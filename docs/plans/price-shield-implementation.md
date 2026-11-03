# Implementation plan: Tarcza (price shield) for dynamic tariffs

Target version: **2.2.0**. This plan is meant to be handed to an implementation agent. It is self-contained, but read these first:

- `CLAUDE.md`: repo commands, architecture, conventions.
- `CONTEXT.md`: domain glossary. Use its terms. **Tarcza** ≠ **transformacja cen przez tarczę** ≠ **taryfa dynamiczna**.
- `docs/adr/0001-tarcza-sterowana-przez-ems.md`: the two non-negotiable decisions:
  1. The integration never computes averages and never changes the transform switch; `price_tge` is never modified.
  2. While the transform is on, the energy price is **flat = threshold** in every hour, including hours cheaper than the threshold. Do NOT "fix" this to `min()`.

## Behaviour summary

The integration is only a data provider. The external EMS (Sauron) computes the monthly average energy price from the hourly `price_tge` attribute. When the average exceeds the shield threshold, it turns on the transform switch. The integration then reports flat energy prices for the current calendar month until Sauron turns the switch off.

Energy price netto per hour (PLN/MWh), for a dynamic seller tariff:

| condition | `price_energy_netto` |
|---|---|
| shield not applied (see below) | `base + exchange_fee`, where `base` = TGE price, clamped to ≥ 0 unless `negative_prices_allowed` (unchanged from today) |
| shield applied, `includes_exchange_fee: false` | `threshold_pln_mwh + exchange_fee` |
| shield applied, `includes_exchange_fee: true` | `threshold_pln_mwh` |

The shield is **applied** to an hour only if ALL of these hold:
- the seller tariff is dynamic and has a `price_shield` block,
- the shield is enabled in options,
- the transform switch is on,
- the hour is in the same calendar year+month as "now".

So tomorrow's hours in a new month are never transformed.

For static seller tariffs nothing changes: `price_energy_netto` = seller zone price, and `exchange_fee` = 0.

Then: `price_gross_pln_mwh = (price_energy_netto + distribution_netto) * (1 + vat)`. This is identical to today's `_compute_total` when the shield is not applied.

Threshold: options store it in **gr/kWh netto**. Internally and in the entity state it is **PLN/MWh netto**: `pln_mwh = gr_kwh * 10`.

## Step 0: Fix the 4 stale tests (separate, first)

PGE Dystrybucja G11 rate was intentionally changed 349.59 → 389.59 in commit `45a9d4b`. The JSON is right; the tests are stale. In `tests/test_tariff_logic.py`, update the values and their comments:

- `test_single_tariff_g11`: 349.59 → 389.59 (both asserts and the comment).
- `test_pstryk_negative_prices_allowed`: `(-50 + 80 + 389.59) * 1.23 = 516.0957`
- `test_tauron_negative_prices_clamped`: `(0 + 89.2 + 389.59) * 1.23 = 588.9117`
- `test_pstryk_positive_prices`: `(300 + 80 + 389.59) * 1.23 = 946.5957`

Check: `python -m pytest tests/test_resolve_zone.py tests/test_tariff_logic.py tests/test_binary_sensor.py` is fully green before you start Step 1.

## Step 1: `tariffs.json`

Add a `price_shield` block to the two dynamic tariffs. Values are netto, following the file convention.

```json
// Pstryk → Dynamic
"price_shield": { "default_enabled": true,  "threshold_netto_gr_kwh": 50, "includes_exchange_fee": false, "trade_fee_shield": 0.0 }
// Tauron Sprzedaż → Dynamic
"price_shield": { "default_enabled": false, "threshold_netto_gr_kwh": 55, "includes_exchange_fee": false, "trade_fee_shield": 19.10 }
```

`trade_fee_shield` is a monthly netto surcharge **added** to `trade_fee` while the shield is enabled. 19.10 = 23.49 brutto / 1.23. All four keys are optional with these defaults: `false`, `0`, `false`, `0.0`.

