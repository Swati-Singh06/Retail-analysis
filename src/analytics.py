"""
Pure-logic helpers: no camera, no network. Everything here is unit-tested in tests/.
"""
import math
import statistics
from collections import deque

import cv2
import numpy as np


# ------------------------------------------------------------------ geometry
def box_iou(a, b):
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    iw = max(0, min(ax2, bx2) - max(ax1, bx1))
    ih = max(0, min(ay2, by2) - max(ay1, by1))
    inter = iw * ih
    union = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - inter
    return inter / union if union > 0 else 0.0


def dedupe(detections, iou_thresh=0.6):
    """Drop duplicate boxes (e.g. an old + new tracker ID on the same person).
    detections: list of dicts with 'box' and 'conf'. Keeps the most confident."""
    kept = []
    for d in sorted(detections, key=lambda d: d["conf"], reverse=True):
        if all(box_iou(d["box"], k["box"]) < iou_thresh for k in kept):
            kept.append(d)
    return kept


def box_anchor(box, mode="center"):
    x1, y1, x2, y2 = box
    cx = (x1 + x2) // 2
    cy = y2 if mode == "bottom" else (y1 + y2) // 2
    return cx, cy


def point_in_zone(point, zone):
    x, y = point
    x1, y1, x2, y2 = zone
    return x1 < x < x2 and y1 < y < y2


# ------------------------------------------------------------------ footfall
class LineCrossingCounter:
    """Counts entries / exits when a tracked person moves from one side of a line
    to the other.

    Why this fixes the "footfall keeps increasing" problem:
      * a brand-new tracker ID never counts by itself - it must be SEEN on one
        side and then on the other side;
      * a small dead-band (hysteresis) ignores jitter right on the line;
      * if the tracker swaps IDs, the new ID inherits the side of the old ID that
        vanished a moment ago nearby, so real crossings are not lost either.
    """

    def __init__(self, line_pos, axis="y", band=12, min_gap=1.0,
                 bridge_time=1.5, bridge_radius=120, forget_after=30.0):
        self.line_pos = line_pos
        self.axis = axis
        self.band = band
        self.min_gap = min_gap
        self.bridge_time = bridge_time
        self.bridge_radius = bridge_radius
        self.forget_after = forget_after
        self.entries = 0
        self.exits = 0
        self.tracks = {}

    def _side(self, coord):
        if coord < self.line_pos - self.band:
            return -1
        if coord > self.line_pos + self.band:
            return 1
        return 0

    def _adopt(self, cx, cy, now, active_ids):
        best, best_d = None, self.bridge_radius
        for oid, st in self.tracks.items():
            if oid in active_ids or now - st["seen"] > self.bridge_time:
                continue
            d = math.hypot(cx - st["pos"][0], cy - st["pos"][1])
            if d < best_d:
                best, best_d = oid, d
        return self.tracks.pop(best) if best is not None else None

    def update(self, detections, now):
        """detections: list of (track_id, cx, cy). Returns list of 'entry'/'exit'."""
        events = []
        active_ids = {tid for tid, _, _ in detections}
        for tid, cx, cy in detections:
            coord = cy if self.axis == "y" else cx
            side = self._side(coord)
            st = self.tracks.get(tid)
            if st is None:
                st = self._adopt(cx, cy, now, active_ids) or {"side": None, "last_count": -1e9}
                self.tracks[tid] = st
            if side != 0:
                prev = st["side"]
                if prev is None:
                    st["side"] = side
                elif side != prev:
                    if now - st["last_count"] >= self.min_gap:
                        if side > prev:
                            self.entries += 1
                            events.append("entry")
                        else:
                            self.exits += 1
                            events.append("exit")
                        st["last_count"] = now
                    st["side"] = side
            st["pos"] = (cx, cy)
            st["seen"] = now
        self.tracks = {k: v for k, v in self.tracks.items()
                       if now - v["seen"] < self.forget_after}
        return events

    @property
    def inside(self):
        return max(self.entries - self.exits, 0)


# ------------------------------------------------------------------ smoothing / alerts
class MedianSmoother:
    """Median of the last N readings: one-frame spikes are ignored."""

    def __init__(self, window=7):
        self.h = deque(maxlen=window)

    def update(self, value):
        self.h.append(value)
        return int(statistics.median_low(self.h))


