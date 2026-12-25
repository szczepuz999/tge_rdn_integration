"""TGE RDN sensor platform - Web Table Parsing with Date Fix."""
import logging
import asyncio
import re
import json
import os
from datetime import datetime, timedelta, time, date
from typing import Dict, List, Optional, Any

try:
    import requests
    from bs4 import BeautifulSoup
    REQUIRED_LIBRARIES_AVAILABLE = True
except ImportError as err:
    REQUIRED_LIBRARIES_AVAILABLE = False
    IMPORT_ERROR = str(err)

import voluptuous as vol
from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import storage
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
    UpdateFailed,
)
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .const import (
    DOMAIN,
    VERSION,
    DEFAULT_NAME,
    TGE_PAGE_URL,
    UNIT_PLN_MWH,
    UNIT_PLN_KWH,
    UNIT_EUR_MWH,
    UNIT_EUR_KWH,
    CONF_UNIT,
    DEFAULT_UNIT,
    CONF_DEALER,
    CONF_DISTRIBUTOR,
    CONF_DEALER_TARIFF,
    CONF_DIST_TARIFF,
    CONF_EXCHANGE_FEE,
    DEFAULT_EXCHANGE_FEE,
    CONF_VAT_RATE,
    DEFAULT_VAT_RATE,
    CONF_DIST_LOW,
    DEFAULT_DIST_LOW,
    CONF_DIST_MED,
    DEFAULT_DIST_MED,
    CONF_DIST_HIGH,
    DEFAULT_DIST_HIGH,
    CONF_FIXED_TRANSMISSION_FEE,
    DEFAULT_FIXED_TRANSMISSION_FEE,
    CONF_TRANSITIONAL_FEE,
    DEFAULT_TRANSITIONAL_FEE,
    CONF_SUBSCRIPTION_FEE,
    DEFAULT_SUBSCRIPTION_FEE,
    CONF_CAPACITY_FEE,
    DEFAULT_CAPACITY_FEE,
    CONF_TRADE_FEE,
    DEFAULT_TRADE_FEE,
    UPDATE_INTERVAL_CURRENT,
    UPDATE_INTERVAL_NEXT_DAY,
    UPDATE_INTERVAL_FREQUENT,
    SENSOR_SHIELD_THRESHOLD,
    SENSOR_SHIELD_ENERGY_PRICE,
)
from .price_cache import FetchError, PriceCache
from .shield import (
    ShieldTransformState,
    energy_price_netto,
    market_price_netto,
    resolve_shield,
    shield_applies,
    shield_price_netto,
)

_LOGGER = logging.getLogger(__name__)

