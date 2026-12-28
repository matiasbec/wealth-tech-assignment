import json
from pathlib import Path
from statistics import stdev

import pytest
from scripts.luna_samples import deviations, load_samples
from scripts.seed import DATA


def test_offline_samples_match_all_ten_rounds() -> None:
    queries = set(json.loads(DATA.with_name("luna_expansions.json").read_bytes()))
    rounds, usage = load_samples(DATA.with_name("luna_samples.jsonl"), queries)
    assert usage["requests"] == 300
    assert len(rounds) == 10
    assert all(set(batch) == queries for batch in rounds)


def test_errors_and_empty_results_keep_the_original_query(tmp_path: Path) -> None:
    path = tmp_path / "capture.jsonl"
    rows = [
        json.dumps(
            {
                "run": i,
                "query": "pay",
                "latency_ms": 100 * i,
                **(
                    {"error": "TimeoutError"}
                    if i == 1
                    else {
                        "phrases": [] if i == 2 else ["PAY", "pay   slip", "Pay Slip"],
                        "input_tokens": 5,
                        "output_tokens": 3,
                        "cached_tokens": 1,
                    }
                ),
            }
        )
        for i in range(1, 11)
    ]
    path.write_text("\n".join(rows), encoding="utf-8")
    rounds, usage = load_samples(path, {"pay"})
    assert [batch["pay"] for batch in rounds[:3]] == [[], [], ["pay slip"]]
    assert usage == {
        "requests": 10,
        "errors": {"TimeoutError": 1},
        "empty_responses": 1,
        "local_fallbacks": 2,
        "p50_ms": 550,
        "p95_ms": 1000,
        "input_tokens": 45,
        "output_tokens": 27,
        "cached_tokens": 9,
    }
    for invalid in [rows[:-1], rows + [rows[0]]]:
        path.write_text("\n".join(invalid), encoding="utf-8")
        with pytest.raises(ValueError):
            load_samples(path, {"pay"})


def test_dispersion_uses_round_means_and_preserves_missing_metrics() -> None:
    scores = [0.25, 0.5, 0.75]
    assert deviations(
        [{"ndcg_at_5": x, "expected_hit_at_10": None} for x in scores]
    ) == {
        "ndcg_at_5_sd": stdev(scores),
        "expected_hit_at_10_sd": None,
    }
