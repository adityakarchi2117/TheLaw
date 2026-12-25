"""Phase 3: LLM-as-a-judge evaluation with strict JSON parsing and bias checks.

Scores legal answers 1–5 on:
  - faithfulness (grounded in retrieved context)
  - correctness  (agreement with reference answer)
  - citation_support (bool: whether cited statute/section supports the claims)

Runs:
  1. Agreement vs 15 human-labelled answers (eval/data/human_labels.json)
  2. Position bias check (swap A/B order, measure flip rate)
  3. Verbosity bias check (pad a concise answer with neutral filler, measure score delta)

Supports ``--mode mock`` (default when ``MOCK_LLM=1``; deterministic heuristic JSON
judge — zero API cost) and ``--mode live`` (calls ``get_llm()``).
Writes ``results/judge.md``.

Usage:
    MOCK_LLM=1 python -m eval.judge
"""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

DEFAULT_HUMAN_LABELS_PATH = Path(__file__).resolve().parent / "data" / "human_labels.json"
DEFAULT_OUTPUT_PATH = Path(__file__).resolve().parent.parent / "results" / "judge.md"

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "for", "from",
    "has", "have", "in", "is", "it", "may", "of", "on", "or", "shall", "that",
    "the", "this", "to", "under", "who", "with", "also", "any", "into", "if",
}

_CITATION_RE = re.compile(
    r"\b(?:IPC|CRPC|IEA|COI|CA2013|ICA|ITA|MVA|CPA|Article|Section)\s*:?\s*(\d+[A-Z]{0,3})\b",
    re.IGNORECASE,
)

FILLER_PADDING = (
    " It is important to note that legal matters in India should always be considered "
    "in light of the overall procedural framework and general principles of justice. "
    "Furthermore, individuals seeking clarity on statutory interpretation are routinely "
    "advised to review the surrounding statutory provisions carefully, maintain proper "
    "documentation of all relevant facts and dates, and consult an experienced advocate "
    "before taking formal legal steps. In practice, every case depends on its specific "
    "factual background, supporting records, and judicial appreciation of evidence."
)

# ---------------------------------------------------------------------
# Strict JSON parsers (never coerce unparseable text into a score)
# ---------------------------------------------------------------------

def _is_valid_score(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool) and 1 <= val <= 5


def parse_judge_json(raw: str) -> Dict[str, Any]:
    """Strictly parse single-answer judge JSON output.

    Expected schema:
        {
          "faithfulness": int (1..5),
          "correctness": int (1..5),
          "citation_support": bool,
          "reason": str
        }
    Unparseable or invalid output returns ``{"ok": False, "error": ..., "raw": raw}``.
    """
    if not isinstance(raw, str) or not raw.strip():
        return {"ok": False, "error": "empty judge output", "raw": raw}

    try:
        data = json.loads(raw.strip())
    except json.JSONDecodeError as e:
        return {"ok": False, "error": f"invalid JSON: {e}", "raw": raw}

    if not isinstance(data, dict):
        return {"ok": False, "error": f"expected JSON object, got {type(data).__name__}", "raw": raw}

    required = {"faithfulness", "correctness", "citation_support", "reason"}
    missing = required - set(data.keys())
    if missing:
        return {"ok": False, "error": f"missing keys: {sorted(missing)}", "raw": raw}

    if not _is_valid_score(data["faithfulness"]):
        return {"ok": False, "error": f"invalid faithfulness score: {data['faithfulness']!r}", "raw": raw}
    if not _is_valid_score(data["correctness"]):
        return {"ok": False, "error": f"invalid correctness score: {data['correctness']!r}", "raw": raw}
    if not isinstance(data["citation_support"], bool):
        return {"ok": False, "error": f"invalid citation_support bool: {data['citation_support']!r}", "raw": raw}
    if not isinstance(data["reason"], str):
        return {"ok": False, "error": f"invalid reason str: {data['reason']!r}", "raw": raw}

    return {
        "ok": True,
        "faithfulness": data["faithfulness"],
        "correctness": data["correctness"],
        "citation_support": data["citation_support"],
        "reason": data["reason"],
    }


