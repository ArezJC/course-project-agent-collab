"""Git 为不联网的本地对象，数据库和私有存储是真实临时实例。"""
import base64
import hashlib
import io
import hmac
import json
import secrets
from dataclasses import replace
from datetime import UTC, datetime
from time import time
from uuid import uuid4
from zipfile import ZipFile

import pytest
from sqlalchemy import text

from app.db.local_storage import temporary_storage
from app.integrations import platform_api
from app.integrations.github import RemoteError
from app.integrations.rustfs import StorageError
from app.main import create_app
from app.modules.snapshots import jobs
from app.modules.snapshots.bindings import Access
from app.modules.snapshots.hooks import Hook
from local import docker
from tests.git_fixture import tree
from tests.helpers import client, sample_project

TARGET = {"platform": "GITHUB", "repository": "sample/course"}
NEW = {"If-None-Match": "*"}


class Fixture:
    repository = TARGET["repository"]
    denied = False

    def __init__(self, path):
        self.head = tree(path)

    def refs(self):
        if self.denied:
            raise RemoteError
        return "main", {"main": self.head}

    def fetch(self, cwd, branch, sha, deadline):
        assert tree(cwd) == sha
        self.directory = cwd


@pytest.fixture(scope="module")
def storage():
    with temporary_storage(docker) as store:
        yield store


@pytest.fixture
def setup(api, storage, tmp_path):
    pid = sample_project(client(api, "leader"))
    access = Access(pid, 1, Fixture(tmp_path), storage)
    app = create_app(access=access)
    path = f"/api/projects/{pid}"
    with client(app, "leader") as c:
        yield app, access, c, path


def grant(c, path):
    r = c.post(path + "/repository/authorizations", json=TARGET)
    assert r.status_code == 200
    return {**TARGET, **r.json()}


def bind(c, path, headers=NEW):
    r = c.put(path + "/repository", json=grant(c, path), headers=headers)
    assert r.status_code == 204
    view = c.get(path + "/repository")
    assert view.json()["binding"]["resource_etag"] == view.headers["etag"]
    return {"If-Match": view.headers["etag"]}


def capture(c, path, sha, key="first", version=1):
    return c.post(path + "/repository/captures", headers={"Idempotency-Key": key},
                  json={"binding_version": version, "branch": "main", "sha": sha})


def test_bind_permissions_etag_and_grant(setup, engine):
    app, access, c, path = setup
    url = path + "/repository"
    for name, status in (("teacher", 403), ("member", 404), ("peer", 404)):
        assert client(app, name).post(url + "/authorizations", json=TARGET).status_code == status
    assert client(app, "peer").post("/api/projects/2/repository/authorizations",
                                    json=TARGET).status_code == 403
    assert c.post(url + "/authorizations", json={**TARGET, "url": "file://x"}).status_code == 422
    assert c.post(url + "/authorizations", json={**TARGET, "repository": "x/y"}).status_code == 403
    body = grant(c, path)
    assert c.put(url, json=body).status_code == 428
    with engine.begin() as db:
        db.execute(text("UPDATE repository_grants SET expires_at=UTC_TIMESTAMP() WHERE project_id=:p"),
                   {"p": access.project})
    assert c.put(url, json=body, headers=NEW).status_code == 403
    body = grant(c, path)
    access.source.denied = True
    assert c.put(url, json=body, headers=NEW).status_code == 503
    assert c.get(url).json()["binding"] is None
    access.source.denied = False
    assert c.put(url, json=body, headers=NEW).status_code == 204
    match = {"If-Match": c.get(url).headers["etag"]}
    assert c.put(url, json=body, headers=match).status_code == 403
    second = bind(c, path, match)
    assert c.delete(url, headers=match).status_code == 412
    assert c.delete(url, headers=second).status_code == 204
    assert c.get(url + "/refs").status_code == 409
    bind(c, path)
    assert c.get(url).json()["binding"]["version"] == 4


