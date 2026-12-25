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


class MockCoordinator:
    def __init__(self, data=None):
        self.data = data if data is not None else {}


class MockEntry:
    def __init__(self, options):
        self.entry_id = "test_entry"
        self.options = options


DIST = {CONF_DISTRIBUTOR: "PGE Dystrybucja", CONF_DIST_TARIFF: "G11", CONF_VAT_RATE: 0.23}
DIST_G11 = 389.59


def make_options(seller=PSTRYK, **extra):
    opts = dict(seller)
    opts.update(DIST)
    if seller is PSTRYK:
        opts[CONF_EXCHANGE_FEE] = 80.0
    opts.update(extra)
    return opts


def make_sensor(options=None, active=False, now=NOW, tariffs_data=None, data=None,
                sensor_type="current_price"):
    """Build a TGERDNSensor with an overridable clock and a shield state."""
    from custom_components.tge_rdn.sensor import TGERDNSensor
    state = ShieldTransformState()
    state.set_active(active)
    sensor = TGERDNSensor(
        MockCoordinator(data), MockEntry(options or make_options()), sensor_type,
        tariffs_data, state,
    )
    sensor._now = lambda: now
    return sensor, state


class TestSensorPricing(unittest.TestCase):
    """TGERDNSensor pricing with the price shield (Pstryk Dynamic, fee 80)."""

    def test_switch_off_raw_pricing(self):
        sensor, _ = make_sensor(active=False)
        b = sensor._price_breakdown(300, NOW)
        self.assertEqual(b["price_energy_netto"], 380)
        self.assertFalse(b["shield_applied"])
        self.assertAlmostEqual(
            sensor._compute_total(300, NOW), (380 + DIST_G11) * 1.23, places=4
        )

    def test_switch_on_flat_threshold(self):
        sensor, _ = make_sensor(active=True)
        b = sensor._price_breakdown(300, NOW)
        self.assertEqual(b["price_energy_netto"], 580)
        self.assertTrue(b["shield_applied"])
        # (580 + 389.59) * 1.23 = 1192.5957 (the plan text says 1190.5957, an arithmetic slip)
        self.assertAlmostEqual(sensor._compute_total(300, NOW), (580 + DIST_G11) * 1.23, places=4)
        self.assertAlmostEqual(sensor._compute_total(300, NOW), 1192.5957, places=4)

    def test_flat_price_regardless_of_tge(self):
        sensor, _ = make_sensor(active=True)
        for tge in (900, -50, 0, 300):
            self.assertEqual(sensor._price_breakdown(tge, NOW)["price_energy_netto"], 580, tge)

    def test_includes_exchange_fee(self):
        import copy
        tariffs = copy.deepcopy(real_tariffs())
        t = find_seller_tariff(tariffs, "Pstryk", "Dynamic")
        t["price_shield"]["includes_exchange_fee"] = True
        sensor, _ = make_sensor(active=True, tariffs_data=tariffs)
        self.assertEqual(sensor._price_breakdown(300, NOW)["price_energy_netto"], 500)

    def test_shield_disabled_in_options(self):
        sensor, _ = make_sensor(
            make_options(**{CONF_SHIELD_ENABLED: False}), active=True, data={"today": None}
        )
        b = sensor._price_breakdown(300, NOW)
        self.assertEqual(b["price_energy_netto"], 380)
        self.assertFalse(b["shield_applied"])
        self.assertIs(sensor.extra_state_attributes["buying_flat_price"], False)

    def test_daily_flat_price_attributes_follow_g13_and_shield(self) -> None:
        options = make_options(**{
            CONF_DISTRIBUTOR: "Tauron Dystrybucja",
            CONF_DIST_TARIFF: "G13",
        })
        sensor, state = make_sensor(
            options, now=datetime(2026, 12, 25, 19, 43), data={"today": None}
        )
        attrs = sensor.extra_state_attributes
        self.assertIs(attrs["distribution_flat_price"], True)
        self.assertIs(attrs["buying_flat_price"], False)

        state.set_active(True)
        attrs = sensor.extra_state_attributes
        self.assertIs(attrs["distribution_flat_price"], True)
        self.assertIs(attrs["buying_flat_price"], True)

        sensor._now = lambda: datetime(2026, 12, 28, 0, 0)
        attrs = sensor.extra_state_attributes
        self.assertIs(attrs["distribution_flat_price"], False)
        self.assertIs(attrs["buying_flat_price"], True)

    def test_month_boundary(self):
        now = datetime(2026, 10, 31, 15, 0)
        sensor, _ = make_sensor(active=True, now=now)
        tomorrow = datetime(2026, 11, 1, 10, 0)
        b = sensor._price_breakdown(300, tomorrow)
        self.assertFalse(b["shield_applied"])
        self.assertEqual(b["price_energy_netto"], 380)
        today_hour = datetime(2026, 10, 31, 20, 0)
        b = sensor._price_breakdown(300, today_hour)
        self.assertTrue(b["shield_applied"])
        self.assertEqual(b["price_energy_netto"], 580)

    def test_attributes_under_transform(self):
        prices = {h: 100.0 + h * 10 for h in range(1, 25)}
        prices[3] = -50.0
        data = {
            "today": {
                "date": "2026-11-15", "total_hours": 24, "average_price": 1.0,
                "hourly_data": [
                    {"hour": h, "time": datetime(2026, 11, 15, h - 1).isoformat(), "price": p}
                    for h, p in prices.items()
                ],
            },
            "tomorrow": {
                "date": "2026-11-16", "total_hours": 1, "average_price": 1.0,
                "hourly_data": [
                    {"hour": 1, "time": datetime(2026, 11, 16, 0).isoformat(), "price": 77.0}
                ],
            },
            "last_update": NOW,
        }
        sensor, _ = make_sensor(active=True, data=data)
        attrs = sensor.extra_state_attributes
        rows = attrs["prices_today_gross"]
        self.assertEqual(len(rows), 24)
        for row in rows:
            self.assertEqual(row["price_tge"], prices[row["hour"]])  # raw
            self.assertTrue(row["shield_applied"])
            self.assertEqual(row["exchange_fee"], 80.0)
            self.assertEqual(row["price_energy_netto"], 580)
            self.assertIn("distribution_zone", row)
            self.assertEqual(row["distribution_netto"], DIST_G11)
        self.assertEqual(
            list(rows[0].keys()),
            ["hour", "time", "price_tge", "exchange_fee", "price_energy_netto",
             "price_energy_market_netto", "price_energy_shield_netto",
             "shield_applied", "distribution_zone", "distribution_netto",
             "price_gross_pln_mwh", "price_gross"],
        )
        self.assertEqual(rows[0]["price_gross_pln_mwh"], round((580 + DIST_G11) * 1.23, 2))
        self.assertEqual(attrs["prices_tomorrow_gross"][0]["price_tge"], 77.0)
        self.assertTrue(attrs["prices_tomorrow_gross"][0]["shield_applied"])
        self.assertTrue(attrs["shield_transform_active"])
        self.assertTrue(attrs["shield_enabled"])
        self.assertEqual(attrs["shield_threshold_netto_pln_mwh"], 500)
        self.assertFalse(attrs["shield_includes_exchange_fee"])
        self.assertEqual(attrs["vat_rate"], 0.23)

    def test_static_seller_unaffected(self):
        opts = make_options(PGE_STATIC)
        opts[CONF_SHIELD_ENABLED] = True
        for active in (False, True):
            sensor, _ = make_sensor(opts, active=active)
            b = sensor._price_breakdown(300, NOW)
            self.assertEqual(b["exchange_fee"], 0)
            self.assertAlmostEqual(b["price_energy_netto"], 504.07)
            self.assertFalse(b["shield_applied"])
            attrs = sensor.extra_state_attributes if sensor.coordinator.data else {}
            self.assertEqual(attrs, {})
        sensor, _ = make_sensor(opts, active=True, data={"today": None, "last_update": NOW})
        attrs = sensor.extra_state_attributes
        self.assertFalse(attrs["shield_transform_active"])
        self.assertIsNone(attrs["shield_threshold_netto_pln_mwh"])


