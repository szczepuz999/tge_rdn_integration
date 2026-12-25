# TGE RDN Integration for Home Assistant

This project is a custom component for Home Assistant that integrates with the Polish energy exchange (TGE RDN) to provide real-time electricity prices. It scrapes the TGE website to fetch the data, calculates prices based on your dealer and distributor tariff, and exposes them as sensors in Home Assistant.

**Version:** 2.4.1

## Features

*   **Real-time Prices:** Fetches hourly electricity prices from [TGE.pl](https://tge.pl/energia-elektryczna-rdn).
*   **Tariff-based Calculations:** Automatically calculates the final cost based on your actual dealer and distributor tariffs (G11, G12, G12w, G13, Dynamic), including VAT, exchange fees, and time-zone-based distribution rates.
*   **Dynamic & Static Tariffs:** Supports both dynamic (TGE spot-price-based) and fixed-price tariffs. For fixed tariffs the seller's contracted energy price is used instead of the TGE price.
*   **Zone-based Distribution Rates:** Automatically resolves the active distribution zone (peak / off-peak / etc.) based on the hour, day type (workday / weekend / holiday), and season (summer / winter).
*   **Negative Price Handling:** Configurable per seller — some sellers (e.g. Pstryk) pass through negative prices; others clamp them to zero.
*   **Pre-populated Fees:** Fixed monthly fees (transmission, transitional, subscription, capacity) are loaded automatically from the selected distributor tariff.
*   **Localization:** Entity names in Polish; configuration dialogs in English and Polish.
*   **Reliable Data:** Uses "Fixing I" prices as the primary source, with automatic fallback to "Fixing II" and the weighted average.
*   **Smart Features:**
    *   **Tomorrow's Prices:** Available from ~12:30 PM.
    *   **Holiday Support:** Automatic detection of Polish national holidays for correct tariff zone resolution.
    *   **DST Support:** Correctly handles 23 h and 25 h days during clock changes.
    *   **Working Day Detection:** Exposes an `is_working_day` attribute for automation logic.
*   **Tarcza (price shield):** For dynamic tariffs that offer it (Pstryk, Tauron) the integration exposes the shield threshold and a switch the EMS uses to tell it when the shield transforms prices. See [Tarcza (price shield)](#tarcza-price-shield).

## Installation

The recommended installation method is via [HACS](https://hacs.xyz/).

1.  Open HACS in your Home Assistant instance.
2.  Go to "Integrations" and click "Explore & Download Repositories".
3.  Search for "TGE RDN" and install it.
4.  Restart Home Assistant.

## Configuration

After installation, configure the integration via the UI:

1.  Go to **Settings** → **Devices & Services**.
2.  Click **Add Integration** and search for **TGE RDN**.
3.  **Step 1 — Dealer & Distributor:**
    *   **Dealer (Seller):** Your energy supplier (see supported sellers below).
    *   **Distributor:** Your distribution network operator (see supported distributors below).
    *   **Price Unit:** PLN/kWh, PLN/MWh, EUR/kWh, or EUR/MWh.
    *   **VAT Rate:** Your applicable VAT rate (default: 0.23 for 23 %).
4.  **Step 2 — Tariffs:**
    *   **Dealer Tariff:** The tariff name offered by your seller (e.g. G11, G12, Dynamic).
    *   **Distributor Tariff:** The distribution tariff for your grid area (e.g. G11, G12, G13).
    *   For **dynamic** seller tariffs the exchange fee and trade fee are filled in automatically from the built-in tariff database.
    *   For **static** seller tariffs (G11, G12, G12w, G13) the seller's fixed energy prices are used; TGE spot prices are ignored.
5.  **Step 3 — Shield (only for tariffs that offer it, e.g. Pstryk Dynamic, Tauron Dynamic):**
    *   **Shield activated at the seller:** whether the shield is part of your contract (default: on for Pstryk, off for Tauron).
    *   **Shield threshold (gr/kWh netto):** netto energy price excluding distribution (default: 50 for Pstryk, 55 for Tauron). Change it if your contract says otherwise.

### Supported Sellers

| Seller | Available Tariffs |
|---|---|
| PGE Obrót | G11, G12, G12w, G12e, Dynamic |
| Tauron Sprzedaż | G11, G12, G12w, G13, Dynamic |
| Enea | G11, G12 |
| Energa Obrót | G11, G12 |
| E.ON Polska | G11, G12 |
| Pstryk | Dynamic (negative prices allowed) |
| Custom | Custom (dynamic, fully manual) |

### Supported Distributors

| Distributor | Available Tariffs |
|---|---|
| PGE Dystrybucja | G11, G12, G12w, G12e |
| Tauron Dystrybucja | G11, G12, G12w, G13 |
| Enea Operator | G11, G12 |
| Energa Operator | G11, G12 |

## Entities Provided

| Entity | Polish name | Description |
|---|---|---|
| `sensor.tge_rdn_current_price` | Aktualna cena | Total cost for the current hour |
| `sensor.tge_rdn_next_hour_price` | Cena w następnej godzinie | Total cost for the next hour |
| `sensor.tge_rdn_daily_average` | Średnia dzienna | Average total price for today |
| `sensor.tge_rdn_current_distribution_price` | Aktualna cena dystrybucji brutto | Distribution price for the current hour, gross (never affected by the shield) |
| `sensor.tge_rdn_current_energy_price` | Aktualna cena energii brutto | Energy price actually charged now, gross (flat during the shield transform) |
| `sensor.tge_rdn_current_energy_price_market` | Aktualna cena energii rynkowa brutto | Energy price from the TGE price + seller margin, gross, **always raw** (ignores the shield) |
| `sensor.tge_rdn_fixed_transmission_fee` | Stała opłata przesyłowa | Fixed monthly transmission fee (PLN, gross) |
| `sensor.tge_rdn_transitional_fee` | Opłata przejściowa | Transitional fee (PLN, gross) |
| `sensor.tge_rdn_subscription_fee` | Opłata abonamentowa | Subscription fee (PLN, gross) |
| `sensor.tge_rdn_capacity_fee` | Opłata mocowa | Capacity fee (PLN, gross) |
| `sensor.tge_rdn_trade_fee` | Opłata handlowa | Trade fee (PLN, gross) |

Shield entities (see below):

| Entity | Polish name | Description |
|---|---|---|
| `sensor.tge_rdn_shield_threshold` | Próg tarczy | Shield threshold, netto PLN/MWh. Unavailable when the shield is disabled |
| `sensor.tge_rdn_shield_energy_price` | Cena energii tarczy brutto | Flat energy price during the shield transform, gross (threshold + margin if not in the shield base). Unavailable when the shield is disabled |
| `binary_sensor.tge_rdn_shield_active` | Tarcza aktywna | On when the shield is part of your contract (enabled in options) |
| `binary_sensor.tge_rdn_hourly_energy_price` | Godzinowa cena energii | On when the energy price follows the hourly TGE price (dynamic tariff, no shield transform) |
| `switch.tge_rdn_shield_transform` | Transformacja cen przez tarczę | On while prices are transformed by the shield. Controlled by the EMS |

The existing `binary_sensor.tge_rdn_is_dynamic_tariff` (Taryfa dynamiczna) still only reports the contract type.

All price sensors expose `prices_today_gross` and `prices_tomorrow_gross` attributes containing hourly breakdowns, as well as `is_working_day`, `price_source`, `dst_support`, and `last_update`.

### Flat daily pricing (EMS)

`sensor.tge_rdn_current_price` exposes two independent boolean attributes for the current local calendar day:

*   **`distribution_flat_price`:** The distribution rate is the same for every hour of the day. This follows the configured tariff schedule, including weekends and Polish public holidays. Standard `G12` still varies by hour on days off.
*   **`buying_flat_price`:** The seller's billed energy price, excluding distribution, is fixed for the whole day. This is `true` if the static energy rates do not vary or the shield transform applies. A dynamic tariff without the transform yields `false`.

For example, with Pstryk Dynamic and Tauron G13 on Christmas Day, distribution is flat regardless of the switch, while energy becomes flat only when the shield transform is on. The EMS can skip searching for the cheapest hour by total cost **within today** when both attributes are `true`. This does not imply that prices tomorrow are the same.

The legacy `weekend_flat_price` is unchanged: it describes a combination of static seller rates and a `weekend_low_zone` in the [tariff catalog](./custom_components/tge_rdn/tariffs.json), not today's rates or the shield state.

## Tarcza (price shield)

Some dynamic sellers offer a *tarcza*: it limits the average netto energy price over the month (weighted by your consumption, excluding distribution) to a threshold. When the monthly average exceeds the threshold, the seller bills the whole month at the threshold.

**The integration is only a data provider.** It does not know your consumption and never computes the monthly average. Your EMS does that, using the hourly `price_tge` attribute, and tells the integration when the shield transforms prices by turning the `switch.tge_rdn_shield_transform` switch on or off. **The integration never changes the switch by itself** (no automatic month reset); it only restores the last state after a restart.

While the switch is on (and the shield is enabled in options), for the current calendar month:

*   the energy price is **flat and equal to the shield threshold in every hour**, including hours when the TGE price is lower. If the seller's exchange fee is not part of the shield base, it is added on top (`threshold + exchange fee`);
*   hours of the next month (for example tomorrow's prices on the last day of a month) are never transformed;
*   the monthly trade fee sensor includes the shield surcharge (for example Tauron's 19.10 PLN netto) whenever the shield is enabled, regardless of the switch.

**`price_tge` is always the raw TGE price**, so your EMS can keep computing the average from it and detect when it drops back below the threshold.

New hourly attributes in `prices_today_gross` / `prices_tomorrow_gross` (all netto values in PLN/MWh, not rounded): `exchange_fee`, `price_energy_netto`, `shield_applied`, `distribution_zone`, `distribution_netto`. `price_gross_pln_mwh = (price_energy_netto + distribution_netto) * (1 + vat_rate)`. Entity-level attributes: `vat_rate`, `shield_enabled`, `shield_threshold_netto_pln_mwh`, `shield_includes_exchange_fee`, `shield_transform_active`.

### Two cost counters (EMS)

While the switch is on, `price_energy_netto` is flat, so a single cost counter would be provisional: if cheap hours later pull the monthly average below the threshold, the seller bills the month at market prices and the earlier flat-priced hours were over-counted. To keep the true cost known at any time, let the EMS run **two counters in parallel for the whole month, regardless of the switch**:

*   **market counter:** kWh × `current_energy_price_market` (the raw price);
*   **shield counter:** kWh × `shield_energy_price` (the flat price).

The cost the seller will bill for the period is the **lower of the two**: if the consumption-weighted average is above the threshold the whole month is billed at the shield price, otherwise at market prices. "Market counter > shield counter" is exactly the "average above the threshold" condition the EMS uses to switch the transformation on, so one comparison drives the switch and the cost forecast. This assumes a constant threshold and a billing period equal to the calendar month. The distribution cost is counted separately with `current_distribution_price`; `energy + distribution` always equals `current_price`. The integration only provides the prices; it does not know your consumption and does not count anything (see ADR 0001).

New hourly attributes: `price_energy_market_netto` and `price_energy_shield_netto` (netto PLN/MWh; the latter is `null` when the shield is disabled or the tariff is static).

The threshold defaults come from `tariffs.json` (Pstryk 50 gr/kWh netto, Tauron 55 gr/kWh netto) and can be overridden in the options. Existing Pstryk installations get the shield enabled (with the switch off) after upgrading.

## Technical Details

*   **Architecture:** Standard Home Assistant custom component using a `DataUpdateCoordinator`.
*   **Dependencies:** `requests`, `beautifulsoup4` (no heavy libraries like pandas).
*   **Data Source:** Parses the HTML table directly from TGE.
*   **Tariff Database:** `tariffs.json` — bundled JSON file with seller and distributor definitions (rates, zone schedules, fixed fees). All rates are netto (VAT applied at runtime).
*   **Requests to TGE:** prices of a day are final once published, so a complete day is fetched once and then served from a cache (also persisted in `.storage/tge_rdn.<entry_id>`, so a restart does not need TGE). At midnight tomorrow's prices become today's without a request. Tomorrow's prices are polled from 12:00 until they appear. Calling `homeassistant.update_entity` only recomputes the state from the cache.
*   **Rate limit and backoff:** at most one request round per 5 minutes; after a network error (timeout, HTTP error, page without the price table) the next attempt waits 5, 10, 20, 40, then 60 minutes. Cached prices are kept on errors. The `last_fetch`, `last_fetch_error`, `fetch_failures` and `next_fetch_allowed` attributes show the state.

## Recent Changes

### v2.4.1
*   **Daily flat-price flags:** `sensor.tge_rdn_current_price` now exposes `distribution_flat_price` and `buying_flat_price` separately. They follow the day's tariff schedule, including Polish public holidays, and the energy flag reflects the shield transform. `weekend_flat_price` is unchanged.

### v2.4.0
*   **Flat weekend pricing:** `sensor.tge_rdn_current_price` now exposes `weekend_flat_price` for the EMS when energy and distribution are both at their lowest fixed rates throughout Saturday and Sunday.

### v2.3.0
*   **Component price sensors:** gross `current_distribution_price`, `current_energy_price` and `current_energy_price_market` (always raw), plus `shield_energy_price` (flat shield price, when the shield is enabled). They are the inputs for tracking real costs and for the two EMS cost counters (market vs shield). New hourly attributes `price_energy_market_netto` and `price_energy_shield_netto`. Existing entities are unchanged.

### v2.2.1
*   **Fix:** a single TGE timeout no longer wipes today's prices. Complete days are cached (also on disk) and never re-fetched; requests to tge.pl are rate-limited with exponential backoff, so an automation retrying `update_entity` cannot get the IP blocked. The hour-boundary timer no longer leaks on options reload.

### v2.2.0
*   **Tarcza (price shield):** New options step, shield threshold sensor, `shield_active` and `hourly_energy_price` binary sensors and a `shield_transform` switch for the EMS. Hourly attributes now include the price breakdown (`exchange_fee`, `price_energy_netto`, `shield_applied`, `distribution_zone`, `distribution_netto`); `price_tge` is always raw.
*   **Trade fee:** includes the shield surcharge when the shield is enabled (Tauron).
*   **Maintenance:** single `VERSION` constant used in logs and attributes.

### v2.1.6
*   **Tariff Fix:** Corrected the afternoon low-price window for G12 tariffs so it also applies on weekends and Polish public holidays, including seasonal PGE hours.

### v2.1.5
*   **Patch Release:** Bumped the integration version for the GitHub release and aligned package metadata across Home Assistant distribution files.

### v2.1.1
*   **Tariff System Overhaul:** Configuration now uses a 2-step flow — select your dealer and distributor, then select the specific tariffs. Rates, zones, and fixed fees are populated automatically from the built-in `tariffs.json` database.
*   **Static Tariff Support:** Non-dynamic tariffs (G11, G12, G12w, G13) use the seller's contracted fixed energy prices instead of TGE spot prices.
*   **Zone-based Distribution:** Distribution rates are resolved automatically using per-tariff zone schedules (hour, day type, season).
*   **Negative Price Handling:** Per-seller configuration for whether negative TGE prices are passed through or clamped to zero.
*   **New Sellers & Distributors:** Added Tauron Sprzedaż (G13 tariff), Pstryk (negative prices), E.ON Polska, Enea Operator, Energa Operator, Tauron Dystrybucja (G13 tariff).
*   **Update Interval:** Changed the default (off-peak) interval from 60 min to 30 min.

### v1.8.5
*   **Localization:** Fixed entity names language.

### v1.8.4
*   **Localization:** Added Polish entity names.
*   **Fixed Fees:** Added support for constant monthly fees (transmission, transitional, subscription, capacity, trade).

### v1.8.2
*   **Data Source:** Switched to "Fixing I" as the primary price source for better accuracy.
*   **Attribute:** Added `price_source` attribute to sensors.

### v1.8.1
*   **Fix:** Corrected date parameter handling in URL to ensure accurate daily data.
*   **Feature:** Added `is_working_day` attribute to current price sensor.

### v1.8.0
*   **Major Overhaul:** Switched from downloading Excel files to direct HTML parsing.
*   **Performance:** Removed `pandas` and `openpyxl` dependencies, significantly reducing size and memory usage.

## Credits

Created by @szczepuz999.