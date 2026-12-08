"""
Retail Intelligence Platform - edge analytics engine
Run from the repository root:   python src/retail_analytics.py

Keys (click the video window first):
    q = quit      r = reset counters + heatmap      f = mark shelf as FULL (stock baseline)
"""
import os
import sys
import time

import cv2
import numpy as np
from ultralytics import YOLO

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config  # noqa: E402
from analytics import (  # noqa: E402
    AlertDebouncer, Heatmap, LineCrossingCounter, MedianSmoother, ZoneDwell,
    box_anchor, dedupe, point_in_zone, recommendation, stock_status,
)
from cloud import CloudSync, LocalLogger  # noqa: E402

TRACKER_CFG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "custom_bytetrack.yaml")
_now = time.time  # replaced by a fake clock in tests


# ------------------------------------------------------------------ parsing
def parse_tracked_persons(result):
    boxes = result.boxes
    if boxes is None or len(boxes) == 0 or boxes.id is None:
        return []
    xyxy = boxes.xyxy.cpu().numpy()
    conf = boxes.conf.cpu().numpy()
    ids = boxes.id.cpu().numpy().astype(int)
    return [{"id": int(i), "box": tuple(int(v) for v in b), "conf": float(c)}
            for b, c, i in zip(xyxy, conf, ids)]


def parse_products(result, names):
    boxes = result.boxes
    if boxes is None or len(boxes) == 0:
        return []
    xyxy = boxes.xyxy.cpu().numpy()
    conf = boxes.conf.cpu().numpy()
    cls = boxes.cls.cpu().numpy().astype(int)
    return [{"box": tuple(int(v) for v in b), "conf": float(c), "label": str(names.get(int(k), "product"))}
            for b, c, k in zip(xyxy, conf, cls)]


# ------------------------------------------------------------------ drawing
def draw_panel(img, lines, x, y, pad=8, line_h=22, width=330, alpha=0.6):
    h = pad * 2 + line_h * len(lines)
    overlay = img.copy()
    cv2.rectangle(overlay, (x, y), (x + width, y + h), (0, 0, 0), -1)
    cv2.addWeighted(overlay, alpha, img, 1 - alpha, 0, img)
    for i, (text, color, scale) in enumerate(lines):
        cv2.putText(img, text, (x + pad + 4, y + pad + 16 + i * line_h),
                    cv2.FONT_HERSHEY_SIMPLEX, scale, color, 1, cv2.LINE_AA)