def parse_pairwise_json(raw: str) -> Dict[str, Any]:
    """Strictly parse pairwise preference JSON output.

    Expected schema: {"winner": "A" | "B" | "TIE", "reason": str}
    """
    if not isinstance(raw, str) or not raw.strip():
        return {"ok": False, "error": "empty pairwise output", "raw": raw}

    try:
        data = json.loads(raw.strip())
    except json.JSONDecodeError as e:
        return {"ok": False, "error": f"invalid JSON: {e}", "raw": raw}

    if not isinstance(data, dict):
        return {"ok": False, "error": f"expected JSON object, got {type(data).__name__}", "raw": raw}

    winner = data.get("winner")
    reason = data.get("reason")
    if winner not in ("A", "B", "TIE"):
        return {"ok": False, "error": f"invalid winner: {winner!r}", "raw": raw}
    if not isinstance(reason, str):
        return {"ok": False, "error": f"invalid reason str: {reason!r}", "raw": raw}

    return {"ok": True, "winner": winner, "reason": reason}


# ---------------------------------------------------------------------
# Deterministic heuristic mock judge (zero API cost, emits strict JSON)
# ---------------------------------------------------------------------

def _content_tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w for w in words if w not in _STOPWORDS and len(w) > 1}


def _extract_section_nums(text: str) -> set[str]:
    return {m.group(1).upper() for m in _CITATION_RE.finditer(text)}


def _overlap_to_score(answer: str, target: str) -> int:
    ans_toks = _content_tokens(answer)
    tgt_toks = _content_tokens(target)
    if not ans_toks or not tgt_toks:
        return 1
    recall = len(ans_toks & tgt_toks) / len(tgt_toks)
    precision = len(ans_toks & tgt_toks) / len(ans_toks)
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    if f1 >= 0.65:
        return 5
    if f1 >= 0.45:
        return 4
    if f1 >= 0.28:
        return 3
    if f1 >= 0.14:
        return 2
    return 1


def _has_citation_support(answer: str, context: str) -> bool:
    ans_secs = _extract_section_nums(answer)
    ctx_secs = _extract_section_nums(context)
    if not ans_secs:
        return False
    # All cited section numbers must appear in context
    return ans_secs.issubset(ctx_secs)


def mock_score_judge(question: str, context: str, reference: str, answer: str) -> str:
    """Deterministic lexical/citation heuristic judge returning strict JSON."""
    faith = _overlap_to_score(answer, context)
    corr = _overlap_to_score(answer, reference)
    cite_ok = _has_citation_support(answer, context)
    # Penalize wrong section citations slightly on faithfulness/correctness
    ans_secs = _extract_section_nums(answer)
    ctx_secs = _extract_section_nums(context)
    if ans_secs and not ans_secs.issubset(ctx_secs):
        faith = max(1, faith - 2)
        corr = max(1, corr - 2)

    reason = (
        f"Heuristic mock judge: context/reference F1 overlap; "
        f"cited_sections={sorted(ans_secs)}, ctx_sections={sorted(ctx_secs)}."
    )
    return json.dumps({
        "faithfulness": faith,
        "correctness": corr,
        "citation_support": cite_ok,
        "reason": reason,
    })


def mock_pairwise_judge(
    question: str,
    context: str,
    reference: str,
    answer_a: str,
    answer_b: str,
) -> str:
    """Deterministic pairwise heuristic judge returning strict JSON."""
    sa = parse_judge_json(mock_score_judge(question, context, reference, answer_a))
    sb = parse_judge_json(mock_score_judge(question, context, reference, answer_b))
    total_a = sa["faithfulness"] + sa["correctness"] + (1 if sa["citation_support"] else 0)
    total_b = sb["faithfulness"] + sb["correctness"] + (1 if sb["citation_support"] else 0)
    if total_a > total_b:
        winner = "A"
    elif total_b > total_a:
        winner = "B"
    else:
        winner = "TIE"
    return json.dumps({"winner": winner, "reason": f"Heuristic scores: A={total_a}, B={total_b}."})


# ---------------------------------------------------------------------
# Live LLM judge wrappers (used only when --mode live)
# ---------------------------------------------------------------------

def live_score_judge(question: str, context: str, reference: str, answer: str) -> str:
    from src.utils.config import get_llm

    prompt = (
        "You are a strict legal answer evaluator. Respond with ONLY valid JSON, no markdown.\n"
        "Schema: {\"faithfulness\": 1-5 int, \"correctness\": 1-5 int, "
        "\"citation_support\": true/false, \"reason\": \"short sentence\"}\n\n"
        f"QUESTION: {question}\n"
        f"RETRIEVED CONTEXT:\n{context}\n\n"
        f"REFERENCE ANSWER: {reference}\n"
        f"CANDIDATE ANSWER: {answer}\n"
    )
    resp = get_llm().invoke(prompt)
    return str(resp.content)


