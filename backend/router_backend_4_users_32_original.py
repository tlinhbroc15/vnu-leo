"""
Backend mô phỏng kết nối Router người dùng qua vệ tinh LEO cho 4 địa điểm:
- Hải Phòng
- Vinh
- Trường Sa
- Phú Quốc

Mục tiêu backend:
1. Tính vị trí 32 vệ tinh LEO theo thời gian.
2. Với mỗi Router người dùng, tìm vệ tinh tốt nhất để kết nối.
3. Kiểm tra tuyến Internet đầy đủ: Router -> Satellite -> Gateway -> Internet.
4. Tính Azimuth, Elevation, Range, FSPL, C/N, latency.
5. Mô phỏng duy trì session và handover vệ tinh/gateway.
6. Xuất log CSV và summary JSON để frontend desktop đọc.

Chỉ cần cài: pip install numpy
"""

from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np


# ============================================================
# 1. THÔNG SỐ MÔ PHỎNG
# ============================================================

R_EARTH_KM = 6371.0
MU = 398600.4418                    # km^3/s^2
OMEGA_EARTH = 7.2921159e-5          # rad/s
LIGHT_SPEED_KM_S = 299792.458

ALTITUDE_KM = 1200.0
R_SAT_KM = R_EARTH_KM + ALTITUDE_KM
MEAN_MOTION = math.sqrt(MU / (R_SAT_KM ** 3))

# Dùng 32 vệ tinh theo yêu cầu.
# Chọn 8 mặt phẳng x 4 vệ tinh, inclination 30 độ để tập trung phủ khu vực Việt Nam.
NUM_PLANES = 8
SATS_PER_PLANE = 4
NUM_SATS = NUM_PLANES * SATS_PER_PLANE
WALKER_INCLINATION_DEG = 30.0
WALKER_PHASING_F = 1

# Ngưỡng kết nối.
MIN_ELEV_DEG = 10.0
HANDOVER_ELEV_DEG = 15.0
MIN_CN_DB = 8.0
GOOD_CN_DB = 14.0
HANDOVER_MARGIN_DB = 2.5
ROUTE_HANDOVER_SCORE_MARGIN = 15.0   # chống ping-pong: chỉ handover nếu tuyến mới tốt hơn đáng kể

# Tần số downlink giả lập Ku-band.
FREQ_GHZ = 12.0
FREQ_MHZ = FREQ_GHZ * 1000.0

# Hằng số link budget mô phỏng.
# C/N = LINK_BUDGET_CONSTANT_DB - FSPL - phụ hao
# Có thể chỉnh để mô phỏng anten tốt/yếu hơn.
LINK_BUDGET_CONSTANT_DB = 194.0
ATMOSPHERIC_LOSS_DB = 1.0
RAIN_LOSS_DB = 0.5

# Độ trễ bổ sung qua gateway/core network.
CORE_NETWORK_DELAY_MS = 10.0
MAKE_BEFORE_BREAK_GAP_MS = 200.0

# Mặc định chạy mô phỏng 24h, mỗi bước 60 giây.
DEFAULT_DURATION_SEC = 24 * 3600
DEFAULT_STEP_SEC = 60


# ============================================================
# 2. ĐỊA ĐIỂM ROUTER NGƯỜI DÙNG VÀ GATEWAY
# ============================================================

ROUTER_SITES = [
    {"name": "HAI_PHONG", "display_name": "Hải Phòng", "lat": 20.8449, "lon": 106.6881, "user_ip": "10.10.1.10"},
    {"name": "VINH", "display_name": "Vinh", "lat": 18.6796, "lon": 105.6813, "user_ip": "10.10.2.10"},
    {"name": "TRUONG_SA", "display_name": "Trường Sa", "lat": 8.6400, "lon": 111.9200, "user_ip": "10.10.3.10"},
    {"name": "PHU_QUOC", "display_name": "Phú Quốc", "lat": 10.2899, "lon": 103.9840, "user_ip": "10.10.4.10"},
]

GATEWAYS = [
    {"name": "HN", "display_name": "Gateway Hà Nội", "lat": 21.0285, "lon": 105.8542},
    {"name": "DN", "display_name": "Gateway Đà Nẵng", "lat": 16.0470, "lon": 108.2062},
    {"name": "HCM", "display_name": "Gateway TP.HCM", "lat": 10.8231, "lon": 106.6297},
]


# ============================================================
# 3. DATA CLASS TRẢ DỮ LIỆU CHO FRONTEND
# ============================================================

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


@dataclass
class SatelliteDef:
    sat_id: str
    plane: int
    slot: int
    altitude_km: float
    inclination_deg: float
    raan_deg: float
    initial_true_anomaly_deg: float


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


