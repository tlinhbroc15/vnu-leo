"""
Router backend thống nhất cho Tauri v2 app.

Nguyên tắc ghép 2 nguồn:
1. Phần vệ tinh:
   - Số lượng vệ tinh, tên vệ tinh LEO-xx và quỹ đạo lấy từ constellation_provider.py.
   - constellation_provider.py dùng đúng logic be_final.py + vnu_leo_min_satellite_calculator.py.
2. Phần router:
   - Giữ công thức và tư duy xử lý từ router_backend_4_users_32.py:
     Azimuth, Elevation, Range, FSPL, C/N, latency, route score,
     session, handover, hysteresis, gateway selection.

Chạy:
    python backend/router_backend_unified.py

WebSocket:
    ws://127.0.0.1:8000/ws
"""

from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

from constellation_provider import ConstellationProvider, SatellitePoint


FREQ_GHZ = 12.0
FREQ_MHZ = FREQ_GHZ * 1000.0
MIN_CN_DB = 8.0
GOOD_CN_DB = 14.0
HANDOVER_ELEV_DEG = 15.0
HANDOVER_MARGIN_DB = 2.5
ROUTE_HANDOVER_SCORE_MARGIN = 15.0
LINK_BUDGET_CONSTANT_DB = 194.0
ATMOSPHERIC_LOSS_DB = 1.0
RAIN_LOSS_DB = 0.5
CORE_NETWORK_DELAY_MS = 10.0
MAKE_BEFORE_BREAK_GAP_MS = 200.0
DEFAULT_STEP_SEC = 30
WS_SLEEP_SEC = 0.25

ROUTER_SITES = [
    {"name": "HAI_PHONG", "display_name": "Hải Phòng", "lat": 20.8449, "lon": 106.6881, "user_ip": "10.10.1.10"},
    {"name": "VINH", "display_name": "Vinh", "lat": 18.6796, "lon": 105.6813, "user_ip": "10.10.2.10"},
    {"name": "TRUONG_SA", "display_name": "Trường Sa", "lat": 8.6400, "lon": 111.9200, "user_ip": "10.10.3.10"},
    {"name": "PHU_QUOC", "display_name": "Phú Quốc", "lat": 10.2899, "lon": 103.9840, "user_ip": "10.10.4.10"},
]

GATEWAYS = [
    {"name": "HN", "display_name": "Gateway Hà Nội", "short_name": "Hà Nội", "lat": 21.0285, "lon": 105.8542},
    {"name": "DN", "display_name": "Gateway Đà Nẵng", "short_name": "Đà Nẵng", "lat": 16.0470, "lon": 108.2062},
    {"name": "HCM", "display_name": "Gateway TP.HCM", "short_name": "TP HCM", "lat": 10.8231, "lon": 106.6297},
]


@dataclass
class GroundPoint:
    name: str
    display_name: str
    lat_deg: float
    lon_deg: float
    lat_rad: float
    lon_rad: float
    x: float
    y: float
    z: float
    user_ip: Optional[str] = None
    short_name: Optional[str] = None


@dataclass
class LinkMetrics:
    azimuth_deg: float
    elevation_deg: float
    range_km: float
    fspl_db: float
    cn_db: float
    latency_oneway_ms: float
    status: str


@dataclass
class RouteCandidate:
    router_name: str
    router_display_name: str
    satellite_id: str
    gateway_name: str
    gateway_display_name: str
    router_link: LinkMetrics
    gateway_link: LinkMetrics
    route_score: float
    rtt_ms: float
    bottleneck_cn_db: float
    bottleneck_elevation_deg: float


@dataclass
class RouterSessionState:
    router_name: str
    router_display_name: str
    session_id: str
    user_ip: str
    status: str = "SEARCHING"
    current_satellite_id: Optional[str] = None
    current_gateway_name: Optional[str] = None
    current_gateway_display_name: Optional[str] = None
    handover_count: int = 0
    outage_seconds: int = 0
    connected_seconds: int = 0
    last_handover_time_sec: Optional[int] = None
    last_event: str = "INIT"


