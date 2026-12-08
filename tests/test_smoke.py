"""
End-to-end smoke test of src/retail_analytics.py with a FAKE camera and FAKE YOLO.
Needs only numpy + opencv (no GPU, no webcam, no internet, no Firebase).
Run with:  python tests/test_smoke.py
"""
import csv
import glob
import os
import sys
import tempfile
import types

import cv2
import numpy as np

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
sys.path.insert(0, SRC)

W, H, N_FRAMES = 640, 480, 140


class T:  # tiny stand-in for a torch tensor
    def __init__(self, a): self.a = np.array(a)
    def cpu(self): return self
    def numpy(self): return self.a


class Boxes:
    def __init__(self, xyxy, conf, cls, ids=None):
        self.xyxy, self.conf, self.cls = T(xyxy), T(conf), T(cls)
        self.id = T(ids) if ids is not None else None
        self._n = len(xyxy)
    def __len__(self): return self._n


class Res:
    def __init__(self, boxes): self.boxes = boxes


STATE = {"i": 0}


class FakeYOLO:
    names = {39: "bottle", 41: "cup"}

    def __init__(self, path): pass

    def track(self, frame, **kw):
        i = STATE["i"]
        y = 60 + i * 3                                  # person walks DOWN across the entry line (y=240)
        pid = 1 if i < 62 else 2                        # tracker swaps ID mid-crossing
        if 61 <= i < 64:                                # brief detection gap
            return [Res(Boxes([], [], [], None))]
        box = [150, y - 60, 250, y + 60]
        dup = [[152, y - 58, 251, y + 61]]              # duplicate box with another ID
        xyxy = [box] + dup + [[300, 100, 350, 400]]     # + a second person standing in Counter 2 (x 217-428)
        ids = [pid, 900 + i, 77]
        return [Res(Boxes(xyxy, [0.9, 0.5, 0.8], [0, 0, 0], ids))]

    def predict(self, frame, **kw):
        n = 3 if STATE["i"] < 70 else 1                 # 3 bottles on the shelf, then 2 removed
        xyxy = [[440 + 60 * k, 300, 480 + 60 * k, 380] for k in range(n)]
        return [Res(Boxes(xyxy, [0.8] * n, [39] * n))]


class FakeCap:
    def isOpened(self): return True
    def set(self, *a): return True
    def read(self):
        if STATE["i"] >= N_FRAMES:
            return False, None
        STATE["i"] += 1
        STATE["i_frame"] = STATE["i"] - 1
        return True, np.full((H, W, 3), 90, np.uint8)
    def release(self): pass


def main():
    fake_mod = types.ModuleType("ultralytics")
    fake_mod.YOLO = FakeYOLO
    sys.modules["ultralytics"] = fake_mod

    shown = []
    cv2.VideoCapture = lambda idx: FakeCap()
    cv2.imshow = lambda title, img: shown.append(img)
    cv2.waitKey = lambda ms: 255
    cv2.destroyAllWindows = lambda: None

    import config
    tmp = tempfile.mkdtemp()
    config.LOG_DIR = tmp
    config.FIREBASE_KEY_PATH = os.path.join(tmp, "missing_key.json")   # -> local-only mode

    import retail_analytics as ra
    clock = {"t": 1000.0}
    def fake_now():
        clock["t"] += 0.1
        return clock["t"]
    ra._now = fake_now

    # FakeCap.read increments STATE["i"] BEFORE the model sees the frame; keep them aligned
    orig_track, orig_predict = FakeYOLO.track, FakeYOLO.predict
    FakeYOLO.track = lambda self, f, **k: (STATE.__setitem__("i", STATE["i"] - 1), orig_track(self, f, **k), STATE.__setitem__("i", STATE["i"] + 1))[1]
    FakeYOLO.predict = lambda self, f, **k: (STATE.__setitem__("i", STATE["i"] - 1), orig_predict(self, f, **k), STATE.__setitem__("i", STATE["i"] + 1))[1]

    code = ra.main()
    assert code == 0, "main() should exit cleanly"
    assert len(shown) > 100, "frames should have been rendered"
    if os.environ.get("SAVE_FRAME"):
        cv2.imwrite(os.environ["SAVE_FRAME"], shown[-5])
    assert shown[0].shape[1] == min(W * 2, config.WINDOW_MAX_WIDTH), "live view + heatmap side by side"

    rows = []
    for path in glob.glob(os.path.join(tmp, "store_log_*.csv")):
        with open(path, newline="", encoding="utf-8") as f:
            rows += list(csv.DictReader(f))
    assert rows, "local CSV log must be written even without Firebase"
    last = rows[-1]
    print("last log row:", {k: last[k] for k in ("entries", "exits", "counter_2", "shelf_stock", "stock_status", "queue_alert", "low_stock_alert", "recommendation")})
    assert int(last["entries"]) == 1, f"exactly ONE entry expected despite ID switch + duplicate, got {last['entries']}"
    assert int(last["exits"]) == 0
    assert int(last["counter_2"]) == 1
    assert any(r["stock_status"] == "OK" for r in rows)
    print("\nSMOKE TEST PASSED")


if __name__ == "__main__":
    main()
