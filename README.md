# VNU-LEO Tauri v2 Router Console

Bản này được dựng theo đúng hướng xử lý:

## 1. Nguồn vệ tinh

Phần vệ tinh lấy theo:

```text
vnu_leo_min_satellite_calculator.py
        ↓
ConstellationProvider
        ↓
router_backend_unified.py
```

Cụ thể:
- Số lượng vệ tinh lấy từ `find_minimum_satellites()`.
- Cấu hình Walker lấy từ `best_coverage.config`.
- RAAN / inclination / true anomaly lấy từ `generate_walker_orbits(config)`.
- Tên vệ tinh thống nhất theo `be_final.py`: `LEO-00`, `LEO-01`, ...

Không dùng cấu hình 32 vệ tinh cố định của `router_backend_4_users_32.py` nữa.

## 2. Nguồn router

Phần router vẫn giữ công thức từ `router_backend_4_users_32.py`:
- Router sites: Hải Phòng, Vinh, Trường Sa, Phú Quốc.
- Gateway: Hà Nội, Đà Nẵng, TP.HCM.
- Azimuth, elevation, range.
- FSPL.
- C/N.
- Latency RTT.
- Route score.
- Session.
- Handover.
- Gateway serving summary.

## 3. Chạy project

```bash
cd vnu-leo-tauri-v2-router-console
npm install
pip install -r backend/requirements.txt
npm run tauri:dev
```

Lệnh trên sẽ chạy đồng thời:
- Backend Python: `python backend/router_backend_unified.py`
- Frontend Vite: `http://127.0.0.1:5173`
- Tauri v2 desktop window.

## 4. API

```text
GET  http://127.0.0.1:8000/health
GET  http://127.0.0.1:8000/snapshot?time_sec=0
WS   ws://127.0.0.1:8000/ws
```

## 5. Lưu ý lần chạy đầu

Lần chạy đầu có thể lâu hơn vì `find_minimum_satellites()` phải tìm cấu hình vệ tinh. Sau lần đầu, app ghi cache vào:

```text
backend/constellation_cache.json
```

Muốn tính lại từ đầu:

```bash
LEO_RECOMPUTE_CONFIG=1 npm run backend
```

Trên Windows PowerShell:

```powershell
$env:LEO_RECOMPUTE_CONFIG="1"
npm run backend
```