def load_tariffs():
    """Load tariffs from JSON file."""
    path = os.path.join(os.path.dirname(__file__), "tariffs.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"sellers": [], "distributors": []}


def _easter(y: int):
    """Calculate Easter Sunday date for a given year."""
    a = y % 19
    b = y // 100
    c = y % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mon = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(y, mon, day)


def is_polish_holiday(d: date) -> bool:
    """Check if a date is a Polish public holiday."""
    fixed = [(1, 1), (1, 6), (5, 1), (5, 3), (8, 15), (11, 1), (11, 11), (12, 25), (12, 26)]
    if (d.month, d.day) in fixed:
        return True
    easter_date = _easter(d.year)
    moveable = [
        easter_date,
        easter_date + timedelta(days=1),
        easter_date + timedelta(days=49),
        easter_date + timedelta(days=60),
    ]
    return d in moveable


def _matches_season(rule_season: str, dt: datetime) -> bool:
    """Check if datetime falls within the rule's season."""
    if rule_season == "all":
        return True
    month = dt.month
    if rule_season == "summer":
        return 4 <= month <= 9
    if rule_season == "winter":
        return month <= 3 or month >= 10
    return True


def _matches_days(rule_days: str, dt: datetime, is_holiday: bool) -> bool:
    """Check if datetime matches the rule's day filter."""
    if rule_days == "all":
        return True
    weekday = dt.weekday()  # 0=Mon, 6=Sun
    if rule_days == "holidays":
        return is_holiday
    if rule_days == "weekends":
        return weekday in (5, 6)
    if rule_days == "workdays":
        return weekday not in (5, 6) and not is_holiday
    return True


def resolve_zone(zones: dict, dt: datetime, is_holiday: bool) -> tuple:
    """Resolve the active zone name and rate for a given datetime.

    Args:
        zones: Zone map from tariffs.json (zone_name -> {rate, schedule}).
        dt: The datetime to evaluate.
        is_holiday: Whether the date is a Polish public holiday.

    Returns:
        Tuple of (zone_name: str, rate: float).
        Falls back to the default zone if no time-based rule matches.
    """
    default_zone = None
    default_rate = 0.0
    hour = dt.hour

    for zone_name, zone_def in zones.items():
        rate = zone_def.get("rate", 0.0)
        for rule in zone_def.get("schedule", []):
            if rule.get("default"):
                default_zone = zone_name
                default_rate = rate
                continue

            rule_hours = rule.get("hours", [])
            rule_days = rule.get("days", "all")
            rule_season = rule.get("season", "all")
            rule_months = rule.get("months")

            if hour not in rule_hours:
                continue
            if not _matches_days(rule_days, dt, is_holiday):
                continue
            if rule_months:
                if dt.month not in rule_months:
                    continue
            elif not _matches_season(rule_season, dt):
                continue

            return (zone_name, rate)

    return (default_zone or "all", default_rate)

async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback
) -> None:
    """Set up sensors from config entry."""

    if not REQUIRED_LIBRARIES_AVAILABLE:
        _LOGGER.error(f"Missing libraries: {IMPORT_ERROR}")
        raise Exception(f"Missing libraries: {IMPORT_ERROR}")

    _LOGGER.info(f"🚀 TGE RDN v{VERSION} - Starting integration...")
    _LOGGER.info("📄 Source: https://tge.pl/energia-elektryczna-rdn")
    _LOGGER.info("✅ Web Table Parsing + DST Support Enabled")
    _LOGGER.info("💰 Price Source: Fixing I (primary)")

    tariffs_data = await hass.async_add_executor_job(load_tariffs)

    coordinator = TGERDNDataUpdateCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()

    shield_state = hass.data[DOMAIN][entry.entry_id]["shield_state"]

    entities = [
        TGERDNSensor(coordinator, entry, "current_price", tariffs_data, shield_state),
        TGERDNSensor(coordinator, entry, "next_hour_price", tariffs_data, shield_state),
        TGERDNSensor(coordinator, entry, "daily_average", tariffs_data, shield_state),
        TGERDNSensor(coordinator, entry, "current_distribution_price", tariffs_data, shield_state),
        TGERDNSensor(coordinator, entry, "current_energy_price", tariffs_data, shield_state),
        TGERDNSensor(coordinator, entry, "current_energy_price_market", tariffs_data, shield_state),
    ]

    # Fixed monthly fees
    fees = [
        ("fixed_transmission_fee", "Fixed Transmission Fee", CONF_FIXED_TRANSMISSION_FEE, DEFAULT_FIXED_TRANSMISSION_FEE),
        ("transitional_fee", "Transitional Fee", CONF_TRANSITIONAL_FEE, DEFAULT_TRANSITIONAL_FEE),
        ("subscription_fee", "Subscription Fee", CONF_SUBSCRIPTION_FEE, DEFAULT_SUBSCRIPTION_FEE),
        ("capacity_fee", "Capacity Fee", CONF_CAPACITY_FEE, DEFAULT_CAPACITY_FEE),
        ("trade_fee", "Trade Fee", CONF_TRADE_FEE, DEFAULT_TRADE_FEE),
    ]

    for fee_id, fee_name, conf_key, def_val in fees:
        entities.append(TGEFixedFeeSensor(entry, fee_id, fee_name, conf_key, def_val, tariffs_data))

    # Shield threshold sensor: create if shield is enabled, or if it was created
    # before (an entity that was created once is never removed; it just becomes
    # unavailable).
    shield = resolve_shield(entry.options, tariffs_data)
    threshold_uid = f"{DOMAIN}_{entry.entry_id}_{SENSOR_SHIELD_THRESHOLD}"
    registry = er.async_get(hass)
    if shield.enabled or registry.async_get_entity_id("sensor", DOMAIN, threshold_uid):
        entities.append(TGEShieldThresholdSensor(entry, tariffs_data))
    # Flat shield energy price (input for the EMS "shield" cost counter): same rule.
    shield_price_uid = f"{DOMAIN}_{entry.entry_id}_{SENSOR_SHIELD_ENERGY_PRICE}"
    if shield.enabled or registry.async_get_entity_id("sensor", DOMAIN, shield_price_uid):
        entities.append(
            TGERDNSensor(coordinator, entry, SENSOR_SHIELD_ENERGY_PRICE, tariffs_data, shield_state)
        )

    async_add_entities(entities, True)
    # Recompute prices exactly at each hour boundary. This normally makes no
    # network request (complete days are cached), see price_cache.py.
    entry.async_on_unload(
        async_track_time_change(hass, coordinator.hourly_update_callback, minute=0, second=0)
    )

    if coordinator.data:
        today_ok = coordinator.data.get("today") is not None
        tomorrow_ok = coordinator.data.get("tomorrow") is not None
        _LOGGER.info(f"✅ TGE RDN v{VERSION} ready! Today: {'✅' if today_ok else '❌'}, Tomorrow: {'✅' if tomorrow_ok else '❌'}")


