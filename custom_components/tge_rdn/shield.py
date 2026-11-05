"""Price shield (tarcza) logic - pure Python, no Home Assistant imports.

The integration is only a data provider. The external EMS decides when the
"transformacja cen przez tarczę" is on (via the switch entity); here we only
describe the shield configuration and compute energy prices accordingly.
See docs/adr/0001-tarcza-sterowana-przez-ems.md.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable, List, Mapping, Optional, Tuple

from .const import (
    CONF_DEALER,
    CONF_DEALER_TARIFF,
    CONF_SHIELD_ENABLED,
    CONF_SHIELD_THRESHOLD,
)


@dataclass(frozen=True)
class ShieldConfig:
    """Resolved shield configuration for the selected seller tariff."""

    available: bool  # selected seller tariff is dynamic and has a price_shield block
    enabled: bool  # available AND user enabled it
    threshold_gr_kwh: float = 0.0
    includes_exchange_fee: bool = False
    trade_fee_shield: float = 0.0  # netto PLN/month

    @property
    def threshold_pln_mwh(self) -> float:
        """Threshold netto in PLN/MWh (options store gr/kWh)."""
        return self.threshold_gr_kwh * 10


def find_seller_tariff(
    tariffs_data: dict, dealer: Optional[str], tariff: Optional[str]
) -> Optional[dict]:
    """Return the seller tariff dict for (dealer, tariff) or None."""
    if not dealer or not tariff:
        return None
    for seller in tariffs_data.get("sellers", []):
        if seller.get("name") == dealer:
            for t in seller.get("tariffs", []):
                if t.get("name") == tariff:
                    return t
            return None
    return None


def _shield_block(tariffs_data: dict, dealer, tariff) -> Optional[dict]:
    """Return the price_shield block of a dynamic tariff, else None."""
    t = find_seller_tariff(tariffs_data, dealer, tariff)
    if not t or not t.get("is_dynamic", False):
        return None
    block = t.get("price_shield")
    return block if isinstance(block, dict) else None


def resolve_shield(options: Mapping, tariffs_data: dict) -> ShieldConfig:
    """Resolve the shield configuration from entry options and tariffs.json."""
    block = _shield_block(
        tariffs_data, options.get(CONF_DEALER), options.get(CONF_DEALER_TARIFF)
    )
    if block is None:
        return ShieldConfig(
            available=False,
            enabled=False,
            threshold_gr_kwh=0.0,
            includes_exchange_fee=False,
            trade_fee_shield=0.0,
        )

    if CONF_SHIELD_ENABLED in options:
        user_enabled = bool(options[CONF_SHIELD_ENABLED])
    else:
        user_enabled = bool(block.get("default_enabled", False))

    if options.get(CONF_SHIELD_THRESHOLD) is not None:
        threshold = float(options[CONF_SHIELD_THRESHOLD])
    else:
        threshold = float(block.get("threshold_netto_gr_kwh", 0))

    return ShieldConfig(
        available=True,
        enabled=user_enabled,
        threshold_gr_kwh=threshold,
        includes_exchange_fee=bool(block.get("includes_exchange_fee", False)),
        trade_fee_shield=float(block.get("trade_fee_shield", 0.0)),
    )


def shield_form_defaults(
    prev_options: Mapping, new_options: Mapping, tariffs_data: dict
) -> Tuple[bool, float]:
    """Defaults (enabled, threshold gr/kWh) for the shield form step.

    Previous option values are kept only if seller and seller tariff did not
    change; otherwise the tariffs.json defaults are used.
    """
    same_tariff = (
        prev_options.get(CONF_DEALER) == new_options.get(CONF_DEALER)
        and prev_options.get(CONF_DEALER_TARIFF) == new_options.get(CONF_DEALER_TARIFF)
    )
    if same_tariff:
        source = dict(prev_options)
        # keep the new dealer/tariff (equal anyway)
        source[CONF_DEALER] = new_options.get(CONF_DEALER)
        source[CONF_DEALER_TARIFF] = new_options.get(CONF_DEALER_TARIFF)
    else:
        source = {
            k: v
            for k, v in new_options.items()
            if k not in (CONF_SHIELD_ENABLED, CONF_SHIELD_THRESHOLD)
        }
    cfg = resolve_shield(source, tariffs_data)
    return cfg.enabled, cfg.threshold_gr_kwh


def shield_applies(
    config: ShieldConfig, transform_active: bool, when: datetime, now: datetime
) -> bool:
    """True if the shield transforms prices for the hour starting at `when`.

    Requires the shield to be enabled, the transform switch on, and the hour to
    be in the same calendar year+month as `now`.
    """
    if not config.enabled or not transform_active:
        return False
    return when.year == now.year and when.month == now.month


def energy_price_netto(
    tge_price: float,
    exchange_fee: float,
    negative_allowed: bool,
    config: ShieldConfig,
    applied: bool,
) -> float:
    """Energy price netto (PLN/MWh) for a dynamic seller tariff.

    While the shield is applied the price is flat = threshold (also in hours
    cheaper than the threshold - never min()), see the ADR.
    """
    if applied:
        return shield_price_netto(exchange_fee, config)
    return market_price_netto(tge_price, exchange_fee, negative_allowed)


def market_price_netto(
    tge_price: float, exchange_fee: float, negative_allowed: bool
) -> float:
    """Market energy price netto (PLN/MWh): TGE price + seller margin, never shielded."""
    base = tge_price if negative_allowed else max(0, tge_price)
    return base + exchange_fee


def shield_price_netto(exchange_fee: float, config: ShieldConfig) -> float:
    """Flat energy price netto (PLN/MWh) charged during the shield transform."""
    if config.includes_exchange_fee:
        return config.threshold_pln_mwh
    return config.threshold_pln_mwh + exchange_fee


class ShieldTransformState:
    """Runtime holder for the transform switch state, shared by platforms of one entry."""

    def __init__(self) -> None:
        self.active: bool = False
        self._listeners: List[Callable[[], None]] = []

    def set_active(self, value: bool) -> None:
        """Update the state; notify listeners only if it changed."""
        value = bool(value)
        if value == self.active:
            return
        self.active = value
        for cb in list(self._listeners):
            cb()

    def add_listener(self, cb: Callable[[], None]) -> Callable[[], None]:
        """Register a change listener; returns an unsubscribe function."""
        self._listeners.append(cb)

        def _unsubscribe() -> None:
            if cb in self._listeners:
                self._listeners.remove(cb)

        return _unsubscribe