def hour_data(price, now=NOW):
    """Coordinator data with a single price valid for the current hour."""
    return {
        "today": {
            "date": now.date().isoformat(), "total_hours": 1, "average_price": 1.0,
            "hourly_data": [{"hour": now.hour + 1, "time": now.isoformat(), "price": price}],
        },
        "last_update": now,
    }


class TestComponentPriceSensors(unittest.TestCase):
    """Gross component prices: inputs for the two EMS cost counters (market vs shield)."""

    VAT = 1.23

    def sensor(self, sensor_type, tge=300.0, active=False, options=None):
        opts = options or make_options(**{CONF_UNIT: UNIT_PLN_MWH})
        s, _ = make_sensor(opts, active=active, data=hour_data(tge), sensor_type=sensor_type)
        return s

    def test_market_price_ignores_transform(self):
        for active in (False, True):
            s = self.sensor("current_energy_price_market", active=active)
            self.assertAlmostEqual(s.state, (300 + 80) * self.VAT, places=4)

    def test_market_price_allows_negative_tge_for_pstryk(self):
        # Pstryk allows negative prices: market = TGE + fee, no clamp
        s = self.sensor("current_energy_price_market", tge=-50.0)
        self.assertAlmostEqual(s.state, (-50 + 80) * self.VAT, places=4)

    def test_shield_price_is_flat_and_independent_of_tge_and_switch(self):
        for active in (False, True):
            for tge in (900.0, -50.0, 300.0):
                s = self.sensor("shield_energy_price", tge=tge, active=active)
                self.assertAlmostEqual(s.state, (500 + 80) * self.VAT, places=4)

    def test_energy_price_follows_transform(self):
        self.assertAlmostEqual(
            self.sensor("current_energy_price", active=False).state, 380 * self.VAT, places=4)
        self.assertAlmostEqual(
            self.sensor("current_energy_price", active=True).state, 580 * self.VAT, places=4)

    def test_energy_equals_market_or_shield_depending_on_switch(self):
        off = self.sensor("current_energy_price", active=False).state
        on = self.sensor("current_energy_price", active=True).state
        self.assertEqual(off, self.sensor("current_energy_price_market").state)
        self.assertEqual(on, self.sensor("shield_energy_price").state)

    def test_distribution_independent_of_shield(self):
        for active in (False, True):
            s = self.sensor("current_distribution_price", active=active)
            self.assertAlmostEqual(s.state, DIST_G11 * self.VAT, places=4)

    def test_energy_plus_distribution_equals_current_price(self):
        for active in (False, True):
            total = self.sensor("current_price", active=active).state
            parts = (
                self.sensor("current_energy_price", active=active).state
                + self.sensor("current_distribution_price", active=active).state
            )
            self.assertAlmostEqual(total, parts, places=4)

    def test_shield_price_includes_exchange_fee_flag(self):
        import copy
        tariffs = copy.deepcopy(real_tariffs())
        find_seller_tariff(tariffs, "Pstryk", "Dynamic")["price_shield"]["includes_exchange_fee"] = True
        s, _ = make_sensor(make_options(**{CONF_UNIT: UNIT_PLN_MWH}), tariffs_data=tariffs,
                           data=hour_data(300.0), sensor_type="shield_energy_price")
        self.assertAlmostEqual(s.state, 500 * self.VAT, places=4)

    def test_shield_price_unavailable_when_shield_disabled(self):
        opts = make_options(**{CONF_UNIT: UNIT_PLN_MWH, CONF_SHIELD_ENABLED: False})
        s = self.sensor("shield_energy_price", options=opts)
        self.assertFalse(s.available)
        self.assertIsNone(s.state)  # never a fake 0

    def test_static_seller_has_no_shield_price_and_market_equals_energy(self):
        opts = make_options(PGE_STATIC, **{CONF_UNIT: UNIT_PLN_MWH, CONF_SHIELD_ENABLED: True})
        shield = self.sensor("shield_energy_price", options=opts)
        self.assertIsNone(shield.state)
        market = self.sensor("current_energy_price_market", options=opts)
        energy = self.sensor("current_energy_price", options=opts)
        self.assertAlmostEqual(market.state, 504.07 * self.VAT, places=4)
        self.assertEqual(market.state, energy.state)

    def test_unit_conversion(self):
        opts = make_options(**{CONF_UNIT: UNIT_PLN_KWH})
        s = self.sensor("current_energy_price_market", options=opts)
        self.assertAlmostEqual(s.state, (300 + 80) * self.VAT / 1000, places=6)

    def test_hourly_attributes_expose_market_and_shield_netto(self):
        s = self.sensor("current_price", active=True)
        row = s.extra_state_attributes["prices_today_gross"][0]
        self.assertEqual(row["price_energy_netto"], 580)
        self.assertEqual(row["price_energy_market_netto"], 380)
        self.assertEqual(row["price_energy_shield_netto"], 580)

    def test_pure_helpers(self):
        from custom_components.tge_rdn.shield import market_price_netto, shield_price_netto
        cfg = resolve_shield(dict(PSTRYK), real_tariffs())
        self.assertEqual(market_price_netto(-50, 80, True), 30)
        self.assertEqual(market_price_netto(-50, 80, False), 80)
        self.assertEqual(shield_price_netto(80, cfg), 580)
        self.assertEqual(shield_price_netto(80, ShieldConfig(True, True, 50, True, 0.0)), 500)


