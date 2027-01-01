"""复算失败分母、实际批次与整次墙钟耗时。"""
from decimal import Decimal

import pytest

from replay import Batch, summarize


def sample() -> list[Batch]:
    return [Batch(pair=1, workers=w, run=w, request=str(w)*10, version=w, draft="a"*64,
                  config=str(w)*64, batch=b, payload=str(b)*64, checked=ids, verdict="AGREE",
                  attempt=b, state="SETTLED", input_tokens=50, output_tokens=10,
                  call_ms=40, wall_ms=Decimal(100 if w == 1 else 60))
            for w in (1, 2) for b, ids in enumerate(("F1 N1", "A1 A2"), 1)]


def test_paired_times_and_failures():
    data = sample()
    data[-1] = data[-1].model_copy(update={"state": "UNKNOWN", "verdict": "FAILED",
                                           "checked": "", "input_tokens": None, "output_tokens": None})
    rows = summarize(data, expected_pairs=1)
    assert rows[1]["wall_ms"] == 100 and rows[1]["call_ms"] == 80
    assert rows[1]["estimated_known_cny"] == Decimal("0.000360")
    assert rows[2]["unknown"] == rows[2]["failed_batches"] == rows[2]["failed_runs"] == 1
    assert rows[2]["batches"] == rows[2]["checked"] == 2
    assert rows[2]["estimated_known_cny"] == Decimal("0.000180")


@pytest.mark.parametrize("change", [{"draft": "b"*64}, {"payload": "c"*64}, {"checked": "F1 N1"},
                                    {"attempt": 1}, {"batch": 1}, {"run": 1}, {"wall_ms": 10},
                                    {"input_tokens": None}, {"state": "UNKNOWN"}])
def test_reject_inconsistent_pairs(change):
    data = sample()
    data[-1] = data[-1].model_copy(update=change)
    with pytest.raises(ValueError):
        summarize(data, expected_pairs=1)


def test_missing_pair_or_batch():
    with pytest.raises(ValueError):
        summarize(sample(), expected_pairs=2)
    with pytest.raises(ValueError):
        summarize(sample()[:-1], expected_pairs=1)