def fetch_tge_day(target_date: datetime) -> Optional[Dict[str, Any]]:
    """Fetch and parse the TGE RDN table for one day (blocking, run in executor).

    Returns None if the page has no prices for that date yet. Raises FetchError
    on network-level failures (timeout, HTTP error, page without the table).
    """
    try:
        date_str = target_date.strftime("%Y-%m-%d")
        # IMPORTANT: The TGE website shows prices for the NEXT day after dateShow parameter
        # To get prices for date X, we need to request dateShow=X-1 (previous day)
        previous_day = target_date - timedelta(days=1)
        date_param = previous_day.strftime("%d-%m-%Y")
        url_with_date = f"{TGE_PAGE_URL}?dateShow={date_param}"
        _LOGGER.debug(f"🔍 Fetching table data for: {date_str} from {url_with_date}")

        try:
            response = requests.get(url_with_date, timeout=30, headers={
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            })
        except requests.RequestException as err:
            raise FetchError(f"request to TGE failed: {err}") from err
        if response.status_code != 200:
            raise FetchError(f"TGE page returned HTTP {response.status_code}")

        soup = BeautifulSoup(response.text, 'html.parser')
        
        # Find the main table
        table = soup.find('table', {'id': 'rdn'})
        if not table:
            table = soup.find('table', class_='table-rdb')
        
        if not table:
            # Usually a WAF/captcha page or a layout change: back off.
            raise FetchError("price table not found on TGE page")
        
        # Parse rows
        rows = table.find_all('tr')
        hourly_data = []
        negative_hours = 0
        
        for row in rows[2:]:  # Skip header rows
            cells = row.find_all('td')
            if len(cells) < 3:
                continue
            
            # First cell contains date and hour: "2025-11-22_H01"
            date_hour_text = cells[0].get_text(strip=True)
            
            # Skip quarter-hour entries
            if '_Q' in date_hour_text:
                continue
            
            # Parse date and hour: format 2025-11-22_H01 or 2025-11-22_H02a
            match = re.match(r'(\d{4}-\d{2}-\d{2})_H(\d{2})([a-z]?)', date_hour_text)
            if not match:
                continue
            
            row_date_str = match.group(1)
            hour_num = int(match.group(2))
            dst_marker = match.group(3)
            
            # Only process rows for target date
            if row_date_str != date_str:
                continue
            
            # Parse price - try multiple columns
            price = None
            
            # Try Fixing I price (column 2) - PRIMARY SOURCE
            if len(cells) > 2:
                price_text = cells[2].get_text(strip=True)
                if price_text and price_text != '-':
                    price_text = price_text.replace(',', '.').replace(' ', '')
                    try:
                        price = float(price_text)
                    except ValueError:
                        pass
            
            # If no Fixing I, try Fixing II price (column 7)
            if price is None and len(cells) > 7:
                price_text = cells[7].get_text(strip=True)
                if price_text and price_text != '-':
                    price_text = price_text.replace(',', '.').replace(' ', '')
                    try:
                        price = float(price_text)
                    except ValueError:
                        pass
            
            # If still no price, try weighted average from all trading (column 13)
            if price is None and len(cells) > 13:
                price_text = cells[13].get_text(strip=True)
                if price_text and price_text != '-':
                    price_text = price_text.replace(',', '.').replace(' ', '')
                    try:
                        price = float(price_text)
                    except ValueError:
                        pass
            
            if price is None:
                continue
            
            if price < 0:
                negative_hours += 1
            
            hour_datetime = target_date.replace(
                hour=hour_num - 1,  # H01 = 00:00-01:00
                minute=0,
                second=0,
                microsecond=0
            )
            
            hourly_data.append({
                'time': hour_datetime.isoformat(),
                'hour': hour_num,
                'price': price,
                'is_negative': price < 0,
                'dst_marker': dst_marker
            })
        
        if not hourly_data:
            _LOGGER.debug(f"No data for {date_str}")
            return None
        
        # Sort by hour
        hourly_data.sort(key=lambda x: x['hour'])
        
        # Calculate statistics
        prices = [item['price'] for item in hourly_data]
        
        result = {
            "date": target_date.date().isoformat(),
            "hourly_data": hourly_data,
            "average_price": sum(prices) / len(prices) if prices else 0,
            "min_price": min(prices) if prices else 0,
            "max_price": max(prices) if prices else 0,
            "total_hours": len(hourly_data),
            "negative_hours": negative_hours,
        }
        
        _LOGGER.debug(f"✅ Found {len(hourly_data)} hours for {date_str}")
        return result
        
    except FetchError:
        raise
    except Exception as e:
        raise FetchError(f"error parsing table for {target_date.date()}: {e}") from e


