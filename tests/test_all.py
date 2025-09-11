# tests/test_all.py
import types
import json

# === Importar módulos (gracias a __init__.py) ===
import downloader.app as dl_mod
import processor.app as pr_mod
import fastapi.app as api_mod

from fastapi.testclient import TestClient

# ------------------------------
# Mocks/Fakes muy sencillos
# ------------------------------

class FakeS3Client:
    def __init__(self):
        self.put_calls = []
        self.objects = {}  # (bucket, key) -> bytes

    # usado por downloader: put_object
    def put_object(self, Bucket, Key, Body, ContentType=None):
        self.put_calls.append((Bucket, Key, Body, ContentType))
        self.objects[(Bucket, Key)] = Body

    # usado por processor: get_object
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
    def __init__(self):
        self.executed = []
    def execute(self, sql, params=None):
        self.executed.append((sql, params))
    def fetchall(self):
        # Devuelve 2 filas ficticias (fechahora, valor)
        return [(1757434536000, 3917.3378), (1757434540000, 3917.3379)]
    def __enter__(self): return self
    def __exit__(self, exc_type, exc, tb): pass

class FakeConn:
    def __init__(self):
        self.cursor_obj = FakeCursor()
    def cursor(self): return self.cursor_obj
    def __enter__(self): return self
    def __exit__(self, exc_type, exc, tb): pass
    def close(self): pass

# ------------------------------
# Tests: DOWNLOADER (Lambda 1)
# ------------------------------

def test_downloader_fetch_and_store(monkeypatch):
    """Verifica que la Lambda downloader escriba dolar-<ts>.json en S3."""
    # 1) Mock de urlopen para devolver JSON crudo
    body = json.dumps({"dummy":"ok","precio":"3917.12"}).encode()
    monkeypatch.setattr(dl_mod.urllib.request, "urlopen", lambda url: FakeResp(body))

    # 2) Fake S3 client
    fake_s3 = FakeS3Client()
    monkeypatch.setattr(dl_mod, "s3", fake_s3)

    # 3) Bucket por env
    monkeypatch.setenv("TARGET_BUCKET", "dolar_raw_xxxx")
    # 4) Ejecutar lambda
    res = dl_mod.fetch_and_store({}, {})

    assert res["status"] == "ok"
    # Debe haber un put_object con key dolar-<algo>.json
    assert any(k.startswith("dolar-") and k.endswith(".json")
               for (_, k, _, _) in fake_s3.put_calls)
    # ContentType correcto
    assert any(ct == "application/json" for *_, ct in fake_s3.put_calls)

# ------------------------------
# Tests: PROCESSOR (Lambda 2)
# ------------------------------

def test_processor_handler_inserts_to_db(monkeypatch):
    """Simula evento S3 y verifica que se ejecuten queries de CREATE/INSERT."""
    # 1) Fake S3 que devuelve el contenido del objeto
    fake_s3 = FakeS3Client()
    bucket = "dolar_raw_xxxx"
    key    = "dolar-1757434536000.json"
    fake_s3.objects[(bucket, key)] = b'{"algo":"x", "valor":"3917.55"}'
    monkeypatch.setattr(pr_mod, "s3", fake_s3)

    # 2) Fake pymysql.connect
    fake_conn = FakeConn()
    monkeypatch.setattr(pr_mod.pymysql, "connect", lambda **kw: fake_conn)

    # 3) Evento S3 mínimo
    event = {
        "Records": [{
            "s3": {
                "bucket": {"name": bucket},
                "object": {"key": key}
            }
        }]
    }

    # 4) Ejecutar handler
    res = pr_mod.handler(event, {})
    assert res["status"] == "ok"

    # 5) Validar que se ejecutó INSERT en tabla (con backticks)
    executed = " ".join(sql for sql, _ in fake_conn.cursor_obj.executed)
    assert "CREATE TABLE IF NOT EXISTS" in executed
    assert "INSERT INTO" in executed

# ------------------------------
# Tests: FASTAPI (API en EC2)
# ------------------------------

def test_fastapi_health():
    client = TestClient(api_mod.app)
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True}

def test_fastapi_query_ok(monkeypatch):
    """Mockea la conexión a DB y verifica el contrato de /query."""
    client = TestClient(api_mod.app)

    # Parchear _conn() para devolver filas simuladas
    def fake_conn():
        return FakeConn()
    monkeypatch.setattr(api_mod, "_conn", fake_conn)

    payload = {"start": "2025-09-10 17:00", "end": "2025-09-10 19:00"}
    r = client.post("/query", json=payload)
    assert r.status_code == 200
    data = r.json()
    assert isinstance(data, list) and len(data) == 2
    assert data[0]["fechahora"] == 1757434536000
    assert data[0]["valor"] == 3917.3378

def test_fastapi_query_bad_range(monkeypatch):
    client = TestClient(api_mod.app)
    monkeypatch.setattr(api_mod, "_conn", lambda: FakeConn())
    r = client.post("/query", json={"start":"2025-09-10 19:00","end":"2025-09-10 17:00"})
    assert r.status_code == 400
    assert "end must be >=" in r.json()["detail"]
