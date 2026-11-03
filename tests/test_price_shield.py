"""Tests for the price shield (tarcza): shield.py logic, sensors, switch."""
import asyncio
import os
import sys
import unittest
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

# Mock Home Assistant modules BEFORE importing from custom_components
mock_ha = MagicMock()
sys.modules["homeassistant"] = mock_ha
sys.modules["homeassistant.components"] = MagicMock()
sys.modules["homeassistant.components.sensor"] = MagicMock()
sys.modules["homeassistant.components.binary_sensor"] = MagicMock()
sys.modules["homeassistant.components.switch"] = MagicMock()
sys.modules["homeassistant.config_entries"] = MagicMock()
sys.modules["homeassistant.const"] = MagicMock()
sys.modules["homeassistant.core"] = MagicMock()
sys.modules["homeassistant.helpers"] = MagicMock()
sys.modules["homeassistant.helpers.entity_platform"] = MagicMock()
sys.modules["homeassistant.helpers.entity_registry"] = MagicMock()
sys.modules["homeassistant.helpers.restore_state"] = MagicMock()
sys.modules["homeassistant.helpers.update_coordinator"] = MagicMock()
sys.modules["homeassistant.helpers.event"] = MagicMock()
sys.modules["homeassistant.util"] = MagicMock()
sys.modules["voluptuous"] = MagicMock()


# Real classes as bases (subclassing a MagicMock instance does not work)
class MockSensorEntity:
    pass


class MockBinarySensorEntity:
    pass


class MockSwitchEntity:
    pass


class MockRestoreEntity:
    pass


class MockCoordinatorEntity:
    def __init__(self, coord):
        self.coordinator = coord

    @property
    def available(self):
        return True


sys.modules["homeassistant.components.sensor"].SensorEntity = MockSensorEntity
sys.modules["homeassistant.components.binary_sensor"].BinarySensorEntity = MockBinarySensorEntity
sys.modules["homeassistant.components.switch"].SwitchEntity = MockSwitchEntity
sys.modules["homeassistant.helpers.restore_state"].RestoreEntity = MockRestoreEntity
sys.modules["homeassistant.helpers.update_coordinator"].CoordinatorEntity = MockCoordinatorEntity

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from custom_components.tge_rdn.shield import (
    ShieldConfig,
    ShieldTransformState,
    energy_price_netto,
    find_seller_tariff,
    resolve_shield,
    shield_applies,
    shield_form_defaults,
)
from custom_components.tge_rdn.const import *


def real_tariffs():
    from custom_components.tge_rdn.sensor import load_tariffs
    return load_tariffs()


NOW = datetime(2026, 11, 15, 12, 0)

PSTRYK = {CONF_DEALER: "Pstryk", CONF_DEALER_TARIFF: "Dynamic"}
TAURON = {CONF_DEALER: "Tauron Sprzedaż", CONF_DEALER_TARIFF: "Dynamic"}
PGE_STATIC = {CONF_DEALER: "PGE Obrót", CONF_DEALER_TARIFF: "G11"}


