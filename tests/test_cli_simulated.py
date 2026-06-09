import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime
from io import StringIO
import json
from pathlib import Path

from tradebot.cli import main
from tradebot.models import Account, CycleReport


CONFIG = """
report_dir = "{report_dir}"
database_path = "{database_path}"

[strategy]
rebalance_threshold_pct = 0.01

[strategy.target_allocations]
SPY = 0.25

[risk]
max_order_notional = 50000
max_position_pct = 0.50
cash_reserve_pct = 0.10
min_trade_notional = 25
price_slippage_pct = 0.003
allow_buys = true
allow_sells = true

[simulated]
initial_cash = 100000

[simulated.prices]
SPY = 500
"""


class CliSimulatedTests(unittest.TestCase):
    def test_run_cycle_execute_writes_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "config.toml"
            report_dir = Path(tmp) / "reports"
            config_path.write_text(CONFIG.format(report_dir=report_dir, database_path=Path(tmp) / "db.sqlite3"))

            code = main([
                "--config",
                str(config_path),
                "--broker",
                "simulated",
                "run-cycle",
                "--execute",
            ])

            self.assertEqual(code, 0)
            self.assertTrue((report_dir / "cycles.jsonl").exists())

    def test_manual_ticket_writes_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "config.toml"
            report_dir = Path(tmp) / "reports"
            config_path.write_text(CONFIG.format(report_dir=report_dir, database_path=Path(tmp) / "db.sqlite3"))

            code = main([
                "--config",
                str(config_path),
                "--broker",
                "simulated",
                "manual-ticket",
            ])

            self.assertEqual(code, 0)
            self.assertTrue((report_dir / "manual_orders.md").exists())

    def test_behavior_command_persists_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "config.toml"
            report_dir = Path(tmp) / "reports"
            behavior_path = Path(tmp) / "ai_behavior.json"
            config_path.write_text(
                f'ai_behavior_path = "{behavior_path}"\n'
                + CONFIG.format(report_dir=report_dir, database_path=Path(tmp) / "db.sqlite3")
            )

            code = main([
                "--config",
                str(config_path),
                "--broker",
                "simulated",
                "behavior",
                "--json",
                "--set-json",
                '{"goal":"Test goal","prompt_preset":"capital_preservation","prefer_options":false}',
            ])

            self.assertEqual(code, 0)
            self.assertTrue(behavior_path.exists())
            self.assertIn('"goal": "Test goal"', behavior_path.read_text())
            self.assertIn('"prompt_preset": "capital_preservation"', behavior_path.read_text())

    def test_fixed_daemon_remains_backward_compatible(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "config.toml"
            report_dir = Path(tmp) / "reports"
            config_path.write_text(CONFIG.format(report_dir=report_dir, database_path=Path(tmp) / "db.sqlite3"))

            code = main([
                "--config",
                str(config_path),
                "--broker",
                "simulated",
                "daemon",
                "--execute",
                "--max-cycles",
                "1",
                "--interval-seconds",
                "1",
                "--auto-mode",
                "fixed",
            ])

            self.assertEqual(code, 0)
            self.assertTrue((report_dir / "cycles.jsonl").exists())

    def test_smart_daemon_dry_run_scheduler_emits_no_orders(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "config.toml"
            report_dir = Path(tmp) / "reports"
            config_path.write_text(CONFIG.format(report_dir=report_dir, database_path=Path(tmp) / "db.sqlite3"))
            output = StringIO()

            with redirect_stdout(output):
                code = main([
                    "--config",
                    str(config_path),
                    "--broker",
                    "simulated",
                    "daemon",
                    "--auto-mode",
                    "smart",
                    "--dry-run-scheduler",
                    "--json-events",
                ])

            self.assertEqual(code, 0)
            self.assertIn('"event": "scheduler"', output.getvalue())
            self.assertFalse((report_dir / "cycles.jsonl").exists())

    def test_smart_daemon_runs_one_simulated_cycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "config.toml"
            report_dir = Path(tmp) / "reports"
            config_path.write_text(CONFIG.format(report_dir=report_dir, database_path=Path(tmp) / "db.sqlite3"))

            code = main([
                "--config",
                str(config_path),
                "--broker",
                "simulated",
                "daemon",
                "--execute",
                "--strategy",
                "rebalance",
                "--auto-mode",
                "smart",
                "--max-cycles",
                "1",
                "--json-events",
            ])

            self.assertEqual(code, 0)
            self.assertTrue((report_dir / "cycles.jsonl").exists())

    def test_harness_eval_uses_latest_ai_cycle_not_latest_rebalance(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "config.toml"
            report_dir = Path(tmp) / "reports"
            report_dir.mkdir()
            config_path.write_text(CONFIG.format(report_dir=report_dir, database_path=Path(tmp) / "db.sqlite3"))
            ai_report = CycleReport(
                broker="simulated",
                mode="dry-run",
                generated_at=datetime(2026, 1, 1, tzinfo=UTC),
                account=Account(cash=100_000, equity=100_000, buying_power=100_000),
                orders=[],
                rejected=[],
                proposed=[],
                strategy="ai",
                ai_thesis="AI cycle.",
            ).to_dict()
            rebalance_report = CycleReport(
                broker="simulated",
                mode="dry-run",
                generated_at=datetime(2026, 1, 2, tzinfo=UTC),
                account=Account(cash=100_000, equity=100_000, buying_power=100_000),
                orders=[],
                rejected=[],
                proposed=[],
                strategy="rebalance",
            ).to_dict()
            (report_dir / "cycles.jsonl").write_text(
                "\n".join(json.dumps(item) for item in [ai_report, rebalance_report])
            )
            output = StringIO()

            with redirect_stdout(output):
                code = main([
                    "--config",
                    str(config_path),
                    "--broker",
                    "simulated",
                    "harness-eval",
                    "--json",
                ])

            self.assertEqual(code, 0)
            payload = json.loads(output.getvalue())
            self.assertNotIn("No cycle available", payload["notes"])


if __name__ == "__main__":
    unittest.main()
