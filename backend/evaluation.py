"""离线 A/B/C 配对实验。按统一标准核验脱敏记录，使用一份人工核验表复算。"""
import argparse
import hashlib
import json
import secrets
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt, ValidationError

CASES = {
    "booking": (
        "学生预约设备，按半小时时段提交，成功后可查本人记录。两人同时预约同一时段时怎么办？",
        "同设备同一时段只允许一条成功记录，另一人收到冲突提示。已有查询接口，拟直接并行开发写入和界面，尚无并发测试任务。"),
    "market": (
        "卖家可发布商品和修改描述，买家确认购买后生成订单。多人同时下单时如何防止重复成交？",
        "每件商品只可成交一次。保留已有描述编辑模块。计划先完成购买页再定义订单状态，未安排重复提交和竞买验证。"),
    "grades": (
        "学生查本人已发布成绩。教师可更正分数，按课程导出。哪些教师可以更正，如何追踪改动？",
        "仅任课教师可以更正并留痕。学生查询已完成。拟由前端隐藏其他课程按钮，缺少后端鉴权及越权测试。"),
}
TASKS = {"requirements": "输出需求、待澄清问题和可验证条件，保留明确规则。",
         "planning": "输出任务、交付物、依赖与测试映射，复用已有成果。"}
GROUPS = "ABC"


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True, str_min_length=1)


class Attempt(Record):
    run_id: str
    elapsed_ms: NonNegativeInt
    first_ms: NonNegativeInt | None
    reserved: PositiveInt
    usage: tuple[int, int] | None
    status: Literal["OK", "FAILED", "TIMEOUT", "TRUNCATED", "UNSENT"]
    output: str | None


class Pair(Record):
    sample_id: str
    draft: Attempt
    B: list[Attempt]
    C: list[Attempt]
    intervention: str | None


class Protocol(Record):
    model: str
    prompt_version: str
    sampling: str
    extra_budget: PositiveInt
    rates: tuple[str, str] | None
    pairs: list[Pair]


class Score(Record):
    required: PositiveInt
    missing: NonNegativeInt
    defects: NonNegativeInt
    found: NonNegativeInt
    claims: NonNegativeInt
    false_claims: NonNegativeInt
    edits: NonNegativeInt
    edit_ms: NonNegativeInt
    note: str


class Sheet(Record):
    reviewer: str
    scores: dict[str, Score]


class CheckSheet(Sheet):
    """核验表绑定准备时的原始运行记录。"""

    sha256: str


def prepare(protocol: Protocol, digest: str) -> dict:
    """生成待填核验表，失败记录保留在运行明细中。"""
    scores = {}
    for key, calls in results(protocol).items():
        if calls[-1].status == "OK":
            row = dict.fromkeys(Score.model_fields)
            if key.endswith("/A"):
                row.update(found=0, claims=0, false_claims=0)
            scores[key] = row
    return {"sha256": digest, "reviewer": None, "scores": scores}


def template() -> dict:
    """共享原稿只能填一次，B、C 分别记录独立复核和主责修订。"""
    return {"model": None, "prompt_version": None, "sampling": None,
            "extra_budget": None, "rates": None,
            "pairs": [{"sample_id": f"{case}/{task}/{i}", "draft": None,
                       "B": [], "C": [], "intervention": None}
                      for case in CASES for task in TASKS for i in range(1, 4)]}


def inputs() -> dict:
    return {f"{case}/{task}": text + TASKS[task] for case, texts in CASES.items()
            for task, text in zip(TASKS, texts, strict=True)}


