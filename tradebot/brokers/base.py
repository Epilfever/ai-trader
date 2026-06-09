from __future__ import annotations

from abc import ABC, abstractmethod

from tradebot.models import Account, OptionContract, OrderFill, OrderIntent, OrderResult, Position, Quote


class Broker(ABC):
    name: str

    @abstractmethod
    def get_account(self) -> Account:
        raise NotImplementedError

    @abstractmethod
    def list_positions(self) -> list[Position]:
        raise NotImplementedError

    @abstractmethod
    def get_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        raise NotImplementedError

    @abstractmethod
    def submit_order(self, intent: OrderIntent) -> OrderResult:
        raise NotImplementedError

    def validate_ready(self) -> list[str]:
        return []

    def get_order_fills(self, broker_order_ids: list[str]) -> dict[str, OrderFill]:
        """Return the broker-confirmed fill state for the given order ids.

        Keyed by broker_order_id. Implementations should omit ids the broker
        no longer knows about rather than raising. Default: no reconciliation
        support (returns empty), which callers treat as "nothing to update".
        """
        return {}

    def list_option_contracts(
        self,
        underlying_symbols: list[str],
        *,
        expiration_date_gte: str | None = None,
        expiration_date_lte: str | None = None,
        limit: int = 100,
    ) -> list[OptionContract]:
        return []

    def get_market_context(self, symbols: list[str]) -> dict:
        return {}
