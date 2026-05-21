"""
ConstellationProvider

Nguồn dữ liệu vệ tinh duy nhất cho app:
- Số lượng vệ tinh: lấy từ vnu_leo_min_satellite_calculator.py giống be_final.py.
- Tên vệ tinh: LEO-00, LEO-01, ... giống be_final.py.
- Quỹ đạo: dùng calc.generate_walker_orbits(config), không dùng cấu hình 32 vệ tinh cố định
  của router_backend_4_users_32.py.

File này chỉ xử lý phần chòm vệ tinh/quỹ đạo.
Các công thức router/link/handover nằm trong router_backend_unified.py.
"""

from __future__ import annotations

import json
import math
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import vnu_leo_min_satellite_calculator as calc


CACHE_FILE = Path(__file__).resolve().parent / "constellation_cache.json"


@dataclass
class SatellitePoint:
    sat_id: str
    index: int
    plane: int
    slot: int
    lat: float
    lon: float
    x: float
    y: float
    z: float


class ConstellationProvider:
    def __init__(self, use_cache: bool = True):
        self.use_cache = use_cache
        self.config, self.coverage_meta = self._load_or_compute_config()

        self.num_sats = self.config.total_sats
        self.inc_rad, self.raan_rad, self.nu0_rad = calc.generate_walker_orbits(self.config)

        self.r_earth_km = calc.R_EARTH_KM
        self.altitude_km = self.config.altitude_km
        self.r_sat_km = self.r_earth_km + self.altitude_km
        self.mu = calc.MU_EARTH
        self.omega_earth = calc.OMEGA_EARTH
        self.light_speed_km_s = calc.C_KM_S
        self.mean_motion = math.sqrt(self.mu / (self.r_sat_km ** 3))
        self.min_elev_deg = calc.MIN_ELEV_DEG

    def _load_or_compute_config(self):
        """
        Mặc định dùng đúng logic be_final.py:
            best_coverage = calc.find_minimum_satellites()
            config = best_coverage.config

        Có cache để lần sau mở app nhanh hơn.
        Nếu muốn buộc tính lại:
            set LEO_RECOMPUTE_CONFIG=1
        """
        recompute = os.getenv("LEO_RECOMPUTE_CONFIG", "0") == "1"

        if self.use_cache and CACHE_FILE.exists() and not recompute:
            data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            cfg = calc.ConstellationConfig(**data["config"])
            return cfg, data.get("coverage_meta", {"source": "cache"})

        calc.VERBOSE = os.getenv("LEO_VERBOSE", "0") == "1"
        best_coverage = calc.find_minimum_satellites()
        if best_coverage is None:
            raise RuntimeError("Không tìm được cấu hình vệ tinh phù hợp từ calculator.")

        cfg = best_coverage.config
        meta = {
            "source": "vnu_leo_min_satellite_calculator.find_minimum_satellites",
            "coverage_ratio": best_coverage.coverage_ratio,
            "min_point_coverage_ratio": best_coverage.min_point_coverage_ratio,
            "max_gap_sec": best_coverage.max_gap_sec,
            "worst_point_name": best_coverage.worst_point_name,
            "avg_visible_sats": best_coverage.avg_visible_sats,
            "max_visible_sats": best_coverage.max_visible_sats,
        }

        if self.use_cache:
            CACHE_FILE.write_text(
                json.dumps({"config": asdict(cfg), "coverage_meta": meta}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

        return cfg, meta

    def satellite_id(self, index: int) -> str:
        return f"LEO-{index:02d}"

    def plane_slot(self, index: int) -> Tuple[int, int]:
        plane = index // self.config.sats_per_plane + 1
        slot = index % self.config.sats_per_plane + 1
        return plane, slot

    def position_ecef(self, index: int, time_sec: float) -> Tuple[float, float, float]:
        inc = self.inc_rad[index]
        raan = self.raan_rad[index]
        nu0 = self.nu0_rad[index]
        theta = nu0 + self.mean_motion * time_sec

        x_eci = self.r_sat_km * (
            math.cos(raan) * math.cos(theta)
            - math.sin(raan) * math.cos(inc) * math.sin(theta)
        )
        y_eci = self.r_sat_km * (
            math.sin(raan) * math.cos(theta)
            + math.cos(raan) * math.cos(inc) * math.sin(theta)
        )
        z_eci = self.r_sat_km * (math.sin(inc) * math.sin(theta))

        theta_g = self.omega_earth * time_sec
        x_ecef = x_eci * math.cos(theta_g) + y_eci * math.sin(theta_g)
        y_ecef = -x_eci * math.sin(theta_g) + y_eci * math.cos(theta_g)
        z_ecef = z_eci

        return x_ecef, y_ecef, z_ecef

    def ecef_to_lat_lon(self, xyz: Tuple[float, float, float]) -> Tuple[float, float]:
        x, y, z = xyz
        lon = math.degrees(math.atan2(y, x))
        lat = math.degrees(math.asin(z / max(math.sqrt(x * x + y * y + z * z), 1e-9)))
        return lat, lon

    def satellite_positions(self, time_sec: float) -> Dict[str, SatellitePoint]:
        result: Dict[str, SatellitePoint] = {}

        for i in range(self.num_sats):
            xyz = self.position_ecef(i, time_sec)
            lat, lon = self.ecef_to_lat_lon(xyz)
            plane, slot = self.plane_slot(i)
            sat_id = self.satellite_id(i)

            result[sat_id] = SatellitePoint(
                sat_id=sat_id,
                index=i,
                plane=plane,
                slot=slot,
                lat=lat,
                lon=lon,
                x=xyz[0],
                y=xyz[1],
                z=xyz[2],
            )

        return result

    def frontend_config(self) -> Dict:
        return {
            "num_sats": self.num_sats,
            "num_planes": self.config.planes,
            "sats_per_plane": self.config.sats_per_plane,
            "altitude_km": self.config.altitude_km,
            "inclination_deg": self.config.inclination_deg,
            "walker_phasing": self.config.phasing,
            "min_elevation_deg": self.min_elev_deg,
            "satellite_name_format": "LEO-00",
            "coverage_meta": self.coverage_meta,
        }