STORAGE_VERSION = 1


def storage_key(entry_id: str) -> str:
    """Key of the on-disk price cache (.storage/tge_rdn.<entry_id>)."""
    return f"{DOMAIN}.{entry_id}"


class TGERDNDataUpdateCoordinator(DataUpdateCoordinator):
    """Coordinator for TGE RDN data."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize coordinator."""
        self.hass = hass
        self.entry = entry
        self.cache = PriceCache()
        self._store = storage.Store(hass, STORAGE_VERSION, storage_key(entry.entry_id))

        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=self._get_update_interval()),
        )

    async def hourly_update_callback(self, now: datetime) -> None:
        """Refresh at the hour boundary (served from cache when possible)."""
        _LOGGER.debug(f"⏰ Hour boundary: {now.hour}:00")
        await self.async_request_refresh()

    def _get_update_interval(self) -> int:
        """Get update interval based on time."""
        now = datetime.now()
        current_time = now.time()

        if time(0, 5) <= current_time <= time(1, 0):
            return UPDATE_INTERVAL_CURRENT
        elif time(11, 0) <= current_time <= time(12, 0):
            return UPDATE_INTERVAL_FREQUENT
        elif time(12, 0) <= current_time <= time(16, 0):
            return UPDATE_INTERVAL_NEXT_DAY
        else:
            return 1800

    async def async_config_entry_first_refresh(self) -> None:
        """Load cached prices from disk, then do the first (guarded) refresh.

        After a restart the cached day is served without a request to TGE, and
        a failed fetch does not raise ConfigEntryNotReady (whose fast setup
        retries would bypass the backoff).
        """
        try:
            self.cache = PriceCache.from_dict(await self._store.async_load())
        except Exception as err:
            _LOGGER.warning(f"Could not load cached TGE prices: {err}")
        await super().async_config_entry_first_refresh()

    async def _async_update_data(self) -> Dict[str, Any]:
        """Serve cached prices; fetch from TGE only what is missing (guarded)."""
        if not REQUIRED_LIBRARIES_AVAILABLE:
            raise UpdateFailed(f"Libraries not available: {IMPORT_ERROR}")

        now = datetime.now()
        if await self.cache.refresh(now, self._fetch_day_data):
            try:
                await self._store.async_save(self.cache.to_dict())
            except Exception as err:
                _LOGGER.warning(f"Could not save cached TGE prices: {err}")
        self.update_interval = timedelta(seconds=self._get_update_interval())
        return self.cache.snapshot(now)

    async def _fetch_day_data(self, date: datetime) -> Optional[Dict[str, Any]]:
        """Fetch one day from the TGE HTML table.

        Returns None if TGE has no prices for that date yet; raises FetchError
        on network-level failures (handled by PriceCache's backoff).
        """
        result = await self.hass.async_add_executor_job(
            fetch_tge_day, date
        )
        if not result:
            _LOGGER.debug(f"No TGE data yet for {date.date()}")
            return None
        hours = len(result.get('hourly_data', []))
        avg = result.get('average_price', 0)
        _LOGGER.info(f"✅ TGE prices for {date.date()}: {hours}h, avg {avg:.2f}")
        return result


# Polish entity names (fixed, not translated)
ENTITY_NAMES_PL = {
    "current_price": "Aktualna cena",
    "next_hour_price": "Cena w następnej godzinie",
    "daily_average": "Średnia dzienna",
    "fixed_transmission_fee": "Stała opłata przesyłowa",
    "transitional_fee": "Opłata przejściowa",
    "subscription_fee": "Opłata abonamentowa",
    "capacity_fee": "Opłata mocowa",
    "trade_fee": "Opłata handlowa",
    "current_distribution_price": "Aktualna cena dystrybucji brutto",
    "current_energy_price": "Aktualna cena energii brutto",
    "current_energy_price_market": "Aktualna cena energii rynkowa brutto",
    "shield_energy_price": "Cena energii tarczy brutto",
    "shield_threshold": "Próg tarczy",
    "shield_active": "Tarcza aktywna",
    "hourly_energy_price": "Godzinowa cena energii",
    "shield_transform": "Transformacja cen przez tarczę",
}


