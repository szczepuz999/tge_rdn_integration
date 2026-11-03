"""TGE RDN binary sensor platform — dynamic tariff indicator."""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, Optional

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    DOMAIN,
    CONF_DEALER,
    CONF_DEALER_TARIFF,
    SENSOR_IS_DYNAMIC,
    SENSOR_SHIELD_ACTIVE,
    SENSOR_HOURLY_ENERGY_PRICE,
)
from .shield import ShieldTransformState, find_seller_tariff, resolve_shield

_LOGGER = logging.getLogger(__name__)

ENTITY_NAME_PL = "Taryfa dynamiczna"
ENTITY_NAME_SHIELD_ACTIVE_PL = "Tarcza aktywna"
ENTITY_NAME_HOURLY_ENERGY_PRICE_PL = "Godzinowa cena energii"


def load_tariffs() -> dict:
    """Load tariffs from JSON file."""
    path = os.path.join(os.path.dirname(__file__), "tariffs.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"sellers": [], "distributors": []}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up binary sensors from config entry."""
    tariffs_data = await hass.async_add_executor_job(load_tariffs)
    shield_state = hass.data[DOMAIN][entry.entry_id]["shield_state"]
    async_add_entities(
        [
            TGEDynamicTariffBinarySensor(entry, tariffs_data),
            TGEShieldActiveBinarySensor(entry, tariffs_data, shield_state),
            TGEHourlyEnergyPriceBinarySensor(entry, tariffs_data, shield_state),
        ],
        True,
    )


class TGEDynamicTariffBinarySensor(BinarySensorEntity):
    """Binary sensor indicating whether the configured seller tariff is dynamic."""

    def __init__(self, entry: ConfigEntry, tariffs_data: dict) -> None:
        """Initialize binary sensor."""
        self._entry = entry
        self._tariffs_data = tariffs_data
        self._attr_has_entity_name = True
        self._attr_name = ENTITY_NAME_PL
        self._attr_unique_id = f"{DOMAIN}_{entry.entry_id}_{SENSOR_IS_DYNAMIC}"
        self._attr_icon = "mdi:lightning-bolt"

    def _resolve_is_dynamic(self) -> bool:
        """Look up is_dynamic flag from tariffs data for the selected seller tariff."""
        opts = self._entry.options
        dealer = opts.get(CONF_DEALER)
        dealer_tariff = opts.get(CONF_DEALER_TARIFF)
        if dealer and dealer_tariff:
            for seller in self._tariffs_data.get("sellers", []):
                if seller["name"] == dealer:
                    for tariff in seller.get("tariffs", []):
                        if tariff["name"] == dealer_tariff:
                            return tariff.get("is_dynamic", False)
                    break
        return False

    @property
    def is_on(self) -> bool:
        """Return True if the current seller tariff is dynamic."""
        return self._resolve_is_dynamic()

    @property
    def extra_state_attributes(self) -> Dict[str, Any]:
        """Return extra attributes."""
        opts = self._entry.options
        return {
            "seller": opts.get(CONF_DEALER, ""),
            "seller_tariff": opts.get(CONF_DEALER_TARIFF, ""),
            "source": "tariffs.json",
        }


class TGEShieldActiveBinarySensor(BinarySensorEntity):
    """Binary sensor: the customer has the shield (tarcza) in the contract.

    This does NOT mean the shield is currently transforming prices; that is the
    "transformacja cen przez tarczę" switch, controlled by the EMS.
    """

    def __init__(
        self,
        entry: ConfigEntry,
        tariffs_data: dict,
        shield_state: Optional[ShieldTransformState] = None,
    ) -> None:
        """Initialize binary sensor."""
        self._entry = entry
        self._tariffs_data = tariffs_data
        self._shield_state = shield_state if shield_state is not None else ShieldTransformState()
        self._attr_has_entity_name = True
        self._attr_name = ENTITY_NAME_SHIELD_ACTIVE_PL
        self._attr_unique_id = f"{DOMAIN}_{entry.entry_id}_{SENSOR_SHIELD_ACTIVE}"
        self._attr_icon = "mdi:shield-check"

    @property
    def is_on(self) -> bool:
        """Return True if the shield is enabled for the selected seller tariff."""
        return resolve_shield(self._entry.options, self._tariffs_data).enabled

    @property
    def extra_state_attributes(self) -> Dict[str, Any]:
        """Return extra attributes."""
        shield = resolve_shield(self._entry.options, self._tariffs_data)
        return {
            "available_for_tariff": shield.available,
            "threshold_gr_kwh": shield.threshold_gr_kwh if shield.available else None,
        }


class TGEHourlyEnergyPriceBinarySensor(BinarySensorEntity):
    """Binary sensor: energy price changes hourly with the TGE price.

    On for a dynamic tariff without the shield transform. Off while the
    transform is on (flat price) and for static tariffs.
    """

    def __init__(
        self,
        entry: ConfigEntry,
        tariffs_data: dict,
        shield_state: Optional[ShieldTransformState] = None,
    ) -> None:
        """Initialize binary sensor."""
        self._entry = entry
        self._tariffs_data = tariffs_data
        self._shield_state = shield_state if shield_state is not None else ShieldTransformState()
        self._attr_has_entity_name = True
        self._attr_name = ENTITY_NAME_HOURLY_ENERGY_PRICE_PL
        self._attr_unique_id = f"{DOMAIN}_{entry.entry_id}_{SENSOR_HOURLY_ENERGY_PRICE}"
        self._attr_icon = "mdi:chart-bell-curve"

    async def async_added_to_hass(self) -> None:
        """Re-render when the shield transform switch changes."""
        await super().async_added_to_hass()
        self.async_on_remove(self._shield_state.add_listener(self.async_write_ha_state))

    @property
    def is_on(self) -> bool:
        """Return True if the energy price follows the hourly TGE price."""
        opts = self._entry.options
        tariff = find_seller_tariff(
            self._tariffs_data, opts.get(CONF_DEALER), opts.get(CONF_DEALER_TARIFF)
        )
        if not tariff or not tariff.get("is_dynamic", False):
            return False
        shield = resolve_shield(opts, self._tariffs_data)
        return not (shield.enabled and self._shield_state.active)

    @property
    def extra_state_attributes(self) -> Dict[str, Any]:
        """Return extra attributes."""
        shield = resolve_shield(self._entry.options, self._tariffs_data)
        return {
            "shield_transform_active": self._shield_state.active and shield.enabled,
        }