# ============================================================
# 4. CÁC HÀM TÍNH TOÁN CƠ BẢN
# ============================================================

def ground_point_from_dict(item: Dict) -> GroundPoint:
    lat_rad = math.radians(item["lat"])
    lon_rad = math.radians(item["lon"])
    x = R_EARTH_KM * math.cos(lat_rad) * math.cos(lon_rad)
    y = R_EARTH_KM * math.cos(lat_rad) * math.sin(lon_rad)
    z = R_EARTH_KM * math.sin(lat_rad)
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
    )


def generate_walker_constellation() -> List[SatelliteDef]:
    """Sinh chòm Walker 32 vệ tinh: 8 mặt phẳng x 4 vệ tinh."""
    sats: List[SatelliteDef] = []
    sat_index = 1

    for plane in range(NUM_PLANES):
        raan_deg = plane * 360.0 / NUM_PLANES
        # Walker phasing: lệch pha giữa các mặt phẳng để giảm khoảng trống phủ sóng.
        plane_phase_deg = plane * WALKER_PHASING_F * 360.0 / NUM_SATS

        for slot in range(SATS_PER_PLANE):
            nu_deg = (slot * 360.0 / SATS_PER_PLANE + plane_phase_deg) % 360.0
            sats.append(
                SatelliteDef(
                    sat_id=f"SAT-{sat_index:02d}",
                    plane=plane + 1,
                    slot=slot + 1,
                    altitude_km=ALTITUDE_KM,
                    inclination_deg=WALKER_INCLINATION_DEG,
                    raan_deg=raan_deg,
                    initial_true_anomaly_deg=nu_deg,
                )
            )
            sat_index += 1

    return sats


def satellite_ecef(sat: SatelliteDef, time_sec: float) -> Tuple[float, float, float]:
    """Tính tọa độ ECEF của vệ tinh theo thời gian, giả sử quỹ đạo tròn."""
    inc = math.radians(sat.inclination_deg)
    raan = math.radians(sat.raan_deg)
    nu0 = math.radians(sat.initial_true_anomaly_deg)
    theta = nu0 + MEAN_MOTION * time_sec

    # ECI circular orbit.
    x_eci = R_SAT_KM * (math.cos(raan) * math.cos(theta) - math.sin(raan) * math.cos(inc) * math.sin(theta))
    y_eci = R_SAT_KM * (math.sin(raan) * math.cos(theta) + math.cos(raan) * math.cos(inc) * math.sin(theta))
    z_eci = R_SAT_KM * (math.sin(inc) * math.sin(theta))

    # ECI -> ECEF do Trái Đất tự quay.
    theta_g = OMEGA_EARTH * time_sec
    x_ecef = x_eci * math.cos(theta_g) + y_eci * math.sin(theta_g)
    y_ecef = -x_eci * math.sin(theta_g) + y_eci * math.cos(theta_g)
    z_ecef = z_eci

    return x_ecef, y_ecef, z_ecef


def calc_az_el_range(ground: GroundPoint, sat_xyz: Tuple[float, float, float]) -> Tuple[float, float, float]:
    """Tính azimuth, elevation, range từ điểm mặt đất tới vệ tinh."""
    sx, sy, sz = sat_xyz
    dx = sx - ground.x
    dy = sy - ground.y
    dz = sz - ground.z

    # Hệ East-North-Up.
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
    elevation_deg = math.degrees(math.asin(up / slant_range_km))
    azimuth_deg = math.degrees(math.atan2(east, north)) % 360.0
    return azimuth_deg, elevation_deg, slant_range_km


def calc_fspl(distance_km: float, freq_mhz: float = FREQ_MHZ) -> float:
    """Free Space Path Loss, d tính bằng km, f tính bằng MHz."""
    return 20.0 * math.log10(distance_km) + 20.0 * math.log10(freq_mhz) + 32.44


def calc_link_metrics(ground: GroundPoint, sat_xyz: Tuple[float, float, float]) -> LinkMetrics:
    az, el, rng = calc_az_el_range(ground, sat_xyz)
    fspl = calc_fspl(rng)
    cn = LINK_BUDGET_CONSTANT_DB - fspl - ATMOSPHERIC_LOSS_DB - RAIN_LOSS_DB
    latency_oneway_ms = rng / LIGHT_SPEED_KM_S * 1000.0

    if el < MIN_ELEV_DEG:
        status = "BELOW_ELEVATION"
    elif cn < MIN_CN_DB:
        status = "LOW_CN"
    elif cn >= GOOD_CN_DB:
        status = "GOOD"
    else:
        status = "FAIR"

    return LinkMetrics(
        azimuth_deg=az,
        elevation_deg=el,
        range_km=rng,
        fspl_db=fspl,
        cn_db=cn,
        latency_oneway_ms=latency_oneway_ms,
        status=status,
    )


