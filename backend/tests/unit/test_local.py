"""启动器单元测试。真实 MySQL 测试由 local.py check 运行。"""
import os
import subprocess
import sys
from unittest.mock import Mock, call

import pytest

import local

CID = "a" * 64


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch):
    # 同一轮 pytest 的业务测试仍需原来的测试库和凭据。
    monkeypatch.setattr(os, "environ", os.environ.copy())
    monkeypatch.setattr(sys, "argv", ["local.py", "check"])


@pytest.mark.parametrize("test", [True, False])
def test_create_mysql(monkeypatch, test):
    monkeypatch.setenv("DOCKER_HOST", "tcp://remote.invalid:2375")
    monkeypatch.setenv("DOCKER_CONTEXT", "remote")
    output = Mock(return_value=CID + "\n")
    monkeypatch.setattr(subprocess, "check_output", output)
    assert local.create_db(test) == CID
    command = output.call_args.args[0]
    env = output.call_args.kwargs["env"]
    assert command[:5] == ["docker", "--host", "unix:///var/run/docker.sock", "create", "--pull=never"]
    assert "DOCKER_HOST" not in env and "DOCKER_CONTEXT" not in env
    assert command[command.index("-p") + 1] == "127.0.0.1::3306"
    assert command[command.index("--tmpfs") + 1] == "/var/lib/mysql:rw,size=768m"
    assert command[-1] == "docker.io/library/mysql:8.4"
    assert env["MYSQL_DATABASE"].startswith("cpac_demo_")
    assert env["MYSQL_DATABASE"].endswith("_test") == test
    assert env["APP_ENV"] == ("test" if test else "development")
    for key in ("MYSQL_PASSWORD", "MYSQL_ROOT_PASSWORD"):
        assert key in command and env[key] not in " ".join(command)


def test_check_uses_own_container(monkeypatch):
    docker = Mock(side_effect=[CID, CID, ""])
    monkeypatch.setattr(local, "docker", docker)
    prepare = Mock()
    monkeypatch.setattr(local, "prepare", prepare)
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)
    local.main()
    prepare.assert_called_once_with(CID)
    assert run.call_args.args[0][1:3] == ["-m", "pytest"]
    assert docker.call_args_list[1:] == [
        call("start", CID), call("rm", "--force", "--volumes", CID)
    ]


def test_failed_start_still_cleans_up(monkeypatch):
    docker = Mock(side_effect=[CID, SystemExit("start failed"), ""])
    monkeypatch.setattr(local, "docker", docker)
    with pytest.raises(SystemExit, match="start failed"):
        local.main()
    docker.assert_called_with("rm", "--force", "--volumes", CID)


def test_invalid_id_never_removes_by_name(monkeypatch):
    docker = Mock(return_value="another-container")
    monkeypatch.setattr(local, "docker", docker)
    with pytest.raises(RuntimeError, match="容器 ID"):
        local.main()
    assert docker.call_count == 1


def test_reject_non_loopback_port(monkeypatch):
    docker = Mock(side_effect=[CID, CID, "0.0.0.0:3306", ""])
    monkeypatch.setattr(local, "docker", docker)
    with pytest.raises(RuntimeError, match="端口映射"):
        local.main()
    docker.assert_called_with("rm", "--force", "--volumes", CID)
