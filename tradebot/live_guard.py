from __future__ import annotations

import os

from tradebot.config import AppConfig
from tradebot.models import Account


def validate_live_execution(
    *,
    config: AppConfig,
    broker_name: str,
    execute: bool,
    strategy_name: str,
    account: Account | None = None,
    cli_ack: bool = False,
    autonomous: bool = False,
) -> list[str]:
    if not execute or broker_name != "alpaca" or config.alpaca.paper:
        return []

    errors: list[str] = []
    live = config.live_trading
    if not live.enabled:
        errors.append("Live trading is locked; set [live_trading].enabled = true")
    if config.permissions.paper_only:
        errors.append("permissions.paper_only = true blocks live order submission")
    if live.require_cli_ack and not cli_ack:
        errors.append("Pass --i-understand-real-money-risk for live order submission")
    env_value = os.getenv(live.acknowledgement_env, "")
    if env_value != live.acknowledgement_phrase:
        errors.append(
            f"Set {live.acknowledgement_env}={live.acknowledgement_phrase} for live order submission"
        )
    if autonomous and not live.allow_autonomous:
        errors.append("Live autonomous mode is locked; set [live_trading].allow_autonomous = true")
    if strategy_name == "ai" and not live.allow_ai_strategy:
        errors.append("Live AI strategy is locked; set [live_trading].allow_ai_strategy = true")
    if account and live.max_account_equity > 0 and account.equity > live.max_account_equity:
        errors.append(
            f"Account equity ${account.equity:,.2f} exceeds live_trading.max_account_equity "
            f"${live.max_account_equity:,.2f}"
        )
    return errors