def is_link_usable(link: LinkMetrics) -> bool:
    return link.elevation_deg >= MIN_ELEV_DEG and link.cn_db >= MIN_CN_DB


def route_score(router_link: LinkMetrics, gateway_link: LinkMetrics) -> float:
    """Chấm điểm tuyến Router -> Satellite -> Gateway."""
    bottleneck_cn = min(router_link.cn_db, gateway_link.cn_db)
    bottleneck_elev = min(router_link.elevation_deg, gateway_link.elevation_deg)
    total_latency = router_link.latency_oneway_ms + gateway_link.latency_oneway_ms + CORE_NETWORK_DELAY_MS

    # Ưu tiên C/N, sau đó elevation, trừ nhẹ độ trễ.
    return bottleneck_cn * 10.0 + bottleneck_elev * 0.25 - total_latency * 0.05


# ============================================================
# 5. BACKEND MÔ PHỎNG ROUTER
# ============================================================

class RouterConnectionBackend:
    def __init__(self):
        self.routers = [ground_point_from_dict(item) for item in ROUTER_SITES]
        self.gateways = [ground_point_from_dict(item) for item in GATEWAYS]
        self.satellites = generate_walker_constellation()
        self.sessions: Dict[str, RouterSessionState] = {}
        self.event_log: List[Dict] = []

        for idx, router in enumerate(self.routers, start=1):
            self.sessions[router.name] = RouterSessionState(
                router_name=router.name,
                router_display_name=router.display_name,
                session_id=f"SES-{idx:04d}",
                user_ip=router.user_ip or f"10.10.{idx}.10",
            )

    def get_config(self) -> Dict:
        return {
            "num_sats": NUM_SATS,
            "num_planes": NUM_PLANES,
            "sats_per_plane": SATS_PER_PLANE,
            "altitude_km": ALTITUDE_KM,
            "inclination_deg": WALKER_INCLINATION_DEG,
            "min_elevation_deg": MIN_ELEV_DEG,
            "min_cn_db": MIN_CN_DB,
            "frequency_ghz": FREQ_GHZ,
            "routers": [asdict(r) for r in self.routers],
            "gateways": [asdict(g) for g in self.gateways],
        }

    def get_satellite_positions(self, time_sec: float) -> Dict[str, Tuple[float, float, float]]:
        return {sat.sat_id: satellite_ecef(sat, time_sec) for sat in self.satellites}

    def find_best_route_for_router(
        self,
        router: GroundPoint,
        sat_positions: Dict[str, Tuple[float, float, float]],
        preferred_satellite_id: Optional[str] = None,
        preferred_gateway_name: Optional[str] = None,
    ) -> Optional[RouteCandidate]:
        """
        Tìm tuyến phục vụ cho một router.
        Điều kiện tuyến Internet hợp lệ:
        - Router nhìn thấy vệ tinh.
        - Cùng vệ tinh đó được ít nhất một Gateway nhìn thấy.

        Có cơ chế hysteresis/stickiness:
        - Nếu tuyến hiện tại vẫn tốt, không đổi tuyến chỉ vì tuyến khác nhỉnh hơn rất nhỏ.
        - Chỉ handover khi tuyến mới tốt hơn đáng kể hoặc tuyến hiện tại gần mất tín hiệu.
        """
        best: Optional[RouteCandidate] = None
        current: Optional[RouteCandidate] = None

        for sat_id, sat_xyz in sat_positions.items():
            router_link = calc_link_metrics(router, sat_xyz)
            if not is_link_usable(router_link):
                continue

            for gateway in self.gateways:
                gateway_link = calc_link_metrics(gateway, sat_xyz)
                if not is_link_usable(gateway_link):
                    continue

                score = route_score(router_link, gateway_link)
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

    def update_session(self, router: GroundPoint, best_route: Optional[RouteCandidate], time_sec: int, step_sec: int) -> Dict:
        session = self.sessions[router.name]
        previous_sat = session.current_satellite_id
        previous_gw = session.current_gateway_name

        if best_route is None:
            session.status = "NO_SIGNAL"
            session.current_satellite_id = None
            session.current_gateway_name = None
            session.current_gateway_display_name = None
            session.outage_seconds += step_sec
            session.last_event = "NO_ROUTE_AVAILABLE"

            snapshot = self._snapshot_from_session(session, time_sec, best_route)
            return snapshot

        # Có tuyến hợp lệ.
        route_changed = (
            previous_sat != best_route.satellite_id
            or previous_gw != best_route.gateway_name
        )

        # Xác định trạng thái.
        if previous_sat is None or previous_gw is None:
            session.status = "CONNECTED"
            session.last_event = f"INITIAL_CONNECT {best_route.satellite_id} via {best_route.gateway_display_name}"
        elif route_changed:
            session.status = "HANDOVER_SUCCESS"
            session.handover_count += 1
            session.last_handover_time_sec = time_sec
            session.last_event = (
                f"HANDOVER {previous_sat}/{previous_gw} -> "
                f"{best_route.satellite_id}/{best_route.gateway_name}"
            )
            self.event_log.append({
                "time_sec": time_sec,
                "router": router.display_name,
                "session_id": session.session_id,
                "from_satellite": previous_sat,
                "to_satellite": best_route.satellite_id,
                "from_gateway": previous_gw,
                "to_gateway": best_route.gateway_name,
                "handover_gap_ms": MAKE_BEFORE_BREAK_GAP_MS,
                "user_ip_maintained": session.user_ip,
                "session_maintained": session.session_id,
            })
        else:
            # Nếu tuyến hiện tại vẫn dùng được nhưng gần ngưỡng thì cảnh báo chuẩn bị handover.
            if (
                best_route.router_link.elevation_deg < HANDOVER_ELEV_DEG
                or best_route.bottleneck_cn_db < MIN_CN_DB + HANDOVER_MARGIN_DB
            ):
                session.status = "HANDOVER_PREPARE"
                session.last_event = "LOW_MARGIN_PREPARE_HANDOVER"
            else:
                session.status = "TRACKING"
                session.last_event = "TRACKING_ACTIVE_ROUTE"

        session.current_satellite_id = best_route.satellite_id
        session.current_gateway_name = best_route.gateway_name
        session.current_gateway_display_name = best_route.gateway_display_name
        session.connected_seconds += step_sec

        return self._snapshot_from_session(session, time_sec, best_route)

    def step(self, time_sec: int, step_sec: int = DEFAULT_STEP_SEC) -> Dict:
        """
        Hàm chính cho frontend gọi theo từng tick thời gian.
        Trả về trạng thái 4 router tại thời điểm time_sec.
        """
        sat_positions = self.get_satellite_positions(time_sec)
        router_snapshots = []

        for router in self.routers:
            session = self.sessions[router.name]
            best_route = self.find_best_route_for_router(
                router,
                sat_positions,
                preferred_satellite_id=session.current_satellite_id,
                preferred_gateway_name=session.current_gateway_name,
            )
            router_snapshots.append(self.update_session(router, best_route, time_sec, step_sec))

        return {
            "time_sec": time_sec,
            "time_hms": seconds_to_hms(time_sec),
            "router_count": len(self.routers),
            "routers": router_snapshots,
        }

    def run(
        self,
        duration_sec: int = DEFAULT_DURATION_SEC,
        step_sec: int = DEFAULT_STEP_SEC,
        export_dir: str | Path = ".",
        export: bool = True,
    ) -> Dict:
        """Chạy mô phỏng và xuất log để frontend/báo cáo sử dụng."""
        export_dir = Path(export_dir)
        export_dir.mkdir(parents=True, exist_ok=True)

        rows: List[Dict] = []
        final_snapshot: Optional[Dict] = None

        for time_sec in range(0, duration_sec, step_sec):
            final_snapshot = self.step(time_sec=time_sec, step_sec=step_sec)
            for item in final_snapshot["routers"]:
                rows.append(flatten_snapshot(item))

        summary = self.build_summary(duration_sec=duration_sec, step_sec=step_sec, final_snapshot=final_snapshot)

        if export:
            csv_path = export_dir / "router_connection_log_4_users_32.csv"
            json_path = export_dir / "router_connection_summary_4_users_32.json"
            events_path = export_dir / "router_handover_events_4_users_32.json"

            write_csv(csv_path, rows)
            json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
            events_path.write_text(json.dumps(self.event_log, ensure_ascii=False, indent=2), encoding="utf-8")

            summary["exported_files"] = {
                "connection_log_csv": str(csv_path),
                "summary_json": str(json_path),
                "handover_events_json": str(events_path),
            }

        return summary

    def build_summary(self, duration_sec: int, step_sec: int, final_snapshot: Optional[Dict]) -> Dict:
        routers_summary = []
        for session in self.sessions.values():
            availability = session.connected_seconds / max(duration_sec, 1)
            routers_summary.append({
                "router": session.router_display_name,
                "session_id": session.session_id,
                "user_ip": session.user_ip,
                "final_status": session.status,
                "final_satellite": session.current_satellite_id,
                "final_gateway": session.current_gateway_display_name,
                "handover_count": session.handover_count,
                "connected_seconds": session.connected_seconds,
                "outage_seconds": session.outage_seconds,
                "availability_percent": round(availability * 100.0, 3),
                "last_event": session.last_event,
            })

        return {
            "simulation": {
                "duration_sec": duration_sec,
                "duration_hms": seconds_to_hms(duration_sec),
                "step_sec": step_sec,
                "num_sats": NUM_SATS,
                "num_planes": NUM_PLANES,
                "sats_per_plane": SATS_PER_PLANE,
                "altitude_km": ALTITUDE_KM,
                "inclination_deg": WALKER_INCLINATION_DEG,
                "min_elevation_deg": MIN_ELEV_DEG,
                "min_cn_db": MIN_CN_DB,
                "route_requirement": "Router -> Satellite -> Gateway -> Internet",
            },
            "routers": routers_summary,
            "handover_events_count": len(self.event_log),
            "last_snapshot": final_snapshot,
        }

    def _snapshot_from_session(
        self,
        session: RouterSessionState,
        time_sec: int,
        route: Optional[RouteCandidate],
    ) -> Dict:
        base = {
            "time_sec": time_sec,
            "time_hms": seconds_to_hms(time_sec),
            "router_name": session.router_name,
            "router_display_name": session.router_display_name,
            "session_id": session.session_id,
            "user_ip": session.user_ip,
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
                "router_azimuth_deg": None,
                "router_elevation_deg": None,
                "router_range_km": None,
                "router_fspl_db": None,
                "router_cn_db": None,
                "gateway_elevation_deg": None,
                "gateway_cn_db": None,
                "rtt_ms": None,
                "route_score": None,
                "bottleneck_cn_db": None,
                "bottleneck_elevation_deg": None,
            })
            return base

        base.update({
            "router_azimuth_deg": round(route.router_link.azimuth_deg, 3),
            "router_elevation_deg": round(route.router_link.elevation_deg, 3),
            "router_range_km": round(route.router_link.range_km, 3),
            "router_fspl_db": round(route.router_link.fspl_db, 3),
            "router_cn_db": round(route.router_link.cn_db, 3),
            "router_link_status": route.router_link.status,
            "gateway_azimuth_deg": round(route.gateway_link.azimuth_deg, 3),
            "gateway_elevation_deg": round(route.gateway_link.elevation_deg, 3),
            "gateway_range_km": round(route.gateway_link.range_km, 3),
            "gateway_fspl_db": round(route.gateway_link.fspl_db, 3),
            "gateway_cn_db": round(route.gateway_link.cn_db, 3),
            "gateway_link_status": route.gateway_link.status,
            "rtt_ms": round(route.rtt_ms, 3),
            "route_score": round(route.route_score, 3),
            "bottleneck_cn_db": round(route.bottleneck_cn_db, 3),
            "bottleneck_elevation_deg": round(route.bottleneck_elevation_deg, 3),
        })
        return base


