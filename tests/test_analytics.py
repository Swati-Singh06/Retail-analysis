"""Run with:  python tests/test_analytics.py   (or: pytest tests/)"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from analytics import (  # noqa: E402
    AlertDebouncer, Heatmap, LineCrossingCounter, MedianSmoother, ZoneDwell,
    dedupe, recommendation, stock_status,
)


def test_clean_crossing_counts_once():
    c = LineCrossingCounter(line_pos=240, axis="y")
    t = 0.0
    for y in range(100, 400, 10):          # walks down across the line
        c.update([(1, 300, y)], t)
        t += 0.1
    assert (c.entries, c.exits) == (1, 0)


def test_walking_back_counts_exit():
    c = LineCrossingCounter(240, "y", min_gap=0.5)
    t = 0.0
    for y in list(range(100, 400, 10)) + list(range(400, 100, -10)):
        c.update([(1, 300, y)], t)
        t += 0.1
    assert (c.entries, c.exits) == (1, 1)


def test_jitter_on_line_not_counted():
    c = LineCrossingCounter(240, "y", band=12)
    for i in range(50):
        c.update([(1, 300, 240 + (5 if i % 2 else -5))], i * 0.1)
    assert (c.entries, c.exits) == (0, 0)


def test_new_ids_appearing_on_line_not_counted():
    """The original bug: tracker keeps issuing new IDs while the person stands on the line."""
    c = LineCrossingCounter(240, "y")
    for i in range(30):
        c.update([(100 + i, 300, 245 + i % 3)], i * 0.2)   # a fresh ID every frame
    assert c.entries == 0


def test_id_switch_during_crossing_counts_exactly_once():
    c = LineCrossingCounter(240, "y")
    t = 0.0
    for y in range(100, 235, 10):          # ID 1 above line
        c.update([(1, 300, y)], t); t += 0.1
    # ID 1 vanishes; ID 2 shows up below the line, nearby, 0.2s later
    t += 0.2
    for y in range(265, 400, 10):
        c.update([(2, 305, y)], t); t += 0.1
    assert (c.entries, c.exits) == (1, 0)


def test_dedupe_removes_duplicate_person_boxes():
    dets = [{"box": (100, 100, 200, 300), "conf": 0.9, "id": 1},
            {"box": (102, 101, 201, 302), "conf": 0.6, "id": 2},   # same person, other ID
            {"box": (400, 100, 500, 300), "conf": 0.8, "id": 3}]
    kept = dedupe(dets, 0.6)
    assert sorted(d["id"] for d in kept) == [1, 3]


def test_alert_debounce_ignores_short_spike():
    a = AlertDebouncer(on_secs=2.0, off_secs=3.0)
    assert a.update(True, 0.0) is False
    assert a.update(True, 1.0) is False
    assert a.update(False, 1.2) is False       # spike ended before 2s -> never fired
    assert a.update(True, 5.0) is False
    assert a.update(True, 7.1) is True         # held > 2s -> fires
    assert a.update(False, 8.0) is True        # not cleared immediately
    assert a.update(False, 11.1) is False      # cleared after 3s


def test_median_smoother_ignores_single_spike():
    m = MedianSmoother(7)
    out = [m.update(v) for v in [1, 1, 1, 2, 1, 1, 1]]
    assert out[-1] == 1


def test_stock_status():
    assert stock_status(0, 0, armed=False) == "WAITING"
    assert stock_status(0, 5, armed=True) == "OUT"
    assert stock_status(5, 5, armed=True) == "OK"
    assert stock_status(3, 5, armed=True) == "OK"
    assert stock_status(2, 5, armed=True) == "LOW"
    assert stock_status(1, 0, armed=True, low_abs=2) == "LOW"
    assert stock_status(3, 0, armed=True, low_abs=2) == "OK"


def test_recommendation():
    assert "open an additional" in recommendation(True, True)
    assert "Counter 2" in recommendation(True, False)
    assert recommendation(False, False) == "No action needed"


def test_dwell_average():
    d = ZoneDwell(["z"], grace=3.0)
    for i in range(20):                                   # one person for 2 seconds
        d.update({"z": {7}}, now=i * 0.1, dt=0.1)
    assert d.visits["z"] == 1
    assert abs(d.avg_dwell("z") - 2.0) < 0.05


def test_heatmap_adds_and_clips_at_edges():
    h = Heatmap(100, 80, radius=10)
    h.add(50, 40)
    h.add(0, 0)            # corner must not crash
    h.add(99, 79)
    h.add(-500, -500)      # fully outside must not crash
    assert h.acc[40, 50] > 0.9
    img = np.zeros((80, 100, 3), np.uint8)
    out = h.render(img)
    assert out.shape == img.shape and out.sum() > 0
    h.reset()
    assert h.acc.max() == 0


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"PASS  {t.__name__}")
    print(f"\nAll {len(tests)} tests passed.")
