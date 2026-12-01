"""The single AI status: NOT_CONFIGURED / CONFIGURED / CONNECTED / INVALID_KEY / SERVICE_ERROR / RATE_LIMITED, verified
with Anthropic's Models API (no tokens), reused instead of re-checked on every page, updated by real requests, the
same answer on every screen, and never exposing the key."""
import json

import anthropic
import httpx2 as httpx
import pytest

from app.services import ai
from tests.test_finance_insights import events

KEY = "sk-ant-api03-TEST-ONLY-not-a-real-key-0000000000000000000000"


@pytest.fixture
def provider(monkeypatch):
    """A stand-in Anthropic: `answer` decides the reply to GET /v1/models/{id}; requests are counted."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    seen = {"models": 0, "messages": 0, "answer": (200, {"type": "model", "id": ai.MODEL, "display_name": "x", "created_at": "2026-01-01T00:00:00Z"})}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/v1/models/"):
            seen["models"] += 1
            if seen["answer"] == "offline":
                raise httpx.ConnectError("network down", request=request)
            code, body = seen["answer"]
            return httpx.Response(code, json=body)
        seen["messages"] += 1
        from tests import fake_claude as fc
        return fc.respond([fc.text("Hello from Claude.")], stream=True)

    monkeypatch.setattr(ai, "_client", anthropic.AsyncAnthropic(api_key=KEY, base_url="https://claude.test", max_retries=0,
                                                                http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx.MockTransport(handler))))
    return seen


def error(kind, msg="x"):
    return {"type": "error", "error": {"type": kind, "message": msg}}


def screens(client) -> dict:
    """What each screen's own data says about AI."""
    return {"status": client.get("/api/ai/status").json()["enabled"],
            "settings": client.get("/api/health").json()["agent_enabled"],
            "assistant": client.get("/api/ai/assistant/info").json()["configured"],
            "dashboard": client.get("/api/ai/insights").json()["ai"]["configured"]}


def test_no_key_is_not_configured_everywhere(login, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    owner = login("owner")
    s = owner.get("/api/ai/status").json()
    assert (s["status"], s["label"], s["enabled"], s["connected"]) == ("NOT_CONFIGURED", "Not configured", False, False)
    assert "services/api/.env" in s["admin_help"] and "restart the API" in s["admin_help"]
    assert s["analysis_note"].startswith("AI-written analysis is unavailable") and s["chat_note"].startswith("Full AI conversation is unavailable")
    assert set(screens(owner).values()) == {False}
    ev = events(owner.post("/api/ai/assistant/ask", json={"question": "Hi"}))
    assert ev[-1][1]["builtin"] is True  # the database answers keep working


def test_malformed_key_is_invalid_without_calling_anthropic(login, provider, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "my-secret-key")
    s = login("owner").get("/api/ai/status?verify=true").json()
    assert s["status"] == "INVALID_KEY" and "sk-ant-" in s["detail"] and provider["models"] == 0
    assert "my-secret-key" not in json.dumps(s)


def test_key_is_verified_once_then_reused_and_owner_can_recheck(login, provider):
    owner, manager = login("owner"), login("manager")
    assert ai.ai_status() == "CONFIGURED"  # a key alone is not "connected"
    s = owner.get("/api/ai/status").json()
    assert (s["status"], s["label"], s["connected"], s["provider"], s["model"]) == ("CONNECTED", "Connected", True, "Anthropic", ai.MODEL)
    assert s["checked_at"] and provider["models"] == 1
    for c in (owner, manager):  # page loads reuse the result
        c.get("/api/ai/status")
    assert provider["models"] == 1
    manager.get("/api/ai/status?verify=true")  # only the Owner can force a new check
    assert provider["models"] == 1
    owner.get("/api/ai/status?verify=true")
    assert provider["models"] == 2
    assert set(screens(owner).values()) == {True}
    assert KEY not in json.dumps(owner.get("/api/ai/status").json()) and KEY not in owner.get("/api/ai/assistant/info").text


@pytest.mark.parametrize("code,kind,status,usable", [
    (401, "authentication_error", "INVALID_KEY", False),
    (403, "permission_error", "INVALID_KEY", False),
    (404, "not_found_error", "INVALID_KEY", False),
    (429, "rate_limit_error", "RATE_LIMITED", True),
    (529, "overloaded_error", "SERVICE_ERROR", True),
    (500, "api_error", "SERVICE_ERROR", True),
])
def test_provider_answers_map_to_statuses(login, provider, code, kind, status, usable):
    provider["answer"] = (code, error(kind))
    owner = login("owner")
    s = owner.get("/api/ai/status").json()
    assert (s["status"], s["enabled"]) == (status, usable) and s["admin_help"]
    assert set(screens(owner).values()) == {usable}  # every screen agrees
    ev = events(owner.post("/api/ai/assistant/ask", json={"question": "Hi"}))
    if usable:  # temporary problems: AI is still tried
        assert provider["messages"] == 1 and "builtin" not in ev[-1][1]
    else:  # rejected key: the chat answers from records instead of failing every question
        assert provider["messages"] == 0 and ev[-1][1]["builtin"] is True
        r = owner.post("/api/ai/insights/generate", json={"period": "week"})
        assert r.status_code == 503 and r.json()["detail"] == "AI is temporarily unavailable. The figures shown come from your store records." and ".env" not in r.json()["detail"]


def test_connection_error_and_real_requests_update_the_status(login, provider):
    owner = login("owner")
    provider["answer"] = "offline"
    s = owner.get("/api/ai/status").json()
    assert (s["status"], s["label"], s["enabled"]) == ("SERVICE_ERROR", "Service unavailable", True) and "network" in s["detail"].lower()
    # a successful real request clears the old error without another check
    ev = events(owner.post("/api/ai/assistant/ask", json={"question": "Hi"}))
    assert ev[-1][0] == "done" and provider["messages"] == 1 and ai.ai_status() == "CONNECTED"


def test_status_needs_sign_in(client):
    assert client.get("/api/ai/status").status_code == 401
