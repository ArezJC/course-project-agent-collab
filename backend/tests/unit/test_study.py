"""使用注入响应验证论文实验隔离、记录和额度边界。"""
import json
from dataclasses import replace
from pathlib import Path

import pytest

import evaluation as ev
import study
import study_audit
import study_review
import study_resume
from app.integrations.llm.provider import Provider, Reply

CFG = Provider("https://example.invalid", "fixture", "CN", (), (100000, 100000), "")
PLAN = {"architecture": "分层", "interface": "写入", "contract_ref": "api-v1", "tasks": [
    {"id": "T1", "title": "验证", "type": "REPORT", "delivery": "报告", "skills": ["QA"],
     "hours": 3, "assignee_id": None, "due_at": "2027-01-03", "dependencies": [],
     "checks": [{"id": "T1-C1", "item_id": "A1", "text": "验证方法", "contribution": "回归"}]}]}


def fixture(cfg: Provider, body: bytes, timeout: float) -> Reply:
    messages = json.loads(body)["messages"]
    prompt, data = (m["content"] for m in messages)
    assert "D6" not in data and "核验人" not in data
    if "checked_ids" in prompt:
        value = {"checked_ids": ["A1"], "verdict": "AGREE", "summary": prompt[:70]}
        if "findings" in prompt:
            value.update(checked_ids=list(study.workflow.SCHEMA), findings=[])
    else:
        value = PLAN if "architecture" in prompt else dict.fromkeys(study.workflow.SCHEMA, "测试")
    return Reply(json.dumps(value), (100, 50))


def test_complete_schedule(tmp_path: Path) -> None:
    folder = tmp_path / "study"
    runner = study.Experiment(folder, CFG, fixture)
    runner.run()
    assert runner.sent == 90 and runner.spent == 13500
    runs = ev.Protocol.model_validate_json((folder / "runs.json").read_bytes())
    assert len(ev.prepare(runs, "digest")["scores"]) == 54
    requests = [json.loads(f.read_bytes()) for f in sorted(folder.glob("*-request.json"))]
    for i in range(0, 90, 5):
        a, b, rb, c, rc = requests[i:i+5]
        assert a["group"] == "A" and {b["group"], c["group"]} == {"B", "C"}
        assert b["input_sha256"] == c["input_sha256"]
        assert b["role"] != c["role"] and b["prompt_sha256"] != c["prompt_sha256"]
        assert rb["role"] == rc["role"] == a["role"]
        assert rb["prompt_sha256"] == rc["prompt_sha256"] == a["prompt_sha256"]
        assert a["role"] == next(row["role"] for row in (b, c) if row["group"] == "B")
    with pytest.raises(FileExistsError):
        runner.run()


@pytest.mark.parametrize("reply", [Reply(error="PROVIDER_TIMEOUT"), Reply(error="NOT_SENT"),
                                    Reply("{}", (99999, 1)), Reply("{}", None)])
def test_stop_on_transport_or_metering_error(tmp_path: Path, reply: Reply) -> None:
    runner = study.Experiment(tmp_path / "stop", CFG, lambda *_: reply)
    with pytest.raises(RuntimeError):
        runner.run()
    assert runner.sent == 1
    assert (runner.folder / "01-result.json").exists()
    assert not (runner.folder / "runs.json").exists()


def test_limits_and_output_filter(tmp_path: Path) -> None:
    for index, limits in enumerate(((0, 100000), (100000, 0))):
        runner = study.Experiment(tmp_path / str(index), replace(CFG, limits=limits), fixture)
        with pytest.raises(ValueError, match="上限"):
            runner.run()
        assert runner.sent == 0
    payload = json.dumps(dict.fromkeys(study.workflow.SCHEMA, "密码=测试占位"))
    runner = study.Experiment(tmp_path, CFG, lambda *_: Reply(payload, (100, 30)))
    calls, draft = runner.branch("booking/requirements/1", "A")
    assert draft is None and calls[0].status == "FAILED" and calls[0].output is None
    assert "占位" not in (tmp_path / "01-result.json").read_text()


def test_invalid_opinion_stops_only_its_branch(tmp_path: Path) -> None:
    runner = study.Experiment(tmp_path, CFG, fixture)
    _, draft = runner.branch("booking/planning/1", "A")
    runner.transport = lambda *_: Reply(
        '{"checked_ids":["A2"],"verdict":"AGREE","summary":"合成"}', (100, 50))
    calls, final = runner.branch("booking/planning/1", "C", draft)
    assert len(calls) == 1 and calls[0].status == "FAILED" and final is None
    assert runner.sent == 2