def seconds_to_hms(time_sec: int | float) -> str:
    time_sec = int(time_sec) % (24 * 3600)
    h = time_sec // 3600
    m = (time_sec % 3600) // 60
    s = time_sec % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def ground_point_from_dict(item: Dict, r_earth_km: float) -> GroundPoint:
    lat_rad = math.radians(item["lat"])
    lon_rad = math.radians(item["lon"])
    x = r_earth_km * math.cos(lat_rad) * math.cos(lon_rad)
    y = r_earth_km * math.cos(lat_rad) * math.sin(lon_rad)
    z = r_earth_km * math.sin(lat_rad)

    return GroundPoint(
        name=item["name"],
        display_name=item["display_name"],
        lat_deg=item["lat"],
        lon_deg=item["lon"],
        lat_rad=lat_rad,
        lon_rad=lon_rad,
        x=x,
        y=y,
        z=z,
        user_ip=item.get("user_ip"),
        short_name=item.get("short_name"),
    )


def calc_az_el_range(ground: GroundPoint, sat: SatellitePoint) -> Tuple[float, float, float]:
    dx = sat.x - ground.x
    dy = sat.y - ground.y
    dz = sat.z - ground.z

    east = -dx * math.sin(ground.lon_rad) + dy * math.cos(ground.lon_rad)
    north = (
        -dx * math.sin(ground.lat_rad) * math.cos(ground.lon_rad)
        - dy * math.sin(ground.lat_rad) * math.sin(ground.lon_rad)
        + dz * math.cos(ground.lat_rad)
    )
    up = (
        dx * math.cos(ground.lat_rad) * math.cos(ground.lon_rad)
        + dy * math.cos(ground.lat_rad) * math.sin(ground.lon_rad)
        + dz * math.sin(ground.lat_rad)
    )

    slant_range_km = math.sqrt(east ** 2 + north ** 2 + up ** 2)
    elevation_deg = math.degrees(math.asin(up / max(slant_range_km, 1e-9)))
    azimuth_deg = math.degrees(math.atan2(east, north)) % 360.0
    return azimuth_deg, elevation_deg, slant_range_km


def calc_fspl(distance_km: float, freq_mhz: float = FREQ_MHZ) -> float:
    return 20.0 * math.log10(max(distance_km, 1e-9)) + 20.0 * math.log10(freq_mhz) + 32.44


