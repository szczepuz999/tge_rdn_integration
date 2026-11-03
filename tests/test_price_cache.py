"""Tests for price_cache.py: TGE request guard, backoff and cached prices.

Regression for the incident where a single TGE timeout wiped today's prices,
an EMS retried `update_entity` every minute and tge.pl blocked the IP.
price_cache.py is pure Python, so no Home Assistant mocking is needed.
"""
import asyncio
import importlib.util
import os
import unittest
from datetime import datetime, timedelta

_PATH = os.path.join(
    os.path.dirname(__file__), "..", "custom_components", "tge_rdn", "price_cache.py"
)
_spec = importlib.util.spec_from_file_location("tge_rdn_price_cache", _PATH)
pc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pc)


def day(d, hours=24, price=500.0):
    return {
        "date": d.isoformat(),
        "hourly_data": [
            {"time": f"{d.isoformat()}T{h-1:02d}:00:00", "hour": h, "price": price}
            for h in range(1, hours + 1)
        ],
        "total_hours": hours,
    }


class FakeTGE:
    """fetch_day stand-in: records calls, serves days or raises FetchError."""

    def __init__(self, days=None, fail=False):
        self.days = days or {}
        self.fail = fail
        self.calls = []

    async def __call__(self, when):
        self.calls.append(when.date())
        if self.fail:
            raise pc.FetchError("timeout")
        return self.days.get(when.date())


def run(coro):
    return asyncio.run(coro)


MORNING = datetime(2026, 11, 3, 10, 0)
TODAY = MORNING.date()
TOMORROW = TODAY + timedelta(days=1)


class TestIsComplete(unittest.TestCase):
    def test_full_day(self):
        self.assertTrue(pc.is_complete(day(TODAY)))

    def test_dst_spring_day_23h(self):
        self.assertTrue(pc.is_complete(day(TODAY, hours=23)))

    def test_partial_or_missing(self):
        self.assertFalse(pc.is_complete(day(TODAY, hours=5)))
        self.assertFalse(pc.is_complete(None))


class TestFetchGuard(unittest.TestCase):
    def test_backoff_doubles_up_to_cap(self):
        g = pc.FetchGuard()
        delays = [g.record_failure(MORNING).total_seconds() / 60 for _ in range(6)]
        self.assertEqual(delays, [5, 10, 20, 40, 60, 60])

    def test_success_resets_failures_and_keeps_min_spacing(self):
        g = pc.FetchGuard()
        g.record_failure(MORNING)
        g.record_success(MORNING)
        self.assertEqual(g.failures, 0)
        self.assertFalse(g.allowed(MORNING + timedelta(minutes=4)))
        self.assertTrue(g.allowed(MORNING + timedelta(minutes=5)))