def test_snapshot_history_isolation_and_integrity(setup, engine):
    app, access, c, path = setup
    match = bind(c, path)
    sha = c.get(path + "/repository/refs").json()["heads"]["main"]
    assert capture(c, path, sha[:8]).status_code == 422
    result = capture(c, path, sha)
    assert result.status_code == 202
    jid = result.json()["job_id"]
    assert capture(c, path, sha).json() == result.json()
    assert capture(c, path, "b" * 40).status_code == 409
    job = c.get(f"{path}/capture-jobs/{jid}").json()
    assert job["status"] == "SUCCEEDED" and job["sha"] == sha
    assert not access.source.directory.exists()
    assert c.delete(path + "/repository", headers=match).status_code == 204
    access.source.denied = True
    suffix = f"/snapshots/{jid}/download"
    assert client(app, "peer").get(path + suffix).status_code == 404
    assert c.get("/api/projects/2" + suffix).status_code == 404
    response = client(app, "teacher").get(path + suffix)
    assert response.status_code == 200 and "object_key" not in job
    assert hashlib.sha256(response.content).hexdigest() == job["sha256"]
    assert ZipFile(io.BytesIO(response.content)).read("sample.sql") == b"SELECT 1;\n"
    with engine.begin() as db:
        db.execute(text("UPDATE verification_snapshots SET sha256=REPEAT('0',64) WHERE job_id=:j"),
                   {"j": jid})
    assert c.get(path + suffix).status_code == 409


@pytest.mark.parametrize("reason", ["HEAD_MOVED", "REMOTE_UNAVAILABLE", "STORAGE_FAILED",
                                    "ACCESS_REVOKED", "BINDING_CHANGED", "TIMEOUT", "STAGE_CHANGED"])
def test_fails_closed(setup, engine, monkeypatch, reason):
    app, access, c, path = setup
    match = bind(c, path)
    original = access.storage.write

    def interrupt(pid, data):
        if reason == "STORAGE_FAILED":
            raise StorageError
        if reason == "BINDING_CHANGED":
            assert client(app, "leader").delete(path + "/repository", headers=match).status_code == 204
        if reason == "HEAD_MOVED":
            access.source.head = "f" * 40
        if reason == "REMOTE_UNAVAILABLE":
            access.source.denied = True
        if reason == "ACCESS_REVOKED":
            with engine.begin() as db:
                db.execute(text("UPDATE project_members SET active=0 WHERE project_id=:p"), {"p": pid})
        if reason == "STAGE_CHANGED":
            with engine.begin() as db:
                db.execute(text("UPDATE projects SET stage_version=stage_version+1 WHERE id=:p"),
                           {"p": pid})
        if reason == "TIMEOUT":
            other = client(app, "leader")
            conflict = capture(other, path, access.source.head, "other")
            assert conflict.json()["code"] == "CAPTURE_IN_PROGRESS"
            with engine.begin() as db:
                db.execute(text("UPDATE snapshot_jobs SET lease_until=UTC_TIMESTAMP() "
                                "WHERE project_id=:p"), {"p": pid})
            jobs.expire(engine)
        return original(pid, data)

    monkeypatch.setattr(access.storage, "write", interrupt)
    jid = capture(c, path, access.source.head).json()["job_id"]
    with engine.connect() as db:
        row = db.execute(text("SELECT * FROM snapshot_jobs WHERE id=:j"), {"j": jid}).mappings().one()
        assert row.error_code == ("BINDING_CHANGED" if reason == "STAGE_CHANGED" else reason)
        stale = reason in ("HEAD_MOVED", "BINDING_CHANGED", "STAGE_CHANGED")
        assert row.status == ("STALE" if stale else "FAILED")
        assert not db.scalar(text("SELECT COUNT(*) FROM verification_snapshots WHERE job_id=:j"),
                             {"j": jid})
        assert db.scalar(text("SELECT stage FROM projects WHERE id=:p"),
                         {"p": access.project}) == "REQUIREMENT"


def test_scope_and_archived_project(setup, api, engine):
    app, access, c, path = setup
    assert client(api, "leader").get(path + "/repository").status_code == 404
    assert "VIEW_REPOSITORY" in c.get(path).json()["actions"]
    assert "VIEW_REPOSITORY" not in c.get("/api/projects/2").json()["actions"]
    match = bind(c, path)
    with engine.begin() as db:
        db.execute(text("UPDATE projects SET stage='ARCHIVED' WHERE id=:p"), {"p": access.project})
    assert c.get(path + "/repository").json()["target"] is None
    assert c.delete(path + "/repository", headers=match).status_code == 409
    assert capture(c, path, access.source.head).status_code == 409