class RouterSimulationBackend:
    def __init__(self):
        self.constellation = ConstellationProvider(use_cache=True)
        self.routers = [ground_point_from_dict(item, self.constellation.r_earth_km) for item in ROUTER_SITES]
        self.gateways = [ground_point_from_dict(item, self.constellation.r_earth_km) for item in GATEWAYS]
        self.sessions: Dict[str, RouterSessionState] = {}
        self.event_log: List[Dict] = []

        for idx, router in enumerate(self.routers, start=1):
            self.sessions[router.name] = RouterSessionState(
                router_name=router.name,
                router_display_name=router.display_name,
                session_id=f"SES-{idx:04d}",
                user_ip=router.user_ip or f"10.10.{idx}.10",
            )

    @property
    def min_elev_deg(self) -> float:
        return self.constellation.min_elev_deg

    def calc_link_metrics(self, ground: GroundPoint, sat: SatellitePoint) -> LinkMetrics:
        az, el, rng = calc_az_el_range(ground, sat)
        fspl = calc_fspl(rng)
        cn = LINK_BUDGET_CONSTANT_DB - fspl - ATMOSPHERIC_LOSS_DB - RAIN_LOSS_DB
        latency_oneway_ms = rng / self.constellation.light_speed_km_s * 1000.0

        if el < self.min_elev_deg:
            status = "BELOW_ELEVATION"
        elif cn < MIN_CN_DB:
            status = "LOW_CN"
        elif cn >= GOOD_CN_DB:
            status = "GOOD"
        else:
            status = "FAIR"

        return LinkMetrics(az, el, rng, fspl, cn, latency_oneway_ms, status)

    def is_link_usable(self, link: LinkMetrics) -> bool:
        return link.elevation_deg >= self.min_elev_deg and link.cn_db >= MIN_CN_DB

    def route_score(self, router_link: LinkMetrics, gateway_link: LinkMetrics) -> float:
        bottleneck_cn = min(router_link.cn_db, gateway_link.cn_db)
        bottleneck_elev = min(router_link.elevation_deg, gateway_link.elevation_deg)
        total_latency = router_link.latency_oneway_ms + gateway_link.latency_oneway_ms + CORE_NETWORK_DELAY_MS
        return bottleneck_cn * 10.0 + bottleneck_elev * 0.25 - total_latency * 0.05

    def find_best_route_for_router(self, router: GroundPoint, sat_positions: Dict[str, SatellitePoint], preferred_satellite_id: Optional[str] = None, preferred_gateway_name: Optional[str] = None) -> Optional[RouteCandidate]:
        best: Optional[RouteCandidate] = None
        current: Optional[RouteCandidate] = None

        for sat_id, sat in sat_positions.items():
            router_link = self.calc_link_metrics(router, sat)
            if not self.is_link_usable(router_link):
                continue

            for gateway in self.gateways:
                gateway_link = self.calc_link_metrics(gateway, sat)
                if not self.is_link_usable(gateway_link):
                    continue

                score = self.route_score(router_link, gateway_link)
                rtt_ms = 2.0 * (router_link.latency_oneway_ms + gateway_link.latency_oneway_ms + CORE_NETWORK_DELAY_MS)

                candidate = RouteCandidate(
                    router_name=router.name,
                    router_display_name=router.display_name,
                    satellite_id=sat_id,
                    gateway_name=gateway.name,
                    gateway_display_name=gateway.display_name,
                    router_link=router_link,
                    gateway_link=gateway_link,
                    route_score=score,
                    rtt_ms=rtt_ms,
                    bottleneck_cn_db=min(router_link.cn_db, gateway_link.cn_db),
                    bottleneck_elevation_deg=min(router_link.elevation_deg, gateway_link.elevation_deg),
                )

                if best is None or candidate.route_score > best.route_score:
                    best = candidate
                if sat_id == preferred_satellite_id and gateway.name == preferred_gateway_name:
                    current = candidate

        if best is None:
            return None
        if current is None:
            return best

        current_has_margin = (
            current.router_link.elevation_deg >= HANDOVER_ELEV_DEG
            and current.gateway_link.elevation_deg >= HANDOVER_ELEV_DEG
            and current.bottleneck_cn_db >= MIN_CN_DB + HANDOVER_MARGIN_DB
        )
        new_route_better_enough = best.route_score > current.route_score + ROUTE_HANDOVER_SCORE_MARGIN

        if current_has_margin and not new_route_better_enough:
            return current
        return best

    def visible_satellites_for_router(self, router: GroundPoint, sat_positions: Dict[str, SatellitePoint], current_satellite_id: Optional[str]) -> List[Dict]:
        visible = []
        for sat_id, sat in sat_positions.items():
            link = self.calc_link_metrics(router, sat)
            if link.elevation_deg >= self.min_elev_deg:
                visible.append({
                    "id": sat_id,
                    "plane": sat.plane,
                    "slot": sat.slot,
                    "lat": round(sat.lat, 4),
                    "lng": round(sat.lon, 4),
                    "azimuth_deg": round(link.azimuth_deg, 2),
                    "elevation_deg": round(link.elevation_deg, 2),
                    "range_km": round(link.range_km, 2),
                    "fspl_db": round(link.fspl_db, 2),
                    "cn_db": round(link.cn_db, 2),
                    "is_current": sat_id == current_satellite_id,
                })
        visible.sort(key=lambda item: item["elevation_deg"], reverse=True)
        return visible[:18]

    def update_session(self, router: GroundPoint, best_route: Optional[RouteCandidate], time_sec: int, step_sec: int, sat_positions: Dict[str, SatellitePoint]) -> Dict:
        session = self.sessions[router.name]
        previous_sat = session.current_satellite_id
        previous_gw = session.current_gateway_name

        if best_route is None:
            if previous_sat is not None or previous_gw is not None:
                self.event_log.append({
                    "time_sec": time_sec,
                    "time_hms": seconds_to_hms(time_sec),
                    "router": router.display_name,
                    "session_id": session.session_id,
                    "from_satellite": previous_sat or "—",
                    "to_satellite": "—",
                    "from_gateway": previous_gw or "—",
                    "to_gateway": "—",
                    "status": "Thất bại",
                    "progress_percent": 0,
                    "handover_gap_ms": None,
                })

            session.status = "NO_SIGNAL"
            session.current_satellite_id = None
            session.current_gateway_name = None
            session.current_gateway_display_name = None
            session.outage_seconds += step_sec
            session.last_event = "NO_ROUTE_AVAILABLE"
            return self.snapshot_from_session(session, time_sec, None, sat_positions, router)

        route_changed = previous_sat != best_route.satellite_id or previous_gw != best_route.gateway_name

        if previous_sat is None or previous_gw is None:
            session.status = "CONNECTED"
            session.last_event = f"INITIAL_CONNECT {best_route.satellite_id} via {best_route.gateway_display_name}"
        elif route_changed:
            session.status = "HANDOVER_SUCCESS"
            session.handover_count += 1
            session.last_handover_time_sec = time_sec
            session.last_event = f"HANDOVER {previous_sat}/{previous_gw} -> {best_route.satellite_id}/{best_route.gateway_name}"
            self.event_log.append({
                "time_sec": time_sec,
                "time_hms": seconds_to_hms(time_sec),
                "router": router.display_name,
                "session_id": session.session_id,
                "from_satellite": previous_sat,
                "to_satellite": best_route.satellite_id,
                "from_gateway": previous_gw,
                "to_gateway": best_route.gateway_name,
                "status": "Thành công",
                "progress_percent": 100,
                "handover_gap_ms": MAKE_BEFORE_BREAK_GAP_MS,
            })
        else:
            if best_route.router_link.elevation_deg < HANDOVER_ELEV_DEG or best_route.bottleneck_cn_db < MIN_CN_DB + HANDOVER_MARGIN_DB:
                session.status = "HANDOVER_PREPARE"
                session.last_event = "LOW_MARGIN_PREPARE_HANDOVER"
            else:
                session.status = "TRACKING"
                session.last_event = "TRACKING_ACTIVE_ROUTE"

        session.current_satellite_id = best_route.satellite_id
        session.current_gateway_name = best_route.gateway_name
        session.current_gateway_display_name = best_route.gateway_display_name
        session.connected_seconds += step_sec
        return self.snapshot_from_session(session, time_sec, best_route, sat_positions, router)

    def snapshot_from_session(self, session: RouterSessionState, time_sec: int, route: Optional[RouteCandidate], sat_positions: Dict[str, SatellitePoint], router: GroundPoint) -> Dict:
        base = {
            "time_sec": time_sec,
            "time_hms": seconds_to_hms(time_sec),
            "router_name": session.router_name,
            "router_display_name": session.router_display_name,
            "session_id": session.session_id,
            "user_ip": session.user_ip,
            "connection": "Online" if route is not None else "Offline",
            "status": session.status,
            "current_satellite_id": session.current_satellite_id,
            "current_gateway_name": session.current_gateway_name,
            "current_gateway_display_name": session.current_gateway_display_name,
            "handover_count": session.handover_count,
            "outage_seconds": session.outage_seconds,
            "connected_seconds": session.connected_seconds,
            "last_event": session.last_event,
        }

        if route is None:
            base.update({
                "azimuth_deg": None,
                "elevation_deg": None,
                "range_km": None,
                "fspl_db": None,
                "cn_db": None,
                "latency_ms": None,
                "gateway_azimuth_deg": None,
                "gateway_elevation_deg": None,
                "gateway_range_km": None,
                "gateway_fspl_db": None,
                "gateway_cn_db": None,
                "route_score": None,
                "bottleneck_cn_db": None,
                "bottleneck_elevation_deg": None,
            })
        else:
            base.update({
                "azimuth_deg": round(route.router_link.azimuth_deg, 2),
                "elevation_deg": round(route.router_link.elevation_deg, 2),
                "range_km": round(route.router_link.range_km, 2),
                "fspl_db": round(route.router_link.fspl_db, 2),
                "cn_db": round(route.router_link.cn_db, 2),
                "latency_ms": round(route.rtt_ms, 2),
                "gateway_azimuth_deg": round(route.gateway_link.azimuth_deg, 2),
                "gateway_elevation_deg": round(route.gateway_link.elevation_deg, 2),
                "gateway_range_km": round(route.gateway_link.range_km, 2),
                "gateway_fspl_db": round(route.gateway_link.fspl_db, 2),
                "gateway_cn_db": round(route.gateway_link.cn_db, 2),
                "route_score": round(route.route_score, 2),
                "bottleneck_cn_db": round(route.bottleneck_cn_db, 2),
                "bottleneck_elevation_deg": round(route.bottleneck_elevation_deg, 2),
            })

        base["visible_satellites"] = self.visible_satellites_for_router(router, sat_positions, session.current_satellite_id)
        return base

    def gateway_summary(self, router_snapshots: List[Dict]) -> List[Dict]:
        rows = []
        for gw in self.gateways:
            served = []
            sats = []
            for router in router_snapshots:
                if router["current_gateway_name"] == gw.name:
                    served.append(router["router_display_name"])
                    if router["current_satellite_id"]:
                        sats.append(router["current_satellite_id"])
            rows.append({
                "gateway_name": gw.name,
                "gateway_display_name": gw.display_name,
                "short_name": gw.short_name,
                "lat": gw.lat_deg,
                "lon": gw.lon_deg,
                "serving_routers": served,
                "connected_satellites": sorted(set(sats)),
                "load": len(served),
                "status": "ACTIVE" if served else "STANDBY",
            })
        return rows

    def satellite_frontend_list(self, sat_positions: Dict[str, SatellitePoint], routers: List[Dict]) -> List[Dict]:
        active_sat_ids = {r["current_satellite_id"] for r in routers if r["current_satellite_id"]}
        in_view_sat_ids = set()
        for r in routers:
            in_view_sat_ids.update(s["id"] for s in r["visible_satellites"])

        result = []
        for sat_id, sat in sat_positions.items():
            if sat_id in active_sat_ids:
                state = "CONNECTED"
            elif sat_id in in_view_sat_ids:
                state = "IN_VIEW"
            else:
                state = "IDLE"
            result.append({"id": sat_id, "lat": round(sat.lat, 4), "lng": round(sat.lon, 4), "plane": sat.plane, "slot": sat.slot, "state": state})
        return result

    def step(self, time_sec: int, step_sec: int = DEFAULT_STEP_SEC) -> Dict:
        sat_positions = self.constellation.satellite_positions(time_sec)
        router_snapshots: List[Dict] = []

        for router in self.routers:
            session = self.sessions[router.name]
            route = self.find_best_route_for_router(router, sat_positions, session.current_satellite_id, session.current_gateway_name)
            router_snapshots.append(self.update_session(router, route, time_sec, step_sec, sat_positions))

        no_signal = sum(1 for r in router_snapshots if r["status"] == "NO_SIGNAL")
        handover_now = sum(1 for r in router_snapshots if r["status"] in {"HANDOVER_PREPARE", "HANDOVER_SUCCESS"})
        connected = len(router_snapshots) - no_signal
        avg_latency = 0.0
        if connected:
            avg_latency = sum((r["latency_ms"] or 0) for r in router_snapshots) / connected

        if no_signal >= 2:
            system_status = "Suy giảm"
            system_status_color = "#ef4444"
        elif no_signal == 1 or handover_now > 0:
            system_status = "Cảnh báo handover"
            system_status_color = "#f59e0b"
        else:
            system_status = "Hoạt động bình thường"
            system_status_color = "#10b981"

        satellites = self.satellite_frontend_list(sat_positions, router_snapshots)
        in_view_sat_count = sum(1 for s in satellites if s["state"] in {"CONNECTED", "IN_VIEW"})

        return {
            "time_sec": time_sec,
            "time_hms": seconds_to_hms(time_sec),
            "config": {
                **self.constellation.frontend_config(),
                "min_cn_db": MIN_CN_DB,
                "frequency_ghz": FREQ_GHZ,
                "route_requirement": "Router -> Satellite -> Gateway -> Internet",
            },
            "overview": {
                "total_satellites": self.constellation.num_sats,
                "active_routers": connected,
                "no_signal_routers": no_signal,
                "in_view_satellites": in_view_sat_count,
                "handover_now": handover_now,
                "system_status": system_status,
                "system_status_color": system_status_color,
                "avg_latency_ms": round(avg_latency, 2),
            },
            "satellites": satellites,
            "routers": router_snapshots,
            "gateway_summary": self.gateway_summary(router_snapshots),
            "handover_log": self.event_log[-80:][::-1],
        }