def test_offline_audit_and_tampering(tmp_path: Path) -> None:
    folder = tmp_path / "study"
    study.Experiment(folder, CFG, fixture).run()
    report = study_audit.audit(folder)
    assert report["physical"]["attempts"] == 90
    assert report["finished_pairs"] == 18 and report["groups"]["B"]["valid"] == 18
    request = folder / "02-request.json"
    data = json.loads(request.read_bytes())
    data["input_sha256"] = "wrong"
    request.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="请求"):
        study_audit.audit(folder)


def test_partial_audit(tmp_path: Path) -> None:
    folder = tmp_path / "partial"
    runner = study.Experiment(folder, CFG, fixture)
    with pytest.raises(RuntimeError):
        def interrupted(cfg, body, timeout):
            return Reply(error="PROVIDER_TIMEOUT") if runner.sent == 6 else fixture(cfg, body, timeout)

        runner.transport = interrupted
        runner.run()
    report = study_audit.audit(folder)
    assert report["physical"]["unknown"] == 1 and report["finished_pairs"] == 2
    assert "groups" not in report


def test_review_page(tmp_path: Path) -> None:
    folder = tmp_path / "study"
    study.Experiment(folder, CFG, fixture).run()
    study_review.main(folder)
    page = (folder / "review-90.html").read_text()
    assert page.count("<article ") == 54 and page.count("第二步") == 36
    assert all(f'href="#r{i}"' in page and f'id="r{i}"' in page for i in range(1, 55))
    assert "&lt;script&gt;" in study_review.display({"summary": "<script>"})


def paused_study(tmp_path: Path):
    """构造额度恰好拦截最后一对 B 修订的实验。"""
    # 第 88 次的追加输入较长，用实际预留确定边界。
    full = tmp_path / "full"
    study.Experiment(full, CFG, fixture).run()
    reserved = json.loads((full / "88-request.json").read_bytes())["reserved"]
    limit = 87 * 150 + reserved - 1
    cfg = replace(CFG, limits=(limit, limit))
    folder = tmp_path / "paused"
    runner = study.Experiment(folder, cfg, fixture)
    with pytest.raises(ValueError, match="上限"):
        runner.run()
    assert runner.sent == 87
    grant = {"after": 87, "used": runner.spent, "tokens": 30000,
             "protocol": study.digest((folder / "protocol.json").read_bytes()),
             "prefix": study_audit.prefix_digest(folder, 87)}
    return folder, cfg, grant


def test_resume_at_revision_once(tmp_path: Path) -> None:
    folder, cfg, grant = paused_study(tmp_path)
    sent = []

    def send(config, body, timeout):
        sent.append(study.digest(body))
        return fixture(config, body, timeout)

    report = study_resume.resume(folder, cfg, send, grant)
    assert report["finished_pairs"] == 18 and report["physical"]["attempts"] == 90
    assert report["physical"]["tokens"] == 13500 and report["available"] == 54
    assert study_resume.resume(folder, cfg, send, grant) == report
    assert sent == [json.loads((tmp_path / "full" / f"{i}-request.json").read_bytes())["request_sha256"]
                    for i in (88, 89, 90)]
    assert study_audit.prefix_digest(folder, 87) == grant["prefix"]
    with pytest.raises(ValueError, match="重复追加"):
        study_resume.resume(folder, cfg, send, {**grant, "tokens": 29999})


def test_resume_no_resend_after_interruption(tmp_path: Path) -> None:
    folder, cfg, grant = paused_study(tmp_path)

    def interrupt(*_):
        raise OSError

    with pytest.raises(OSError):
        study_resume.resume(folder, cfg, interrupt, grant)
    assert (folder / "88-request.json").exists()
    with pytest.raises(ValueError, match="未核实"):
        study_resume.resume(folder, cfg, lambda *_: pytest.fail("禁止重发"), grant)


def test_resume_rejects_invalid_grant(tmp_path: Path) -> None:
    folder, cfg, grant = paused_study(tmp_path)
    for change in ({"tokens": 30001}, {"prefix": "invalid"}, {"used": 0}, {"tokens": 1}):
        with pytest.raises(ValueError):
            study_resume.resume(folder, cfg, lambda *_: pytest.fail("禁止外发"), {**grant, **change})
    assert not (folder / "88-request.json").exists()