@pytest.mark.parametrize("platform", ["GITHUB", "GITEE"])
def test_signed_activity_isolated_by_binding(setup, engine, platform):
    _, access, _, path = setup
    access.source.platform = platform
    hook = Hook(platform, access.project, 1, 42, secrets.token_bytes(32), {300: 1, 301: 99999})
    app = create_app(access=replace(access, hook=hook))
    c = client(app, "leader")
    repo = path + "/repository"
    target = {**TARGET, "platform": platform}
    wrong = "GITHUB" if platform == "GITEE" else "GITEE"
    assert c.post(repo + "/authorizations", json={**target, "platform": wrong}).status_code == 403

    def attach(headers):
        grant = c.post(repo + "/authorizations", json=target)
        assert grant.status_code == 200
        assert c.put(repo, json={**target, **grant.json()}, headers=headers).status_code == 204
        view = c.get(repo)
        assert view.json()["binding"]["platform"] == platform
        return {"If-Match": view.headers["etag"]}

    match = attach(NEW)
    assert capture(c, path, access.source.head).status_code == 202
    assert c.get(repo).json()["jobs"][0]["status"] == "SUCCEEDED"
    anonymous = client(app)
    anonymous.headers.clear()
    assert anonymous.post(repo + "/authorizations", json=target).status_code == 403
    delivery = str(uuid4())
    prefix = "x-github" if platform == "GITHUB" else "x-cpac"

    def send(sender, number=delivery, corrupt=False, rid=42):
        body = {"repository": {"id": rid, "full_name": target["repository"]},
                "sender": {"id": sender}, "ref": "refs/heads/main", "after": access.source.head,
                "commits": [{"author": {"id": 300}}]}
        if platform == "GITEE":
            body["delivery"] = number
        raw = json.dumps(body).encode()
        headers = {prefix+"-event": "push", prefix+"-delivery": number,
                   "content-type": "application/json",
                   "x-hub-signature-256": "sha256=" + hmac.digest(hook.secret, raw, "sha256").hex()}
        return anonymous.post(repo + "/hooks/1", content=raw + (b" " if corrupt else b""), headers=headers)

    assert send(300, corrupt=True).status_code == 403
    assert send(300, rid=43).status_code == 422
    assert send(301).status_code == send(301).status_code == 204
    assert send(300).status_code == 409
    assert send(300, str(uuid4())).status_code == 204
    assert c.get(repo).json()["binding"]["pushes"] == {"verified": 1, "unknown": 1}
    with engine.connect() as db:
        for table in ("submissions", "review_rounds"):
            assert db.scalar(text(f"SELECT COUNT(*) FROM {table} WHERE project_id=:p"),
                             {"p": access.project}) == 0
    attach(match)
    assert send(302, str(uuid4())).status_code == 409
    assert c.get(repo).json()["binding"]["pushes"] == {"verified": 0, "unknown": 0}


def test_gitee_native_rechecks_actor_and_event(setup, monkeypatch):
    _, access, _, path = setup
    access.source.platform = "GITEE"
    secret = secrets.token_bytes(32)
    service = platform_api.PlatformAPI("GITEE", TARGET["repository"], 42, secrets.token_hex(20),
                                       {300: (1, secrets.token_hex(20))})
    hook = Hook("GITEE", access.project, 1, 42, secrets.token_bytes(32), api=service, native_secret=secret)
    app = create_app(access=replace(access, hook=hook))
    leader, anonymous = client(app, "leader"), client(app)
    anonymous.headers.clear()
    url = path + "/repository"
    target = {**TARGET, "platform": "GITEE"}
    grant = leader.post(url + "/authorizations", json=target).json()
    assert leader.put(url, json={**target, **grant}, headers=NEW).status_code == 204
    payload = {"ref": "refs/heads/main", "before": "a"*40, "after": access.source.head}
    body = dict(payload, hook_name="push_hooks", repository={"id": 42}, sender={"id": 300})
    event = {"id": 4, "repo": {"id": 42}, "actor": {"id": 300}, "type": "PushEvent",
             "payload": payload, "created_at": datetime.now(UTC).isoformat()}
    profile = {"id": 300}
    monkeypatch.setattr(platform_api, "get", lambda platform, path, token: profile if path == "/user" else [event])

    def send(data, offset=0, corrupt=False):
        stamp = str(int((time()+offset)*1000))
        token = base64.b64encode(hmac.digest(secret, stamp.encode()+b"\n"+secret, "sha256")).decode()
        return anonymous.post(url+"/hooks/1", json=data, headers={"X-Gitee-Event": "Push Hook",
            "X-Gitee-Token": token + ("x" if corrupt else ""), "X-Gitee-Timestamp": stamp})

    assert send(body, corrupt=True).status_code == send(body, offset=-400).status_code == 403
    assert send(dict(body, after="b"*40)).status_code == 403
    assert send(dict(body, sender={"id": 301})).status_code == 403
    assert send(body).status_code == send(body).status_code == 204
    profile["id"] = 301
    event["id"] = 5
    assert send(body).status_code == 204
    assert leader.get(url).json()["binding"]["pushes"] == {"verified": 1, "unknown": 1}
