import subprocess
import unittest
from unittest.mock import patch

from tradebot.ai_provider import OpenCodeProvider, extract_json_payload, parse_ai_critique, parse_ai_decision


class AIProviderTests(unittest.TestCase):
    def test_extracts_direct_decision_json(self):
        payload = extract_json_payload(
            '{"thesis":"Hold risk steady","confidence":0.6,'
            '"data_quality":{"usable":true},"decision_process":{"regime":"mixed"},'
            '"risk_assessment":{"portfolio_fit":"small"},"evidence":[{"symbol":"SPY"}],'
            '"trades":[]}'
        )

        decision = parse_ai_decision(payload)

        self.assertEqual(decision.thesis, "Hold risk steady")
        self.assertEqual(decision.confidence, 0.6)
        self.assertEqual(decision.data_quality["usable"], True)
        self.assertEqual(decision.evidence[0]["symbol"], "SPY")
        self.assertEqual(decision.trades, [])
        self.assertEqual(decision.recommended_action, "trade")

    def test_parses_explicit_abstain_decision(self):
        decision = parse_ai_decision(
            {
                "thesis": "No trade because option spreads are too wide.",
                "confidence": 0.65,
                "recommended_action": "abstain",
                "trades": [],
            }
        )

        self.assertEqual(decision.recommended_action, "abstain")
        self.assertEqual(decision.trades, [])

    def test_rejects_abstain_with_trades(self):
        with self.assertRaises(ValueError):
            parse_ai_decision(
                {
                    "thesis": "Conflicted.",
                    "confidence": 0.4,
                    "recommended_action": "abstain",
                    "trades": [{"symbol": "SPY"}],
                }
            )

    def test_parses_critic_payload(self):
        critique = parse_ai_critique(
            {
                "approved": False,
                "stand_down": True,
                "summary": "Option evidence is stale.",
                "risk_flags": ["stale_option_chain"],
                "trade_adjustments": [{"symbol": "SPY", "action": "remove"}],
            }
        )

        self.assertTrue(critique.stand_down)
        self.assertEqual(critique.risk_flags, ["stale_option_chain"])

    def test_extracts_decision_from_opencode_event_text(self):
        raw = (
            '{"type":"message","content":[{"text":"{\\"thesis\\":\\"Buy SPY\\",'
            '\\"confidence\\":0.7,\\"trades\\":[{\\"symbol\\":\\"SPY\\",'
            '\\"side\\":\\"buy\\",\\"notional\\":1000}]}"}]}'
        )

        payload = extract_json_payload(raw)

        self.assertEqual(payload["thesis"], "Buy SPY")
        self.assertEqual(payload["trades"][0]["symbol"], "SPY")

    def test_provider_surfaces_model_failure(self):
        def runner(cmd, stdin, timeout):
            return subprocess.CompletedProcess(cmd, 1, "", "auth failed")

        provider = OpenCodeProvider(command_runner=runner)
        provider.readiness_errors = lambda: []  # type: ignore[method-assign]

        with self.assertRaises(RuntimeError):
            provider.request_trade_decision("prompt")

    def test_provider_passes_model_variant(self):
        seen = {}

        def runner(cmd, stdin, timeout):
            seen["cmd"] = cmd
            return subprocess.CompletedProcess(
                cmd,
                0,
                '{"thesis":"Hold","confidence":0.5,"trades":[]}',
                "",
            )

        provider = OpenCodeProvider(
            model="openai/gpt-5.5",
            variant="medium",
            command_runner=runner,
        )
        provider.readiness_errors = lambda: []  # type: ignore[method-assign]

        provider.request_trade_decision("prompt")

        self.assertIn("--variant", seen["cmd"])
        self.assertIn("medium", seen["cmd"])

    def test_provider_uses_explicit_opencode_binary(self):
        seen = {}

        def runner(cmd, stdin, timeout):
            seen["cmd"] = cmd
            return subprocess.CompletedProcess(
                cmd,
                0,
                '{"thesis":"Hold","confidence":0.5,"trades":[]}',
                "",
            )

        provider = OpenCodeProvider(opencode_bin="/bin/sh", command_runner=runner)

        provider.request_trade_decision("prompt")

        self.assertEqual(seen["cmd"][0], "/bin/sh")

    def test_provider_reports_missing_explicit_opencode_binary(self):
        provider = OpenCodeProvider(opencode_bin="/definitely/missing/opencode")

        self.assertEqual(
            provider.readiness_errors(),
            ["opencode CLI is not installed or not executable: /definitely/missing/opencode"],
        )

    def test_model_status_marks_missing_primary_unavailable(self):
        def runner(cmd, stdin, timeout):
            return subprocess.CompletedProcess(cmd, 0, "fallback/model\n", "")

        provider = OpenCodeProvider(
            model="primary/model",
            fallback_models=["fallback/model"],
            opencode_bin="/bin/sh",
            command_runner=runner,
        )

        status = provider.model_status()

        self.assertFalse(status["available"])
        self.assertFalse(status["primary_available"])
        self.assertTrue(status["fallbacks_available"]["fallback/model"])

    def test_model_status_requires_fallbacks_available(self):
        def runner(cmd, stdin, timeout):
            return subprocess.CompletedProcess(cmd, 0, "primary/model\n", "")

        provider = OpenCodeProvider(
            model="primary/model",
            fallback_models=["missing/fallback"],
            opencode_bin="/bin/sh",
            command_runner=runner,
        )

        status = provider.model_status()

        self.assertFalse(status["available"])
        self.assertTrue(status["primary_available"])
        self.assertFalse(status["fallbacks_available"]["missing/fallback"])

    def test_model_status_can_skip_deep_model_check(self):
        def runner(cmd, stdin, timeout):
            raise AssertionError("model list should not be called")

        provider = OpenCodeProvider(
            model="primary/model",
            fallback_models=["fallback/model"],
            opencode_bin="/bin/sh",
            command_runner=runner,
        )

        with patch.dict("os.environ", {"TRADEBOT_SKIP_OPENCODE_MODEL_CHECK": "1"}):
            status = provider.model_status()

        self.assertTrue(status["available"])
        self.assertTrue(status["primary_available"])
        self.assertTrue(status["fallbacks_available"]["fallback/model"])

    def test_runtime_errors_skip_model_check_unless_strict(self):
        def runner(cmd, stdin, timeout):
            raise AssertionError("model list should not be called")

        provider = OpenCodeProvider(
            model="primary/model",
            opencode_bin="/bin/sh",
            command_runner=runner,
        )

        self.assertEqual(provider.runtime_errors(), [])

    def test_provider_retries_low_variant_on_budget_error(self):
        seen = []

        def runner(cmd, stdin, timeout):
            seen.append(cmd)
            if "medium" in cmd:
                return subprocess.CompletedProcess(
                    cmd,
                    1,
                    "",
                    "This request requires more credits, or fewer max_tokens.",
                )
            return subprocess.CompletedProcess(
                cmd,
                0,
                '{"thesis":"Hold","confidence":0.5,"trades":[]}',
                "",
            )

        provider = OpenCodeProvider(
            model="openai/gpt-5.5",
            variant="medium",
            command_runner=runner,
        )
        provider.readiness_errors = lambda: []  # type: ignore[method-assign]

        decision = provider.request_trade_decision("prompt")

        self.assertEqual(decision.thesis, "Hold")
        self.assertIn("medium", seen[0])
        self.assertIn("low", seen[1])

    def test_provider_tries_fallback_model_after_budget_error(self):
        seen = []

        def runner(cmd, stdin, timeout):
            seen.append(cmd)
            if "fallback/model" in cmd:
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    '{"thesis":"Fallback hold","confidence":0.5,"trades":[]}',
                    "",
                )
            return subprocess.CompletedProcess(
                cmd,
                1,
                "",
                "This request requires more credits, or fewer max_tokens.",
            )

        provider = OpenCodeProvider(
            model="expensive/model",
            fallback_models=["fallback/model"],
            variant="medium",
            command_runner=runner,
        )
        provider.readiness_errors = lambda: []  # type: ignore[method-assign]

        decision = provider.request_trade_decision("prompt")

        self.assertEqual(decision.thesis, "Fallback hold")
        self.assertIn("expensive/model", seen[0])
        self.assertIn("fallback/model", seen[-1])
        self.assertIn("low", seen[-1])

    def test_provider_reports_timeout_without_leaking_prompt(self):
        def runner(cmd, stdin, timeout):
            raise subprocess.TimeoutExpired(cmd, timeout)

        provider = OpenCodeProvider(command_runner=runner, timeout_seconds=7)
        provider.readiness_errors = lambda: []  # type: ignore[method-assign]

        with self.assertRaises(RuntimeError) as error:
            provider.request_trade_decision("secret prompt that should stay out of the error")

        message = str(error.exception)
        self.assertIn("OpenCode timed out after 7s", message)
        self.assertNotIn("secret prompt", message)

    def test_provider_tries_fallback_model_after_timeout(self):
        seen = []

        def runner(cmd, stdin, timeout):
            seen.append(cmd)
            if "fallback/model" in cmd:
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    '{"thesis":"Fallback after timeout","confidence":0.5,"trades":[]}',
                    "",
                )
            raise subprocess.TimeoutExpired(cmd, timeout)

        provider = OpenCodeProvider(
            model="slow/model",
            fallback_models=["fallback/model"],
            variant="medium",
            command_runner=runner,
        )
        provider.readiness_errors = lambda: []  # type: ignore[method-assign]

        decision = provider.request_trade_decision("prompt")

        self.assertEqual(decision.thesis, "Fallback after timeout")
        self.assertIn("slow/model", seen[0])
        self.assertIn("fallback/model", seen[-1])


if __name__ == "__main__":
    unittest.main()
