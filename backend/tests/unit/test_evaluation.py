"""用合成观测验证单表核验、计量复算及旧实验包兼容性。"""
import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

import evaluation as ev


def experiment():
    data = ev.template()
    data.update(model="fixture", sampling="fixture", prompt_version="v1", extra_budget=6000,
                rates=["2", "8"])
    for p in data["pairs"]:
        def call(name):
            return {"run_id": p["sample_id"]+name, "elapsed_ms": 40, "first_ms": 5, "reserved": 3000,
                    "usage": [1200, 300], "status": "OK", "output": "合成样本"}
        p.update(draft=call("0"), B=[call("1"), call("2")], C=[call("3"), call("4")])
    data["pairs"][0]["C"][1].update(status="TIMEOUT", usage=None, output=None)
    return data


def test_cli_blind_report(tmp_path):
    folder = tmp_path/"synthetic"

    def command(action):
        subprocess.run([sys.executable, str(Path(ev.__file__)), action, str(folder)], check=True)

    command("init")
    assert len(json.loads((folder/"inputs.json").read_text())) == 6
    (folder/"runs.json").write_text(json.dumps(experiment()))
    command("blind")
    packets = json.loads((folder/"blind.json").read_text())
    assert len(packets) == 53
    assert all(set(v) == {"input", "output"} for v in packets.values())
    reviews = json.loads((folder/"reviews.json").read_text())
    assert len(reviews) == 35 and set(reviews) < set(packets)
    assert all(set(v) == {"draft", "review"} for v in reviews.values())
    score = dict(required=4, missing=1, defects=0, found=0, claims=0, false_claims=0,
                 edits=1, edit_ms=200, note="合成")
    for name in ("left", "right", "decisions"):
        scores = {key: score for key in packets} if name != "decisions" else {}
        ev.save(folder/(name+".json"), {"reviewer": name, "scores": scores})
    command("report")
    report = json.loads((folder/"report.json").read_text())
    assert len(report["details"]) == 54 and len(report["differences"]) == 54
    assert report["physical"]["attempts"] == 90
    assert report["physical"]["tokens"] == 89*1500
    assert report["physical"]["unknown"] == 1
    assert report["physical"]["reserved_unknown"] == 3000
    assert Decimal(report["physical"]["known_yuan"]) == Decimal("0.0048")*89
    c = report["groups"]["booking/requirements/C"]
    assert c["availability"] == [2, 3] and c["missing"] == [2, 8]
    assert report["differences"]["booking/requirements/1/C-B"]["yuan"] is None
    assert Decimal(report["differences"]["booking/requirements/1/B-A"]["yuan"]) == Decimal("0.0096")
    assert c["discovery"] is None and c["false"] is None
    assert report["differences"]["booking/requirements/1/C-B"]["missing"] is None


def test_reject_unpaired_or_over_budget():
    data = experiment()
    for field, value in (("extra_budget", 5999), ("pairs", data["pairs"][:-1])):
        with pytest.raises(ValueError):
            ev.results(ev.Protocol.model_validate_json(json.dumps({**data, field: value})))
    data["pairs"][1]["draft"] = data["pairs"][0]["draft"]
    with pytest.raises(ValueError, match="重复引用"):
        ev.results(ev.Protocol.model_validate_json(json.dumps(data)))


def test_unresolved_disagreement():
    p = ev.Protocol.model_validate_json(json.dumps(experiment()))
    mapping, _ = ev.blind(p)
    score = ev.Score(required=2, missing=0, defects=1, found=0, claims=0, false_claims=0,
                     edits=0, edit_ms=0, note="样例")
    left = ev.Sheet(reviewer="甲", scores=dict.fromkeys(mapping, score))
    right = ev.Sheet(reviewer="乙", scores=left.scores.copy())
    alias = next(iter(mapping))
    right.scores[alias] = score.model_copy(update={"missing": 1})
    with pytest.raises(ValueError, match="分歧"):
        ev.summarize(p, mapping, left, right, {})
    assert ev.summarize(p, mapping, left, right, {alias: score})["disagreements"] == 1



def test_single_sheet_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """一份核验表即可复算，超时保留在分母中且不产生质量结论。"""
    folder = tmp_path / "study"

    def run(action: str) -> None:
        monkeypatch.setattr(sys, "argv", ["evaluation.py", action, str(folder)])
        ev.main()

    run("init")
    runs = folder / "runs.json"
    runs.write_text(json.dumps(experiment()))
    run("prepare")
    checks = folder / "checks.json"
    data = json.loads(checks.read_text())
    assert len(data["scores"]) == 53
    assert "booking/requirements/1/C" not in data["scores"]
    assert data["scores"]["booking/requirements/1/A"]["claims"] == 0
    with pytest.raises(ev.ValidationError):
        run("report")
    data["reviewer"] = "核验人"
    for key, row in data["scores"].items():
        row.update(required=4, missing=1, defects=1, edits=1, edit_ms=200, note="条目 1 遗漏")
        if not key.endswith("/A"):
            row.update(found=1, claims=2, false_claims=1)
    checks.write_text(json.dumps(data))
    raw = runs.read_bytes()
    runs.write_bytes(raw + b" ")
    with pytest.raises(ValueError, match="原始记录"):
        run("report")
    assert not (folder / "report.json").exists()
    runs.write_bytes(raw)
    run("report")
    report = json.loads((folder / "report.json").read_text())
    assert report["disagreements"] is None
    assert len(report["details"]) == 54 and report["physical"]["attempts"] == 90
    assert report["details"]["booking/requirements/1/C"]["quality"] is None
    assert report["groups"]["booking/requirements/C"]["availability"] == [2, 3]
    assert report["groups"]["booking/requirements/C"]["false"] == [2, 4]
    assert report["groups"]["booking/requirements/A"]["false"] is None
    assert not (folder / "private.json").exists()


def test_single_sheet_rejects_inconsistent_scores() -> None:
    """拒绝漏填、质量计数越界和同一原稿采用不同基准。"""
    protocol = ev.Protocol.model_validate_json(json.dumps(experiment()))
    keys = ev.prepare(protocol, "fixture")["scores"]
    mapping = {key: key for key in keys}
    score = ev.Score(required=2, missing=0, defects=1, found=0, claims=0,
                     false_claims=0, edits=0, edit_ms=0, note="核验样例")
    sheet = ev.Sheet(reviewer="甲", scores=dict.fromkeys(keys, score))
    key = "booking/requirements/1/B"
    del sheet.scores[key]
    with pytest.raises(ValueError, match="覆盖"):
        ev.summarize(protocol, mapping, sheet)
    for field, value, message in (("required", 3, "清单"), ("missing", 3, "分母")):
        sheet.scores[key] = score.model_copy(update={field: value})
        with pytest.raises(ValueError, match=message):
            ev.summarize(protocol, mapping, sheet)
    with pytest.raises(ev.ValidationError):
        ev.Score.model_validate({**score.model_dump(), "note": " "})
