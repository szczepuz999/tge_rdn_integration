"""Constants for TGE RDN integration."""

DOMAIN = "tge_rdn"
VERSION = "2.4.0"
DEFAULT_NAME = "TGE RDN"

# Price units
UNIT_PLN_MWH = "PLN/MWh"
UNIT_PLN_KWH = "PLN/kWh"
UNIT_EUR_MWH = "EUR/MWh"
UNIT_EUR_KWH = "EUR/kWh"

# Configuration
CONF_UNIT = "unit"
DEFAULT_UNIT = UNIT_PLN_KWH

CONF_DEALER = "dealer"
CONF_DISTRIBUTOR = "distributor"
CONF_DEALER_TARIFF = "dealer_tariff"
CONF_DIST_TARIFF = "dist_tariff"

CONF_EXCHANGE_FEE = "exchange_fee"
CONF_VAT_RATE = "vat_rate"
CONF_DIST_LOW = "dist_low"
CONF_DIST_MED = "dist_med"
CONF_DIST_HIGH = "dist_high"
CONF_FIXED_TRANSMISSION_FEE = "fixed_transmission_fee"
CONF_TRANSITIONAL_FEE = "transitional_fee"
CONF_SUBSCRIPTION_FEE = "subscription_fee"
CONF_CAPACITY_FEE = "capacity_fee"
CONF_TRADE_FEE = "trade_fee"

# Price shield (tarcza)
CONF_SHIELD_ENABLED = "shield_enabled"
CONF_SHIELD_THRESHOLD = "shield_threshold_gr_kwh"

# Binary sensor
SENSOR_IS_DYNAMIC = "is_dynamic_tariff"
SENSOR_SHIELD_ACTIVE = "shield_active"
SENSOR_HOURLY_ENERGY_PRICE = "hourly_energy_price"

# Sensor / switch keys for the price shield
SENSOR_SHIELD_THRESHOLD = "shield_threshold"
SENSOR_SHIELD_ENERGY_PRICE = "shield_energy_price"
SWITCH_SHIELD_TRANSFORM = "shield_transform"

DEFAULT_EXCHANGE_FEE = 2.0
DEFAULT_VAT_RATE = 0.23
DEFAULT_DIST_LOW = 80.0
DEFAULT_DIST_MED = 120.0
DEFAULT_DIST_HIGH = 160.0
DEFAULT_FIXED_TRANSMISSION_FEE = 0.0
DEFAULT_TRANSITIONAL_FEE = 0.0
DEFAULT_SUBSCRIPTION_FEE = 0.0
DEFAULT_CAPACITY_FEE = 0.0
DEFAULT_TRADE_FEE = 0.0

# Update intervals (seconds)
UPDATE_INTERVAL_CURRENT = 300      # 5 min
UPDATE_INTERVAL_NEXT_DAY = 600     # 10 min
UPDATE_INTERVAL_FREQUENT = 900     # 15 min
UPDATE_INTERVAL_NORMAL = 3600      # 1 hour

# TGE DATA SOURCE
TGE_PAGE_URL = "https://tge.pl/energia-elektryczna-rdn"