backend = RouterSimulationBackend()
app = FastAPI(title="VNU-LEO Router Console Backend")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


@app.get("/health")
async def health():
    return {"status": "ok", "config": {**backend.constellation.frontend_config(), "min_cn_db": MIN_CN_DB, "frequency_ghz": FREQ_GHZ}}


@app.get("/snapshot")
async def snapshot(time_sec: int = 0):
    return backend.step(time_sec=time_sec)


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    frame = 0
    try:
        while True:
            payload = backend.step(frame * DEFAULT_STEP_SEC, DEFAULT_STEP_SEC)
            await websocket.send_json(payload)
            frame += 1
            await asyncio.sleep(WS_SLEEP_SEC)
    except WebSocketDisconnect:
        print("WebSocket disconnected")
    except Exception as exc:
        print("WebSocket error:", exc)


if __name__ == "__main__":
    print("=== VNU-LEO ROUTER CONSOLE BACKEND ===")
    cfg = backend.constellation.config
    print(f"Satellites: {cfg.total_sats} | Planes: {cfg.planes} | Sats/plane: {cfg.sats_per_plane}")
    print(f"Altitude: {cfg.altitude_km} km | Inclination: {cfg.inclination_deg}° | Phasing: {cfg.phasing}")
    print("WS: ws://127.0.0.1:8000/ws")
    uvicorn.run(app, host="127.0.0.1", port=8000)
