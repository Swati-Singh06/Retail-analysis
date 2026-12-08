# 🛍️ Retail Intelligence Platform — Edge AI Shopper, Queue & Inventory Analytics

**Smart India Hackathon · Problem Statement ID 26179 · Qualcomm Inc. · Theme: Smart Automation (Hardware)**

An AI retail-analytics prototype that turns a single camera feed into live business insight — **footfall, checkout-queue alerts, shelf stock status, dwell time and a movement heatmap** — with all computer vision running **locally on the device**. Cloud sync is optional: if the internet or Firebase is unavailable, detection keeps running and everything is logged to a local CSV.

> Camera → on-device YOLOv8 + ByteTrack → rules engine → (optional) Firebase → live web dashboard

---

## ✨ Features

| Module | What it does |
|---|---|
| **Shopper analytics** | Anonymous person tracking, **entries / exits / currently inside** via a virtual line, movement **heatmap**, **average dwell time per visit** in each zone |
| **Queue intelligence** | Live queue length for 2 checkout counters, debounced alerts, and an actionable **recommendation** ("redirect to Counter 2" / "open an additional counter") |
| **Inventory monitoring** | Shelf-zone product count with **OK / LOW / OUT** status. Press `F` while the shelf is full to set the baseline; low stock is judged against it |
| **Edge-first processing** | All inference on-device; non-blocking cloud sync in a background thread; works with no internet |
| **Privacy-aware** | Only anonymous boxes + track IDs. No faces, no identities, no video/images stored or uploaded — only aggregate numbers |
| **Operations dashboard** | Live cards, LIVE/offline indicator, trend chart, alert sounds, recommendation banner |
| **Local logging** | Every reading is appended to `logs/store_log_<date>.csv` (basis for daily/weekly reports) |

## 🧠 How the tricky parts work

- **Stable footfall** – a new tracker ID never counts by itself; it must be *seen on one side of the line and then the other*. A dead-band ignores jitter on the line, duplicate boxes are removed (IoU), and when the tracker swaps IDs the new ID inherits the side of the ID that just vanished nearby. A tuned ByteTrack config (`src/custom_bytetrack.yaml`) lowers ID switches further.
- **No flickering alerts** – counts are median-smoothed and alerts use ON/OFF hold times (`AlertDebouncer`), so one bad frame can't fire an alert.
- **Stock detection** – person tracking and product detection use two separate model instances; products are detected every few frames since shelves change slowly.

## 🏗️ Architecture

```
Camera ─► YOLOv8n (person tracking + product detection)        ◄── runs on the edge device
              │
              ├─ LineCrossingCounter  → entries / exits / inside
              ├─ Zone logic           → Counter 1 / Counter 2 queues, Shelf stock
              ├─ ZoneDwell + Heatmap  → dwell time, movement density
              └─ Alert rules (debounced) + recommendation
              │
              ├─► local CSV log      (always, offline-safe)
              └─► Firebase Realtime DB (background thread, optional)
                         │
                         ▼
                 dashboard/index.html  (live web dashboard)
```

## 📁 Repository layout

```
├── src/
│   ├── retail_analytics.py     # main app (camera loop, drawing, keys)
│   ├── analytics.py            # tested logic: counting, debounce, dwell, heatmap, stock rules
│   ├── cloud.py                # offline-safe Firebase sync + CSV logger
│   ├── config.py               # ALL settings (camera index, zones, thresholds…)
│   └── custom_bytetrack.yaml   # tuned tracker settings
├── dashboard/index.html        # live dashboard (open in any browser; add ?debug to see raw data)
├── tools/check_cloud.py        # one-command health check of the live data path
├── tests/                      # unit, cloud, smoke and dashboard tests (no camera needed)
├── firebase_database.rules.json
├── requirements.txt
└── docs/screenshots/           # add your screenshots here
```

## 🚀 Quick start

```bash
# 1. install (Python 3.10+)
pip install -r requirements.txt

# 2. run the edge app from the repo root  (Windows: use  py  instead of  python)
python src/retail_analytics.py
```

It works immediately with **no Firebase** (local-only mode). To enable the live dashboard:

1. Create a free Firebase project → **Realtime Database** (any region).
2. *Project settings → Service accounts → Generate new private key*, save it in the repo root as **`firebase_key.json`** (git-ignored — **never commit it**).
3. Put your database URL in `src/config.py` (`FIREBASE_DB_URL`) and your web-app config in `dashboard/index.html`.
4. Paste `firebase_database.rules.json` into *Realtime Database → Rules* (public read, **no public write** — the Python Admin SDK still writes).
5. Open `dashboard/index.html` in a browser; click **Enable alert sound** once.

### Controls (click the video window first)

| Key | Action |
|---|---|
| `q` | quit |
| `r` | reset counters, dwell time and heatmap |
| `f` | mark the shelf as **full** (sets stock baseline) |

### Tuning for your camera (`src/config.py`)

- `CAMERA_INDEX` — `0` laptop camera, `1`/`2` external webcam
- `ZONES` — counter and shelf areas as fractions of the frame
- `LINE_ORIENTATION` / `LINE_POSITION` — entry line (use `"vertical"` if people walk left↔right)
- `QUEUE_ALERT_THRESHOLD`, `ALERT_ON_SECONDS`, `STOCK_LOW_RATIO`

## 🧪 Tests

```bash
python tests/test_analytics.py   # 12 unit tests (counting, ID-switch handling, debounce, stock rules…)
python tests/test_cloud.py       # cloud sync with a fake Firebase (failures are never silent)
python tests/test_smoke.py       # runs the full app loop with a fake camera + fake YOLO
node tests/dashboard.test.mjs    # optional: dashboard behaviour with mocked Firebase (npm i jsdom)
```

## 🔄 Dashboard not updating live?

Run the health check — it tests every link of *edge app → Firebase → browser* and prints the exact fix:

```bash
python tools/check_cloud.py        # Windows: py tools\check_cloud.py
```

| Symptom | Real cause | Fix |
|---|---|---|
| Dashboard shows `--` forever | Edge app is in LOCAL-ONLY mode (no key / old or deleted key / wrong URL) | Read the `[Cloud]` lines in the app's terminal; put the key in the repo root (any `*firebase-adminsdk*.json` name is auto-detected) |
| Red box: *PERMISSION_DENIED* | Database rules block reads | Paste `firebase_database.rules.json` in *Realtime Database → Rules* and **Publish** |
| Amber: *Edge device not sending* | Python app stopped / crashed / offline | Restart it; the video panel shows the cloud status |
| Amber: *Offline – reconnecting* | Browser lost internet | Nothing — it reconnects automatically |

How live updates work: the edge app writes `store_data` every 2 s from a background thread; the dashboard keeps **one** realtime listener (Firebase WebSocket) — no polling, no page reloads. Only changed values touch the DOM, chart history is rebuilt from the snapshot (no duplicates), cleared data shows an empty-state message, and listeners are removed on page close.

## 🩺 Troubleshooting

| Problem | Fix |
|---|---|
| Shelf stock stays 0 | The demo detects real **bottles/cups/bowls/fruit/books/vases**. Keep them fully inside the yellow *Shelf* zone; the panel shows "products seen" so you can tell detection from zone problems |
| Camera won't open | Change `CAMERA_INDEX` in `config.py`; close other apps using the camera |
| `Firebase disabled → LOCAL-ONLY` | Key file missing/misnamed — it must be `firebase_key.json` in the repo root. The app still runs |
| Dashboard says "Edge device not sending" | The Python app isn't running, or no internet / wrong database URL |
| Slow / low FPS | Lower `IMGSZ` in `config.py` (e.g. 320) |

## ⚠️ Known limitations (prototype scope)

- Lightweight tracker can still re-assign IDs under heavy occlusion or poor light; the counting logic is designed to tolerate this, but a Re-ID model is the production answer.
- Products are generic COCO objects standing in for real SKUs; production needs a model fine-tuned on the retailer's catalogue (planogram compliance, SKU-level stock).
- Single camera; multi-camera / multi-store aggregation is future work.

## 🔭 Roadmap

Custom SKU model & planogram compliance · multi-camera/multi-store dashboard · deployment on Qualcomm Snapdragon/QCS hardware (ONNX / Qualcomm AI Hub) · POS/ERP integration · automated daily & weekly reports from the CSV logs · congestion *prediction* from queue-growth trends

## 👤 Author

**Swati** — B.Tech CSE, LNCT Bhopal