# ============================================================
# 6. HÀM PHỤ TRỢ XUẤT LOG
# ============================================================

def seconds_to_hms(time_sec: int | float) -> str:
    time_sec = int(time_sec)
    h = time_sec // 3600
    m = (time_sec % 3600) // 60
    s = time_sec % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def flatten_snapshot(snapshot: Dict) -> Dict:
    return dict(snapshot)


def write_csv(path: Path, rows: List[Dict]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return

    fieldnames = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


# ============================================================
# 7. DEMO CHẠY BACKEND
# ============================================================

if __name__ == "__main__":
    backend = RouterConnectionBackend()

    print("=== VNU-LEO ROUTER CONNECTION BACKEND ===")
    print(f"Routers: {', '.join([r['display_name'] for r in ROUTER_SITES])}")
    print(f"Satellites: {NUM_SATS} = {NUM_PLANES} planes x {SATS_PER_PLANE} satellites")
    print(f"Altitude: {ALTITUDE_KM} km | Inclination: {WALKER_INCLINATION_DEG}°")
    print(f"Min Elevation: {MIN_ELEV_DEG}° | Min C/N: {MIN_CN_DB} dB")
    print("Running 24h simulation...\n")

    output_dir = Path(__file__).resolve().parent
    summary = backend.run(
        duration_sec=DEFAULT_DURATION_SEC,
        step_sec=DEFAULT_STEP_SEC,
        export_dir=output_dir,
        export=True,
    )

    print(json.dumps(summary, ensure_ascii=False, indent=2))