# Component price sensors: sensor type -> key in _price_breakdown (all netto, VAT added on top).
# Distribution never depends on the shield; "market" is always the raw TGE-based price;
# the shield price is the flat price charged during the transform. EMS multiplies these
# by kWh in two parallel counters (see ADR 0001, "Two cost counters").
COMPONENT_PRICE_KEYS = {
    "current_distribution_price": "distribution_netto",
    "current_energy_price": "price_energy_netto",
    "current_energy_price_market": "price_energy_market_netto",
    SENSOR_SHIELD_ENERGY_PRICE: "price_energy_shield_netto",
}


class TGEFixedFeeSensor(SensorEntity):
    """Sensor for fixed monthly fees."""

    def __init__(self, entry: ConfigEntry, fee_id: str, fee_name: str, config_key: str, default_val: float, tariffs_data: dict = None) -> None:
        """Initialize fee sensor."""
        self._entry = entry
        self._fee_id = fee_id
        self._config_key = config_key
        self._default_val = default_val
        self._attr_has_entity_name = True
        self._attr_name = ENTITY_NAMES_PL.get(fee_id, fee_name)
        self._attr_unique_id = f"{DOMAIN}_{entry.entry_id}_{fee_id}"
        self._attr_native_unit_of_measurement = "PLN"
        self._attr_icon = "mdi:cash"
        self._tariffs_data = tariffs_data if tariffs_data is not None else load_tariffs()
        self._shield = resolve_shield(entry.options, self._tariffs_data)

    def _trade_fee_shield(self) -> float:
        """Monthly netto surcharge for the shield (only while the shield is enabled)."""
        return self._shield.trade_fee_shield if self._shield.enabled else 0.0

    def _load_fee(self) -> float:
        """Load fee value from tariffs data based on selected distributor/seller."""
        opts = self._entry.options

        # trade_fee comes from seller tariff
        if self._fee_id == "trade_fee":
            dealer = opts.get(CONF_DEALER)
            dealer_tariff = opts.get(CONF_DEALER_TARIFF)
            if dealer and dealer_tariff:
                for s in self._tariffs_data.get("sellers", []):
                    if s["name"] == dealer:
                        for t in s.get("tariffs", []):
                            if t["name"] == dealer_tariff:
                                return t.get("trade_fee", self._default_val)
            return self._default_val

        # Other fixed fees come from distributor tariff
        dist = opts.get(CONF_DISTRIBUTOR)
        dist_tariff = opts.get(CONF_DIST_TARIFF)
        if dist and dist_tariff:
            for d in self._tariffs_data.get("distributors", []):
                if d["name"] == dist:
                    for t in d.get("tariffs", []):
                        if t["name"] == dist_tariff:
                            return t.get("fixed_fees", {}).get(self._fee_id, self._default_val)
        return self._default_val

    @property
    def native_value(self) -> float:
        """Return fee value gross (VAT applied to netto tariffs data)."""
        vat = self._entry.options.get(CONF_VAT_RATE, DEFAULT_VAT_RATE)
        fee = self._load_fee()
        if self._fee_id == "trade_fee":
            fee += self._trade_fee_shield()
        return fee * (1 + vat)

    @property
    def state(self) -> float:
        """Return fee value for test environments that inspect state directly."""
        return self.native_value

    @property
    def extra_state_attributes(self) -> Dict[str, Any]:
        """Return attributes (trade fee: netto base and shield surcharge)."""
        if self._fee_id != "trade_fee":
            return {}
        return {
            "trade_fee_base": self._load_fee(),
            "trade_fee_shield": self._trade_fee_shield(),
        }


class TGEShieldThresholdSensor(SensorEntity):
    """Shield threshold (netto, PLN/MWh)."""

    def __init__(self, entry: ConfigEntry, tariffs_data: dict = None) -> None:
        """Initialize threshold sensor."""
        self._entry = entry
        self._attr_has_entity_name = True
        self._attr_name = ENTITY_NAMES_PL[SENSOR_SHIELD_THRESHOLD]
        self._attr_unique_id = f"{DOMAIN}_{entry.entry_id}_{SENSOR_SHIELD_THRESHOLD}"
        self._attr_native_unit_of_measurement = "PLN/MWh"
        self._attr_icon = "mdi:shield-half-full"
        self._shield = resolve_shield(
            entry.options, tariffs_data if tariffs_data is not None else load_tariffs()
        )

    @property
    def available(self) -> bool:
        """Unavailable (never 0) when the shield is disabled or not offered."""
        return self._shield.enabled

    @property
    def native_value(self) -> Optional[float]:
        """Return the threshold netto in PLN/MWh."""
        if not self._shield.enabled:
            return None
        return self._shield.threshold_pln_mwh

    @property
    def state(self) -> Optional[float]:
        """Return value for test environments that inspect state directly."""
        return self.native_value

    @property
    def extra_state_attributes(self) -> Dict[str, Any]:
        """Return attributes."""
        opts = self._entry.options
        return {
            "threshold_gr_kwh": self._shield.threshold_gr_kwh,
            "includes_exchange_fee": self._shield.includes_exchange_fee,
            "seller": opts.get(CONF_DEALER, ""),
            "seller_tariff": opts.get(CONF_DEALER_TARIFF, ""),
        }