class TestFeesAndThreshold(unittest.TestCase):
    def setUp(self):
        self.tariffs = real_tariffs()

    def fee_sensor(self, options):
        from custom_components.tge_rdn.sensor import TGEFixedFeeSensor
        return TGEFixedFeeSensor(
            MockEntry(options), "trade_fee", "Trade Fee", CONF_TRADE_FEE, 0.0, self.tariffs
        )

    def test_trade_fee_with_shield(self):
        s = self.fee_sensor(make_options(TAURON, **{CONF_SHIELD_ENABLED: True}))
        self.assertAlmostEqual(s.native_value, (0 + 19.10) * 1.23, places=6)
        attrs = s.extra_state_attributes
        self.assertEqual(attrs["trade_fee_base"], 0)
        self.assertEqual(attrs["trade_fee_shield"], 19.10)

    def test_trade_fee_shield_disabled(self):
        s = self.fee_sensor(make_options(TAURON))
        self.assertEqual(s.native_value, 0)
        self.assertEqual(s.extra_state_attributes["trade_fee_shield"], 0)

    def test_other_fee_untouched(self):
        from custom_components.tge_rdn.sensor import TGEFixedFeeSensor
        s = TGEFixedFeeSensor(
            MockEntry(make_options(TAURON, **{CONF_SHIELD_ENABLED: True})),
            "capacity_fee", "Capacity Fee", CONF_CAPACITY_FEE, 0.0, self.tariffs,
        )
        self.assertEqual(s.extra_state_attributes, {})

    def test_threshold_sensor(self):
        from custom_components.tge_rdn.sensor import TGEShieldThresholdSensor
        s = TGEShieldThresholdSensor(MockEntry(make_options()), self.tariffs)
        self.assertTrue(s.available)
        self.assertEqual(s.native_value, 500)
        self.assertEqual(s.state, 500)
        self.assertEqual(s.extra_state_attributes["threshold_gr_kwh"], 50)
        self.assertEqual(s.extra_state_attributes["seller"], "Pstryk")
        self.assertEqual(s._attr_native_unit_of_measurement, "PLN/MWh")
        self.assertEqual(s._attr_unique_id, f"{DOMAIN}_test_entry_{SENSOR_SHIELD_THRESHOLD}")

    def test_threshold_sensor_unavailable_when_disabled(self):
        from custom_components.tge_rdn.sensor import TGEShieldThresholdSensor
        s = TGEShieldThresholdSensor(MockEntry(make_options(TAURON)), self.tariffs)
        self.assertFalse(s.available)
        self.assertIsNone(s.native_value)  # never 0


