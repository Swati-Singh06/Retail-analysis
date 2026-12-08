"""
All tunable settings live here. Edit this file - no need to touch the main script.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ---------------- CAMERA ----------------
CAMERA_INDEX = 0          # 0 = laptop camera, 1 = external webcam (try 2 if 1 fails)
FRAME_WIDTH = 640
FRAME_HEIGHT = 480

# ---------------- FIREBASE (optional - app also works fully offline) ----------------
# Put your service-account key next to README as firebase_key.json (never commit it!)
FIREBASE_KEY_PATH = os.environ.get("FIREBASE_KEY_PATH", os.path.join(ROOT, "firebase_key.json"))
FIREBASE_DB_URL = os.environ.get(
    "FIREBASE_DB_URL",
    "https://retail-analytics-demo-1cc96-default-rtdb.asia-southeast1.firebasedatabase.app",
)
UPDATE_INTERVAL = 2       # seconds between live updates
HISTORY_INTERVAL = 10     # seconds between points saved for the dashboard chart
LOG_DIR = os.path.join(ROOT, "logs")   # local CSV logs (works with no internet)

# ---------------- DETECTION ----------------
IMGSZ = 480               # smaller = faster, larger = more accurate
PERSON_CONF = 0.35
PRODUCT_CONF = 0.25
PERSON_DEDUPE_IOU = 0.6   # two person boxes overlapping more than this = same person

# COCO classes used as stand-ins for retail products in this demo
# 39 bottle, 40 wine glass, 41 cup, 45 bowl, 46 banana, 47 apple, 49 orange, 73 book, 75 vase
PRODUCT_CLASSES = [39, 40, 41, 45, 46, 47, 49, 73, 75]
PRODUCT_EVERY_N_FRAMES = 4  # stock changes slowly, so we don't need it on every frame

# ---------------- ZONES (fractions of the frame: x1, y1, x2, y2) ----------------
ZONES = {
    "counter1": (0.00, 0.0, 0.34, 1.0),
    "counter2": (0.34, 0.0, 0.67, 1.0),
    "shelf":    (0.67, 0.0, 1.00, 1.0),
}
ZONE_LABELS = {"counter1": "Counter 1", "counter2": "Counter 2", "shelf": "Shelf"}
ZONE_COLORS = {                      # BGR
    "counter1": (0, 165, 255),
    "counter2": (255, 0, 255),
    "shelf":    (0, 255, 255),
}
ANCHOR = "center"         # "center" or "bottom" (use "bottom" for real ceiling/wall cameras)

# ---------------- FOOTFALL LINE ----------------
LINE_ORIENTATION = "horizontal"   # "horizontal" (up/down) or "vertical" (left/right)
LINE_POSITION = 0.5               # fraction of frame height (or width)
LINE_BAND_PX = 12                 # dead-zone around line to ignore jitter
LINE_MIN_GAP_SEC = 1.0            # min seconds between two counts of the same track
LINE_BRIDGE_SEC = 1.5             # re-link a "new" ID to an ID that vanished this recently...
LINE_BRIDGE_RADIUS_PX = 120       # ...if it appeared this close to where the old one vanished

# ---------------- QUEUE & STOCK ALERT RULES ----------------
QUEUE_ALERT_THRESHOLD = 2         # people in one counter zone
ALERT_ON_SECONDS = 2.0            # condition must hold this long before alert fires
ALERT_OFF_SECONDS = 3.0           # ...and must be gone this long before alert clears
STOCK_LOW_RATIO = 0.4             # LOW when stock <= 40% of the "full" baseline (press F)
STOCK_LOW_ABS = 2                 # LOW when no baseline set and stock < this

# ---------------- DISPLAY ----------------
WINDOW_TITLE = "Retail Intelligence - Edge Analytics"
SHOW_HEATMAP_PANEL = True
WINDOW_MAX_WIDTH = 1280
HEATMAP_RADIUS = 38
HEATMAP_DECAY = 0.9995
