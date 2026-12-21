import json
import types

import pytest
from fastapi.testclient import TestClient

from secqa import api, store
from secqa.config import Settings

pytestmark = pytest.mark.unit


def settings(**over):
    return Settings(_env_file=None, **over)


def fake_request(host, headers=None):
    return types.SimpleNamespace(client=types.SimpleNamespace(host=host), headers=headers or {})


def test_health_reports_database_and_backend(monkeypatch):
    monkeypatch.setattr(store, "health", lambda url: {"ok": True, "pgvector": "0.8.7"})
    body = TestClient(api.create_app(settings())).get("/api/health").json()
    assert body == {
        "status": "ok",
        "backend": "anthropic_api",
        "llm_ready": True,  # replay mode needs no key
        "database": {"ok": True, "pgvector": "0.8.7"},
    }


def test_health_is_degraded_without_a_database(monkeypatch):
    monkeypatch.setattr(store, "health", lambda url: {"ok": False, "error": "OperationalError"})
    body = TestClient(api.create_app(settings())).get("/api/health").json()
    assert body["status"] == "degraded"


def test_llm_ready_needs_the_key_for_live_keyed_backends():
    assert api.llm_ready(settings(llm_mode="live", llm_backend="anthropic_api")) is False
    assert api.llm_ready(settings(llm_mode="live", anthropic_api_key="sk")) is True
    assert api.llm_ready(settings(llm_mode="live", llm_backend="gemini")) is False


def test_client_ip_trusts_forwarded_for_only_from_the_proxy():
    trusted = {"127.0.0.1"}
    via_nginx = fake_request("127.0.0.1", {"x-forwarded-for": "6.6.6.6, 1.2.3.4"})
    assert api.client_ip(via_nginx, trusted) == "1.2.3.4"  # nginx's own (last) entry
    spoofed = fake_request("9.9.9.9", {"x-forwarded-for": "1.1.1.1"})
    assert api.client_ip(spoofed, trusted) == "9.9.9.9"  # untrusted peer: header ignored


def test_ip_hash_separates_visitors_and_hides_the_ip():
    trusted = {"127.0.0.1"}
    a = api.ip_hash(fake_request("127.0.0.1", {"x-forwarded-for": "1.2.3.4"}), trusted, b"k")
    b = api.ip_hash(fake_request("127.0.0.1", {"x-forwarded-for": "5.6.7.8"}), trusted, b"k")
    assert a != b and len(a) == 16 and "1.2.3.4" not in a


def test_ip_hash_is_keyed_so_it_cannot_be_reversed_by_hashing_every_address():
    import hashlib

    request = fake_request("127.0.0.1", {"x-forwarded-for": "1.2.3.4"})
    stored = api.ip_hash(request, {"127.0.0.1"}, b"server-secret")
    assert stored != hashlib.sha256(b"1.2.3.4").hexdigest()[:16]  # what an attacker can compute
    assert stored == api.ip_hash(request, {"127.0.0.1"}, b"server-secret")  # stable for the cap
    assert stored != api.ip_hash(request, {"127.0.0.1"}, b"another-secret")


def test_cors_is_denied_by_default(monkeypatch):
    monkeypatch.setattr(store, "health", lambda url: {"ok": True, "pgvector": "x"})
    client = TestClient(api.create_app(settings()))
    r = client.get("/api/health", headers={"origin": "http://evil.example"})
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}


def test_cors_allows_a_configured_origin(monkeypatch):
    monkeypatch.setattr(store, "health", lambda url: {"ok": True, "pgvector": "x"})
    client = TestClient(api.create_app(settings(allowed_origins="http://localhost:3000")))
    r = client.get("/api/health", headers={"origin": "http://localhost:3000"})
    assert r.headers.get("access-control-allow-origin") == "http://localhost:3000"


def test_sse_format():
    assert api.sse("final", {"a": 1}) == 'event: final\ndata: {"a": 1}\n\n'
    assert json.loads(api.sse("x", {"b": [1]}).split("data: ")[1]) == {"b": [1]}


def test_services_load_the_embedder_once_under_concurrency(monkeypatch):
    import threading
    import time

    from secqa import embed

    made = []

    class Slow:
        def __init__(self):
            time.sleep(0.05)
            made.append(self)

    monkeypatch.setattr(embed, "Embedder", Slow)
    services = api.Services(settings())
    threads = [threading.Thread(target=lambda: services.embedder) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(made) == 1
