r"""
One-command health check for the LIVE data path:
    edge app -> Firebase Realtime Database -> dashboard (browser)

Run:   python tools/check_cloud.py          (Windows: py tools\check_cloud.py)
It tells you exactly which link is broken and how to fix it.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import config  # noqa: E402
from cloud import explain_error, find_key  # noqa: E402

OK, BAD, WARN = "[ OK ]", "[FAIL]", "[WARN]"
problems = []


def report(tag, msg, fix=None):
    print(f"{tag} {msg}")
    if tag == BAD:
        problems.append(fix or msg)
        if fix:
            print(f"       -> FIX: {fix}")


def http_get(url, timeout=8):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:  # DNS, offline, timeout
        return None, str(e)


def main():
    print("=== Retail Intelligence - live data health check ===\n")

    # 1. key file ------------------------------------------------------------
    key = find_key(config.FIREBASE_KEY_PATH)
    info = None
    if not key:
        report(BAD, "Service-account key not found",
               f"Put your downloaded key in {os.path.dirname(config.FIREBASE_KEY_PATH)} "
               f"(any '*firebase-adminsdk*.json' name works, or rename to firebase_key.json)")
    else:
        try:
            info = json.load(open(key, encoding="utf-8"))
            assert info.get("type") == "service_account"
            report(OK, f"Key file found: {os.path.basename(key)} (project: {info.get('project_id')})")
        except Exception:
            report(BAD, f"{os.path.basename(key)} is not a valid service-account JSON",
                   "Download a fresh key: Firebase Console > Project settings > Service accounts > Generate new private key")

    # 2. database URL --------------------------------------------------------
    url = config.FIREBASE_DB_URL.rstrip("/")
    if info and info.get("project_id") not in url:
        report(BAD, f"Database URL does not match project '{info.get('project_id')}'",
               "Set FIREBASE_DB_URL in src/config.py to the URL shown at the top of Realtime Database")
    else:
        report(OK, f"Database URL: {url}")

    # 3. internet ------------------------------------------------------------
    code, body = http_get(f"{url}/.json?shallow=true")
    if code is None:
        report(BAD, f"Cannot reach Firebase ({body[:80]})", "Check internet / proxy / firewall")
        return finish()

    # 4. admin write + read back (what the Python edge app does) ----------------
    if key and info:
        try:
            import firebase_admin
            from firebase_admin import credentials, db
            firebase_admin.initialize_app(credentials.Certificate(key), {"databaseURL": url})
            ref = db.reference("_diagnostics/ping")
            stamp = time.time()
            t0 = time.time()
            ref.set({"t": stamp})
            back = ref.get()
            ms = (time.time() - t0) * 1000
            if back and abs(back.get("t", 0) - stamp) < 1e-6:
                report(OK, f"Edge app can WRITE and read back from Firebase ({ms:.0f} ms)")
            else:
                report(BAD, "Wrote to Firebase but read-back did not match", "Re-run; if it repeats, regenerate the key")
        except Exception as exc:
            report(BAD, f"Edge app cannot write to Firebase: {explain_error(exc)}",
                   "Download a NEW private key (old/deleted keys are rejected) and check the database URL")

    # 5. browser-style public read (this is what dashboard/index.html does) ------
    code, body = http_get(f"{url}/store_data.json")
    if code in (401, 403):
        report(BAD, "Dashboard (browser) is NOT allowed to read the database - rules block it",
               "Firebase Console > Realtime Database > Rules: paste firebase_database.rules.json > Publish")
    elif code == 404:
        report(BAD, "Database not found (404)", "Check FIREBASE_DB_URL / create the Realtime Database")
    elif code != 200:
        report(BAD, f"Unexpected response {code}: {body[:80]}")
    else:
        report(OK, "Dashboard (browser) is allowed to read the database (rules OK)")
        data = json.loads(body) if body else None
        if not data:
            report(WARN, "store_data is empty - the edge app has not sent data yet. Start: py src\\retail_analytics.py")
        else:
            age = time.time() - float(data.get("last_updated", 0))
            if age <= 10:
                report(OK, f"LIVE: last update {age:.1f}s ago | entries={data.get('entries')} "
                           f"C1={data.get('counter_1')} C2={data.get('counter_2')} stock={data.get('shelf_stock')}")
            else:
                report(WARN, f"Data is STALE: last update {age:.0f}s ago - edge app is not running or not sending. "
                             f"Check its terminal for '[Cloud]' lines")
    return finish()


def finish():
    print()
    if problems:
        print(f"{len(problems)} problem(s) found - fix the [FAIL] items above, then run this check again.")
        return 1
    print("Everything on the live path looks healthy.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
