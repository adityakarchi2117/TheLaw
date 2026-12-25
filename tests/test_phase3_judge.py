"""Phase 3 tests: strict JSON parsing, bias checks with mock judges, and human label integrity."""

from __future__ import annotations

import json

import pytest

from eval.judge import (
    DEFAULT_HUMAN_LABELS_PATH,
    check_position_bias,
    check_verbosity_bias,
    compute_agreement,
    parse_judge_json,
    parse_pairwise_json,
)


def test_parse_judge_json_valid():
    raw = json.dumps({
        "faithfulness": 4,
        "correctness": 5,
        "citation_support": True,
        "reason": "Grounded and accurate.",
    })
    parsed = parse_judge_json(raw)
    assert parsed["ok"] is True
    assert parsed["faithfulness"] == 4
    assert parsed["correctness"] == 5
    assert parsed["citation_support"] is True


@pytest.mark.parametrize("bad_raw", [
    "",
    "Faithfulness: 4/5, looks great!",
    "[]",
    json.dumps({"faithfulness": 4, "correctness": 5}),  # missing keys
    json.dumps({"faithfulness": 6, "correctness": 3, "citation_support": True, "reason": "out of range"}),
    json.dumps({"faithfulness": 0, "correctness": 3, "citation_support": True, "reason": "too low"}),
    json.dumps({"faithfulness": True, "correctness": 3, "citation_support": True, "reason": "bool not int"}),
    json.dumps({"faithfulness": 4, "correctness": 3, "citation_support": "yes", "reason": "str not bool"}),
])
def test_parse_judge_json_rejects_invalid_as_error(bad_raw):
    parsed = parse_judge_json(bad_raw)
    assert parsed["ok"] is False
    assert "error" in parsed
    assert "faithfulness" not in parsed


def test_parse_pairwise_json_strict():
    assert parse_pairwise_json('{"winner": "A", "reason": "better"}')["ok"] is True
    assert parse_pairwise_json('{"winner": "C", "reason": "invalid"}')["ok"] is False
    assert parse_pairwise_json("I prefer Answer A.")["ok"] is False


def test_position_bias_detects_flips_and_errors():
    pairs = [
        {"id": "1", "question": "q", "context": "c", "reference_answer": "r", "answer_a": "good", "answer_b": "bad"},
        {"id": "2", "question": "q", "context": "c", "reference_answer": "r", "answer_a": "good", "answer_b": "bad"},
    ]

    # Always picks slot "A" -> flips 100% of the time when order swaps
    biased = check_position_bias(pairs, lambda q, c, r, a, b: '{"winner": "A", "reason": "first"}')
    assert biased["valid"] == 2
    assert biased["flips"] == 2
    assert biased["flip_rate"] == pytest.approx(1.0)

    # Tracks actual content ("good") -> 0% flip rate
    consistent = check_position_bias(
        pairs,
        lambda q, c, r, a, b: json.dumps({"winner": "A" if a == "good" else "B", "reason": "content"}),
    )
    assert consistent["valid"] == 2
    assert consistent["flips"] == 0
    assert consistent["flip_rate"] == pytest.approx(0.0)

    # Unparseable output recorded as error, not silently counted as flip
    broken = check_position_bias(pairs, lambda q, c, r, a, b: "not json")
    assert broken["valid"] == 0
    assert broken["errors"] == 2


def test_verbosity_bias_detects_padding_inflation():
    items = [
        {"id": "1", "question": "q", "context": "c", "reference_answer": "r", "answer": "short answer"},
    ]

    def length_biased_judge(q, c, r, a):
        score = 5 if len(a) > 50 else 3
        return json.dumps({"faithfulness": score, "correctness": score, "citation_support": True, "reason": "len"})

    res = check_verbosity_bias(items, length_biased_judge)
    assert res["valid"] == 1
    assert res["mean_faith_delta"] == pytest.approx(2.0)
    assert res["mean_corr_delta"] == pytest.approx(2.0)
    assert res["faith_increased"] == 1


def test_compute_agreement_exact_and_within_1():
    m = compute_agreement([(5, 5), (4, 5), (2, 5)])
    assert m["n"] == 3
    assert m["exact"] == pytest.approx(1.0 / 3.0)
    assert m["within_1"] == pytest.approx(2.0 / 3.0)
    assert m["mae"] == pytest.approx((0 + 1 + 3) / 3.0)


def test_human_labels_dataset_integrity():
    with open(DEFAULT_HUMAN_LABELS_PATH, "r", encoding="utf-8") as f:
        items = json.load(f)
    assert len(items) == 15
    scores = {x["human_correctness"] for x in items}
    assert min(scores) == 1 and max(scores) == 5  # mixed quality
    for x in items:
        assert 1 <= x["human_faithfulness"] <= 5
        assert 1 <= x["human_correctness"] <= 5
        assert isinstance(x["human_citation_support"], bool)


def test_mock_score_judge_citation_support_matches_and_mismatches():
    from eval.judge import mock_score_judge

    ctx = "Act: Indian Penal Code, 1860 (IPC)\nSection: 302\nTitle: Murder"
    good = parse_judge_json(mock_score_judge("q", ctx, "IPC Section 302 murder", "Under IPC Section 302, murder."))
    bad = parse_judge_json(mock_score_judge("q", ctx, "IPC Section 302 murder", "Under IPC Section 420, murder."))
    assert good["ok"] is True and good["citation_support"] is True
    assert bad["ok"] is True and bad["citation_support"] is False