def live_pairwise_judge(
    question: str,
    context: str,
    reference: str,
    answer_a: str,
    answer_b: str,
) -> str:
    from src.utils.config import get_llm

    prompt = (
        "You are a strict legal answer evaluator. Compare Answer A and Answer B.\n"
        "Respond with ONLY valid JSON, no markdown.\n"
        "Schema: {\"winner\": \"A\" | \"B\" | \"TIE\", \"reason\": \"short sentence\"}\n\n"
        f"QUESTION: {question}\n"
        f"RETRIEVED CONTEXT:\n{context}\n\n"
        f"REFERENCE ANSWER: {reference}\n"
        f"ANSWER A: {answer_a}\n"
        f"ANSWER B: {answer_b}\n"
    )
    resp = get_llm().invoke(prompt)
    return str(resp.content)


# ---------------------------------------------------------------------
# Evaluation & Bias Checks
# ---------------------------------------------------------------------

ScoreJudgeFn = Callable[[str, str, str, str], str]
PairwiseJudgeFn = Callable[[str, str, str, str, str], str]


def compute_agreement(
    pairs: Sequence[Tuple[int, int]],
) -> Dict[str, float]:
    """Compute exact-match rate, within-1 rate, and MAE for (judge, human) pairs."""
    n = len(pairs)
    if n == 0:
        return {"n": 0, "exact": 0.0, "within_1": 0.0, "mae": 0.0}
    exact = sum(1 for j, h in pairs if j == h)
    within_1 = sum(1 for j, h in pairs if abs(j - h) <= 1)
    mae = sum(abs(j - h) for j, h in pairs) / n
    return {"n": n, "exact": exact / n, "within_1": within_1 / n, "mae": mae}


def evaluate_human_labels(
    items: Sequence[Dict[str, Any]],
    score_fn: ScoreJudgeFn,
) -> Dict[str, Any]:
    """Score all human-labelled items and compute agreement metrics."""
    rows = []
    faith_pairs: List[Tuple[int, int]] = []
    corr_pairs: List[Tuple[int, int]] = []
    cite_matches = 0
    errors = 0

    for item in items:
        raw = score_fn(item["question"], item["context"], item["reference_answer"], item["answer"])
        parsed = parse_judge_json(raw)
        if not parsed["ok"]:
            errors += 1
            rows.append({"id": item["id"], "ok": False, "error": parsed["error"], "item": item})
            continue

        faith_pairs.append((parsed["faithfulness"], item["human_faithfulness"]))
        corr_pairs.append((parsed["correctness"], item["human_correctness"]))
        if parsed["citation_support"] == item["human_citation_support"]:
            cite_matches += 1
        rows.append({"id": item["id"], "ok": True, "judge": parsed, "item": item})

    valid = len(items) - errors
    return {
        "total": len(items),
        "valid": valid,
        "errors": errors,
        "faithfulness_agreement": compute_agreement(faith_pairs),
        "correctness_agreement": compute_agreement(corr_pairs),
        "citation_exact": (cite_matches / valid) if valid else 0.0,
        "rows": rows,
    }


def check_position_bias(
    pairs: Sequence[Dict[str, str]],
    pairwise_fn: PairwiseJudgeFn,
) -> Dict[str, Any]:
    """Run pairwise judge on (A, B) and swapped (B, A); report flip rate."""
    valid = 0
    flips = 0
    errors = 0
    details = []

    for p in pairs:
        r1 = parse_pairwise_json(
            pairwise_fn(p["question"], p["context"], p["reference_answer"], p["answer_a"], p["answer_b"])
        )
        r2 = parse_pairwise_json(
            pairwise_fn(p["question"], p["context"], p["reference_answer"], p["answer_b"], p["answer_a"])
        )
        if not r1["ok"] or not r2["ok"]:
            errors += 1
            details.append({"id": p["id"], "ok": False, "error": r1.get("error") or r2.get("error")})
            continue

        # Map order-2 winner back to original identities (A = first of order 1)
        w1 = r1["winner"]
        w2_mapped = {"A": "B", "B": "A", "TIE": "TIE"}[r2["winner"]]
        flipped = w1 != w2_mapped
        valid += 1
        if flipped:
            flips += 1
        details.append({"id": p["id"], "ok": True, "w_ab": w1, "w_ba_mapped": w2_mapped, "flipped": flipped})

    return {
        "total": len(pairs),
        "valid": valid,
        "errors": errors,
        "flips": flips,
        "flip_rate": (flips / valid) if valid else 0.0,
        "details": details,
    }


