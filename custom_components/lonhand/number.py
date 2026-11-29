"""Temps de montée et de descente de chaque volet, réglables dans l'interface."""
from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberMode, RestoreNumber
from homeassistant.const import EntityCategory, UnitOfTime

from .cover import DOWN, UP


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    if discovery_info is None:
        return
    async_add_entities(
        TravelTime(cover, direction)
        for cover in discovery_info["covers"]
        for direction in (UP, DOWN)
    )


class TravelTime(RestoreNumber):
    _attr_device_class = NumberDeviceClass.DURATION
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_native_min_value = 1
    _attr_native_max_value = 120
    _attr_native_step = 0.1
    _attr_mode = NumberMode.BOX
    _attr_should_poll = False

    def __init__(self, cover, direction: int) -> None:
        self._cover = cover
        self._direction = direction
        label, key = ("montée", "up") if direction == UP else ("descente", "down")
        self._attr_name = f"{cover.name} temps de {label}"
        self._attr_unique_id = f"{cover.unique_id}_travel_{key}"

    @property
    def native_value(self) -> float:
        return self._cover.travel[self._direction]

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        data = await self.async_get_last_number_data()
        if data is not None and data.native_value is not None:
            self._cover.travel[self._direction] = data.native_value

    async def async_set_native_value(self, value: float) -> None:
        self._cover.travel[self._direction] = value
        self.async_write_ha_state()