## Step 2: New pure module `custom_components/tge_rdn/shield.py`

The module must have **no Home Assistant imports**, so it is unit-testable without mocks. Contents:

```python
@dataclass(frozen=True)
class ShieldConfig:
    available: bool            # selected seller tariff is dynamic and has a price_shield block
    enabled: bool              # available AND user enabled it
    threshold_gr_kwh: float
    includes_exchange_fee: bool
    trade_fee_shield: float    # netto PLN/month
    @property
    def threshold_pln_mwh(self) -> float: return self.threshold_gr_kwh * 10

def find_seller_tariff(tariffs_data: dict, dealer: str | None, tariff: str | None) -> dict | None
def resolve_shield(options: Mapping, tariffs_data: dict) -> ShieldConfig
def shield_form_defaults(prev_options: Mapping, new_options: Mapping, tariffs_data: dict) -> tuple[bool, float]
def shield_applies(config: ShieldConfig, transform_active: bool, when: datetime, now: datetime) -> bool
def energy_price_netto(tge_price, exchange_fee, negative_allowed, config, applied) -> float   # dynamic tariffs only

class ShieldTransformState:
    """Runtime holder for the transform switch state, shared between platforms of one config entry."""
    active: bool = False
    def set_active(self, value: bool) -> None      # updates and calls listeners only if the value changed
    def add_listener(self, cb: Callable[[], None]) -> Callable[[], None]   # returns an unsubscribe function
```

Rules for `resolve_shield`:
- **Enabled**: if `CONF_SHIELD_ENABLED` is missing from options, use the JSON `default_enabled`. This is the upgrade path: existing Pstryk users get the shield enabled, with the switch off.
- **Threshold**: if `CONF_SHIELD_THRESHOLD` is missing, use the JSON `threshold_netto_gr_kwh`.
- **No block**: if the tariff is not dynamic or has no block, return `available=False, enabled=False`, even if the options say enabled.

Rules for `shield_form_defaults`:
- If dealer and dealer tariff are unchanged versus `prev_options`, keep the previous option values.
- Otherwise use the JSON defaults. For example, switching from Pstryk to Tauron must not carry over `enabled=True` / 50.

Use `find_seller_tariff` in the new code. Refactoring the existing duplicated lookups is optional and out of scope.

## Step 3: `const.py`

Add these constants:
- `VERSION = "2.2.0"`
- `CONF_SHIELD_ENABLED = "shield_enabled"`
- `CONF_SHIELD_THRESHOLD = "shield_threshold_gr_kwh"`
- `SENSOR_SHIELD_ACTIVE = "shield_active"`
- `SENSOR_HOURLY_ENERGY_PRICE = "hourly_energy_price"`
- `SENSOR_SHIELD_THRESHOLD = "shield_threshold"`
- `SWITCH_SHIELD_TRANSFORM = "shield_transform"`

Replace the hard-coded `"2.1.6"` strings in `__init__.py` and `sensor.py` (log lines and the `version` attribute) with `VERSION`.

## Step 4: `__init__.py`

- `PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.SWITCH]`
- Replace `hass.data[DOMAIN][entry.entry_id] = entry.data` with `= {"shield_state": ShieldTransformState()}`. Nothing else reads it; confirm with grep.
- Every platform's `async_setup_entry` gets the state with `hass.data[DOMAIN][entry.entry_id]["shield_state"]`.

## Step 5: `sensor.py`

