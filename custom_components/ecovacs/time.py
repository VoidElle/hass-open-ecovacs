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
from .extras import DO_NOT_DISTURB


@dataclass(kw_only=True, frozen=True)
class EcovacsTimeEntityDescription(TimeEntityDescription):
    """Ecovacs time entity description."""

    field: str


ENTITY_DESCRIPTIONS = tuple(
    EcovacsTimeEntityDescription(
        field=field,
        key=f"do_not_disturb_{field}",
        translation_key=f"do_not_disturb_{field}",
        entity_category=EntityCategory.CONFIG,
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
            EcovacsDoNotDisturbTime,
            DO_NOT_DISTURB,
            description,
        )


class EcovacsDoNotDisturbTime(EcovacsExtraEntity, TimeEntity):
    """Start or end of the do not disturb period."""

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
            {key: self._data[key] for key in ("enable", "start", "end")}
            | {self.entity_description.field: f"{value.hour}:{value.minute}"}
        )
