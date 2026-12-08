"""Cloud sync tests with a FAKE firebase_admin (no internet, no real key).  Run: python tests/test_cloud.py"""
import io
import json
import os
import sys
import tempfile
import time
import types
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import cloud  # noqa: E402


def make_key(folder, name):
    p = os.path.join(folder, name)
    json.dump({"type": "service_account", "project_id": "demo-proj"}, open(p, "w"))
    return p


def install_fake_firebase(fail_with=None):
    sent = []
    class Ref:
        def __init__(self, path): self.path = path
        def set(self, data):
            if fail_with: raise Exception(fail_with)
            sent.append((self.path, data))
        def push(self, data):
            if fail_with: raise Exception(fail_with)
            sent.append((self.path + "/*", data))
    fa = types.ModuleType("firebase_admin")
    fa.initialize_app = lambda *a, **k: None
    cr = types.ModuleType("firebase_admin.credentials"); cr.Certificate = lambda p: object()
    db = types.ModuleType("firebase_admin.db"); db.reference = lambda p: Ref(p)
    fa.credentials, fa.db = cr, db
    sys.modules.update({"firebase_admin": fa, "firebase_admin.credentials": cr, "firebase_admin.db": db})
    return sent


def wait(cond, secs=2.0):
    t = time.time()
    while time.time() - t < secs and not cond():
        time.sleep(0.02)


def test_find_key_autodiscovers_downloaded_name():
    d = tempfile.mkdtemp()
    k = make_key(d, "retail-analytics-demo-1cc96-firebase-adminsdk-fbsvc-ae8d09123b.json")
    assert cloud.find_key(os.path.join(d, "firebase_key.json")) == k
    assert cloud.find_key(os.path.join(tempfile.mkdtemp(), "firebase_key.json")) is None


def test_missing_key_is_reported_not_silent():
    buf = io.StringIO()
    with redirect_stdout(buf):
        c = cloud.CloudSync(os.path.join(tempfile.mkdtemp(), "firebase_key.json"), "https://x.firebaseio.com")
    assert not c.enabled and c.status_text.startswith("disabled")
    assert "LOCAL-ONLY" in buf.getvalue()


def test_successful_send_goes_online():
    sent = install_fake_firebase()
    d = tempfile.mkdtemp(); make_key(d, "firebase_key.json")
    c = cloud.CloudSync(os.path.join(d, "firebase_key.json"), "https://demo-proj-default-rtdb.firebasedatabase.app")
    c.send({"entries": 1}, save_history=True)
    wait(lambda: c.online)
    assert c.online and c.status_text == "ON"
    assert ("store_data", {"entries": 1}) in sent and ("store_history/*", {"entries": 1}) in sent


def test_first_time_failure_is_printed_and_shown():
    install_fake_firebase(fail_with="invalid_grant: Invalid JWT Signature")
    d = tempfile.mkdtemp(); make_key(d, "firebase_key.json")
    buf = io.StringIO()
    with redirect_stdout(buf):
        c = cloud.CloudSync(os.path.join(d, "firebase_key.json"), "https://demo-proj-default-rtdb.firebasedatabase.app")
        c.send({"a": 1})
        wait(lambda: c.last_error)
        time.sleep(0.1)
    assert not c.online and "NEW private key" in c.status_text
    assert "send FAILED" in buf.getvalue(), "first failure must be printed (was silent before)"


def test_explain_error_hints():
    assert "URL" in cloud.explain_error(Exception("404 Not Found"))
    assert "internet" in cloud.explain_error(Exception("Name or service not known"))
    assert "permission" in cloud.explain_error(Exception("Permission denied"))


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t(); print(f"PASS  {t.__name__}")
    print(f"\nAll {len(tests)} cloud tests passed.")