### `TGERDNSensor`
- Add the constructor params `shield_state: ShieldTransformState | None = None`. If it is `None`, create a private, inactive one so the existing tests keep working.
- Store `self._shield = resolve_shield(opts, tariffs_data)`.
- Add `def _now(self) -> datetime: return datetime.now()` so tests can override it.
- Add `_price_breakdown(self, tge_price, when) -> dict`. It returns `exchange_fee`, `price_energy_netto`, `shield_applied`, `distribution_zone`, `distribution_netto`, `total_netto`. Compute the zone with the existing `_resolve(when)`.
- `_compute_total(tge_price, when)` keeps its signature and returns `breakdown["total_netto"] * (1 + vat)`. Existing tests call it. `current_price`, `next_hour_price` and `daily_average` then pick up the transform automatically.
- In `async_added_to_hass`, call `await super().async_added_to_hass()`, then `self.async_on_remove(self._shield_state.add_listener(self.async_write_ha_state))`.
- Hourly attribute entries in both `prices_today_gross` and `prices_tomorrow_gross`, in this order:
  `hour, time, price_tge, exchange_fee, price_energy_netto, shield_applied, distribution_zone, distribution_netto, price_gross_pln_mwh, price_gross`
  - `price_tge` stays exactly `h["price"]`.
  - The new netto fields are **not rounded**.
  - `price_gross_pln_mwh` and `price_gross` keep their current rounding (2 and 6 decimal places).
- Entity-level attributes to add: `vat_rate`, `shield_enabled`, `shield_threshold_netto_pln_mwh` (`None` if not available), `shield_includes_exchange_fee`, `shield_transform_active` (`shield_state.active and shield.enabled`).

### `TGEFixedFeeSensor` (trade fee only)
- The value becomes `trade_fee + (trade_fee_shield if shield.enabled else 0)`, then gross as today.
- Add the attributes `trade_fee_base` and `trade_fee_shield` (netto).
- The other fees are unchanged.

### New `TGEShieldThresholdSensor`
- Polish name "Próg tarczy", unique_id `f"{DOMAIN}_{entry_id}_{SENSOR_SHIELD_THRESHOLD}"`, unit `"PLN/MWh"`, icon `mdi:shield-half-full`.
- State: `threshold_pln_mwh`.
- `available` is `shield.enabled`.
- Attributes: `threshold_gr_kwh`, `includes_exchange_fee`, `seller`, `seller_tariff`.

Add the new Polish names to `ENTITY_NAMES_PL`.

### Entity creation rule (shared by the threshold sensor and the switch)
Create the entity if `shield.enabled`, **or** if it already exists in the entity registry (`homeassistant.helpers.entity_registry.async_get(hass).async_get_entity_id(platform, DOMAIN, unique_id)`). An entity that was created once is never removed. When the shield is disabled or the tariff loses its shield block, the entity reports `available = False`. Never report 0.

## Step 6: `binary_sensor.py`

- Keep `TGEDynamicTariffBinarySensor` **unchanged**. It reports the contract type.
- New `TGEShieldActiveBinarySensor`:
  - Name "Tarcza aktywna", key `SENSOR_SHIELD_ACTIVE`, icon `mdi:shield-check`.
  - `is_on = shield.enabled`.
  - Always created.
  - Attributes: `available_for_tariff`, `threshold_gr_kwh`.
- New `TGEHourlyEnergyPriceBinarySensor`:
  - Name "Godzinowa cena energii", key `SENSOR_HOURLY_ENERGY_PRICE`, icon `mdi:chart-bell-curve`.
  - `is_on = tariff.is_dynamic and not (shield.enabled and shield_state.active)`.
  - Always created.
  - Registers a `shield_state` listener in `async_added_to_hass`.
- Both take `(entry, tariffs_data, shield_state=None)`.

## Step 7: New `switch.py`

`TGEShieldTransformSwitch(SwitchEntity, RestoreEntity)`:
- Polish name "Transformacja cen przez tarczę", unique_id `f"{DOMAIN}_{entry_id}_{SWITCH_SHIELD_TRANSFORM}"`, icon `mdi:shield-sync`.
- `is_on` returns `shield_state.active`.
- `async_turn_on` / `async_turn_off` call `shield_state.set_active(True/False)`, then `async_write_ha_state()`.
- `available` is `shield.enabled`. The state is kept while the entity is unavailable, but it has no effect on prices, because `shield_applies` checks `enabled`.
- `async_added_to_hass`:
  - Restore the last state: `last = await self.async_get_last_state()`; if `last and last.state == "on"`, call `shield_state.set_active(True)`.
  - Register a listener so the switch re-renders.