class TGERDNSensor(CoordinatorEntity, SensorEntity):
    """TGE RDN sensor."""

    def __init__(
        self,
        coord,
        entry: ConfigEntry,
        sensor_type: str,
        tariffs_data: dict = None,
        shield_state: Optional[ShieldTransformState] = None,
    ) -> None:
        """Initialize sensor."""
        super().__init__(coord)
        self._coord = coord
        self._entry = entry
        self._sensor_type = sensor_type
        self._attr_has_entity_name = True
        self._attr_name = ENTITY_NAMES_PL.get(sensor_type, sensor_type)
        self._attr_unique_id = f"{DOMAIN}_{entry.entry_id}_{sensor_type}"
        self._last_hour = None

        opts = entry.options
        self._unit = opts.get(CONF_UNIT, DEFAULT_UNIT)
        self._vat = opts.get(CONF_VAT_RATE, DEFAULT_VAT_RATE)

        if tariffs_data is None:
            tariffs_data = load_tariffs()

        # Price shield (tarcza): config from options + runtime transform switch state
        self._shield = resolve_shield(opts, tariffs_data)
        self._shield_state = shield_state if shield_state is not None else ShieldTransformState()

        # Load seller tariff info
        self._is_dynamic = False
        self._seller_prices: Dict[str, float] = {}
        self._negative_prices_allowed = False
        dealer_name = opts.get(CONF_DEALER)
        dealer_tariff_name = opts.get(CONF_DEALER_TARIFF)
        if dealer_name and dealer_tariff_name:
            for s in tariffs_data.get("sellers", []):
                if s["name"] == dealer_name:
                    self._negative_prices_allowed = s.get("negative_prices_allowed", False)
                    for t in s.get("tariffs", []):
                        if t["name"] == dealer_tariff_name:
                            self._is_dynamic = t.get("is_dynamic", False)
                            self._seller_prices = t.get("energy_prices_netto_mwh", {})
                            break
                    break

        # Exchange fee only applies for dynamic tariffs
        self._fee = opts.get(CONF_EXCHANGE_FEE, DEFAULT_EXCHANGE_FEE) if self._is_dynamic else 0.0

        # Load distribution zone schedule from tariffs.json
        self._zones = None
        weekend_low_zone = None
        dist_name = opts.get(CONF_DISTRIBUTOR)
        dist_tariff_name = opts.get(CONF_DIST_TARIFF)
        if dist_name and dist_tariff_name:
            for d in tariffs_data.get("distributors", []):
                if d["name"] == dist_name:
                    for t in d.get("tariffs", []):
                        if t["name"] == dist_tariff_name:
                            self._zones = t.get("zones")
                            weekend_low_zone = t.get("weekend_low_zone")
                            break
                    break

        self._weekend_flat_price = False
        if weekend_low_zone is not None:
            if (
                not isinstance(weekend_low_zone, str)
                or not self._zones
                or weekend_low_zone not in self._zones
            ):
                _LOGGER.warning(
                    "❌ Invalid weekend_low_zone %r for %s / %s",
                    weekend_low_zone, dist_name, dist_tariff_name,
                )
            else:
                price = self._seller_price_for_zone(weekend_low_zone)
                self._weekend_flat_price = (
                    price is not None and price == min(self._seller_prices.values())
                )

        # Fallback for legacy configs without zones in JSON
        if not self._zones:
            dl = opts.get(CONF_DIST_LOW, DEFAULT_DIST_LOW)
            self._zones = {"all": {"rate": dl, "schedule": [{"default": True}]}}

    def _now(self) -> datetime:
        """Current local time (overridable in tests)."""
        return datetime.now()

    async def async_added_to_hass(self) -> None:
        """Re-render when the shield transform switch changes."""
        await super().async_added_to_hass()
        self.async_on_remove(self._shield_state.add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        """Return if available (the shield price only while the shield is enabled)."""
        if self._sensor_type == SENSOR_SHIELD_ENERGY_PRICE and not self._shield.enabled:
            return False
        return REQUIRED_LIBRARIES_AVAILABLE and super().available

    @property
    def native_unit_of_measurement(self) -> str:
        """Return unit."""
        return self._unit

    @property
    def state(self) -> Optional[float]:
        """Return state."""
        if not REQUIRED_LIBRARIES_AVAILABLE or not self.coordinator.data:
            return None
        try:
            h = self._now().hour
            if self._sensor_type == "current_price" and self._last_hour and self._last_hour != h:
                _LOGGER.info(f"⏰ Current price: {self._last_hour}:XX → {h}:XX")
            self._last_hour = h
            return self._calc()
        except Exception as err:
            _LOGGER.error(f"Error: {err}")
            return None

    def _seller_price_for_zone(self, zone_name: str) -> Optional[float]:
        """Return the static energy price for the zone, if configured."""
        if self._is_dynamic:
            return None
        price = self._seller_prices.get(zone_name)
        return self._seller_prices.get("all") if price is None else price

    def _resolve(self, when) -> tuple:
        """Resolve (zone_name, dist_rate, energy_price_netto) for given time."""
        try:
            local = when.astimezone() if hasattr(when, 'astimezone') else when
        except Exception:
            local = when
        holiday = is_polish_holiday(local.date())
        zone_name, dist_rate = resolve_zone(self._zones, local, holiday)
        return zone_name, dist_rate, self._seller_price_for_zone(zone_name)

    def _daily_flat_prices(self, now: datetime) -> tuple[bool, bool]:
        """Return whether distribution and billed energy are flat for the local day."""
        dist_rates: set[float] = set()
        seller_prices: set[Optional[float]] = set()
        for hour in range(24):
            _, dist_rate, seller_price = self._resolve(now.replace(hour=hour))
            dist_rates.add(dist_rate)
            seller_prices.add(seller_price)

        buying_flat = shield_applies(self._shield, self._shield_state.active, now, now) or (
            len(seller_prices) == 1 and None not in seller_prices
        )
        return len(dist_rates) == 1, buying_flat

    def _price_breakdown(self, tge_price: float, when) -> Dict[str, Any]:
        """Break the price for one hour down into its netto components (PLN/MWh).

        `price_tge` is never modified; the price shield only affects the energy
        price (flat = threshold while the transform is on, see ADR 0001).
        """
        zone_name, dist_rate, seller_price = self._resolve(when)
        applied = False
        if seller_price is not None:
            # static seller tariff: zone price, no shield
            energy = seller_price + self._fee
            market = energy
            shield_price = None
        else:
            market = market_price_netto(tge_price, self._fee, self._negative_prices_allowed)
            shield_price = (
                shield_price_netto(self._fee, self._shield) if self._shield.enabled else None
            )
            applied = shield_applies(
                self._shield, self._shield_state.active, when, self._now()
            )
            energy = energy_price_netto(
                tge_price, self._fee, self._negative_prices_allowed, self._shield, applied
            )
        return {
            "exchange_fee": self._fee,
            "price_energy_netto": energy,
            "price_energy_market_netto": market,
            "price_energy_shield_netto": shield_price,
            "shield_applied": applied,
            "distribution_zone": zone_name,
            "distribution_netto": dist_rate,
            "total_netto": energy + dist_rate,
        }

    def _compute_total(self, tge_price: float, when) -> float:
        """Compute total price in PLN/MWh netto+VAT for given TGE price and time."""
        return self._price_breakdown(tge_price, when)["total_netto"] * (1 + self._vat)

    def _hour_entry(self, h: Dict[str, Any], when) -> Dict[str, Any]:
        """Build one hourly attribute entry (price_tge stays raw)."""
        b = self._price_breakdown(h["price"], when)
        total = b["total_netto"] * (1 + self._vat)
        return {
            "hour": h["hour"],
            "time": h["time"],
            "price_tge": h["price"],
            "exchange_fee": b["exchange_fee"],
            "price_energy_netto": b["price_energy_netto"],
            "price_energy_market_netto": b["price_energy_market_netto"],
            "price_energy_shield_netto": b["price_energy_shield_netto"],
            "shield_applied": b["shield_applied"],
            "distribution_zone": b["distribution_zone"],
            "distribution_netto": b["distribution_netto"],
            "price_gross_pln_mwh": round(total, 2),
            "price_gross": round(self._apply_unit(total), 6),
        }

    def _apply_unit(self, mwh: float) -> float:
        if self._unit == UNIT_PLN_KWH: return mwh / 1000
        elif self._unit == UNIT_EUR_MWH: return mwh / 4.3
        elif self._unit == UNIT_EUR_KWH: return mwh / 4300
        return mwh

    def _get_dist(self, when) -> float:
        """Distribution rate logic — delegates to resolve_zone()."""
        _zone_name, rate, _ep = self._resolve(when)
        return rate

    def _is_holiday(self, d: date) -> bool:
        """Check if Polish holiday."""
        return is_polish_holiday(d)

    def _is_working_day(self) -> bool:
        """Check if today is a normal working day (not weekend or holiday)."""
        today = self._now().date()
        if today.weekday() in (5, 6):
            return False
        return not is_polish_holiday(today)

    def _calc(self) -> Optional[float]:
        """Calculate value."""
        d = self.coordinator.data
        n = self._now()

        if self._sensor_type == "current_price":
            td = d.get("today")
            if not td or not td.get("hourly_data"):
                return None
            h = n.hour + 1
            for x in td["hourly_data"]:
                if x["hour"] == h:
                    total = self._compute_total(x["price"], n)
                    return self._apply_unit(total)
            return None

        elif self._sensor_type in COMPONENT_PRICE_KEYS:
            td = d.get("today")
            if not td or not td.get("hourly_data"):
                return None
            h = n.hour + 1
            for x in td["hourly_data"]:
                if x["hour"] == h:
                    b = self._price_breakdown(x["price"], n)
                    netto = b[COMPONENT_PRICE_KEYS[self._sensor_type]]
                    if netto is None:
                        return None
                    return self._apply_unit(netto * (1 + self._vat))
            return None

        elif self._sensor_type == "next_hour_price":
            nh = n.hour + 2
            next_time = n + timedelta(hours=1)
            if nh > 24:
                tm = d.get("tomorrow")
                if not tm: return None
                for x in tm.get("hourly_data", []):
                    if x["hour"] == nh - 24:
                        total = self._compute_total(x["price"], next_time)
                        return self._apply_unit(total)
            else:
                td = d.get("today")
                if not td: return None
                for x in td.get("hourly_data", []):
                    if x["hour"] == nh:
                        total = self._compute_total(x["price"], next_time)
                        return self._apply_unit(total)
            return None

        elif self._sensor_type == "daily_average":
            td = d.get("today")
            if not td: return None
            tots = []
            for x in td.get("hourly_data", []):
                hdt = n.replace(hour=(x["hour"]-1)%24, minute=0, second=0, microsecond=0)
                tots.append(self._compute_total(x["price"], hdt))
            if not tots: return None
            return self._apply_unit(sum(tots) / len(tots))

        return None

    @property
    def extra_state_attributes(self) -> Dict[str, Any]:
        """Return attributes."""
        if not REQUIRED_LIBRARIES_AVAILABLE or not self.coordinator.data:
            return {}
        data = self.coordinator.data

        attrs = {
            "version": VERSION,
            "source": TGE_PAGE_URL,
            "dst_support": True,
            "price_source": "Fixing I",
            "last_update": data.get("last_update"),
            "last_fetch": data.get("last_fetch"),
            "last_fetch_error": data.get("last_fetch_error"),
            "fetch_failures": data.get("fetch_failures", 0),
            "next_fetch_allowed": data.get("next_fetch_allowed"),
            "unit": self._unit,
            "is_working_day": self._is_working_day(),
            "vat_rate": self._vat,
            "shield_enabled": self._shield.enabled,
            "shield_threshold_netto_pln_mwh": (
                self._shield.threshold_pln_mwh if self._shield.available else None
            ),
            "shield_includes_exchange_fee": self._shield.includes_exchange_fee,
            "shield_transform_active": self._shield_state.active and self._shield.enabled,
        }
        if self._sensor_type == "current_price":
            attrs["weekend_flat_price"] = self._weekend_flat_price
            distribution_flat, buying_flat = self._daily_flat_prices(self._now())
            attrs["distribution_flat_price"] = distribution_flat
            attrs["buying_flat_price"] = buying_flat

        if data.get("today"):
            today = data["today"]
            n = self._now()
            attrs["today"] = {
                "date": today.get("date"),
                "hours": today.get("total_hours"),
                "average": today.get("average_price"),
            }
            attrs["prices_today_gross"] = []
            for h in today.get("hourly_data", []):
                when = n.replace(hour=(h["hour"]-1)%24, minute=0, second=0, microsecond=0)
                attrs["prices_today_gross"].append(self._hour_entry(h, when))

        if data.get("tomorrow"):
            tomorrow = data["tomorrow"]
            n = self._now()
            attrs["tomorrow"] = {
                "date": tomorrow.get("date"),
                "hours": tomorrow.get("total_hours"),
                "average": tomorrow.get("average_price"),
            }
            attrs["prices_tomorrow_gross"] = []
            for h in tomorrow.get("hourly_data", []):
                when = (n + timedelta(days=1)).replace(hour=(h["hour"]-1)%24, minute=0, second=0, microsecond=0)
                attrs["prices_tomorrow_gross"].append(self._hour_entry(h, when))

        return attrs