def require(ok: bool, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def results(protocol: Protocol) -> dict[str, list[Attempt]]:
    """一次复核、一次修订。失败后停止，已安排的组仍进入可用率分母。"""
    seen = set()
    records = {}
    expected = {p["sample_id"] for p in template()["pairs"]}
    for pair in protocol.pairs:
        require(pair.sample_id in expected, "重复或未知样本")
        expected.remove(pair.sample_id)
        for a in [pair.draft, *pair.B, *pair.C]:
            require(a.run_id not in seen, "重复引用尝试")
            seen.add(a.run_id)
            require(a.first_ms is None or a.first_ms <= a.elapsed_ms, "首段时间错误")
            require(a.status != "OK" or bool(a.output), "成功须有结果")
            require(a.status != "UNSENT" or a.usage == (0, 0), "未发出须记录零用量")
            require(a.usage is None or min(a.usage) >= 0, "用量不能为负")
        for group, calls in (("A", []), ("B", pair.B), ("C", pair.C)):
            if group != "A":
                count = 0 if pair.draft.status != "OK" else 2 if calls and calls[0].status == "OK" else 1
                require(len(calls) == count, "复核或修订记录不完整")
                require(sum(max(a.reserved, sum(a.usage or ())) for a in calls)
                        <= protocol.extra_budget, "超过统一追加预算")
            records[pair.sample_id+"/"+group] = [pair.draft, *calls]
    require(not expected, "缺少配对样本")
    return records


def blind(protocol: Protocol) -> tuple[dict, dict]:
    """随机别名与排序。交给评审的材料仅含输入和最终输出。"""
    records = results(protocol)
    order = [key for key, calls in records.items() if calls[-1].status == "OK"]
    secrets.SystemRandom().shuffle(order)
    mapping = {secrets.token_hex(8): key for key in order}
    prompts = inputs()
    return mapping, {alias: {"input": prompts[key.rsplit("/", 2)[0]], "output": records[key][-1].output}
                     for alias, key in mapping.items()}


def cost(calls: list[Attempt], rates: tuple[str, str] | None) -> dict:
    price = None
    if rates:
        x, y = map(Decimal, rates)
        require(x.is_finite() and y.is_finite() and min(x, y) >= 0, "无效单价")
        price = sum((a.usage[0]*x+a.usage[1]*y for a in calls if a.usage), Decimal(0))/1000000
    return {"attempts": len(calls), "elapsed_ms": sum(a.elapsed_ms for a in calls),
            "first_ms": [a.first_ms for a in calls],
            "tokens": sum(sum(a.usage or ()) for a in calls),
            "unknown": sum(a.usage is None for a in calls),
            "reserved_unknown": sum(a.reserved for a in calls if a.usage is None),
            "known_yuan": None if price is None else str(price)}


def summarize(protocol: Protocol, mapping: dict, left: Sheet, right: Sheet | None = None,
              decisions: dict[str, Score] | None = None) -> dict:
    """新版只需一份核验表，旧实验包仍逐项校验分歧裁定。"""
    records = results(protocol)
    valid = {k for k, calls in records.items() if calls[-1].status == "OK"}
    require(set(mapping.values()) == valid and len(mapping) == len(valid), "核验索引不一致")
    require(left.scores.keys() == mapping.keys(), "核验表必须覆盖全部且仅覆盖有效结果")
    decisions = decisions or {}
    if right is not None:
        require(left.reviewer != right.reviewer and right.scores.keys() == mapping.keys(),
                "旧实验包需两份独立完整评分")
        conflicts = {i for i in mapping if left.scores[i].model_dump(exclude={"note"})
                     != right.scores[i].model_dump(exclude={"note"})}
        require(conflicts == decisions.keys(), "需逐项记录分歧裁定")
    else:
        require(not decisions, "单表核验不接受额外裁定")
    scores = {}
    refs = {}
    for alias, key in mapping.items():
        sample, group = key.rsplit("/", 1)
        rows = [left.scores[alias]]
        if right is not None:
            rows.append(right.scores[alias])
        if alias in decisions:
            rows.append(decisions[alias])
        for s in rows:
            require(s.missing <= s.required and s.found <= s.defects and s.false_claims <= s.claims
                    and s.found <= s.claims-s.false_claims, "质量分子超出分母")
            require(group != "A" or not s.claims, "原稿组没有复核")
        score = decisions.get(alias, left.scores[alias])
        ref = (score.required, score.defects)
        require(refs.setdefault(sample, ref) == ref, "配对参考清单不一致")
        scores[key] = score

    def aggregate(keys: list[str]) -> dict:
        rows = [scores[k] for k in keys if k in scores]

        def ratio(a: str, b: str) -> list[int] | None:
            total = sum(getattr(s, b) for s in rows)
            return [sum(getattr(s, a) for s in rows), total] if total else None

        return {"availability": [len(rows), len(keys)], "missing": ratio("missing", "required"),
                "discovery": None if keys[0].endswith("/A") else ratio("found", "defects"),
                "false": ratio("false_claims", "claims"), "edits": sum(s.edits for s in rows),
                "edit_ms": sum(s.edit_ms for s in rows),
                **cost([a for k in keys for a in records[k]], protocol.rates)}

    details = {k: {"status": calls[-1].status, **cost(calls, protocol.rates),
                   "quality": scores[k].model_dump(exclude={"note"}) if k in scores else None}
               for k, calls in records.items()}
    differences = {}
    for pair in protocol.pairs:
        for a, b in ("BA", "CA", "CB"):
            ka, kb = (pair.sample_id+"/"+i for i in (a, b))
            diff = {field: details[ka][field]-details[kb][field]
                    for field in ("tokens", "elapsed_ms", "unknown", "attempts")}
            comparable = {ka, kb} <= valid
            for field in ("missing", "edits", "edit_ms"):
                diff[field] = (getattr(scores[ka], field)-getattr(scores[kb], field)
                               if comparable else None)
            diff["found"] = (scores[ka].found-scores[kb].found if comparable and b != "A"
                             and scores[ka].defects else None)
            diff["yuan"] = None
            if protocol.rates and not (details[ka]["unknown"] or details[kb]["unknown"]):
                diff["yuan"] = str(Decimal(details[ka]["known_yuan"])-Decimal(details[kb]["known_yuan"]))
            differences[pair.sample_id+"/"+a+"-"+b] = diff
    physical = [a for p in protocol.pairs for a in [p.draft, *p.B, *p.C]]
    return {"physical": cost(physical, protocol.rates), "differences": differences,
            "disagreements": len(decisions) if right is not None else None, "details": details,
            "groups": {prefix+"/"+group: aggregate([k for k in records if k.startswith(prefix+"/")
                                                    and k.endswith("/"+group)])
                       for prefix in inputs() for group in GROUPS}}


def save(path: Path, value: dict) -> None:
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def packet_digest(folder: Path) -> list[str]:
    return [hashlib.sha256((folder/name).read_bytes()).hexdigest()
            for name in ("blind.json", "reviews.json")]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["init", "prepare", "report", "blind"])
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    folder = args.folder
    if args.action == "init":
        folder.mkdir(mode=0o700)
        save(folder/"inputs.json", inputs())
        save(folder/"runs.json", template())
        return
    raw = (folder/"runs.json").read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    protocol = Protocol.model_validate_json(raw)
    require(json.loads((folder/"inputs.json").read_text()) == inputs(), "实验输入已变化")
    checks = folder / "checks.json"
    legacy = folder / "private.json"
    if args.action == "prepare":
        require(not legacy.exists(), "请分开存放新旧实验包")
        save(checks, prepare(protocol, digest))
        return
    if checks.exists():
        require(args.action == "report" and not legacy.exists(), "请分开存放新旧实验包")
        sheet = CheckSheet.model_validate_json(checks.read_bytes())
        require(sheet.sha256 == digest, "核验表生成后原始记录发生变化")
        mapping = {key: key for key in sheet.scores}
        save(folder / "report.json", summarize(protocol, mapping, sheet))
        return
    # 兼容既有实验包，仍按其原始核验规则和摘要复算。
    if args.action == "blind":
        mapping, packets = blind(protocol)
        records = results(protocol)
        reviews = {alias: {"draft": records[key][0].output, "review": records[key][1].output}
                   for alias, key in mapping.items() if not key.endswith("/A")}
        save(folder/"blind.json", packets)
        save(folder/"reviews.json", reviews)
        save(folder/"private.json", {"sha256": digest, "mapping": mapping,
                                     "packets": packet_digest(folder)})
        return
    private = json.loads(legacy.read_text())
    require(digest == private["sha256"] and private["packets"] == packet_digest(folder),
            "盲评后原始记录或评审材料发生变化")
    sheets = [Sheet.model_validate_json((folder/f"{name}.json").read_bytes())
              for name in ("left", "right", "decisions")]
    report = summarize(protocol, private["mapping"], sheets[0], sheets[1], sheets[2].scores)
    save(folder/"report.json", report)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValidationError, ValueError, ArithmeticError, KeyError) as exc:
        raise SystemExit(f"实验资料或目录不符合要求（{type(exc).__name__}），请核对输入与核验记录") from None