- **No other logic.** The integration never turns it on or off on its own: no month reset, no automation.
- Use the creation rule from Step 5.

## Step 8: Config and options flow (`config_flow.py`)

Add a third step `shield` to both `TGERDNConfigFlow` and `TGERDNOptionsFlow`:
- After the `tariffs` step, call `resolve_shield(self.data, tariffs_data)`.
  - If it is not `available`: set `data[CONF_SHIELD_ENABLED] = False` and create the entry as today.
  - If it is available: go to `async_step_shield`.
- Form fields:
  - `vol.Required(CONF_SHIELD_ENABLED, default=<from shield_form_defaults>): bool`
  - `vol.Required(CONF_SHIELD_THRESHOLD, default=<…>): vol.All(vol.Coerce(float), vol.Range(min=0))`
- `prev_options`: in the options flow, `config_entry.options`; in the config flow, `{}`.
- Existing behaviour stays as it is: auto-filling `exchange_fee` / `trade_fee`, the unique_id abort, and reload on options change.

## Step 9: Translations

Keep `strings.json`, `translations/en.json` and `translations/pl.json` in sync.

- Add the `shield` step under both `config.step` and `options.step`.
  - PL title: "Tarcza".
  - PL description: "Tarcza ogranicza średnią cenę energii netto w miesiącu do progu. Zaznacz, jeśli tarcza jest aktywna w Twojej umowie u sprzedawcy. Próg podaj w gr/kWh netto (bez dystrybucji)."
  - Field labels: "Tarcza aktywowana u sprzedawcy", "Próg tarczy (gr/kWh netto)".
  - Add English equivalents in the EN files.
- `strings.json` is also missing the `config.step.tariffs` block; add it while you are there.
- Add `entity.sensor.shield_threshold`, `entity.binary_sensor.shield_active`, `entity.binary_sensor.hourly_energy_price` and `entity.switch.shield_transform` descriptions in the same style as the existing ones.

## Step 10: Tests (new file `tests/test_price_shield.py`)

Copy the mocking preamble from `tests/test_tariff_logic.py`. Also stub these modules, defining plain classes as the bases:
- `homeassistant.components.switch` with `SwitchEntity`,
- `homeassistant.components.binary_sensor` with `BinarySensorEntity`,
- `homeassistant.helpers.restore_state` with `RestoreEntity`,
- `homeassistant.helpers.entity_registry`.

Subclassing a `MagicMock` instance does not work. The bases must be real classes.

pytest runs all files in one process, and whichever file imports `sensor.py` first decides the mocks. The new file must pass **both** standalone and in the combined run.

Test cases. Use the real `tariffs.json`, PGE Dystrybucja G11 (389.59), VAT 0.23, and `now = 2026-11-15 12:00` unless stated otherwise.

**`shield.py` (pure)**
1. Pstryk Dynamic, no shield options → `available` and `enabled` are True, threshold 50 gr/kWh, `threshold_pln_mwh == 500`, `trade_fee_shield == 0`.
2. Tauron Dynamic, no shield options → `available` True, `enabled` False, 55 → 550, `trade_fee_shield == 19.10`.
3. An options override (`enabled=True`, threshold 52.5) → `threshold_pln_mwh == 525`.
4. A static tariff (PGE G11) or a seller without a block, with `CONF_SHIELD_ENABLED=True` → `available` and `enabled` are both False.
5. `shield_applies`: same month → True; `when=2026-12-01 00:00` with `now=2026-11-30 15:00` → False; switch off → False; shield disabled → False.
6. `shield_form_defaults`: same dealer+tariff keeps previous values; Pstryk→Tauron switches to the JSON defaults (False, 55).
7. `ShieldTransformState`: a listener is called on a change, is not called when the value is set to the same value, and unsubscribe works.

