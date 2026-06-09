from __future__ import annotations

from typing import Any


def score_cycle_harness(cycle: dict[str, Any] | None) -> dict[str, Any]:
    if not cycle:
        return {"score": 0, "grade": "missing", "components": {}, "notes": ["No cycle available"]}
    context = cycle.get("ai_market_context") or {}
    components = {
        "context_breadth": _score_context_breadth(context),
        "technical_and_macro": _score_technical_macro(context),
        "portfolio_and_memory": _score_portfolio_memory(context),
        "decision_structure": _score_decision_structure(cycle),
        "evidence_linkage": _score_evidence_linkage(cycle),
        "risk_and_fillability": _score_risk_fillability(cycle),
        "data_quality": _score_data_quality(context, cycle),
        "microstructure_options_macro": _score_microstructure_options_macro(context),
        "outcome_calibration": _score_outcome_calibration(context, cycle),
        "critic_and_auditability": _score_critic_auditability(cycle),
    }
    score = round(sum(components.values()) / len(components), 1)
    return {
        "score": score,
        "grade": _grade(score),
        "components": components,
        "notes": _notes(score, components, context, cycle),
    }


def _score_context_breadth(context: dict[str, Any]) -> float:
    sources = set(context.get("sources", []))
    news = context.get("news", [])
    macro_news = context.get("macro_news", [])
    symbol_count = len(context.get("symbols", {}))
    score = min(len(sources) * 8, 32)
    score += min(len(news) * 2, 24)
    score += min(len(macro_news) * 2, 16)
    score += min(symbol_count * 7, 28)
    return min(score, 100)


def _score_technical_macro(context: dict[str, Any]) -> float:
    symbols = context.get("symbols", {})
    technical_symbols = sum(1 for item in symbols.values() if item.get("technical_indicators"))
    macro = context.get("macro_indicators", {})
    macro_with_technicals = sum(1 for item in macro.values() if item.get("technical_indicators"))
    score = min(technical_symbols * 18, 54)
    score += min(macro_with_technicals * 7, 42)
    score += 4 if context.get("market_regime") else 0
    return min(score, 100)


def _score_portfolio_memory(context: dict[str, Any]) -> float:
    score = 0
    portfolio = context.get("portfolio_context") or {}
    if portfolio.get("gross_exposure_pct") is not None:
        score += 35
    if portfolio.get("cash_pct") is not None:
        score += 20
    if portfolio.get("positions"):
        score += 15
    memory = context.get("decision_memory") or []
    score += min(len(memory) * 10, 30)
    return min(score, 100)


def _score_decision_structure(cycle: dict[str, Any]) -> float:
    score = 0
    if cycle.get("ai_thesis"):
        score += 20
    if cycle.get("ai_confidence") is not None:
        score += 15
    if cycle.get("ai_decision_process"):
        score += 25
    if cycle.get("ai_data_quality"):
        score += 20
    if cycle.get("ai_risk_assessment"):
        score += 20
    return min(score, 100)


def _score_evidence_linkage(cycle: dict[str, Any]) -> float:
    evidence = cycle.get("ai_evidence") or []
    proposed = cycle.get("proposed") or []
    reasons = " ".join(str(order.get("reason", "")) for order in proposed).lower()
    score = min(len(evidence) * 18, 54)
    keywords = ["source", "spread", "volume", "trend", "news", "macro", "rsi", "sma"]
    score += min(sum(1 for word in keywords if word in reasons) * 8, 32)
    if proposed and evidence:
        score += 14
    return min(score, 100)


def _score_risk_fillability(cycle: dict[str, Any]) -> float:
    proposed = cycle.get("proposed") or []
    rejected = cycle.get("rejected") or []
    if not proposed and not rejected:
        return 70 if cycle.get("ai_thesis") else 20
    accepted_ratio = len(proposed) / max(len(proposed) + len(rejected), 1)
    score = accepted_ratio * 55
    risk = cycle.get("ai_risk_assessment") or {}
    if risk.get("liquidity"):
        score += 15
    if risk.get("portfolio_fit"):
        score += 15
    if risk.get("max_loss_note"):
        score += 15
    return min(score, 100)


def _score_data_quality(context: dict[str, Any], cycle: dict[str, Any]) -> float:
    score = 80
    errors = context.get("errors") or []
    score -= min(len(errors) * 8, 40)
    data_quality = cycle.get("ai_data_quality") or {}
    if data_quality.get("usable") is True:
        score += 10
    if data_quality.get("source_count"):
        score += min(float(data_quality["source_count"]) * 2, 10)
    return max(0, min(score, 100))


def _score_microstructure_options_macro(context: dict[str, Any]) -> float:
    symbols = context.get("symbols", {})
    microstructure = sum(1 for item in symbols.values() if item.get("microstructure"))
    option_quality = sum(
        1
        for item in symbols.values()
        if (item.get("option_chain_summary") or item.get("options") or {}).get("has_greeks")
        or (item.get("option_chain_summary") or item.get("options") or {}).get("median_spread_pct") is not None
    )
    regime = context.get("macro_regime_signals") or {}
    score = min(microstructure * 18, 36)
    score += min(option_quality * 18, 36)
    score += 10 if regime.get("vix_term_structure") is not None else 0
    score += 10 if regime.get("hyg_lqd_ratio") is not None else 0
    score += 8 if context.get("alt_data") else 0
    return min(score, 100)


def _score_outcome_calibration(context: dict[str, Any], cycle: dict[str, Any]) -> float:
    outcomes = context.get("recent_outcomes") or []
    memory = context.get("decision_memory") or []
    memory_with_outcomes = sum(1 for item in memory if item.get("realized_outcomes"))
    score = min(len(outcomes) * 8, 60)
    score += min(memory_with_outcomes * 12, 30)
    if cycle.get("ai_confidence") is not None and outcomes:
        score += 10
    return min(score, 100)


def _score_critic_auditability(cycle: dict[str, Any]) -> float:
    score = 0
    critique = cycle.get("ai_critique") or {}
    telemetry = cycle.get("ai_telemetry") or {}
    if critique.get("summary"):
        score += 35
    if critique.get("risk_flags") is not None:
        score += 15
    if cycle.get("ai_prompt_hash"):
        score += 25
    if telemetry.get("latency_seconds") is not None:
        score += 15
    if telemetry.get("estimated_prompt_tokens") is not None:
        score += 10
    return min(score, 100)


def _grade(score: float) -> str:
    if score >= 85:
        return "strong"
    if score >= 70:
        return "good"
    if score >= 55:
        return "partial"
    return "weak"


def _notes(
    score: float,
    components: dict[str, float],
    context: dict[str, Any],
    cycle: dict[str, Any],
) -> list[str]:
    notes = [f"Harness score {score}/100 ({_grade(score)})."]
    weak = [name for name, value in components.items() if value < 60]
    if weak:
        notes.append("Weakest components: " + ", ".join(weak[:3]))
    if context.get("errors"):
        notes.append(f"Source errors recorded: {len(context['errors'])}")
    if cycle.get("rejected"):
        notes.append(f"Rejected orders: {len(cycle['rejected'])}")
    if context.get("recent_outcomes"):
        notes.append(f"Recent mark-to-market outcomes: {len(context['recent_outcomes'])}")
    return notes
