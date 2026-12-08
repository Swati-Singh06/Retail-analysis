"""
Edge-first design: detection NEVER waits for the internet.
 * LocalLogger always writes a CSV on the device (works fully offline).
 * CloudSync pushes to Firebase from a background thread; if Firebase/internet/key
   is missing or fails, the camera loop keeps running at full speed.
 * Every cloud failure is PRINTED (never silent) and shown on the video panel.
"""
import csv
import glob
import json
import os
import queue
import threading
import time


def find_key(key_path):
    """Return the service-account key file to use.
    Accepts the configured path, or auto-discovers a downloaded
    '*firebase-adminsdk*.json' in the repo root / src / current folder."""
    if os.path.isfile(key_path):
        return key_path
    root = os.path.dirname(os.path.abspath(key_path))
    for folder in (root, os.path.join(root, "src"), os.getcwd()):
        for cand in sorted(glob.glob(os.path.join(folder, "*firebase-adminsdk*.json"))):
            return cand
    return None


def explain_error(exc):
    """Turn a raw exception into a one-line human hint."""
    text = str(exc)
    low = text.lower()
    if "invalid_grant" in low or "invalid jwt" in low or "jwt" in low:
        return "key rejected (deleted/old key or wrong PC clock) - download a NEW private key"
    if "permission" in low or "401" in low or "403" in low:
        return "permission denied by Firebase"
    if "404" in low or "not found" in low:
        return "database URL wrong or database not created"
    if "name or service not known" in low or "getaddrinfo" in low or "connection" in low or "timed out" in low:
        return "no internet / cannot reach Firebase"
    return text[:120]


class LocalLogger:
    def __init__(self, log_dir):
        os.makedirs(log_dir, exist_ok=True)
        self.path = os.path.join(log_dir, f"store_log_{time.strftime('%Y-%m-%d')}.csv")

    def write(self, row):
        is_new = not os.path.exists(self.path)
        with open(self.path, "a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(row.keys()))
            if is_new:
                writer.writeheader()
            writer.writerow(row)


class CloudSync:
    def __init__(self, key_path, db_url):
        self.enabled = False
        self.online = False
        self.last_error = ""
        self.sent = 0
        self._q = queue.Queue(maxsize=50)
        try:
            key = find_key(key_path)
            if not key:
                raise FileNotFoundError(f"no key file. Put firebase_key.json in {os.path.dirname(key_path)}")
            with open(key, encoding="utf-8") as f:
                info = json.load(f)
            if info.get("type") != "service_account":
                raise ValueError(f"{os.path.basename(key)} is not a service-account key")
            if info.get("project_id") and info["project_id"] not in db_url:
                print(f"[Cloud] WARNING: database URL does not contain project id '{info['project_id']}'. "
                      f"Check FIREBASE_DB_URL in src/config.py")
            import firebase_admin
            from firebase_admin import credentials, db

            firebase_admin.initialize_app(credentials.Certificate(key), {"databaseURL": db_url})
            self._current = db.reference("store_data")
            self._history = db.reference("store_history")
            self.enabled = True
            threading.Thread(target=self._worker, daemon=True).start()
            print(f"[Cloud] Firebase sync enabled (key: {os.path.basename(key)})")
        except Exception as exc:  # missing key, bad URL, library missing...
            self.last_error = explain_error(exc)
            print(f"[Cloud] Firebase disabled -> LOCAL-ONLY mode: {self.last_error}")

    @property
    def status_text(self):
        if not self.enabled:
            return f"disabled ({self.last_error})"
        if self.online:
            return "ON"
        return f"off ({self.last_error})" if self.last_error else "connecting..."

    def send(self, data, save_history=False):
        if not self.enabled:
            return
        try:
            self._q.put_nowait((dict(data), save_history))
        except queue.Full:
            pass  # drop - the local CSV still has it

    def _worker(self):
        while True:
            data, save_history = self._q.get()
            try:
                self._current.set(data)
                if save_history:
                    self._history.push(data)
                self.sent += 1
                if not self.online:
                    print("[Cloud] ONLINE - live data is reaching Firebase")
                self.online = True
                self.last_error = ""
            except Exception as exc:
                msg = explain_error(exc)
                if msg != self.last_error or self.online:   # print every NEW kind of failure
                    print(f"[Cloud] send FAILED, continuing locally: {msg}")
                self.online = False
                self.last_error = msg