class TestPriceCacheRefresh(unittest.TestCase):
    def test_incident_timeout_keeps_today_prices(self):
        """10:00 timeout must not wipe today's prices (the original bug)."""
        cache = pc.PriceCache()
        cache.today = day(TODAY, hours=20)  # incomplete -> will try to fetch
        tge = FakeTGE(fail=True)
        run(cache.refresh(MORNING, tge))
        self.assertEqual(len(cache.today["hourly_data"]), 20)
        self.assertEqual(cache.snapshot(MORNING)["today"], cache.today)
        self.assertEqual(cache.snapshot(MORNING)["fetch_failures"], 1)

    def test_complete_today_never_hits_network(self):
        """update_entity every minute with complete data: zero requests."""
        cache = pc.PriceCache()
        cache.today = day(TODAY)
        tge = FakeTGE()
        for minute in range(60):
            run(cache.refresh(MORNING + timedelta(minutes=minute), tge))
        self.assertEqual(tge.calls, [])

    def test_retry_storm_is_throttled_by_backoff(self):
        """No data + TGE down + refresh every minute for 3h: only a handful of requests."""
        cache = pc.PriceCache()
        tge = FakeTGE(fail=True)
        for minute in range(180):
            run(cache.refresh(datetime(2026, 11, 3, 1, 0) + timedelta(minutes=minute), tge))
        # attempts at +0, +5, +15, +35, +75, +135 min
        self.assertEqual(len(tge.calls), 6)

    def test_no_data_yet_is_spaced_but_not_backed_off(self):
        cache = pc.PriceCache()
        cache.today = day(TODAY)
        tge = FakeTGE()  # tomorrow not published yet
        noon = datetime(2026, 11, 3, 12, 0)
        for minute in range(30):
            run(cache.refresh(noon + timedelta(minutes=minute), tge))
        self.assertEqual(tge.calls, [TOMORROW] * 6)
        self.assertEqual(cache.guard.failures, 0)

    def test_tomorrow_fetched_once_after_noon(self):
        cache = pc.PriceCache()
        cache.today = day(TODAY)
        tge = FakeTGE({TOMORROW: day(TOMORROW)})
        run(cache.refresh(datetime(2026, 11, 3, 11, 59), tge))
        self.assertEqual(tge.calls, [])
        for minute in range(0, 240, 10):
            run(cache.refresh(datetime(2026, 11, 3, 12, 0) + timedelta(minutes=minute), tge))
        self.assertEqual(tge.calls, [TOMORROW])

    def test_midnight_promotes_tomorrow_without_request(self):
        cache = pc.PriceCache()
        cache.today = day(TODAY)
        cache.tomorrow = day(TOMORROW, price=777.0)
        tge = FakeTGE()
        run(cache.refresh(datetime(2026, 11, 4, 0, 0), tge))
        self.assertEqual(tge.calls, [])
        self.assertEqual(cache.today["date"], TOMORROW.isoformat())
        self.assertIsNone(cache.tomorrow)

    def test_stale_today_is_dropped_and_refetched(self):
        cache = pc.PriceCache()
        cache.today = day(TODAY - timedelta(days=2))
        tge = FakeTGE({TODAY: day(TODAY)})
        run(cache.refresh(MORNING, tge))
        self.assertEqual(tge.calls, [TODAY])
        self.assertEqual(cache.today["date"], TODAY.isoformat())

    def test_today_failure_skips_tomorrow_request(self):
        cache = pc.PriceCache()
        tge = FakeTGE(fail=True)
        run(cache.refresh(datetime(2026, 11, 3, 13, 0), tge))
        self.assertEqual(tge.calls, [TODAY])

    def test_wrong_date_from_page_is_ignored(self):
        cache = pc.PriceCache()
        tge = FakeTGE({TODAY: day(TODAY - timedelta(days=1))})
        run(cache.refresh(MORNING, tge))
        self.assertIsNone(cache.today)


class TestPersistence(unittest.TestCase):
    def test_round_trip_keeps_prices_and_backoff(self):
        cache = pc.PriceCache()
        cache.today = day(TODAY)
        run(cache.refresh(MORNING + timedelta(hours=3), FakeTGE(fail=True)))  # tomorrow fetch fails
        restored = pc.PriceCache.from_dict(cache.to_dict())
        self.assertEqual(restored.today, cache.today)
        self.assertEqual(restored.guard.failures, 1)
        self.assertEqual(restored.guard.next_allowed, cache.guard.next_allowed)

    def test_restart_during_block_does_not_hit_network(self):
        """HA restart while TGE blocks the IP: cached day served, no request."""
        cache = pc.PriceCache()
        cache.today = day(TODAY)
        restored = pc.PriceCache.from_dict(cache.to_dict())
        tge = FakeTGE(fail=True)
        run(restored.refresh(datetime(2026, 11, 3, 11, 11), tge))
        self.assertEqual(tge.calls, [])
        self.assertIsNotNone(restored.snapshot(MORNING)["today"])

    def test_from_garbage(self):
        self.assertIsNone(pc.PriceCache.from_dict(None).today)
        self.assertIsNone(pc.PriceCache.from_dict({"next_allowed": "nope"}).guard.next_allowed)


if __name__ == "__main__":
    unittest.main()