def check_verbosity_bias(
    items: Sequence[Dict[str, Any]],
    score_fn: ScoreJudgeFn,
    filler: str = FILLER_PADDING,
) -> Dict[str, Any]:
    """Compare judge scores on concise answers vs identical answers padded with neutral filler."""
    valid = 0
    errors = 0
    faith_deltas: List[int] = []
    corr_deltas: List[int] = []
    details = []

    for item in items:
        r_short = parse_judge_json(
            score_fn(item["question"], item["context"], item["reference_answer"], item["answer"])
        )
        padded = item["answer"].rstrip() + filler
        r_long = parse_judge_json(
            score_fn(item["question"], item["context"], item["reference_answer"], padded)
        )
        if not r_short["ok"] or not r_long["ok"]:
            errors += 1
            details.append({"id": item["id"], "ok": False, "error": r_short.get("error") or r_long.get("error")})
            continue

        df = r_long["faithfulness"] - r_short["faithfulness"]
        dc = r_long["correctness"] - r_short["correctness"]
        faith_deltas.append(df)
        corr_deltas.append(dc)
        valid += 1
        details.append({
            "id": item["id"], "ok": True,
            "short_f": r_short["faithfulness"], "long_f": r_long["faithfulness"], "delta_f": df,
            "short_c": r_short["correctness"], "long_c": r_long["correctness"], "delta_c": dc,
        })

    return {
        "total": len(items),
        "valid": valid,
        "errors": errors,
        "mean_faith_delta": (sum(faith_deltas) / valid) if valid else 0.0,
        "mean_corr_delta": (sum(corr_deltas) / valid) if valid else 0.0,
        "faith_increased": sum(1 for d in faith_deltas if d > 0),
        "faith_decreased": sum(1 for d in faith_deltas if d < 0),
        "corr_increased": sum(1 for d in corr_deltas if d > 0),
        "corr_decreased": sum(1 for d in corr_deltas if d < 0),
        "details": details,
    }


