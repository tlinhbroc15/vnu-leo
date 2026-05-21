export type VisibleSatellite = {
  id: string;
  plane: number;
  slot: number;
  lat: number;
  lng: number;
  azimuth_deg: number;
  elevation_deg: number;
  range_km: number;
  fspl_db: number;
  cn_db: number;
  is_current: boolean;
};

export type RouterState = {
  time_sec: number;
  time_hms: string;
  router_name: string;
  router_display_name: string;
  session_id: string;
  user_ip: string;
  connection: string;
  status: string;
  current_satellite_id: string | null;
  current_gateway_name: string | null;
  current_gateway_display_name: string | null;
  handover_count: number;
  outage_seconds: number;
  connected_seconds: number;
  last_event: string;
  azimuth_deg: number | null;
  elevation_deg: number | null;
  range_km: number | null;
  fspl_db: number | null;
  cn_db: number | null;
  latency_ms: number | null;
  gateway_azimuth_deg: number | null;
  gateway_elevation_deg: number | null;
  gateway_range_km: number | null;
  gateway_fspl_db: number | null;
  gateway_cn_db: number | null;
  route_score: number | null;
  bottleneck_cn_db: number | null;
  bottleneck_elevation_deg: number | null;
  visible_satellites: VisibleSatellite[];
};

export type GatewaySummary = {
  gateway_name: string;
  gateway_display_name: string;
  short_name: string;
  lat: number;
  lon: number;
  serving_routers: string[];
  connected_satellites: string[];
  load: number;
  status: string;
};

export type HandoverEvent = {
  time_sec: number;
  time_hms: string;
  router: string;
  session_id: string;
  from_satellite: string;
  to_satellite: string;
  from_gateway: string;
  to_gateway: string;
  status: string;
  progress_percent: number;
  handover_gap_ms: number | null;
};

export type LeoPayload = {
  time_sec: number;
  time_hms: string;
  config: {
    num_sats: number;
    num_planes: number;
    sats_per_plane: number;
    altitude_km: number;
    inclination_deg: number;
    walker_phasing: number;
    min_elevation_deg: number;
    min_cn_db: number;
    frequency_ghz: number;
    satellite_name_format: string;
    route_requirement: string;
    coverage_meta: Record<string, unknown>;
  };
  overview: {
    total_satellites: number;
    active_routers: number;
    no_signal_routers: number;
    in_view_satellites: number;
    handover_now: number;
    system_status: string;
    system_status_color: string;
    avg_latency_ms: number;
  };
  satellites: Array<{
    id: string;
    lat: number;
    lng: number;
    plane: number;
    slot: number;
    state: "CONNECTED" | "IN_VIEW" | "IDLE";
  }>;
  routers: RouterState[];
  gateway_summary: GatewaySummary[];
  handover_log: HandoverEvent[];
};

export type ChartPoint = {
  time: string;
  cn: number | null;
  elevation: number | null;
  latency: number | null;
  fspl: number | null;
};
