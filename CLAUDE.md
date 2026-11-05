# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A Home Assistant custom component (HACS) at `custom_components/tge_rdn/`. It scrapes hourly day-ahead electricity prices from TGE RDN (https://tge.pl/energia-elektryczna-rdn, "Fixing I" first, then Fixing II / weighted average as fallbacks). It then computes the final consumer price: seller energy price + exchange fee + distribution zone rate, plus VAT. The domain is the Polish electricity market. Seller ("dealer", sprzedawca) and distributor (DSO, dystrybutor) are independent choices, each with its own tariff.

## Commands

No build step, linter config, or CI. Tests are plain `unittest` classes run with pytest:

```bash
python -m pytest tests/test_resolve_zone.py tests/test_tariff_logic.py tests/test_binary_sensor.py tests/test_price_shield.py tests/test_price_cache.py   # real unit tests
python -m pytest tests/test_tariff_logic.py::TestTariffLogic::test_single_tariff_g11                  # single test
```

- Only the five files above are real offline unit tests. They stub `homeassistant.*` through `sys.modules` before importing `custom_components.tge_rdn`, so Home Assistant does not need to be installed. Run them from the repo root. New tests must use the same mocking preamble, except tests of pure modules (`test_price_cache.py` loads `price_cache.py` directly).
- The other `tests/test_*.py` files (`test_simple`, `test_tge_scraping`, `test_v1.8.2_final`, …) are old standalone scripts. Many hit the live TGE site. Don't treat them as a regression suite. `tests/tge_page_sample.html` is a saved TGE page for offline parsing checks.
- Many tests hard-code expected rates and totals taken from `tariffs.json`. When you change a rate in the JSON, update the matching test assertions in the same commit (recent commits do this). The suite is currently green.

## Architecture

**Data-driven tariffs.** `tariffs.json` is the single source of truth: `sellers[]` and `distributors[]`, each with `tariffs[]`. Adding or fixing a seller, distributor, or tariff should normally be a JSON-only change. The Python code has no `if tariff == "G12"` branching.
- Seller tariff: `is_dynamic`, plus `exchange_fee` / `trade_fee` for dynamic tariffs, or `energy_prices_netto_mwh` keyed by zone name for static tariffs. Seller-level `negative_prices_allowed` decides whether negative TGE prices are clamped to 0.
- Distributor tariff: `zones` (`zone_name -> {rate, schedule[]}`) and `fixed_fees`. All rates are **netto PLN/MWh**. VAT is applied at runtime.
- Zone names must match between the seller's `energy_prices_netto_mwh` keys and the distributor's `zones` keys (`all`, `low`/`high`, `peak`/`mid_peak`/`off_peak`). The resolved distributor zone also selects the static seller price, with `all` as the fallback.

**Zone resolution** (`sensor.py: resolve_zone`). The resolver walks the zones in JSON order and returns the first rule that matches `hours` (0–23) + `days` (`all|workdays|weekends|holidays`) + `season` (`summer` = Apr–Sep, `winter` = Oct–Mar) or `months`. If nothing matches, it falls back to the zone with `{"default": true}`. Because the first match wins, rule order across zones matters. `is_polish_holiday` (Easter-based movable feasts) feeds both `holidays` and `workdays`.

**Price calculation** (`TGERDNSensor._compute_total`): `(base + exchange_fee_if_dynamic + dist_rate) * (1 + vat)`. `base` is the static seller price, or the TGE price (clamped unless negatives are allowed). Unit conversion happens last. EUR uses a hard-coded rate of 4.3.

**TGE scraping quirks** (`TGERDNDataUpdateCoordinator._parse_html_table_for_date`):
- To get prices for date X, request `?dateShow=<X-1 as dd-mm-YYYY>`. The page shows the *next* day.
- TGE hours run 1–24: hour `h` covers `(h-1):00–h:00`. So the current price uses `now.hour + 1`. DST days have 23 or 25 rows.
- Scraping (`fetch_tge_day`) uses blocking `requests` + BeautifulSoup and must run in the executor. It raises `FetchError` on network-level failures (timeout, HTTP error, page without the table) and returns None only if the date is not on the page.