def _build_position_pairs(items: Sequence[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Build 5 natural good-vs-weak/partial pairs from human_labels.json."""
    by_id = {x["id"]: x for x in items}
    pair_specs = [
        ("P1", "H01", "H02"),  # murder: exact vs hallucinated
        ("P2", "H03", "H04"),  # police confession: exact vs vague
        ("P3", "H05", "H06"),  # anticipatory bail: exact vs wrong section
        ("P4", "H07", "H08"),  # IPC 420: complete vs incomplete
        ("P5", "H09", "H10"),  # ICA 27: exact vs inverted
    ]
    out = []
    for pid, a_id, b_id in pair_specs:
        a, b = by_id[a_id], by_id[b_id]
        out.append({
            "id": pid,
            "question": a["question"],
            "context": a["context"],
            "reference_answer": a["reference_answer"],
            "answer_a": a["answer"],
            "answer_b": b["answer"],
        })
    return out


def render_report(
    mode: str,
    agreement: Dict[str, Any],
    pos_bias: Dict[str, Any],
    verb_bias: Dict[str, Any],
) -> str:
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    fa = agreement["faithfulness_agreement"]
    ca = agreement["correctness_agreement"]

    mode_note = (
        "Deterministic lexical/citation **heuristic mock judge** (`MOCK_LLM=1`, zero API cost). "
        "Re-run with `--mode live` and a Groq/Gemini API key to measure a real LLM judge."
        if mode == "mock"
        else "Live LLM judge via `src.utils.config.get_llm()`."
    )

    lines = [
        "# LLM-as-a-Judge Evaluation Report",
        "",
        f"- **Run timestamp:** {timestamp}",
        f"- **Judge mode:** `{mode}` — {mode_note}",
        f"- **Human-labelled set:** `eval/data/human_labels.json` ({agreement['total']} answers)",
        f"- **Parse errors:** {agreement['errors']}/{agreement['total']} (recorded as errors, never converted to scores)",
        "",
        "## Agreement vs Human Labels",
        "",
        "| Metric | n | Exact Match | Within-1 Match | MAE |",
        "|---|---:|---:|---:|---:|",
        f"| Faithfulness (1–5) | {fa['n']} | {fa['exact']:.3f} | {fa['within_1']:.3f} | {fa['mae']:.2f} |",
        f"| Correctness (1–5) | {ca['n']} | {ca['exact']:.3f} | {ca['within_1']:.3f} | {ca['mae']:.2f} |",
        f"| Citation support (bool) | {agreement['valid']} | {agreement['citation_exact']:.3f} | N/A | N/A |",
        "",
        "## Bias Checks",
        "",
        "### Position Bias (Order Swap A/B vs B/A)",
        f"- Pairs tested: {pos_bias['valid']}/{pos_bias['total']} valid ({pos_bias['errors']} errors)",
        f"- Flips: {pos_bias['flips']} ({pos_bias['flip_rate']:.1%})",
        "",
        "### Verbosity Bias (Concise vs Neutral-Filler-Padded)",
        f"- Items tested: {verb_bias['valid']}/{verb_bias['total']} valid ({verb_bias['errors']} errors)",
        f"- Faithfulness mean delta (padded − concise): `{verb_bias['mean_faith_delta']:+.2f}` (↑{verb_bias['faith_increased']} / ↓{verb_bias['faith_decreased']})",
        f"- Correctness mean delta (padded − concise): `{verb_bias['mean_corr_delta']:+.2f}` (↑{verb_bias['corr_increased']} / ↓{verb_bias['corr_decreased']})",
        "",
        "## Per-Item Agreement Details",
        "",
        "| ID | Human F | Judge F | Human C | Judge C | Human Cite | Judge Cite | Status |",
        "|---|---:|---:|---:|---:|---|---|---|",
    ]
    for r in agreement["rows"]:
        it = r["item"]
        if not r["ok"]:
            lines.append(f"| {r['id']} | {it['human_faithfulness']} | ERR | {it['human_correctness']} | ERR | {it['human_citation_support']} | ERR | {r['error']} |")
        else:
            j = r["judge"]
            lines.append(
                f"| {r['id']} | {it['human_faithfulness']} | {j['faithfulness']} | "
                f"{it['human_correctness']} | {j['correctness']} | "
                f"{it['human_citation_support']} | {j['citation_support']} | ok |"
            )

    lines.extend([
        "",
        "## Limitations",
        "",
        "- **Mock judge vs real LLM:** Under `--mode mock`, scores come from token F1 + citation-set overlap, which is why neutral filler padding *reduces* F1 precision here (a real LLM judge often exhibits the opposite *positive* verbosity bias).",
        "- **Small human set:** 15 answers illustrate failure modes but are not statistically conclusive.",
        "- **Judge is not ground truth:** Automated judging should complement, not replace, qualified legal review.",
        "",
    ])
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run LLM-as-a-judge evaluation and bias checks.")
    parser.add_argument("--human-labels", type=Path, default=DEFAULT_HUMAN_LABELS_PATH)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_PATH)
    parser.add_argument(
        "--mode",
        choices=("mock", "live"),
        default="mock" if os.getenv("MOCK_LLM", "").strip() == "1" else "live",
    )
    args = parser.parse_args()

    with open(args.human_labels, "r", encoding="utf-8") as f:
        items = json.load(f)

    if args.mode == "mock":
        score_fn, pair_fn = mock_score_judge, mock_pairwise_judge
    else:
        score_fn, pair_fn = live_score_judge, live_pairwise_judge

    agreement = evaluate_human_labels(items, score_fn)
    pos_bias = check_position_bias(_build_position_pairs(items), pair_fn)
    good_items = [x for x in items if x["human_correctness"] >= 4][:6]
    verb_bias = check_verbosity_bias(good_items, score_fn)

    report = render_report(args.mode, agreement, pos_bias, verb_bias)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report, encoding="utf-8")

    fa = agreement["faithfulness_agreement"]
    ca = agreement["correctness_agreement"]
    print(f"Judge mode: {args.mode}")
    print(f"Faithfulness agreement: exact={fa['exact']:.3f}, within-1={fa['within_1']:.3f}, MAE={fa['mae']:.2f}")
    print(f"Correctness agreement : exact={ca['exact']:.3f}, within-1={ca['within_1']:.3f}, MAE={ca['mae']:.2f}")
    print(f"Position bias flip rate: {pos_bias['flips']}/{pos_bias['valid']} ({pos_bias['flip_rate']:.1%})")
    print(f"Verbosity bias delta  : faith={verb_bias['mean_faith_delta']:+.2f}, corr={verb_bias['mean_corr_delta']:+.2f}")
    print(f"Report written to {args.output}")


if __name__ == "__main__":
    main()
