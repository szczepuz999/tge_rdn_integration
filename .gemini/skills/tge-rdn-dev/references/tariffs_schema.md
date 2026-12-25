# Tariffs Schema

This reference documents the structure of `tariffs.json` used by the TGE RDN integration. All rates are **netto PLN/MWh** unless stated otherwise; VAT is applied at runtime.

## File Location
`custom_components/tge_rdn/tariffs.json`

## Schema Structure
```json
{
  "sellers": [
    {
      "name": "Seller Name",
      "negative_prices_allowed": false,
      "tariffs": [
        { "name": "G11", "is_dynamic": false, "energy_prices_netto_mwh": { "all": 502.03 } },
        { "name": "G12", "is_dynamic": false, "energy_prices_netto_mwh": { "high": 547.97, "low": 417.97 } },
        {
          "name": "Dynamic",
          "is_dynamic": true,
          "exchange_fee": 80.0,
          "trade_fee": 0.0,
          "price_shield": {
            "default_enabled": true,
            "threshold_netto_gr_kwh": 50,
            "includes_exchange_fee": false,
            "trade_fee_shield": 0.0
          }
        }
      ]
    }
  ],
  "distributors": [
    {
      "name": "Distributor Name",
      "tariffs": [
        {
          "name": "G12",
          "zones": {
            "low": {
              "rate": 117.07,
              "schedule": [
                { "hours": [22,23,0,1,2,3,4,5], "days": "all", "season": "all" },
                { "hours": [13,14], "days": "all", "season": "winter" }
              ]
            },
            "high": { "rate": 442.28, "schedule": [{ "default": true }] }
          },
          "fixed_fees": {
            "fixed_transmission_fee": 14.39,
            "transitional_fee": 0.0,
            "subscription_fee": 4.47,
            "capacity_fee": 24.07
          }
        }
      ]
    }
  ]
}
```

## Seller tariffs
- Static tariff: `is_dynamic: false` and `energy_prices_netto_mwh` keyed by zone name (`all`, `low`/`high`, `peak`/`mid_peak`/`off_peak`). The distributor zone resolved for the hour selects the price, `all` is the fallback. Zone names must match the distributor's `zones` keys.
- Dynamic tariff: `is_dynamic: true`, price = TGE price + `exchange_fee` (per MWh) + distribution. `trade_fee` is a monthly fee. Seller-level `negative_prices_allowed` decides whether negative TGE prices are clamped to 0.

## `price_shield` block (dynamic tariffs only)
Optional. Present only on dynamic tariffs of sellers that offer a *tarcza* (see `CONTEXT.md`). A tariff without the block (or a static tariff) has no shield: the shield step, the threshold sensor and the transform switch are not offered.

| Key | Default | Meaning |
|---|---|---|
| `default_enabled` | `false` | Whether the shield is enabled when the user has not set the option (also the upgrade path for existing entries) |
| `threshold_netto_gr_kwh` | `0` | Shield threshold in **gr/kWh netto**, excluding distribution. Internally and in entity state it is `x * 10` PLN/MWh |
| `includes_exchange_fee` | `false` | `true`: the threshold already includes the seller margin (energy price = threshold during the transform). `false`: energy price = threshold + `exchange_fee` |
| `trade_fee_shield` | `0.0` | Monthly netto surcharge **added** to `trade_fee` while the shield is enabled (for example Tauron 19.10 = 23.49 brutto / 1.23) |

While the transform switch (controlled only by the EMS) is on, the energy price of every hour in the current calendar month is flat = threshold (see `docs/adr/0001-tarcza-sterowana-przez-ems.md`). `price_tge` is never modified.

## Distributor zones
- `zones` maps `zone_name -> {rate, schedule[]}`. The resolver walks zones in JSON order and the first matching rule wins, so rule order across zones matters.
- A rule matches `hours` (0-23), `days` (`all|workdays|weekends|holidays`) and `season` (`summer` = Apr-Sep, `winter` = Oct-Mar) or `months`. If no rule matches, the zone with `{"default": true}` is used.
- `weekend_low_zone` is optional. Set it to the name of the cheapest zone only if that zone resolves for every hour of Saturday and Sunday year-round. It describes the schedule; it does not change zone resolution and does not imply flat pricing on weekday holidays.
- `fixed_fees` holds the monthly fees exposed by the fixed-fee sensors.