**`TGERDNSensor` pricing**, Pstryk Dynamic, exchange_fee 80:
8. Switch off, TGE 300 → `price_energy_netto` 380, `shield_applied` False, total `(380 + 389.59) * 1.23`.
9. Switch on (shield_state.active=True), TGE 300 → energy 580 (500 + 80), total `(580 + 389.59) * 1.23 = 1190.5957`.
10. Switch on, TGE 900 and TGE −50 → both have energy 580. This is the flat-price rule.
11. A copy of the tariffs data with `includes_exchange_fee: true` → energy 500.
12. Switch on, `CONF_SHIELD_ENABLED=False` → raw pricing (energy 380).
13. Switch on, `now=2026-10-31 15:00`, tomorrow hour `2026-11-01 10:00` → not transformed. A today hour on 2026-10-31 → transformed.
14. Attributes with coordinator data for today: under the transform, `price_tge` equals the raw input for every hour, `shield_applied` is True, `exchange_fee` is 80, and `distribution_zone` / `distribution_netto` are present. The entity-level `shield_transform_active` is True and `shield_threshold_netto_pln_mwh` is 500.
15. Static seller (PGE Obrót G11) → `exchange_fee` 0, energy 504.07, `shield_applied` False, regardless of the switch.

**Fees and other entities**
16. Trade fee for Tauron Dynamic with the shield enabled → `(0 + 19.10) * 1.23`. The `trade_fee_base` and `trade_fee_shield` attributes are present. With the shield disabled → 0.
17. Threshold sensor: Pstryk → state 500, `threshold_gr_kwh` 50, available. Tauron with the shield disabled → `available` False.
18. Shield-active binary sensor: Pstryk → on; Tauron default → off; static tariff → off.
19. Hourly-energy-price binary sensor: Pstryk with the switch off → on; switch on → off; Pstryk with the shield disabled and the switch on → on; static tariff → off.
20. Switch: `async_turn_on` / `async_turn_off` update `shield_state` and notify listeners. Restoring a mocked last state of `"on"` sets the state to active. `available` is False when the shield is disabled. Run async methods with `asyncio.run`.
21. The existing `TGEDynamicTariffBinarySensor` tests are untouched and still pass.

Verification commands (all must be green):
```bash
python -m pytest tests/test_resolve_zone.py tests/test_tariff_logic.py tests/test_binary_sensor.py tests/test_price_shield.py
python -m pytest tests/test_price_shield.py
python -c "import json; json.load(open('custom_components/tge_rdn/tariffs.json', encoding='utf-8'))"
```
Also do a syntax and import check: `python -m py_compile custom_components/tge_rdn/*.py`.

## Step 11: Version and docs

- Set version `2.2.0` in `manifest.json`, `hacs.json`, `const.VERSION` and the README header.
- README:
  - Add a "Tarcza (price shield)" section: what it is, the config step, the 4 new entities, the new hourly attributes.
  - State explicitly that the EMS must drive the switch and that `price_tge` is always raw.
  - Add a `v2.2.0` entry to "Recent Changes".
  - Leave the old version entries alone.
- `CLAUDE.md`:
  - Update the config flow description to 3 steps, the entity list and the platforms (now includes `switch`).
  - Mention `shield.py`, the `price_shield` JSON block, and that the stale-test note is resolved.
  - Point to `CONTEXT.md` and `docs/adr/`.
- `.gemini/skills/tge-rdn-dev/references/tariffs_schema.md`: document the `price_shield` block.

## Out of scope (do not implement)

- 15-minute resolution.
- Consumption tracking or averaging in the integration.
- Automatic month reset of the switch.
- Enea "Ceny Dynamiczne Max".
- Statutory price caps.
- Refactoring the duplicated `load_tariffs()`.

## Known data caveats (do not block on these)

- Pstryk 50 gr netto is the 2027 regulamin value. The 2026 regulamin says 0.61 zł brutto, and it includes the 0.08 service fee in the average base.
- Tauron's 55 gr netto comes from media reports. The official page says "0,68 zł/kWh" without stating netto or brutto.
- Users can override the threshold in options.
