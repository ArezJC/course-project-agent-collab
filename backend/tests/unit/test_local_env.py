"""所有写入和密钥输入均使用临时目录及虚构值，不访问工作树的密钥。"""
import getpass
import os
import os
import stat
import sys
import warnings
from unittest.mock import Mock

import pytest

import local
from app.core import local_env
from app.integrations.llm import provider


@pytest.fixture
def path(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    monkeypatch.setattr(local_env, "ENV_FILE", path)
    monkeypatch.setattr(os, "environ", os.environ.copy())
    for name in local_env.OPTIONS:
        monkeypatch.delenv(name, raising=False)
    return path


def write(path, content):
    path.touch(mode=0o600)
    path.write_text(content, encoding="utf-8")


def command(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["local.py", *args])
    local.main()


@pytest.mark.parametrize("existing", [True, False])
def test_set_and_status(path, existing, monkeypatch, capsys):
    if existing:
        write(path, "# local\nDEEPSEEK_API_KEY=\nCPAC_MODEL_PROJECT_TOKENS=3500\n")
    monkeypatch.setattr(getpass, "getpass", lambda prompt: "mock-only-value")
    command(monkeypatch, "set-key")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert local_env.load(path, deepseek=True)[local_env.KEY] == "mock-only-value"
    backups = list(path.parent.glob(".env.bak.*"))
    assert len(backups) == int(existing)
    if existing:
        assert stat.S_IMODE(backups[0].stat().st_mode) == 0o600
        assert "mock-only-value" not in backups[0].read_text()
        assert local_env.load(path)["CPAC_MODEL_PROJECT_TOKENS"] == "3500"
    assert not list(path.parent.glob(".env.tmp.*"))
    command(monkeypatch, "key-status")
    with pytest.raises(SystemExit):
        command(monkeypatch, "set-key")
    out, err = capsys.readouterr()
    assert "密钥已保存" in out and "未覆盖" in err
    assert "mock-only-value" not in out + err
    assert local_env.KEY not in os.environ


def test_no_plaintext_fallback(path, monkeypatch):
    def unsupported(prompt):
        warnings.warn("unsupported", getpass.GetPassWarning)
    monkeypatch.setattr(getpass, "getpass", unsupported)
    with pytest.raises(ValueError, match="交互终端"):
        local_env.set_key(path)
    assert not path.exists()


def test_optional_file_env_priority_and_no_shell(path, monkeypatch):
    assert local_env.load(path) == {}
    with pytest.raises(ValueError, match="缺少"):
        local_env.load(path, deepseek=True)
    write(path, 'DEEPSEEK_API_KEY="mock-only-value"\nCPAC_MODEL_MODE=SAMPLE\n')
    monkeypatch.setenv(local_env.KEY, "process-override")
    assert local_env.load(path)[local_env.KEY] == "process-override"
    assert local_env.load(path, deepseek=True)["CPAC_MODEL_MODE"] == "REAL"
    assert local_env.parse("DEEPSEEK_API_KEY=$(id)")[local_env.KEY] == "$(id)"


@pytest.mark.parametrize("content", ["OTHER=mock-only-value", "mock-only-value",
                                     "DEEPSEEK_API_KEY=mock-only-value\nDEEPSEEK_API_KEY="])
def test_malformed_file_does_not_echo_input(path, content, monkeypatch, capsys):
    write(path, content)
    with pytest.raises(SystemExit):
        command(monkeypatch, "key-status")
    assert "mock-only-value" not in "".join(capsys.readouterr())


@pytest.mark.parametrize("kind", ["mode", "link", "hardlink", "fifo"])
def test_reject_unsafe_file(path, kind):
    target = path.parent / "other"
    write(target, "DEEPSEEK_API_KEY=mock-only-value")
    if kind == "link":
        path.symlink_to(target)
    elif kind == "hardlink":
        path.hardlink_to(target)
    elif kind == "fifo":
        os.mkfifo(path, mode=0o600)
    else:
        write(path, "")
        path.chmod(0o644)
    with pytest.raises(ValueError):
        local_env.load(path)


def test_check_skips_file_and_strips_key(path, monkeypatch):
    write(path, "invalid")
    monkeypatch.setenv(local_env.KEY, "mock-only-value")
    monkeypatch.setenv("CPAC_MODEL_MODE", "REAL")
    monkeypatch.setattr(local, "create_db", lambda test: "isolated")
    monkeypatch.setattr(local, "docker", Mock())
    monkeypatch.setattr(local, "prepare", Mock())

    def check(*args, **kwargs):
        assert local_env.KEY not in os.environ
        assert provider.Provider.load() is None

    monkeypatch.setattr(local.subprocess, "run", check)
    command(monkeypatch, "check")


@pytest.mark.parametrize("args,enabled", [(("api",), False), (("api", "--deepseek"), True),
                                          (("demo", "--deepseek"), True)])
def test_only_app_receives_key(path, args, enabled, monkeypatch):
    write(path, "DEEPSEEK_API_KEY=mock-only-value\nCPAC_MODEL_MODE=SAMPLE\n")
    monkeypatch.setattr(local, "DIST", path.parent)
    (path.parent / "index.html").touch()

    def isolated(*args):
        assert local_env.KEY not in os.environ
        return "isolated"

    def app():
        cfg = provider.Provider.load()
        if enabled:
            assert cfg.secret == "mock-only-value"
        else:
            assert cfg is None
        return Mock()

    monkeypatch.setattr(local, "create_db", isolated)
    monkeypatch.setattr(local, "docker", isolated)
    monkeypatch.setattr(local, "prepare", isolated)
    monkeypatch.setattr(local, "create_app", app)
    monkeypatch.setattr(local.uvicorn, "run", Mock())
    command(monkeypatch, *args)
    assert local_env.KEY not in os.environ
    local.uvicorn.run.assert_called_once()


def test_delivery_scope_is_separate(path, monkeypatch):
    monkeypatch.setenv("CPAC_MODEL_MODE", "REAL")
    monkeypatch.setenv(local_env.KEY, "mock-only-value")
    versions = set()
    for scope in ("FICTIONAL_SRS", "FICTIONAL_SRS_PLAN", "FICTIONAL_DELIVERY", "FICTIONAL_SUPERVISION"):
        monkeypatch.setenv("CPAC_MODEL_SCOPE", scope)
        cfg = provider.Provider.load()
        assert cfg.delivery_enabled == (scope == "FICTIONAL_DELIVERY")
        assert cfg.planning_enabled == (scope == "FICTIONAL_SRS_PLAN")
        assert cfg.supervision_enabled == (scope == "FICTIONAL_SUPERVISION")
        versions.add(cfg.version)
    assert len(versions) == 4


def test_replay_is_opt_in_and_bounded(path, monkeypatch):
    """原有授权不可借并行开关启用其他角色。"""
    monkeypatch.setenv("CPAC_MODEL_MODE", "REAL")
    monkeypatch.setenv(local_env.KEY, os.urandom(16).hex())
    monkeypatch.setenv("CPAC_REPLAY_WORKERS", "2")
    for mode in ("FICTIONAL_SRS", "FICTIONAL_SRS_PLAN", "FICTIONAL_DELIVERY", "FICTIONAL_SUPERVISION"):
        monkeypatch.setenv("CPAC_MODEL_SCOPE", mode)
        cfg = provider.Provider.load()
        assert cfg.requirements_enabled == mode.startswith("FICTIONAL_SRS")
        assert cfg.review_parallelism == 1 and cfg.review_batch_size == 4
        assert not (cfg.delivery_enabled and cfg.supervision_enabled)
    monkeypatch.setenv("CPAC_MODEL_SCOPE", "FICTIONAL_REPLAY")
    versions = set()
    for count in ("1", "2"):
        monkeypatch.setenv("CPAC_REPLAY_WORKERS", count)
        cfg = provider.Provider.load()
        assert cfg.requirements_enabled and cfg.planning_enabled and cfg.delivery_enabled and cfg.supervision_enabled
        assert cfg.review_parallelism == int(count) and cfg.review_batch_size == 2
        assert cfg.projects == (1,) and cfg.max_calls == 4
        versions.add(cfg.version)
    assert len(versions) == 2
    monkeypatch.setenv("CPAC_REPLAY_WORKERS", "3")
    with pytest.raises(ValueError):
        provider.Provider.load()