class TestShieldBinarySensors(unittest.TestCase):
    def setUp(self):
        self.tariffs = real_tariffs()

    def shield_active(self, options):
        from custom_components.tge_rdn.binary_sensor import TGEShieldActiveBinarySensor
        return TGEShieldActiveBinarySensor(MockEntry(options), self.tariffs, ShieldTransformState())

    def hourly(self, options, active):
        from custom_components.tge_rdn.binary_sensor import TGEHourlyEnergyPriceBinarySensor
        state = ShieldTransformState()
        state.set_active(active)
        return TGEHourlyEnergyPriceBinarySensor(MockEntry(options), self.tariffs, state), state

    def test_shield_active(self):
        s = self.shield_active(dict(PSTRYK))
        self.assertTrue(s.is_on)
        self.assertTrue(s.extra_state_attributes["available_for_tariff"])
        self.assertEqual(s.extra_state_attributes["threshold_gr_kwh"], 50)
        self.assertEqual(s._attr_unique_id, f"{DOMAIN}_test_entry_{SENSOR_SHIELD_ACTIVE}")
        self.assertFalse(self.shield_active(dict(TAURON)).is_on)
        self.assertTrue(self.shield_active({**TAURON, CONF_SHIELD_ENABLED: True}).is_on)
        static = self.shield_active({**PGE_STATIC, CONF_SHIELD_ENABLED: True})
        self.assertFalse(static.is_on)
        self.assertFalse(static.extra_state_attributes["available_for_tariff"])

    def test_hourly_energy_price(self):
        s, state = self.hourly(dict(PSTRYK), active=False)
        self.assertTrue(s.is_on)
        state.set_active(True)
        self.assertFalse(s.is_on)
        # shield disabled in options: switch has no effect
        s, _ = self.hourly({**PSTRYK, CONF_SHIELD_ENABLED: False}, active=True)
        self.assertTrue(s.is_on)
        # static tariff: never hourly
        s, _ = self.hourly(dict(PGE_STATIC), active=False)
        self.assertFalse(s.is_on)
        # dynamic tariff without shield block
        s, _ = self.hourly({CONF_DEALER: "PGE Obrót", CONF_DEALER_TARIFF: "Dynamic"}, active=True)
        self.assertTrue(s.is_on)
        self.assertEqual(s._attr_unique_id, f"{DOMAIN}_test_entry_{SENSOR_HOURLY_ENERGY_PRICE}")

    def test_hourly_registers_listener(self):
        from custom_components.tge_rdn import binary_sensor as bs
        s, state = self.hourly(dict(PSTRYK), active=False)
        removers = []
        s.async_write_ha_state = MagicMock()
        s.async_on_remove = removers.append
        # base class may or may not provide async_added_to_hass depending on which
        # test module stubbed it first
        with patch.object(bs.BinarySensorEntity, "async_added_to_hass", AsyncMock(), create=True):
            asyncio.run(s.async_added_to_hass())
        state.set_active(True)
        s.async_write_ha_state.assert_called_once()
        self.assertEqual(len(removers), 1)
        removers[0]()  # unsubscribe
        state.set_active(False)
        s.async_write_ha_state.assert_called_once()


