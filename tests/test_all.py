# tests/test_all.py
import os
import json
import types
import importlib.util
from fastapi.testclient import TestClient

# ---------- helpers: import modules by file path ----------
def _load_module(module_name: str, file_path: str):
    spec = importlib.util.spec_from_file_location(module_name, file_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore
    return mod

# Load your three modules exactly from their files
dl_mod = _load_module("downloader_scrapper", "downloader/scrapper.py")
pr_mod = _load_module("processor_processor", "processor/processor.py")

# For the FastAPI module, set env BEFORE loading to avoid KeyError on import
os.environ.setdefault("DB_HOST", "localhost")
os.environ.setdefault("DB_PORT", "3306")
os.environ.setdefault("DB_USER", "user")
os.environ.setdefault("DB_PASS", "pass")
os.environ.setdefault("DB_NAME", "db")
fa_mod = _load_module("user_fastapi_app", "fastapi/app.py")

# ------------------------------
# fakes/mocks used across tests
# ------------------------------
class FakeS3Client:
    def __init__(self):
        self.put_calls = []
        self.objects = {}  # (bucket, key) -> bytes

    # used by downloader: put_object
    def put_object(self, Bucket, Key, Body, ContentType=None):
        self.put_calls.append((Bucket, Key, Body, ContentType))
        self.objects[(Bucket, Key)] = Body

    # used by processor: get_object
    def get_object(self, Bucket, Key):
        return {"Body": types.SimpleNamespace(read=lambda: self.objects[(Bucket, Key)])}

class FakeResp:
    def __init__(self, body_bytes):
        self._b = body_bytes
    def read(self):
        return self._b
    def __enter__(self): return self
    def __exit__(self, exc_type, exc, tb): pass

class FakeCursor:
    def __init__(self, rows=None):
        self.executed = []
        self._rows = rows if rows is not None else [
            (1757434536000, 3917.3378),
            (1757434540000, 3917.3379),
        ]
    def execute(self, sql, params=None):
        self.executed.append((sql, params))
    def fetchall(self):
        return self._rows
    def __enter__(self): return self
    def __exit__(self, exc_type, exc, tb): pass

class FakeConn:
    def __init__(self, rows=None):
        self.cursor_obj = FakeCursor(rows)
    def cursor(self): return self.cursor_obj
    def __enter__(self): return self
    def __exit__(self, exc_type, exc, tb): pass
    def close(self): pass

# ------------------------------
# DOWNLOADER tests (downloader/scrapper.py)
# ------------------------------
def test_downloader_fetch_and_store(monkeypatch):
    # Mock network
    body = json.dumps({"dummy":"ok","precio":"3917.12"}).encode()
    monkeypatch.setattr(dl_mod.urllib.request, "urlopen", lambda url: FakeResp(body))
    # Mock S3
    fake_s3 = FakeS3Client()
    monkeypatch.setattr(dl_mod, "s3", fake_s3)
    # Env for bucket (optional; file has default)
    monkeypatch.setenv("TARGET_BUCKET", "dolar_raw_testbucket")

    res = dl_mod.fetch_and_store({}, {})
    assert res["status"] == "ok"
    # Verify an S3 put with dolar-<ts>.json
    assert any(k.startswith("dolar-") and k.endswith(".json")
               for (_, k, _, _) in fake_s3.put_calls)
    # Verify ContentType
    assert any(ct == "application/json" for *_, ct in fake_s3.put_calls)

# ------------------------------
# PROCESSOR tests (processor/processor.py)
# ------------------------------
def test_processor_handler_inserts_to_db(monkeypatch):
    # Fake S3 returning an object body
    fake_s3 = FakeS3Client()
    bucket = "dolar_raw_testbucket"
    key    = "dolar-1757434536000.json"
    fake_s3.objects[(bucket, key)] = b'{"algo":"x","valor":"3917.55"}'
    monkeypatch.setattr(pr_mod, "s3", fake_s3)

    # Fake DB connect
    fake_conn = FakeConn()
    monkeypatch.setattr(pr_mod.pymysql, "connect", lambda **kw: fake_conn)

    event = {"Records": [{"s3": {"bucket": {"name": bucket}, "object": {"key": key}}}]}
    res = pr_mod.handler(event, {})

    assert res["status"] == "ok"
    # Ensure CREATE and INSERT ran
    executed_sql = " ".join(sql for sql, _ in fake_conn.cursor_obj.executed)
    assert "CREATE TABLE IF NOT EXISTS" in executed_sql
    assert "INSERT INTO" in executed_sql

# ------------------------------
# FASTAPI tests (fastapi/app.py)
# ------------------------------
def test_fastapi_health():
    client = TestClient(fa_mod.app)
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True}

def test_fastapi_query_ok(monkeypatch):
    client = TestClient(fa_mod.app)
    # Patch DB connector to avoid real DB
    monkeypatch.setattr(fa_mod, "_conn", lambda: FakeConn())
    payload = {"start": "2025-09-10 17:00", "end": "2025-09-10 19:00"}
    r = client.post("/query", json=payload)
    assert r.status_code == 200
    data = r.json()
    assert isinstance(data, list) and len(data) == 2
    assert data[0]["fechahora"] == 1757434536000
    assert data[0]["valor"] == 3917.3378

def test_fastapi_query_bad_range(monkeypatch):
    client = TestClient(fa_mod.app)
    monkeypatch.setattr(fa_mod, "_conn", lambda: FakeConn())
    r = client.post("/query", json={"start":"2025-09-10 19:00","end":"2025-09-10 17:00"})
    assert r.status_code == 400
    assert "end must be >=" in r.json()["detail"]