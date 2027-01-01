"""不联网。授权证明与 Git 调用均为本机替身。"""
import hashlib
import json
import secrets
from dataclasses import replace
from time import time

import pytest

from app.integrations import gitee, github, platform_api
from app.modules.snapshots.fixture import configure


def test_fail_closed_on_unproven_deploy_key(tmp_path, monkeypatch):
    identity = tmp_path / "fixture"
    identity.touch(mode=0o600)
    public = b"sample public"
    proof = gitee.Grant("sample/course", public, True, True, time()+60)
    current = proof
    remote = gitee.Gitee(proof.repository, identity, lambda key: current)
    monkeypatch.setattr(gitee, "run", lambda *a, **kw: public)
    calls = []

    def read(args, *_):
        calls.append(args)
        assert "git@gitee.com:sample/course.git" in args
        return b"ref: refs/heads/main\tHEAD\n" + b"a"*40 + b"\trefs/heads/main\n"

    monkeypatch.setattr(github, "run", read)
    assert remote.refs() == ("main", {"main": "a"*40})
    for current in (None, replace(proof, public_key=b"other"), replace(proof, read_only=False),
                    replace(proof, expires_at=time()-1), replace(proof, single_repository=False),
                    replace(proof, repository="other/repo")):
        with pytest.raises(github.RemoteError):
            remote.refs()
        with pytest.raises(github.RemoteError):
            remote.fetch(tmp_path, "main", "a"*40, 100)
    assert len(calls) == 1


def test_platform_proof_requires_current_key_and_exclusive_scope(tmp_path, monkeypatch):
    identity, proof, config = [tmp_path / name for name in ("identity", "proof", "fixture")]
    for f in (identity, proof, config):
        f.touch(mode=0o600)
    public = b"sample public"
    grant = dict(repository="sample/course", repository_id=32, key_id=9, read_only=True,
                 single_repository=True, expires_at=time()+80, public_sha256=hashlib.sha256(public).hexdigest())
    settings = dict(project=1, actor=1, platform="GITEE", repository=grant["repository"], repository_id=32,
                    proof=str(proof), reader=secrets.token_hex(20), binding_version=1,
                    hook_secret=secrets.token_hex(32), accounts=[dict(member_id=1, platform_id=7,
                                                                     credential=secrets.token_hex(20))])
    config.write_text(json.dumps(settings))
    proof.write_text(json.dumps(grant))
    source, hook = configure(config, identity)
    repo = {"id": 32, "private": True, "html_url": "https://gitee.com/sample/course"}
    key = {"id": 9, "key": "sample public comment"}
    replies = {"/repos/sample/course": repo, "/repos/sample/course/keys/9": key, "/user": {"id": 7}}
    monkeypatch.setattr(platform_api, "get", lambda platform, path, credential: replies[path])
    assert source.verify(public).read_only and hook.api.member(7) == 1
    replies["/user"] = {"id": 8}
    assert hook.api.member(7) is None and hook.api.member(8) is None
    for field in ("read_only", "single_repository", "expires_at", "repository_id", "public_sha256"):
        proof.write_text(json.dumps({**grant, field: False}))
        with pytest.raises(github.RemoteError):
            source.verify(public)
    proof.write_text(json.dumps(grant))
    key["key"] = "different public"
    with pytest.raises(github.RemoteError):
        source.verify(public)
    config.chmod(0o644)
    with pytest.raises(github.RemoteError):
        configure(config, identity)


@pytest.mark.parametrize("platform", ["GITHUB", "GITEE"])
def test_platform_account_request_is_fixed_and_private(monkeypatch, platform):
    secret = secrets.token_hex(24)
    api = platform_api.PlatformAPI(platform, "sample/course", 2, "", {123: (5, secret)})
    status = 200

    class Connection:
        def __init__(self, host, timeout):
            assert host == ("api.github.com" if platform == "GITHUB" else "gitee.com")
            assert timeout <= 5

        def request(self, method, path, headers):
            assert method == "GET" and path == ("/user" if platform == "GITHUB" else "/api/v5/user")
            assert headers["Authorization"] == "Bearer " + secret

        def getresponse(self):
            self.status = status
            return self

        def read(self, limit):
            return b'{"id":123}'

        def close(self):
            pass

    monkeypatch.setattr(platform_api.http.client, "HTTPSConnection", Connection)
    assert api.member(123) == 5 and secret not in repr(api)
    status = 302
    assert api.member(123) is None
