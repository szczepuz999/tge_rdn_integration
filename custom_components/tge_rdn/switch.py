"""TGE RDN switch platform - price shield transform switch.

The switch is controlled exclusively by the external EMS (or the user). The
integration never changes its state on its own, it only restores the last
state after a restart. See docs/adr/0001-tarcza-sterowana-przez-ems.md.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Optional

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import (
    DOMAIN,
    SWITCH_SHIELD_TRANSFORM,
)
from .shield import ShieldTransformState, resolve_shield

_LOGGER = logging.getLogger(__name__)

ENTITY_NAME_PL = "Transformacja cen przez tarczę"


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
    """Set up the shield transform switch from config entry."""
    tariffs_data = await hass.async_add_executor_job(load_tariffs)
    shield_state = hass.data[DOMAIN][entry.entry_id]["shield_state"]
    shield = resolve_shield(entry.options, tariffs_data)

    # Create if the shield is enabled, or if the entity was created before: an
    # entity that was created once is never removed, it just becomes unavailable.
    unique_id = f"{DOMAIN}_{entry.entry_id}_{SWITCH_SHIELD_TRANSFORM}"
    registry = er.async_get(hass)
    if shield.enabled or registry.async_get_entity_id("switch", DOMAIN, unique_id):
        async_add_entities([TGEShieldTransformSwitch(entry, tariffs_data, shield_state)])


class TGEShieldTransformSwitch(SwitchEntity, RestoreEntity):
    """Switch "transformacja cen przez tarczę" - on when the EMS says so."""

    def __init__(
        self,
        entry: ConfigEntry,
        tariffs_data: dict,
        shield_state: Optional[ShieldTransformState] = None,
    ) -> None:
        """Initialize switch."""
        self._entry = entry
        self._tariffs_data = tariffs_data
        self._shield = resolve_shield(entry.options, tariffs_data)
        self._shield_state = shield_state if shield_state is not None else ShieldTransformState()
        self._attr_has_entity_name = True
        self._attr_name = ENTITY_NAME_PL
        self._attr_unique_id = f"{DOMAIN}_{entry.entry_id}_{SWITCH_SHIELD_TRANSFORM}"
        self._attr_icon = "mdi:shield-sync"

    async def async_added_to_hass(self) -> None:
        """Restore the last state and re-render on state changes."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state == "on":
            self._shield_state.set_active(True)
        self.async_on_remove(self._shield_state.add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        """Unavailable when the shield is disabled; the state is kept meanwhile.

        While unavailable the switch has no effect on prices (shield_applies
        checks `enabled`).
        """
        return self._shield.enabled

    @property
    def is_on(self) -> bool:
        """Return True while the transform is on."""
        return self._shield_state.active

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the transform on (called by the EMS or the user)."""
        self._shield_state.set_active(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the transform off (called by the EMS or the user)."""
        self._shield_state.set_active(False)
        self.async_write_ha_state()