**Request guard** (`price_cache.py`, pure, tested in `tests/test_price_cache.py`). Never bypass it: tge.pl blocks IPs that poll too often, and EMS clients may call `update_entity` in a loop. A complete day (≥23 hours) is final and never fetched again; at midnight `tomorrow` becomes `today`; failures keep cached prices. `FetchGuard` allows one attempt per 5 min and backs off 5→60 min after failures. Cache + backoff persist in `.storage/tge_rdn.<entry_id>`, so restarts need no request, and a failed first fetch must not raise `ConfigEntryNotReady`. A timer refreshes at each full hour (unregistered on unload).

**Config.** The config flow (`config_flow.py`) has 3 steps: `user` (dealer, distributor, unit, VAT), then `tariffs` (dealer tariff, distributor tariff, auto-filled fees), then `shield` (only if the seller tariff has a `price_shield` block: enabled + threshold in gr/kWh netto). The options flow mirrors it, and changing options reloads the entry. Sensors read `entry.options`. `load_tariffs()` is duplicated in `sensor.py`, `config_flow.py`, and `binary_sensor.py`.

**Entities.** Three coordinator-backed price sensors (`current_price`, `next_hour_price`, `daily_average`), three gross component sensors (`current_distribution_price`, `current_energy_price`, `current_energy_price_market`; `COMPONENT_PRICE_KEYS` in `sensor.py` maps them to `_price_breakdown` keys) plus `shield_energy_price` (only while the shield is enabled), five standalone fixed-fee sensors that read `fixed_fees` from JSON (or options), a binary sensor `is_dynamic_tariff`, and the shield entities: sensor `shield_threshold`, binary sensors `shield_active` and `hourly_energy_price`, switch `shield_transform` (platforms: sensor, binary_sensor, switch). Entity names are Polish (`ENTITY_NAMES_PL` in `sensor.py`). Config UI strings live in `strings.json` + `translations/{en,pl}.json`, so keep all three in sync.

**Price shield (tarcza).** `shield.py` is a pure module (no Home Assistant imports) with `ShieldConfig`, `resolve_shield`, `shield_applies`, `energy_price_netto` and `ShieldTransformState` (the switch state shared between platforms via `hass.data[DOMAIN][entry_id]["shield_state"]`). The seller tariff gets an optional `price_shield` block in `tariffs.json` (`default_enabled`, `threshold_netto_gr_kwh`, `includes_exchange_fee`, `trade_fee_shield`). Hourly attributes expose the price breakdown. `price_tge` is never modified, `market_price_netto` / `shield_price_netto` give the raw and the flat price for the EMS's two cost counters (README, "Two cost counters"), the flat-threshold rule and "only the EMS toggles the switch" are fixed by the ADR. Read `CONTEXT.md` (domain glossary: tarcza vs transformacja cen przez tarczę vs taryfa dynamiczna) and `docs/adr/` before touching this.

## Conventions

- **Releases:** bump the version in `manifest.json` and `hacs.json` together. Recent tariff-fix commits bump both. `const.VERSION` (used in log strings and the `version` attribute) and the README header and "Recent Changes" section must be bumped too.
- Log messages use emoji prefixes (🚀 startup, ✅ success, ❌ error, ⏰ timing, 🔍/📡 fetch).
- Constants live in `const.py` as `CONF_*`, `DEFAULT_*`, `UNIT_*`.

## Other agent docs in the repo (partly stale)

- `.github/instructions/tge-rdn-development.instructions.md` and `.github/prompts/add-tariff.prompt.md` cover the domain model (tariff types G11/G12/G12w/G12n/G13/G13s/G14, bill components) and the add-tariff workflow. Caveat: they describe a 4-step wizard and a `vat_rate` on each seller tariff. The code actually has a 3-step flow (the third, `shield`, only for tariffs with a `price_shield` block), and VAT is a single global option.
- `.gemini/skills/tge-rdn-dev/references/tariffs_schema.md` documents the current zone-based schema including `price_shield`. The copy in `tge-rdn-dev/` (repo root) is outdated: it documents the old `logic: single|dual_standard|…` / `dist_low|med|high` schema.
