"""Ecovacs time module."""

from dataclasses import dataclass
from datetime import time
from typing import override

from homeassistant.components.time import TimeEntity, TimeEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .controller import EcovacsConfigEntry
from .entity import EcovacsExtraEntity, async_add_extra_entities
from .extras import CHARGE_TIME, DO_NOT_DISTURB, Setting


@dataclass(kw_only=True, frozen=True)
class EcovacsTimeEntityDescription(TimeEntityDescription):
    """Ecovacs time entity description."""

    setting: Setting
    field: str


ENTITY_DESCRIPTIONS = tuple(
    EcovacsTimeEntityDescription(
        setting=setting,
        field=field,
        key=f"{name}_{field}",
        translation_key=f"{name}_{field}",
        entity_category=EntityCategory.CONFIG,
    )
    for name, setting in (
        ("do_not_disturb", DO_NOT_DISTURB),
        ("energy_saving_charging", CHARGE_TIME),
    )
    for field in ("start", "end")
)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: EcovacsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add entities for passed config_entry in HA."""
    for description in ENTITY_DESCRIPTIONS:
        async_add_extra_entities(
            config_entry.runtime_data,
            async_add_entities,
            EcovacsExtraTime,
            description.setting,
            description,
        )


class EcovacsExtraTime(EcovacsExtraEntity, TimeEntity):
    """Start or end of a period."""

    entity_description: EcovacsTimeEntityDescription

    @property
    @override
    def native_value(self) -> time | None:
        """Return the time. The robot sends it like 22:0."""
        try:
            hour, minute = str(self._data[self.entity_description.field]).split(":")
            return time(int(hour), int(minute))
        except KeyError, ValueError:
            return None

    @override
    async def async_set_value(self, value: time) -> None:
        """Change the time, keeping the rest."""
        await self._async_set(
            {self.entity_description.field: f"{value.hour}:{value.minute}"},
            ("enable", "start", "end"),
        )
