"""离线复算 8.5 的成对需求复核。只读脱敏批次表，不加载应用或模型配置。"""
import argparse
import csv
import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, ValidationError

Digest = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
EXPECTED = {1: "F1 N1", 2: "A1 A2"}


class Batch(BaseModel):
    """本次实验每轮两批，每批一次尝试。失败批必须原位保留。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    pair: PositiveInt
    workers: int = Field(ge=1, le=2)
    run: PositiveInt
    request: str = Field(pattern="^[0-9a-f]{10}$")
    version: PositiveInt
    draft: Digest
    config: Digest
    batch: int = Field(ge=1, le=2)
    payload: Digest
    checked: str
    verdict: Literal["AGREE", "REVISE", "ESCALATE", "FAILED"]
    attempt: int = Field(ge=1, le=2)
    state: Literal["SETTLED", "UNKNOWN", "RELEASED"]
    input_tokens: int | None = Field(ge=0)
    output_tokens: int | None = Field(ge=0)
    call_ms: int = Field(ge=0)
    wall_ms: Decimal = Field(gt=0, allow_inf_nan=False)


def read(path: Path) -> list[Batch]:
    """拒绝多余列或不完整的记录，错误信息不回显材料。"""
    result = []
    with path.open(encoding="utf-8", newline="") as stream:
        rows = csv.DictReader(stream)
        if rows.fieldnames != list(Batch.model_fields):
            raise ValueError("批次表头不匹配")
        for row in rows:
            try:
                result.append(Batch.model_validate({k: None if k in ("input_tokens", "output_tokens")
                                                    and v == "" else v for k, v in row.items()}))
            except ValidationError:
                raise ValueError(f"第 {rows.line_num} 行批次记录无效") from None
    return result


def summarize(rows: list[Batch], *, expected_pairs: int = 4) -> dict:
    """校验配对、覆盖和计量，按运行统计墙钟时间，按每次尝试累计费用。"""
    groups = defaultdict(list)
    for row in rows:
        if row.state == "SETTLED":
            if row.input_tokens is None or row.output_tokens is None:
                raise ValueError("结算缺少用量")
        elif row.input_tokens is not None or row.output_tokens is not None or row.verdict != "FAILED":
            raise ValueError("未知或释放的尝试不能冒充已结算结果")
        if row.verdict != "FAILED" and row.checked != EXPECTED[row.batch]:
            raise ValueError("有效意见与必查编号不一致")
        groups[row.pair, row.workers].append(row)
    pairs = {r.pair for r in rows}
    if (expected_pairs < 1 or len(pairs) != expected_pairs or max(pairs) != expected_pairs
            or len(groups) != 2 * expected_pairs):
        raise ValueError("缺少配对")
    if len({r.run for r in rows}) != len(groups) or len({r.version for r in rows}) != len(groups):
        raise ValueError("重复使用运行或候选版本")
    for pair in pairs:
        signatures = []
        for workers in (1, 2):
            group = sorted(groups[pair, workers], key=lambda r: r.batch)
            if ([r.batch for r in group] != [1, 2] or {r.attempt for r in group} != {1, 2}
                    or len({(r.run, r.version, r.request, r.draft, r.wall_ms) for r in group}) != 1
                    or group[0].payload == group[1].payload):
                raise ValueError("批次缺失、重复或混用运行")
            signatures.append([(r.draft, r.payload) for r in group])
        if signatures[0] != signatures[1]:
            raise ValueError("配对稿件或发送摘要不一致")
    result = {}
    for workers in (1, 2):
        subset = [r for r in rows if r.workers == workers]
        if len({r.config for r in subset}) != 1:
            raise ValueError("组内配置发生变化")
        times = [r.wall_ms for r in subset if r.batch == 1]
        failed = [r for r in subset if r.verdict == "FAILED"]
        inputs = sum(r.input_tokens or 0 for r in subset)
        outputs = sum(r.output_tokens or 0 for r in subset)
        result[workers] = {
            "runs": len(times), "failed_runs": len({r.run for r in failed}),
            "batches": len(subset), "failed_batches": len(failed),
            "checked": 2 * (len(subset) - len(failed)),
            "wall_ms": sum(times), "median_ms": median(times),
            "call_ms": sum(r.call_ms for r in subset),
            "unknown": sum(r.state == "UNKNOWN" for r in subset),
            "known_input": inputs, "known_output": outputs,
            "estimated_known_cny": Decimal(2 * inputs + 8 * outputs) / 1_000_000,
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--pairs", default=4, type=int, help="预先约定的配对数量")
    args = parser.parse_args()
    try:
        print(json.dumps(summarize(read(args.csv), expected_pairs=args.pairs), default=str, indent=2))
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))
