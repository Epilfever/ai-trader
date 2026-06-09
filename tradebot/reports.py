from __future__ import annotations

import json
from pathlib import Path

from tradebot.models import CycleReport


def write_jsonl_report(report: CycleReport, report_dir: Path) -> Path:
    report_dir.mkdir(parents=True, exist_ok=True)
    path = report_dir / "cycles.jsonl"
    with path.open("a") as handle:
        handle.write(json.dumps(report.to_dict(), sort_keys=True) + "\n")
    return path


def write_manual_order_report(report: CycleReport, report_dir: Path) -> Path:
    report_dir.mkdir(parents=True, exist_ok=True)
    path = report_dir / "manual_orders.md"
    lines = [
        "# Manual Order Ticket",
        "",
        f"Generated: {report.generated_at.isoformat()}",
        f"Mode: {report.mode}",
        f"Account equity: ${report.account.equity:,.2f}",
        f"Cash: ${report.account.cash:,.2f}",
        "",
    ]
    if not report.proposed:
        lines.append("No orders proposed.")
    else:
        lines.extend(["| Symbol | Side | Quantity | Limit | Notional | Reason |", "| --- | --- | ---: | ---: | ---: | --- |"])
        for order in report.proposed:
            lines.append(
                "| "
                f"{order.symbol} | {order.side.value.upper()} | {order.qty or 0:.6f} | "
                f"${order.limit_price or 0:,.2f} | ${order.notional:,.2f} | {order.reason} |"
            )
    if report.rejected:
        lines.extend(["", "## Rejected", ""])
        for rejection in report.rejected:
            lines.append(f"- {rejection.intent.symbol}: {rejection.reason}")
    path.write_text("\n".join(lines) + "\n")
    return path

