"""通过本机 ASGI 请求验证 SSE 协议，鉴权与业务事实使用注入响应。"""
from contextlib import nullcontext

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.modules.runs import router


@pytest.mark.parametrize("outcome", ["complete", "revoke", "disconnect"])
def test_stream_rechecks_progress_and_access(monkeypatch, outcome):
    app = FastAPI()
    app.include_router(router.create_router(None, None))
    statuses = iter(["draft", "check", "end"])
    reads = []

    def read(conn, user, pid, rid):
        node = next(statuses)
        reads.append(node)
        if outcome == "revoke" and node == "check":
            raise HTTPException(403, "REPOSITORY_DENIED")
        return {"status": "SUCCEEDED" if node == "end" else "RUNNING",
                "progress": {"next": node, "completed": [{"output": "未发布草稿"}]*len(reads),
                             "pending": []}, "result": {"text": "未发布草稿"}}

    async def disconnected(request):
        return outcome == "disconnect"

    monkeypatch.setattr(router.auth, "transaction", lambda *_: nullcontext((None, None)))
    monkeypatch.setattr(router.supervision, "read", lambda *_: None)
    monkeypatch.setattr(router.weekly, "read", lambda *_: None)
    monkeypatch.setattr(router.advice, "read", lambda *a, **kw: None)
    monkeypatch.setattr(router.assistance, "read", lambda *a, **kw: None)
    monkeypatch.setattr(router.service, "read", read)
    monkeypatch.setattr(router.Request, "is_disconnected", disconnected)
    path = "/api/projects/1/agent-runs/42/events"
    with TestClient(app) as client:
        response = client.get(path)
        assert response.status_code == 200 and response.headers["x-accel-buffering"] == "no"
        assert "未发布草稿" not in response.text and "output" not in response.text
        assert "id: 42-RUNNING-draft-1-0" in response.text
        if outcome == "complete":
            assert response.text.count("event: progress") == 2
            assert "id: 42-RUNNING-check-2-0" in response.text
            assert "event: end" in response.text
            statuses = iter(["end"])
            assert not client.get(path, headers={"Last-Event-ID": "42-SUCCEEDED"}).content
        else:
            assert len(reads) == (1 if outcome == "disconnect" else 2)
            assert "event: end" not in response.text
