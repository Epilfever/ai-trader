from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from typing import Any, Callable


CommandRunner = Callable[[list[str], str, int], subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class AITradeDecision:
    thesis: str
    confidence: float
    trades: list[dict[str, Any]]
    raw_response: str
    evidence: list[dict[str, Any]] = field(default_factory=list)
    risk_assessment: dict[str, Any] = field(default_factory=dict)
    data_quality: dict[str, Any] = field(default_factory=dict)
    decision_process: dict[str, Any] = field(default_factory=dict)
    recommended_action: str = "trade"
    critique: dict[str, Any] = field(default_factory=dict)
    telemetry: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AICritique:
    approved: bool
    stand_down: bool
    summary: str
    risk_flags: list[str] = field(default_factory=list)
    trade_adjustments: list[dict[str, Any]] = field(default_factory=list)
    raw_response: str = ""


class OpenCodeProvider:
    def __init__(
        self,
        *,
        model: str = "openai/gpt-5-codex",
        fallback_models: list[str] | None = None,
        variant: str | None = None,
        timeout_seconds: int = 60,
        attach_url: str | None = None,
        opencode_bin: str | None = None,
        command_runner: CommandRunner | None = None,
    ) -> None:
        self.model = model
        self.fallback_models = fallback_models or []
        self.variant = variant
        self.timeout_seconds = timeout_seconds
        self.attach_url = attach_url
        self.opencode_bin = opencode_bin or os.getenv("OPENCODE_BIN") or "opencode"
        self.command_runner = command_runner or self._run_command

    def readiness_errors(self) -> list[str]:
        if shutil.which(self.opencode_bin) is None:
            return [f"opencode CLI is not installed or not executable: {self.opencode_bin}"]
        return []

    def runtime_errors(self) -> list[str]:
        errors = self.readiness_errors()
        if errors:
            return errors
        if os.getenv("TRADEBOT_STRICT_OPENCODE_MODEL_CHECK") != "1":
            return []
        models, error = self.available_models()
        if error:
            return [error]
        missing = [model for model in [self.model, *self.fallback_models] if model not in models]
        if self.model in missing:
            suggestions = [
                model for model in sorted(models) if self.model.split("/")[-1] in model
            ][:5]
            suffix = f" Available close matches: {', '.join(suggestions)}" if suggestions else ""
            return [f"OpenCode model is not available: {self.model}.{suffix}"]
        if missing:
            return [f"OpenCode fallback model is not available: {missing[0]}"]
        return []

    def available_models(self) -> tuple[set[str], str | None]:
        completed = self._complete([self.opencode_bin, "models"], "", 10)
        if completed.returncode != 0:
            return set(), _clean_error(completed.stderr or completed.stdout)
        return {line.strip() for line in completed.stdout.splitlines() if line.strip()}, None

    def model_status(self) -> dict[str, Any]:
        errors = self.readiness_errors()
        if errors:
            return {
                "available": False,
                "primary_available": False,
                "fallbacks_available": {},
                "errors": errors,
            }
        if os.getenv("TRADEBOT_SKIP_OPENCODE_MODEL_CHECK") == "1":
            return {
                "available": True,
                "primary_available": True,
                "fallbacks_available": {
                    model: True for model in self.fallback_models
                },
                "errors": [],
            }
        models, error = self.available_models()
        if error:
            return {
                "available": False,
                "primary_available": False,
                "fallbacks_available": {},
                "errors": [error],
            }
        fallback_status = {model: model in models for model in self.fallback_models}
        primary_available = self.model in models
        errors = []
        if not primary_available:
            errors.append(f"OpenCode model is not available: {self.model}")
        missing_fallbacks = [model for model, available in fallback_status.items() if not available]
        if missing_fallbacks:
            errors.append(f"OpenCode fallback model is not available: {missing_fallbacks[0]}")
        return {
            "available": primary_available and not missing_fallbacks,
            "primary_available": primary_available,
            "fallbacks_available": fallback_status,
            "errors": errors,
        }

    def request_trade_decision(self, prompt: str) -> AITradeDecision:
        errors = self.readiness_errors()
        if errors:
            raise RuntimeError("; ".join(errors))
        started = time.monotonic()
        model_used = self.model
        variant_used = self.variant
        cmd = self._run_args(prompt, self.variant)
        completed = self._complete(cmd, "", self.timeout_seconds)
        decision, error = _decision_or_error(completed)
        if decision:
            return _with_telemetry(
                decision,
                model=model_used,
                variant=variant_used,
                prompt=prompt,
                started=started,
                fallback_used=False,
            )
        if self.variant and self.variant != "low":
            variant_used = "low"
            completed = self._complete(
                self._run_args(prompt, "low"),
                "",
                self.timeout_seconds,
            )
            decision, error = _decision_or_error(completed)
            if decision:
                return _with_telemetry(
                    decision,
                    model=model_used,
                    variant=variant_used,
                    prompt=prompt,
                    started=started,
                    fallback_used=True,
                )
        for fallback_model in self.fallback_models:
            model_used = fallback_model
            variant_used = "low"
            completed = self._complete(
                self._run_args(prompt, "low", model=fallback_model),
                "",
                self.timeout_seconds,
            )
            decision, error = _decision_or_error(completed)
            if decision:
                return _with_telemetry(
                    decision,
                    model=model_used,
                    variant=variant_used,
                    prompt=prompt,
                    started=started,
                    fallback_used=True,
                )
        raise RuntimeError(error)

    def request_trade_critique(self, prompt: str, decision: AITradeDecision) -> AICritique:
        critique_prompt = _build_critique_prompt(prompt, decision)
        completed = self._complete(
            self._run_args(critique_prompt, self.variant),
            "",
            self.timeout_seconds,
        )
        critique, error = _critique_or_error(completed)
        if critique:
            return critique
        raise RuntimeError(error)

    def _run_args(
        self,
        prompt: str,
        variant: str | None,
        *,
        model: str | None = None,
    ) -> list[str]:
        cmd = [self.opencode_bin, "run", "--format", "json", "--model", model or self.model]
        if variant:
            cmd.extend(["--variant", variant])
        if self.attach_url:
            cmd.extend(["--attach", self.attach_url])
        cmd.append(prompt)
        return cmd

    def _complete(
        self,
        cmd: list[str],
        stdin: str,
        timeout_seconds: int,
    ) -> subprocess.CompletedProcess[str]:
        try:
            return self.command_runner(cmd, stdin, timeout_seconds)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(
                cmd,
                124,
                "",
                _timeout_error(cmd, timeout_seconds),
            )

    @staticmethod
    def _run_command(
        cmd: list[str],
        stdin: str,
        timeout_seconds: int,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            cmd,
            input=stdin,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )


def parse_ai_decision(payload: dict[str, Any], raw_response: str = "") -> AITradeDecision:
    if payload.get("type") == "error" or "error" in payload:
        message = payload.get("error", {}).get("data", {}).get("message") if isinstance(payload.get("error"), dict) else None
        raise ValueError(message or "OpenCode returned an error event")
    thesis = str(payload.get("thesis", "")).strip()
    confidence = float(payload.get("confidence", 0))
    trades = payload.get("trades", [])
    evidence = payload.get("evidence", [])
    risk_assessment = payload.get("risk_assessment", {})
    data_quality = payload.get("data_quality", {})
    decision_process = payload.get("decision_process", {})
    recommended_action = str(payload.get("recommended_action", "trade")).lower()
    if not thesis:
        raise ValueError("AI response missing thesis")
    if confidence < 0 or confidence > 1:
        raise ValueError("AI confidence must be between 0 and 1")
    if not isinstance(trades, list):
        raise ValueError("AI trades must be a list")
    if not isinstance(evidence, list):
        raise ValueError("AI evidence must be a list")
    if not isinstance(risk_assessment, dict):
        raise ValueError("AI risk_assessment must be an object")
    if not isinstance(data_quality, dict):
        raise ValueError("AI data_quality must be an object")
    if not isinstance(decision_process, dict):
        raise ValueError("AI decision_process must be an object")
    if recommended_action not in {"trade", "abstain"}:
        raise ValueError("AI recommended_action must be trade or abstain")
    if recommended_action == "abstain" and trades:
        raise ValueError("AI recommended_action abstain cannot include trades")
    return AITradeDecision(
        thesis=thesis,
        confidence=confidence,
        trades=trades,
        raw_response=raw_response,
        evidence=evidence,
        risk_assessment=risk_assessment,
        data_quality=data_quality,
        decision_process=decision_process,
        recommended_action=recommended_action,
    )


def parse_ai_critique(payload: dict[str, Any], raw_response: str = "") -> AICritique:
    approved = bool(payload.get("approved", False))
    stand_down = bool(payload.get("stand_down", False))
    summary = str(payload.get("summary", "")).strip()
    risk_flags = payload.get("risk_flags", [])
    trade_adjustments = payload.get("trade_adjustments", [])
    if not summary:
        raise ValueError("AI critique missing summary")
    if not isinstance(risk_flags, list):
        raise ValueError("AI critique risk_flags must be a list")
    if not isinstance(trade_adjustments, list):
        raise ValueError("AI critique trade_adjustments must be a list")
    return AICritique(
        approved=approved,
        stand_down=stand_down,
        summary=summary,
        risk_flags=[str(flag) for flag in risk_flags],
        trade_adjustments=[
            item for item in trade_adjustments if isinstance(item, dict)
        ],
        raw_response=raw_response,
    )


def _decision_or_error(
    completed: subprocess.CompletedProcess[str],
) -> tuple[AITradeDecision | None, str]:
    if completed.returncode != 0:
        return None, _clean_error(completed.stderr or completed.stdout)
    raw_response = completed.stdout.strip()
    try:
        payload = extract_json_payload(raw_response)
        return parse_ai_decision(payload, raw_response), ""
    except Exception as exc:
        return None, _clean_error(str(exc))


def _critique_or_error(
    completed: subprocess.CompletedProcess[str],
) -> tuple[AICritique | None, str]:
    if completed.returncode != 0:
        return None, _clean_error(completed.stderr or completed.stdout)
    raw_response = completed.stdout.strip()
    try:
        payload = extract_json_payload(raw_response, required_keys={"summary"})
        return parse_ai_critique(payload, raw_response), ""
    except Exception as exc:
        return None, _clean_error(str(exc))


def extract_json_payload(
    raw_output: str,
    *,
    required_keys: set[str] | None = None,
) -> dict[str, Any]:
    required_keys = required_keys or {"thesis", "confidence", "trades"}
    direct = _try_json_object(raw_output)
    if direct is not None:
        decision = _find_object_with_keys(direct, required_keys)
        if decision is not None:
            return decision

    text_fragments = []
    for line in raw_output.splitlines():
        event = _try_json_object(line)
        if event is None:
            continue
        candidate = _find_object_with_keys(event, required_keys)
        if candidate is not None:
            return candidate
        text_fragments.extend(_collect_text(event))

    for fragment in reversed(text_fragments):
        candidate = _try_json_object(fragment) or _try_json_object(_extract_json_block(fragment))
        if candidate is not None:
            return candidate

    block = _extract_json_block(raw_output)
    candidate = _try_json_object(block)
    if candidate is not None:
        return candidate
    raise ValueError("Could not extract JSON object from AI response")


def _find_object_with_keys(value: Any, required_keys: set[str]) -> dict[str, Any] | None:
    if isinstance(value, dict):
        if required_keys.issubset(value):
            return value
        for child in value.values():
            found = _find_object_with_keys(child, required_keys)
            if found is not None:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _find_object_with_keys(child, required_keys)
            if found is not None:
                return found
    return None


def _collect_text(value: Any) -> list[str]:
    fragments: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"text", "content", "message", "output"} and isinstance(child, str):
                fragments.append(child)
            else:
                fragments.extend(_collect_text(child))
    elif isinstance(value, list):
        for child in value:
            fragments.extend(_collect_text(child))
    return fragments


