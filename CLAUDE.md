# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A Home Assistant custom component (HACS) at `custom_components/tge_rdn/`. It scrapes hourly day-ahead electricity prices from TGE RDN (https://tge.pl/energia-elektryczna-rdn, "Fixing I" first, then Fixing II / weighted average as fallbacks). It then computes the final consumer price: seller energy price + exchange fee + distribution zone rate, plus VAT. The domain is the Polish electricity market. Seller ("dealer", sprzedawca) and distributor (DSO, dystrybutor) are independent choices, each with its own tariff.

## Commands

No build step, linter config, or CI. Tests are plain `unittest` classes run with pytest:

```bash
python -m pytest tests/test_resolve_zone.py tests/test_tariff_logic.py tests/test_binary_sensor.py   # real unit tests
python -m pytest tests/test_tariff_logic.py::TestTariffLogic::test_single_tariff_g11                  # single test
```

- Only the three files above are real offline unit tests. They stub `homeassistant.*` through `sys.modules` before importing `custom_components.tge_rdn`, so Home Assistant does not need to be installed. Run them from the repo root. New tests must use the same mocking preamble.
- The other `tests/test_*.py` files (`test_simple`, `test_tge_scraping`, `test_v1.8.2_final`, …) are old standalone scripts. Many hit the live TGE site. Don't treat them as a regression suite. `tests/tge_page_sample.html` is a saved TGE page for offline parsing checks.
- Many tests hard-code expected rates and totals taken from `tariffs.json`. When you change a rate in the JSON, update the matching test assertions in the same commit (recent commits do this). As of this writing, 4 `test_tariff_logic.py` tests fail because their expected values no longer match the JSON.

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
- Scraping uses blocking `requests` + BeautifulSoup and must run in the executor. The update interval varies by time of day. An extra 5-minute timer forces a refresh at each hour boundary.

**Config.** The config flow (`config_flow.py`) has 2 steps: `user` (dealer, distributor, unit, VAT), then `tariffs` (dealer tariff, distributor tariff, auto-filled fees). The options flow mirrors it, and changing options reloads the entry. Sensors read `entry.options`. `load_tariffs()` is duplicated in `sensor.py`, `config_flow.py`, and `binary_sensor.py`.

**Entities.** Three coordinator-backed price sensors (`current_price`, `next_hour_price`, `daily_average`), five standalone fixed-fee sensors that read `fixed_fees` from JSON (or options), and a binary sensor `is_dynamic_tariff`. Entity names are Polish (`ENTITY_NAMES_PL` in `sensor.py`). Config UI strings live in `strings.json` + `translations/{en,pl}.json`, so keep all three in sync.

## Conventions

- **Releases:** bump the version in `manifest.json` and `hacs.json` together. Recent tariff-fix commits bump both. The version also appears in log strings in `__init__.py` / `sensor.py` and in the README "Recent Changes" section, and those are currently out of date (they say 2.1.6 while the manifest says 2.1.9).
- Log messages use emoji prefixes (🚀 startup, ✅ success, ❌ error, ⏰ timing, 🔍/📡 fetch).
- Constants live in `const.py` as `CONF_*`, `DEFAULT_*`, `UNIT_*`.

## Other agent docs in the repo (partly stale)

- `.github/instructions/tge-rdn-development.instructions.md` and `.github/prompts/add-tariff.prompt.md` cover the domain model (tariff types G11/G12/G12w/G12n/G13/G13s/G14, bill components) and the add-tariff workflow. Caveat: they describe a 4-step wizard and a `vat_rate` on each seller tariff. The code actually has a 2-step flow, and VAT is a single global option.
- `.gemini/skills/tge-rdn-dev/references/tariffs_schema.md` matches the current zone-based schema. The copy in `tge-rdn-dev/` (repo root) is outdated: it documents the old `logic: single|dual_standard|…` / `dist_low|med|high` schema.
