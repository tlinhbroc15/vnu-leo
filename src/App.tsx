import { useEffect, useMemo, useState, type ReactNode } from "react";
import {
  Activity,
  Antenna,
  Gauge,
  Globe2,
  LayoutDashboard,
  Radio,
  RotateCcw,
  Satellite,
  ShieldCheck,
  Signal,
  WifiOff,
} from "lucide-react";
import type { ChartPoint, GatewaySummary, HandoverEvent, LeoPayload, RouterState, VisibleSatellite } from "./types";

const ROUTER_TABS = ["Hải Phòng", "Vinh", "Trường Sa", "Phú Quốc"];
const WS_URL = "ws://127.0.0.1:8000/ws";
type HistoryMap = Record<string, ChartPoint[]>;

function formatNumber(value: number | null | undefined, suffix = "", digits = 1) {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value.toFixed(digits)}${suffix}`;
}

function statusClass(status: string) {
  if (status === "NO_SIGNAL") return "danger";
  if (status.includes("HANDOVER")) return "warning";
  if (status === "CONNECTED" || status === "TRACKING") return "success";
  return "muted";
}

function useLeoSocket() {
  const [payload, setPayload] = useState<LeoPayload | null>(null);
  const [connected, setConnected] = useState(false);
  const [lastError, setLastError] = useState("");

  useEffect(() => {
    let ws: WebSocket | null = null;
    let reconnectTimer: number | undefined;
    let closedByEffect = false;

    const connect = () => {
      ws = new WebSocket(WS_URL);
      ws.onopen = () => {
        setConnected(true);
        setLastError("");
      };
      ws.onmessage = (event) => {
        try {
          setPayload(JSON.parse(event.data) as LeoPayload);
        } catch {
          setLastError("Không đọc được JSON từ backend.");
        }
      };
      ws.onerror = () => {
        setConnected(false);
        setLastError("Chưa kết nối được Python backend tại ws://127.0.0.1:8000/ws");
      };
      ws.onclose = () => {
        setConnected(false);
        if (!closedByEffect) reconnectTimer = window.setTimeout(connect, 1200);
      };
    };

    connect();
    return () => {
      closedByEffect = true;
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      if (ws) ws.close();
    };
  }, []);

  return { payload, connected, lastError };
}

export default function App() {
  const { payload, connected, lastError } = useLeoSocket();
  const [activeTab, setActiveTab] = useState("Dashboard");
  const [history, setHistory] = useState<HistoryMap>({});

  useEffect(() => {
    if (!payload) return;
    setHistory((prev) => {
      const next: HistoryMap = { ...prev };
      for (const router of payload.routers) {
        const arr = next[router.router_display_name] ? [...next[router.router_display_name]] : [];
        arr.push({
          time: payload.time_hms,
          cn: router.cn_db,
          elevation: router.elevation_deg,
          latency: router.latency_ms,
          fspl: router.fspl_db,
        });
        next[router.router_display_name] = arr.slice(-80);
      }
      return next;
    });
  }, [payload?.time_sec]);

  const selectedRouter = useMemo(() => {
    if (!payload || activeTab === "Dashboard") return null;
    return payload.routers.find((item) => item.router_display_name === activeTab) ?? null;
  }, [payload, activeTab]);

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-icon"><Satellite size={23} /></div>
          <div><h1>VNU-LEO</h1><p>Router Console</p></div>
        </div>

        <nav className="tabs">
          <button className={activeTab === "Dashboard" ? "tab active" : "tab"} onClick={() => setActiveTab("Dashboard")}>
            <LayoutDashboard size={18} /> Dashboard
          </button>
          {ROUTER_TABS.map((tab) => (
            <button key={tab} className={activeTab === tab ? "tab active" : "tab"} onClick={() => setActiveTab(tab)}>
              <Antenna size={18} /> {tab}
            </button>
          ))}
        </nav>

        <div className="backend-card">
          <div className={`dot ${connected ? "online" : "offline"}`} />
          <div><strong>{connected ? "Backend online" : "Backend offline"}</strong><span>{connected ? "Python WebSocket đang chạy" : "Chạy npm run backend"}</span></div>
        </div>
      </aside>

      <main className="content">
        <Topbar payload={payload} connected={connected} error={lastError} activeTab={activeTab} />
        {!payload ? (
          <EmptyState error={lastError} />
        ) : activeTab === "Dashboard" ? (
          <Dashboard payload={payload} />
        ) : selectedRouter ? (
          <RouterPage router={selectedRouter} history={history[selectedRouter.router_display_name] ?? []} config={payload.config} />
        ) : (
          <EmptyState error="Không tìm thấy router." />
        )}
      </main>
    </div>
  );
}

function Topbar({
  payload,
  connected,
  error,
  activeTab,
}: {
  payload: LeoPayload | null;
  connected: boolean;
  error: string;
  activeTab: string;
}) {
  if (activeTab === "Dashboard") {
    return (
      <header className="dashboard-topbar">
        <div className="dashboard-title-block">
          <p className="eyebrow">Real-time user terminal monitor</p>
          <h2>Dashboard tổng quan kết nối LEO</h2>
          <p className="dashboard-subtitle">
            Theo dõi 4 router người dùng, vệ tinh đang bám bắt, gateway đang phục vụ và trạng thái handover.
          </p>
        </div>

        <div className="dashboard-stat-group">
          <DashboardStatCard
            value={payload ? `${payload.overview.active_routers}/4` : "—"}
            label="Connected"
          />
          <DashboardStatCard
            value={payload ? payload.handover_log.length : "—"}
            label="Handover"
          />
          <DashboardStatCard
            value={payload ? `${payload.overview.avg_latency_ms}` : "—"}
            label="ms"
            subLabel="Avg RTT"
          />
        </div>
      </header>
    );
  }

  return (
    <header className="topbar">
      <div>
        <p className="eyebrow">Tauri v2 · React · Python FastAPI WebSocket</p>
        <h2>{activeTab}</h2>
      </div>

      <div className="topbar-right">
        {payload && (
          <>
            <Pill icon={<Satellite size={15} />} label={`${payload.config.num_sats} vệ tinh`} />
            <Pill icon={<Globe2 size={15} />} label={`${payload.config.num_planes} × ${payload.config.sats_per_plane}`} />
            <Pill icon={<Activity size={15} />} label={payload.time_hms} />
          </>
        )}
        <span className={`connection-pill ${connected ? "success" : "danger"}`}>
          {connected ? "Live" : error || "Offline"}
        </span>
      </div>
    </header>
  );
}

function DashboardStatCard({
  value,
  label,
  subLabel,
}: {
  value: string | number;
  label: string;
  subLabel?: string;
}) {
  return (
    <article className="dashboard-stat-card">
      <strong>{value}</strong>
      <span>{label}</span>
      {subLabel && <small>{subLabel}</small>}
    </article>
  );
}

function EmptyState({ error }: { error: string }) {
  return <section className="empty"><WifiOff size={42} /><h3>Chưa có dữ liệu mô phỏng</h3><p>{error || "Hãy chạy backend Python trước, sau đó mở app Tauri."}</p><code>npm run backend</code><code>npm run tauri:dev</code></section>;
}

function Dashboard({ payload }: { payload: LeoPayload }) {
  return (
    <div className="dashboard-grid compact-dashboard">
      <section className="compact-router-grid">
        {payload.routers.map((router) => (
          <RouterStatusCard key={router.router_name} router={router} />
        ))}
      </section>

      <section className="panel compact-panel">
        <PanelHeader title="Trạm gateway đang phục vụ router" subtitle="Gateway serving map" />
        <GatewayTable rows={payload.gateway_summary} />
      </section>

      <section className="panel compact-panel">
        <div className="compact-panel-title-row">
          <PanelHeader title="Lịch sử chuyển giao kết nối" subtitle="Handover log" />
          <span className="event-count">{payload.handover_log.length} events</span>
        </div>
        <HandoverTable rows={payload.handover_log} routers={payload.routers} time={payload.time_hms} />
      </section>
    </div>
  );
}

function RouterStatusCard({ router }: { router: RouterState }) {
  return (
    <article className="compact-router-card">
      <div className="compact-router-card-head">
        <div>
          <p>Router</p>
          <h3>{router.router_display_name}</h3>
        </div>
        <span className={`badge compact-status ${statusClass(router.status)}`}>{router.status}</span>
      </div>

      <div className="compact-router-lines">
        <span>🛰 {router.current_satellite_id ?? "—"}</span>
        <span>⌂ {router.current_gateway_display_name ?? "—"}</span>
        <span>▥ C/N {formatNumber(router.cn_db, " dB", 2)}</span>
        <span>▥ Elev {formatNumber(router.elevation_deg, "°", 2)}</span>
        <span>⟳ RTT {formatNumber(router.latency_ms, " ms", 2)}</span>
        <span>⟳ HO {router.handover_count}</span>
      </div>
    </article>
  );
}

function HandoverTable({
  rows,
  routers,
  time,
}: {
  rows: HandoverEvent[];
  routers: RouterState[];
  time: string;
}) {
  const fallbackRows = routers
    .filter((r) => r.status.includes("HANDOVER"))
    .map((r) => ({
      time_sec: r.time_sec,
      time_hms: time,
      router: r.router_display_name,
      session_id: r.session_id,
      from_satellite: r.current_satellite_id ?? "—",
      to_satellite: r.current_satellite_id ?? "—",
      from_gateway: r.current_gateway_name ?? "—",
      to_gateway: r.current_gateway_name ?? "—",
      status: "Đang handover",
      progress_percent: r.status === "HANDOVER_SUCCESS" ? 100 : 45,
      handover_gap_ms: null,
    }));

  const displayRows = rows.length ? rows : fallbackRows;

  const gatewayText = (row: HandoverEvent) => {
    if (row.from_gateway === row.to_gateway) return row.to_gateway || row.from_gateway || "—";
    return `${row.from_gateway || "—"} → ${row.to_gateway || "—"}`;
  };

  const statusText = (row: HandoverEvent) => {
    if (row.status === "Thành công" && row.handover_gap_ms) return `Thành công`;
    if (row.status.includes("Đang")) return `${row.progress_percent}%`;
    return row.status;
  };

  return (
    <div className="table-wrap compact-handover-table">
      <table>
        <thead>
          <tr>
            <th>Time</th>
            <th>Router</th>
            <th>Satellite trước</th>
            <th>Satellite mới</th>
            <th>Gateway</th>
            <th>Kết nối handover</th>
          </tr>
        </thead>
        <tbody>
          {displayRows.length === 0 ? (
            <tr><td colSpan={6} className="empty-cell">Chưa có handover trong phiên hiện tại.</td></tr>
          ) : (
            displayRows.slice(0, 10).map((row, idx) => (
              <tr key={`${row.time_hms}-${idx}`}>
                <td>{row.time_hms}</td>
                <td>{row.router}</td>
                <td>{row.from_satellite}</td>
                <td>{row.to_satellite}</td>
                <td>{gatewayText(row)}</td>
                <td>
                  <span className={`badge ${
                    row.status === "Thành công" ? "success" : row.status === "Thất bại" ? "danger" : "warning"
                  }`}>
                    {statusText(row)}
                  </span>
                </td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}

function GatewayTable({ rows }: { rows: GatewaySummary[] }) {
  return (
    <div className="table-wrap compact gateway-serving-table">
      <table>
        <thead>
          <tr>
            <th>Gateway</th>
            <th>Số router</th>
            <th>Đang phục vụ</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((gw) => (
            <tr key={gw.gateway_name}>
              <td>
                <strong>{gw.gateway_display_name}</strong>
                <span className="gateway-code"> / {gw.gateway_name}</span>
              </td>
              <td>{gw.load}</td>
              <td>
                {gw.serving_routers.length ? (
                  <div className="router-chip-list">
                    {gw.serving_routers.map((router) => (
                      <span className="router-chip" key={router}>{router}</span>
                    ))}
                  </div>
                ) : (
                  <span className="muted-text">Chưa phục vụ router nào</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function RouterPage({ router, history, config }: { router: RouterState; history: ChartPoint[]; config: LeoPayload["config"] }) {
  return (
    <div className="router-page">
      <section className="router-hero panel"><div><p className="eyebrow">Router người dùng cuối</p><h2>{router.router_display_name}</h2><p className="muted-text">Session {router.session_id} · IP {router.user_ip} · {router.connection}</p></div><div className="hero-badges"><span className={`badge ${statusClass(router.status)}`}>{router.status}</span><span className="badge muted">{router.current_satellite_id ?? "No satellite"}</span><span className="badge muted">{router.current_gateway_display_name ?? "No gateway"}</span></div></section>
      <section className="metrics-grid"><MetricCard title="Azimuth" value={formatNumber(router.azimuth_deg, "°", 1)} icon={<RotateCcw />} /><MetricCard title="Elevation" value={formatNumber(router.elevation_deg, "°", 1)} icon={<Antenna />} /><MetricCard title="FSPL" value={formatNumber(router.fspl_db, " dB", 1)} icon={<Radio />} /><MetricCard title="C/N" value={formatNumber(router.cn_db, " dB", 1)} icon={<Signal />} /><MetricCard title="Latency RTT" value={formatNumber(router.latency_ms, " ms", 1)} icon={<Activity />} /><MetricCard title="Handover" value={router.handover_count} icon={<Satellite />} /></section>
      <section className="router-layout"><div className="panel antenna-panel"><PanelHeader title="Antenna view" subtitle={`Min elevation ${config.min_elevation_deg}° · ${router.visible_satellites.length} vệ tinh khả kiến`} /><AntennaView satellites={router.visible_satellites} router={router} /></div><div className="panel session-panel"><PanelHeader title="Connection session" subtitle="Thông tin phiên kết nối hiện tại" /><div className="session-list"><Row label="Session ID" value={router.session_id} /><Row label="User IP" value={router.user_ip} /><Row label="Connection" value={router.connection} /><Row label="Current satellite" value={router.current_satellite_id ?? "—"} /><Row label="Current gateway" value={router.current_gateway_display_name ?? "—"} /><Row label="Last event" value={router.last_event} /><Row label="Bottleneck C/N" value={formatNumber(router.bottleneck_cn_db, " dB", 1)} /><Row label="Gateway elevation" value={formatNumber(router.gateway_elevation_deg, "°", 1)} /><Row label="Route score" value={formatNumber(router.route_score, "", 2)} /></div></div></section>
      <section className="chart-grid"><MiniLineChart title="C/N theo thời gian" data={history.map((p) => ({ x: p.time, y: p.cn }))} suffix=" dB" /><MiniLineChart title="Elevation theo thời gian" data={history.map((p) => ({ x: p.time, y: p.elevation }))} suffix="°" /><MiniLineChart title="Latency theo thời gian" data={history.map((p) => ({ x: p.time, y: p.latency }))} suffix=" ms" /><MiniLineChart title="FSPL theo thời gian" data={history.map((p) => ({ x: p.time, y: p.fspl }))} suffix=" dB" /></section>
    </div>
  );
}

function AntennaView({ satellites, router }: { satellites: VisibleSatellite[]; router: RouterState }) {
  const size = 360, cx = size / 2, cy = size / 2, maxR = 140;
  const toXY = (sat: VisibleSatellite) => { const r = ((90 - sat.elevation_deg) / 90) * maxR; const theta = ((sat.azimuth_deg - 90) * Math.PI) / 180; return { x: cx + r * Math.cos(theta), y: cy + r * Math.sin(theta) }; };
  const current = satellites.find((sat) => sat.is_current); const currentXY = current ? toXY(current) : null;
  return <div className="antenna-view"><svg viewBox={`0 0 ${size} ${size}`} role="img"><circle cx={cx} cy={cy} r={140} className="radar-ring" /><circle cx={cx} cy={cy} r={95} className="radar-ring" /><circle cx={cx} cy={cy} r={48} className="radar-ring" /><line x1={cx} y1={32} x2={cx} y2={328} className="radar-axis" /><line x1={32} y1={cy} x2={328} y2={cy} className="radar-axis" /><text x={cx} y={24} textAnchor="middle">N</text><text x={cx} y={348} textAnchor="middle">S</text><text x={25} y={cy + 4}>W</text><text x={335} y={cy + 4}>E</text>{currentXY && <line x1={cx} y1={cy} x2={currentXY.x} y2={currentXY.y} className="antenna-line" />}<g className="antenna-base"><circle cx={cx} cy={cy} r={13} /><path d={`M ${cx - 30} ${cy + 28} Q ${cx} ${cy - 12} ${cx + 30} ${cy + 28}`} /></g>{satellites.map((sat) => { const p = toXY(sat); return <g key={sat.id}><circle cx={p.x} cy={p.y} r={sat.is_current ? 8 : 5} className={sat.is_current ? "sat-dot active" : "sat-dot"} /><text x={p.x + 8} y={p.y - 8}>{sat.id}</text></g>; })}</svg><div className="antenna-caption"><span>Antenna heading: {formatNumber(router.azimuth_deg, "°", 1)}</span><span>Uplift angle: {formatNumber(router.elevation_deg, "°", 1)}</span></div></div>;
}

function MiniLineChart({ title, data, suffix }: { title: string; data: Array<{ x: string; y: number | null }>; suffix: string }) {
  const clean = data.filter((d) => d.y !== null) as Array<{ x: string; y: number }>;
  const width = 500, height = 180, pad = 28;
  const path = useMemo(() => { if (clean.length < 2) return ""; const ys = clean.map((d) => d.y); const min = Math.min(...ys); const max = Math.max(...ys); const span = Math.max(max - min, 1); return clean.map((d, i) => { const x = pad + (i / Math.max(clean.length - 1, 1)) * (width - pad * 2); const y = height - pad - ((d.y - min) / span) * (height - pad * 2); return `${i === 0 ? "M" : "L"} ${x.toFixed(1)} ${y.toFixed(1)}`; }).join(" "); }, [clean.length, clean[clean.length - 1]?.y]);
  const last = clean[clean.length - 1];
  return <div className="panel chart-card"><div className="chart-head"><h3>{title}</h3><span>{last ? `${last.y.toFixed(1)}${suffix}` : "—"}</span></div><svg viewBox={`0 0 ${width} ${height}`}><line x1={pad} y1={height - pad} x2={width - pad} y2={height - pad} className="chart-axis" /><line x1={pad} y1={pad} x2={pad} y2={height - pad} className="chart-axis" />{path ? <path d={path} className="chart-line" /> : <text x="50%" y="50%" textAnchor="middle">Đang nhận dữ liệu...</text>}</svg></div>;
}

function MetricCard({ title, value, icon, tone }: { title: string; value: string | number; icon: ReactNode; tone?: "success" | "warning" | "danger" }) { return <article className={`metric-card ${tone ?? ""}`}><div className="metric-icon">{icon}</div><div><p>{title}</p><h3>{value}</h3></div></article>; }
function PanelHeader({ title, subtitle }: { title: string; subtitle: string }) { return <div className="panel-header"><div><h3>{title}</h3><p>{subtitle}</p></div></div>; }
function Row({ label, value }: { label: string; value: ReactNode }) { return <div className="row"><span>{label}</span><strong>{value}</strong></div>; }
function Pill({ icon, label }: { icon: ReactNode; label: string }) { return <span className="pill">{icon}{label}</span>; }