class TestShieldTransformSwitch(unittest.TestCase):
    def setUp(self):
        self.tariffs = real_tariffs()

    def make_switch(self, options=None):
        from custom_components.tge_rdn.switch import TGEShieldTransformSwitch
        state = ShieldTransformState()
        sw = TGEShieldTransformSwitch(MockEntry(options or dict(PSTRYK)), self.tariffs, state)
        sw.async_write_ha_state = MagicMock()
        return sw, state

    def test_identity(self):
        sw, _ = self.make_switch()
        self.assertEqual(sw._attr_unique_id, f"{DOMAIN}_test_entry_{SWITCH_SHIELD_TRANSFORM}")
        self.assertEqual(sw._attr_name, "Transformacja cen przez tarczę")
        self.assertEqual(sw._attr_icon, "mdi:shield-sync")

    def test_turn_on_off(self):
        sw, state = self.make_switch()
        notified = []
        state.add_listener(lambda: notified.append(state.active))
        self.assertFalse(sw.is_on)
        asyncio.run(sw.async_turn_on())
        self.assertTrue(state.active)
        self.assertTrue(sw.is_on)
        asyncio.run(sw.async_turn_off())
        self.assertFalse(state.active)
        self.assertFalse(sw.is_on)
        self.assertEqual(notified, [True, False])
        self.assertEqual(sw.async_write_ha_state.call_count, 2)

    def run_added(self, sw, last_state):
        from custom_components.tge_rdn import switch as sw_mod
        removers = []
        sw.async_on_remove = removers.append
        sw.async_get_last_state = AsyncMock(return_value=last_state)
        with patch.object(sw_mod.SwitchEntity, "async_added_to_hass", AsyncMock(), create=True):
            asyncio.run(sw.async_added_to_hass())
        return removers

    def test_restore_on(self):
        sw, state = self.make_switch()
        removers = self.run_added(sw, MagicMock(state="on"))
        self.assertTrue(state.active)
        self.assertEqual(len(removers), 1)
        # listener re-renders the switch on EMS changes
        sw.async_write_ha_state.reset_mock()
        state.set_active(False)
        sw.async_write_ha_state.assert_called_once()

    def test_restore_off_or_missing(self):
        for last in (MagicMock(state="off"), MagicMock(state="unavailable"), None):
            sw, state = self.make_switch()
            self.run_added(sw, last)
            self.assertFalse(state.active)

    def test_available_follows_shield_enabled(self):
        sw, _ = self.make_switch(dict(PSTRYK))
        self.assertTrue(sw.available)
        sw, state = self.make_switch({**PSTRYK, CONF_SHIELD_ENABLED: False})
        self.assertFalse(sw.available)
        # state is kept while unavailable
        asyncio.run(sw.async_turn_on())
        self.assertTrue(sw.is_on)
        sw, _ = self.make_switch(dict(TAURON))
        self.assertFalse(sw.available)

    def test_unavailable_switch_has_no_price_effect(self):
        sensor, state = make_sensor(make_options(**{CONF_SHIELD_ENABLED: False}), active=False)
        state.set_active(True)
        self.assertEqual(sensor._price_breakdown(300, NOW)["price_energy_netto"], 380)