def _try_json_object(value: str) -> dict[str, Any] | None:
    if not value:
        return None
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _extract_json_block(value: str) -> str:
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", value, re.DOTALL)
    if fenced:
        return fenced.group(1)
    start = value.find("{")
    if start == -1:
        return ""
    depth = 0
    in_string = False
    escape = False
    for index in range(start, len(value)):
        char = value[index]
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
        else:
            if char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    return value[start : index + 1]
    return ""


def _with_telemetry(
    decision: AITradeDecision,
    *,
    model: str,
    variant: str | None,
    prompt: str,
    started: float,
    fallback_used: bool,
) -> AITradeDecision:
    prompt_bytes = prompt.encode("utf-8")
    telemetry = {
        "model": model,
        "variant": variant,
        "latency_seconds": round(time.monotonic() - started, 3),
        "prompt_chars": len(prompt),
        "prompt_bytes": len(prompt_bytes),
        "response_chars": len(decision.raw_response or ""),
        "estimated_prompt_tokens": max(1, len(prompt) // 4),
        "fallback_used": fallback_used,
    }
    return AITradeDecision(
        thesis=decision.thesis,
        confidence=decision.confidence,
        trades=decision.trades,
        raw_response=decision.raw_response,
        evidence=decision.evidence,
        risk_assessment=decision.risk_assessment,
        data_quality=decision.data_quality,
        decision_process=decision.decision_process,
        recommended_action=decision.recommended_action,
        critique=decision.critique,
        telemetry=telemetry,
    )


def _build_critique_prompt(prompt: str, decision: AITradeDecision) -> str:
    payload = {
        "thesis": decision.thesis,
        "confidence": decision.confidence,
        "recommended_action": decision.recommended_action,
        "decision_process": decision.decision_process,
        "risk_assessment": decision.risk_assessment,
        "evidence": decision.evidence,
        "trades": decision.trades,
    }
    return (
        "<role>You are a skeptical trading-risk critic. Attack the proposed decision "
        "using only the original prompt and proposed JSON. Prefer standing down when "
        "evidence is stale, source linkage is weak, options are illiquid, sizing violates "
        "constraints, or the thesis ignores a material contrary signal.</role>\n"
        "<schema>{\"approved\":true,\"stand_down\":false,\"summary\":\"short critique\","
        "\"risk_flags\":[\"flag\"],\"trade_adjustments\":[{\"symbol\":\"SPY\","
        "\"action\":\"keep|remove|reduce\",\"reason\":\"why\"}]}</schema>\n"
        "<rules>Return only JSON. Use stand_down=true if all trades should be removed. "
        "Use approved=false if any trade has material evidence, data quality, liquidity, "
        "option-greek, expiration, or risk problems. Do not invent market data.</rules>\n"
        "<proposed_decision>\n"
        + json.dumps(payload, sort_keys=True)
        + "\n</proposed_decision>\n"
        "<original_prompt>\n"
        + prompt
        + "\n</original_prompt>"
    )


def _clean_error(value: str) -> str:
    cleaned = value.replace("\x00", "").strip()
    cleaned = re.sub(r"\x1b\[[0-9;]*m", "", cleaned)
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    if not lines:
        return "OpenCode command failed"
    return "\n".join(_compact_text(line, 240) for line in lines[:6])


def _looks_like_budget_error(value: str) -> bool:
    lower = value.lower()
    return (
        "max_tokens" in lower
        or "more credits" in lower
        or "can only afford" in lower
        or "timed out" in lower
    )


def _timeout_error(cmd: list[str], timeout_seconds: int) -> str:
    model = _cmd_value(cmd, "--model") or "default model"
    variant = _cmd_value(cmd, "--variant")
    variant_suffix = f" variant={variant}" if variant else ""
    return (
        f"OpenCode timed out after {timeout_seconds}s while waiting for "
        f"{model}{variant_suffix}. The AI provider may be slow or unavailable; "
        "try again, choose a faster model, or raise [opencode].timeout_seconds."
    )


def _cmd_value(cmd: list[str], flag: str) -> str | None:
    try:
        index = cmd.index(flag)
    except ValueError:
        return None
    value_index = index + 1
    if value_index >= len(cmd):
        return None
    return cmd[value_index]


def _compact_text(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return value[: max(0, limit - 1)].rstrip() + "…"