class AlertDebouncer:
    """Alert turns ON only after the condition holds `on_secs`, and turns OFF only
    after it has been gone `off_secs`. No more flickering alerts."""

    def __init__(self, on_secs=2.0, off_secs=3.0):
        self.on_secs = on_secs
        self.off_secs = off_secs
        self.active = False
        self._since = None

    def update(self, condition, now):
        if condition != self.active:
            if self._since is None:
                self._since = now
            elif now - self._since >= (self.on_secs if condition else self.off_secs):
                self.active = condition
                self._since = None
        else:
            self._since = None
        return self.active


# ------------------------------------------------------------------ dwell time
class ZoneDwell:
    """Average dwell time per visit in each zone.
    A 'visit' starts when an ID shows up in a zone and it was not there in the last
    `grace` seconds (so brief tracking gaps don't create fake visits)."""

    def __init__(self, names, grace=3.0):
        self.grace = grace
        self.person_seconds = {n: 0.0 for n in names}
        self.visits = {n: 0 for n in names}
        self._last_in = {n: {} for n in names}

    def update(self, zone_ids, now, dt):
        for name, ids in zone_ids.items():
            self.person_seconds[name] += dt * len(ids)
            last = self._last_in[name]
            for tid in ids:
                if tid not in last or now - last[tid] > self.grace:
                    self.visits[name] += 1
                last[tid] = now
            for tid in [t for t, ts in last.items() if now - ts > 60]:
                del last[tid]

    def avg_dwell(self, name):
        v = self.visits[name]
        return self.person_seconds[name] / v if v else 0.0


# ------------------------------------------------------------------ heatmap
class Heatmap:
    """Accumulates where people stood/moved. Old activity slowly fades (decay)."""

    def __init__(self, width, height, radius=38, decay=0.9995):
        self.w, self.h, self.r, self.decay = width, height, radius, decay
        self.acc = np.zeros((height, width), np.float32)
        k = cv2.getGaussianKernel(2 * radius + 1, radius / 2.0)
        kernel = (k @ k.T).astype(np.float32)
        self.kernel = kernel / kernel.max()

    def add(self, cx, cy):
        x0, y0 = cx - self.r, cy - self.r
        ax0, ay0 = max(0, x0), max(0, y0)
        ax1, ay1 = min(self.w, cx + self.r + 1), min(self.h, cy + self.r + 1)
        if ax1 <= ax0 or ay1 <= ay0:
            return
        kx0, ky0 = ax0 - x0, ay0 - y0
        self.acc[ay0:ay1, ax0:ax1] += self.kernel[ky0:ky0 + (ay1 - ay0), kx0:kx0 + (ax1 - ax0)]

    def step(self):
        self.acc *= self.decay

    def reset(self):
        self.acc[:] = 0

    def render(self, base_bgr):
        """Colour overlay only where there was activity (rest of the image stays clear)."""
        peak = float(self.acc.max())
        if peak < 1e-3:
            return base_bgr.copy()
        norm = np.clip(self.acc / max(peak, 8.0) * 255.0, 0, 255).astype(np.uint8)
        color = cv2.applyColorMap(norm, cv2.COLORMAP_JET).astype(np.float32)
        alpha = (norm.astype(np.float32) / 255.0)[..., None] * 0.75
        out = base_bgr.astype(np.float32) * (1 - alpha) + color * alpha
        return out.astype(np.uint8)


# ------------------------------------------------------------------ business rules
def stock_status(count, baseline, armed, low_ratio=0.4, low_abs=2):
    """WAITING (nothing seen on shelf yet) / OK / LOW / OUT."""
    if not armed:
        return "WAITING"
    if count <= 0:
        return "OUT"
    if baseline:
        limit = math.ceil(round(baseline * low_ratio, 6))
        return "LOW" if (count < baseline and count <= limit) else "OK"
    return "LOW" if count < low_abs else "OK"


def recommendation(alert1, alert2):
    if alert1 and alert2:
        return "Both counters busy - open an additional billing counter"
    if alert1:
        return "Counter 1 busy - redirect customers to Counter 2"
    if alert2:
        return "Counter 2 busy - redirect customers to Counter 1"
    return "No action needed"