if __name__ == "__main__":
    unittest.main()


class TestFetchTgeDay(unittest.TestCase):
    """fetch_tge_day: network-level failures become FetchError (-> backoff)."""

    def setUp(self):
        from custom_components.tge_rdn import sensor
        from custom_components.tge_rdn.price_cache import FetchError
        self.sensor = sensor
        self.FetchError = FetchError
        self.target = datetime(2025, 11, 22)

    def _response(self, status=200, text=""):
        r = MagicMock()
        r.status_code = status
        r.text = text
        return r

    def test_timeout_raises_fetch_error(self):
        import requests
        with patch.object(self.sensor.requests, "get", side_effect=requests.Timeout("read timeout")):
            with self.assertRaises(self.FetchError):
                self.sensor.fetch_tge_day(self.target)

    def test_http_403_raises_fetch_error(self):
        with patch.object(self.sensor.requests, "get", return_value=self._response(403)):
            with self.assertRaises(self.FetchError):
                self.sensor.fetch_tge_day(self.target)

    def test_page_without_table_raises_fetch_error(self):
        page = "<html><body>Checking your browser...</body></html>"
        with patch.object(self.sensor.requests, "get", return_value=self._response(200, page)):
            with self.assertRaises(self.FetchError):
                self.sensor.fetch_tge_day(self.target)

    def test_sample_page_parses(self):
        path = os.path.join(os.path.dirname(__file__), "tge_page_sample.html")
        with open(path, encoding="utf-8") as f:
            page = f.read()
        with patch.object(self.sensor.requests, "get", return_value=self._response(200, page)):
            day = self.sensor.fetch_tge_day(self.target)
        # the saved sample is truncated: it contains only the H01 row
        self.assertEqual(day["date"], "2025-11-22")
        self.assertEqual(day["hourly_data"][0]["hour"], 1)

    def test_date_not_on_page_returns_none(self):
        path = os.path.join(os.path.dirname(__file__), "tge_page_sample.html")
        with open(path, encoding="utf-8") as f:
            page = f.read()
        with patch.object(self.sensor.requests, "get", return_value=self._response(200, page)):
            self.assertIsNone(self.sensor.fetch_tge_day(datetime(2025, 11, 30)))