def draw_zone(img, zone, color, label):
    x1, y1, x2, y2 = zone
    cv2.rectangle(img, (x1, y1), (x2 - 1, y2 - 1), color, 2)
    cv2.putText(img, label, (x1 + 8, y1 + 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2, cv2.LINE_AA)


# ------------------------------------------------------------------ main
def main():
    cap = cv2.VideoCapture(config.CAMERA_INDEX)
    if not cap.isOpened():
        print(f"Could not open camera {config.CAMERA_INDEX}. Try CAMERA_INDEX = 1 or 2 in src/config.py")
        return 1
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, config.FRAME_WIDTH)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config.FRAME_HEIGHT)
    ok, first = cap.read()
    if not ok:
        print("Camera opened but returned no frame.")
        return 1
    h, w = first.shape[:2]
    print(f"Camera resolution: {w}x{h}")

    # two model instances: one TRACKS people, one only DETECTS products
    # (sharing one instance would reset the tracker's memory)
    person_model = YOLO("yolov8n.pt")
    product_model = YOLO("yolov8n.pt")

    zones = {n: (int(f[0] * w), int(f[1] * h), int(f[2] * w), int(f[3] * h))
             for n, f in config.ZONES.items()}
    axis = "y" if config.LINE_ORIENTATION == "horizontal" else "x"
    line_pos = int(config.LINE_POSITION * (h if axis == "y" else w))

    def new_state():
        return (
            LineCrossingCounter(line_pos, axis, config.LINE_BAND_PX, config.LINE_MIN_GAP_SEC,
                                config.LINE_BRIDGE_SEC, config.LINE_BRIDGE_RADIUS_PX),
            ZoneDwell(list(zones)),
            Heatmap(w, h, config.HEATMAP_RADIUS, config.HEATMAP_DECAY),
        )

    counter, dwell, heatmap = new_state()
    q_smooth = {"counter1": MedianSmoother(7), "counter2": MedianSmoother(7)}
    q_alert = {"counter1": AlertDebouncer(config.ALERT_ON_SECONDS, config.ALERT_OFF_SECONDS),
               "counter2": AlertDebouncer(config.ALERT_ON_SECONDS, config.ALERT_OFF_SECONDS)}
    stock_smooth = MedianSmoother(5)
    stock_alert = AlertDebouncer(config.ALERT_ON_SECONDS, config.ALERT_OFF_SECONDS)

    cloud = CloudSync(config.FIREBASE_KEY_PATH, config.FIREBASE_DB_URL)
    logger = LocalLogger(config.LOG_DIR)

    products, stock_count, baseline, armed = [], 0, 0, False
    frame_idx, fps = 0, 0.0
    prev_t = _now()
    last_update = last_history = 0.0

    print("Running. Click the video window, then: q=quit  r=reset  f=mark shelf FULL")
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            now = _now()
            dt = min(max(now - prev_t, 1e-3), 0.5)
            prev_t = now
            fps = 0.9 * fps + 0.1 * (1.0 / dt) if fps else 1.0 / dt
            raw = frame.copy()  # clean copy for the heatmap
            frame_idx += 1

            # ---------- people: detect + track ----------
            res = person_model.track(frame, persist=True, conf=config.PERSON_CONF, classes=[0],
                                     tracker=TRACKER_CFG, imgsz=config.IMGSZ, verbose=False)[0]
            persons = dedupe(parse_tracked_persons(res), config.PERSON_DEDUPE_IOU)

            # ---------- products: detect only, every N frames ----------
            if frame_idx % config.PRODUCT_EVERY_N_FRAMES == 1:
                pres = product_model.predict(frame, conf=config.PRODUCT_CONF, classes=config.PRODUCT_CLASSES,
                                             imgsz=config.IMGSZ, verbose=False)[0]
                products = dedupe(parse_products(pres, product_model.names), 0.5)
                on_shelf = sum(1 for p in products if point_in_zone(box_anchor(p["box"]), zones["shelf"]))
                stock_count = stock_smooth.update(on_shelf)
                if stock_count > 0:
                    armed = True

            # ---------- per-person logic ----------
            zone_ids = {n: set() for n in zones}
            line_inputs = []
            for p in persons:
                c = box_anchor(p["box"], config.ANCHOR)
                p["pt"] = c
                line_inputs.append((p["id"], c[0], c[1]))
                heatmap.add(*c)
                for n, z in zones.items():
                    if point_in_zone(c, z):
                        zone_ids[n].add(p["id"])
            counter.update(line_inputs, now)
            heatmap.step()
            dwell.update(zone_ids, now, dt)

            # ---------- queues (smoothed + debounced) ----------
            q = {n: q_smooth[n].update(len(zone_ids[n])) for n in q_smooth}
            qa = {n: q_alert[n].update(q[n] >= config.QUEUE_ALERT_THRESHOLD, now) for n in q_alert}
            any_queue_alert = qa["counter1"] or qa["counter2"]
            advice = recommendation(qa["counter1"], qa["counter2"])

            # ---------- stock ----------
            status = stock_status(stock_count, baseline, armed, config.STOCK_LOW_RATIO, config.STOCK_LOW_ABS)
            low_stock = stock_alert.update(status in ("LOW", "OUT"), now)

            # ---------- send / log ----------
            if now - last_update >= config.UPDATE_INTERVAL:
                data = {
                    "last_updated": float(now),
                    "footfall_count": int(counter.entries),
                    "entries": int(counter.entries),
                    "exits": int(counter.exits),
                    "inside": int(counter.inside),
                    "counter_1": int(q["counter1"]),
                    "counter_2": int(q["counter2"]),
                    "people_in_queue": int(q["counter1"] + q["counter2"]),
                    "queue_alert_1": bool(qa["counter1"]),
                    "queue_alert_2": bool(qa["counter2"]),
                    "queue_alert": bool(any_queue_alert),
                    "recommendation": advice,
                    "shelf_stock": int(stock_count),
                    "shelf_baseline": int(baseline),
                    "stock_status": status,
                    "low_stock_alert": bool(low_stock),
                    "products_visible": int(len(products)),
                    "dwell_avg_counter1": round(dwell.avg_dwell("counter1"), 1),
                    "dwell_avg_counter2": round(dwell.avg_dwell("counter2"), 1),
                    "dwell_avg_shelf": round(dwell.avg_dwell("shelf"), 1),
                    "fps": round(fps, 1),
                }
                save_hist = now - last_history >= config.HISTORY_INTERVAL
                cloud.send(data, save_history=save_hist)
                logger.write(data)
                last_update = now
                if save_hist:
                    last_history = now
                print(f"[{time.strftime('%H:%M:%S')}] in:{counter.entries} out:{counter.exits} "
                      f"C1:{q['counter1']} C2:{q['counter2']} stock:{stock_count}({status}) "
                      f"cloud:{cloud.status_text} fps:{fps:.0f}")

            # ---------- draw live view ----------
            view = frame
            for name, z in zones.items():
                draw_zone(view, z, config.ZONE_COLORS[name], config.ZONE_LABELS[name])
            if axis == "y":
                cv2.line(view, (0, line_pos), (w, line_pos), (255, 80, 0), 2)
                cv2.putText(view, "ENTRY LINE (down = in)", (8, line_pos - 6),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 80, 0), 1, cv2.LINE_AA)
            else:
                cv2.line(view, (line_pos, 0), (line_pos, h), (255, 80, 0), 2)
            for p in persons:
                x1, y1, x2, y2 = p["box"]
                cv2.rectangle(view, (x1, y1), (x2, y2), (0, 255, 0), 2)
                cv2.putText(view, f"Person #{p['id']}", (x1, max(y1 - 6, 14)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1, cv2.LINE_AA)
            for pr in products:
                x1, y1, x2, y2 = pr["box"]
                cv2.rectangle(view, (x1, y1), (x2, y2), (0, 255, 255), 2)
                cv2.putText(view, pr["label"], (x1, max(y1 - 6, 14)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1, cv2.LINE_AA)

            stock_txt = f"{stock_count}/{baseline}" if baseline else f"{stock_count}"
            lines = [
                (f"IN {counter.entries}   OUT {counter.exits}   INSIDE {counter.inside}", (255, 255, 255), 0.6),
                (f"Counter 1: {q['counter1']}   avg dwell {dwell.avg_dwell('counter1'):.0f}s", config.ZONE_COLORS["counter1"], 0.5),
                (f"Counter 2: {q['counter2']}   avg dwell {dwell.avg_dwell('counter2'):.0f}s", config.ZONE_COLORS["counter2"], 0.5),
                (f"Shelf stock: {stock_txt} [{status}]   products seen {len(products)}", config.ZONE_COLORS["shelf"], 0.5),
                (f"FPS {fps:.0f} | cloud {cloud.status_text}"[:52], (180, 180, 180), 0.45),
            ]
            if any_queue_alert:
                lines.append((advice.upper(), (60, 60, 255), 0.5))
            if low_stock:
                lines.append(("SHELF NEEDS REPLENISHMENT", (0, 120, 255), 0.5))
            if status == "WAITING":
                lines.append(("Put products on shelf, then press F", (200, 200, 200), 0.45))
            draw_panel(view, lines, 8, h - (16 + 22 * len(lines)) - 8)

            if config.SHOW_HEATMAP_PANEL:
                heat = heatmap.render(raw)
                for name, z in zones.items():
                    x1, y1, x2, y2 = z
                    cv2.rectangle(heat, (x1, y1), (x2 - 1, y2 - 1), config.ZONE_COLORS[name], 1)
                cv2.putText(heat, "Movement heatmap (red = busiest)", (8, 22),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2, cv2.LINE_AA)
                shown = np.hstack([view, heat])
            else:
                shown = view
            if shown.shape[1] > config.WINDOW_MAX_WIDTH:
                scale = config.WINDOW_MAX_WIDTH / shown.shape[1]
                shown = cv2.resize(shown, None, fx=scale, fy=scale)
            cv2.imshow(config.WINDOW_TITLE, shown)

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            if key == ord("r"):
                counter, dwell, heatmap = new_state()
                print("[Reset] counters, dwell and heatmap cleared")
            if key == ord("f"):
                baseline, armed = int(stock_count), stock_count > 0
                print(f"[Shelf] baseline set to {baseline} items")
    except KeyboardInterrupt:
        pass
    finally:
        cap.release()
        cv2.destroyAllWindows()
        print(f"Stopped. Logs saved in: {config.LOG_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