class TestShieldPure(unittest.TestCase):
    """shield.py has no HA dependencies."""

    def setUp(self):
        self.tariffs = real_tariffs()

    def test_pstryk_defaults(self):
        cfg = resolve_shield(dict(PSTRYK), self.tariffs)
        self.assertTrue(cfg.available)
        self.assertTrue(cfg.enabled)
        self.assertEqual(cfg.threshold_gr_kwh, 50)
        self.assertEqual(cfg.threshold_pln_mwh, 500)
        self.assertEqual(cfg.trade_fee_shield, 0)
        self.assertFalse(cfg.includes_exchange_fee)

    def test_tauron_defaults(self):
        cfg = resolve_shield(dict(TAURON), self.tariffs)
        self.assertTrue(cfg.available)
        self.assertFalse(cfg.enabled)
        self.assertEqual(cfg.threshold_gr_kwh, 55)
        self.assertEqual(cfg.threshold_pln_mwh, 550)
        self.assertEqual(cfg.trade_fee_shield, 19.10)

    def test_options_override(self):
        opts = dict(TAURON)
        opts[CONF_SHIELD_ENABLED] = True
        opts[CONF_SHIELD_THRESHOLD] = 52.5
        cfg = resolve_shield(opts, self.tariffs)
        self.assertTrue(cfg.enabled)
        self.assertEqual(cfg.threshold_pln_mwh, 525)

    def test_explicit_disable_on_pstryk(self):
        opts = dict(PSTRYK)
        opts[CONF_SHIELD_ENABLED] = False
        cfg = resolve_shield(opts, self.tariffs)
        self.assertTrue(cfg.available)
        self.assertFalse(cfg.enabled)

    def test_static_and_blockless_not_available(self):
        for base in (
            PGE_STATIC,
            {CONF_DEALER: "PGE Obrót", CONF_DEALER_TARIFF: "Dynamic"},  # dynamic, no block
            {CONF_DEALER: "NonExistent", CONF_DEALER_TARIFF: "G11"},
            {},
        ):
            opts = dict(base)
            opts[CONF_SHIELD_ENABLED] = True
            cfg = resolve_shield(opts, self.tariffs)
            self.assertFalse(cfg.available, base)
            self.assertFalse(cfg.enabled, base)

    def test_find_seller_tariff(self):
        t = find_seller_tariff(self.tariffs, "Pstryk", "Dynamic")
        self.assertTrue(t["is_dynamic"])
        self.assertIsNone(find_seller_tariff(self.tariffs, "Pstryk", "G11"))
        self.assertIsNone(find_seller_tariff(self.tariffs, None, "Dynamic"))

    def test_shield_applies(self):
        cfg = resolve_shield(dict(PSTRYK), self.tariffs)
        self.assertTrue(shield_applies(cfg, True, datetime(2026, 11, 20, 3, 0), NOW))
        # next month, "now" at the end of the month
        self.assertFalse(
            shield_applies(cfg, True, datetime(2026, 12, 1, 0, 0), datetime(2026, 11, 30, 15, 0))
        )
        # same month number, different year
        self.assertFalse(shield_applies(cfg, True, datetime(2027, 11, 15, 12, 0), NOW))
        # switch off
        self.assertFalse(shield_applies(cfg, False, NOW, NOW))
        # shield disabled
        off = resolve_shield({**PSTRYK, CONF_SHIELD_ENABLED: False}, self.tariffs)
        self.assertFalse(shield_applies(off, True, NOW, NOW))

    def test_form_defaults(self):
        prev = {**PSTRYK, CONF_SHIELD_ENABLED: False, CONF_SHIELD_THRESHOLD: 61.0}
        # unchanged dealer+tariff keeps previous values
        self.assertEqual(shield_form_defaults(prev, dict(PSTRYK), self.tariffs), (False, 61.0))
        # Pstryk -> Tauron uses JSON defaults, no carry-over
        new = {**TAURON, CONF_SHIELD_ENABLED: True, CONF_SHIELD_THRESHOLD: 50}
        self.assertEqual(shield_form_defaults(prev, new, self.tariffs), (False, 55))
        # fresh config flow
        self.assertEqual(shield_form_defaults({}, dict(PSTRYK), self.tariffs), (True, 50))
        # upgrade path: unchanged tariff, no stored shield options -> JSON defaults
        self.assertEqual(shield_form_defaults(dict(PSTRYK), dict(PSTRYK), self.tariffs), (True, 50))

    def test_energy_price_netto(self):
        cfg = resolve_shield(dict(PSTRYK), self.tariffs)
        self.assertEqual(energy_price_netto(300, 80, True, cfg, False), 380)
        self.assertEqual(energy_price_netto(-50, 80, True, cfg, False), 30)
        self.assertEqual(energy_price_netto(-50, 80, False, cfg, False), 80)
        self.assertEqual(energy_price_netto(300, 80, True, cfg, True), 580)
        self.assertEqual(energy_price_netto(900, 80, True, cfg, True), 580)
        incl = ShieldConfig(True, True, 50, True, 0.0)
        self.assertEqual(energy_price_netto(300, 80, True, incl, True), 500)

    def test_transform_state(self):
        state = ShieldTransformState()
        self.assertFalse(state.active)
        calls = []
        unsub = state.add_listener(lambda: calls.append(state.active))
        state.set_active(True)
        self.assertEqual(calls, [True])
        state.set_active(True)  # no change -> no call
        self.assertEqual(calls, [True])
        state.set_active(False)
        self.assertEqual(calls, [True, False])
        unsub()
        state.set_active(True)
        self.assertEqual(calls, [True, False])
        unsub()  # idempotent


if __name__ == "__main__":
    unittest.main()
