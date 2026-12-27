"""Ecovacs switch module."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, override

from deebot_client.capabilities import CapabilitySet
from deebot_client.command import CommandWithMessageHandling
from deebot_client.events import EnableEvent, OtaEvent
from deebot_client.events.auto_empty import AutoEmptyEvent

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .controller import EcovacsConfigEntry
from .entity import (
    EcovacsCapabilityEntityDescription,
    EcovacsDescriptionEntity,
    EcovacsEntity,
    EcovacsExtraEntity,
    async_add_extra_entities,
)
from .extras import (
    CHARGE_TIME,
    CLEANING_SOLUTION,
    DO_NOT_DISTURB,
    FILL_LIGHT,
    SWITCH_STATES,
    WASH_INFO,
    Setting,
)
from .util import get_supported_entities


@dataclass(kw_only=True, frozen=True)
class EcovacsSwitchEntityDescription(
    SwitchEntityDescription,
    EcovacsCapabilityEntityDescription,
):
    """Ecovacs switch entity description."""

    set_fn: Callable[[CapabilitySet, bool], CommandWithMessageHandling] = (
        lambda cap, enabled: cap.set(enabled)
    )
    value_fn: Callable[[Any], bool | None] = lambda event: event.enabled


ENTITY_DESCRIPTIONS: tuple[EcovacsSwitchEntityDescription, ...] = (
    EcovacsSwitchEntityDescription(
        capability_fn=lambda c: c.settings.advanced_mode,
        key="advanced_mode",
        translation_key="advanced_mode",
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.CONFIG,
    ),
    EcovacsSwitchEntityDescription(
        capability_fn=lambda c: c.clean.continuous,
        key="continuous_cleaning",
        translation_key="continuous_cleaning",
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.CONFIG,
    ),
    EcovacsSwitchEntityDescription(
        capability_fn=lambda c: c.settings.carpet_auto_fan_boost,
        key="carpet_auto_fan_boost",
        translation_key="carpet_auto_fan_boost",
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.CONFIG,
    ),
    EcovacsSwitchEntityDescription(
        capability_fn=lambda c: c.clean.preference,
        key="clean_preference",
        translation_key="clean_preference",
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.CONFIG,
    ),
    EcovacsSwitchEntityDescription(
        capability_fn=lambda c: c.settings.true_detect,
        key="true_detect",
        translation_key="true_detect",
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.CONFIG,
    ),
    EcovacsSwitchEntityDescription(
        capability_fn=lambda c: c.settings.border_switch,
        key="border_switch",
        translation_key="border_switch",
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.CONFIG,
    ),
    EcovacsSwitchEntityDescription(
        capability_fn=lambda c: c.settings.child_lock,
        key="child_lock",
        translation_key="child_lock",
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.CONFIG,
    ),
    EcovacsSwitchEntityDescription(
        capability_fn=lambda c: c.settings.moveup_warning,
        key="move_up_warning",
        translation_key="move_up_warning",
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.CONFIG,
    ),
    EcovacsSwitchEntityDescription(
        capability_fn=lambda c: c.settings.cross_map_border_warning,
        key="cross_map_border_warning",
        translation_key="cross_map_border_warning",
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.CONFIG,
    ),
    EcovacsSwitchEntityDescription(
        capability_fn=lambda c: c.settings.safe_protect,
        key="safe_protect",
        translation_key="safe_protect",
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.CONFIG,
    ),
    EcovacsSwitchEntityDescription(
        capability_fn=lambda c: c.settings.border_spin,
        key="border_spin",
        translation_key="border_spin",
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.CONFIG,
    ),
    EcovacsSwitchEntityDescription(
        capability_fn=lambda c: c.station.auto_empty if c.station else None,
        # Passing no frequency keeps the one set with the auto_empty select
        set_fn=lambda cap, enabled: cap.set(enabled, None),
        key="auto_empty",
        translation_key="auto_empty",
        entity_category=EntityCategory.CONFIG,
    ),
    EcovacsSwitchEntityDescription(
        capability_fn=lambda c: c.settings.voice_assistant,
        key="voice_assistant",
        translation_key="voice_assistant",
        entity_category=EntityCategory.CONFIG,
    ),
    EcovacsSwitchEntityDescription(
        capability_fn=lambda c: c.settings.ota,
        value_fn=lambda event: event.auto_enabled,
        key="auto_update",
        translation_key="auto_update",
        entity_category=EntityCategory.CONFIG,
    ),
)


@dataclass(kw_only=True, frozen=True)
class EcovacsExtraSwitchEntityDescription(SwitchEntityDescription):
    """Description of a switch for a setting deebot-client does not know."""

    entity_category: EntityCategory | None = EntityCategory.CONFIG
    setting: Setting
    # The value that is switched
    field: str = "enable"
    # Values to send back unchanged, if the robot reported them
    keep: tuple[str, ...] = ()


EXTRA_ENTITY_DESCRIPTIONS = (
    EcovacsExtraSwitchEntityDescription(
        setting=DO_NOT_DISTURB,
        keep=("start", "end"),
        key="do_not_disturb",
        translation_key="do_not_disturb",
    ),
    EcovacsExtraSwitchEntityDescription(
        setting=CHARGE_TIME,
        keep=("start", "end"),
        key="energy_saving_charging",
        translation_key="energy_saving_charging",
    ),
    EcovacsExtraSwitchEntityDescription(
        setting=CLEANING_SOLUTION,
        key="cleaning_solution_dosing",
        translation_key="cleaning_solution_dosing",
    ),
    # "workMode" as the night vision light is inferred
    EcovacsExtraSwitchEntityDescription(
        setting=FILL_LIGHT,
        field="workMode",
        keep=("level", "videoMode"),
        key="night_vision_light",
        translation_key="night_vision_light",
    ),
    # "dryMop" as the forced run without water is inferred
    EcovacsExtraSwitchEntityDescription(
        setting=WASH_INFO,
        field="dryMop",
        keep=("interval",),
        key="run_without_water",
        translation_key="run_without_water",
    ),
    *(
        EcovacsExtraSwitchEntityDescription(
            setting=SWITCH_STATES[name],
            field=name,
            key=key,
            translation_key=key,
        )
        for name, key in (
            ("floorDirectionClean", "clean_along_floor"),
            ("extremePassage", "extreme_passage"),
            ("carpetCleaningFirst", "carpet_cleaning_first"),
            ("carpetCleaningFine", "carpet_cleaning_fine"),
            ("ultrasonicRecognizeLevel", "carpet_recognition_sensitivity"),
        )
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: EcovacsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add entities for passed config_entry in HA."""
    controller = config_entry.runtime_data
    entities: list[EcovacsEntity] = get_supported_entities(
        controller, EcovacsSwitchEntity, ENTITY_DESCRIPTIONS
    )
    if entities:
        async_add_entities(entities)
    for description in EXTRA_ENTITY_DESCRIPTIONS:
        async_add_extra_entities(
            controller,
            async_add_entities,
            EcovacsExtraSwitch,
            description.setting,
            description,
        )


class EcovacsSwitchEntity(
    EcovacsDescriptionEntity[
        CapabilitySet[EnableEvent | AutoEmptyEvent | OtaEvent, ...]
    ],
    SwitchEntity,
):
    """Ecovacs switch entity."""

    entity_description: EcovacsSwitchEntityDescription

    _attr_is_on = False

    @override
    async def async_added_to_hass(self) -> None:
        """Set up the event listeners now that hass is ready."""
        await super().async_added_to_hass()

        async def on_event(event: EnableEvent | AutoEmptyEvent | OtaEvent) -> None:
            self._attr_is_on = self.entity_description.value_fn(event)
            self.async_write_ha_state()

        self._subscribe(self._capability.event, on_event)

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the entity on."""
        await self._device.execute_command(
            self.entity_description.set_fn(self._capability, True)
        )

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the entity off."""
        await self._device.execute_command(
            self.entity_description.set_fn(self._capability, False)
        )


class EcovacsExtraSwitch(EcovacsExtraEntity, SwitchEntity):
    """Switch for a setting deebot-client does not know."""

    entity_description: EcovacsExtraSwitchEntityDescription

    @property
    @override
    def is_on(self) -> bool:
        """Return if the robot has it on."""
        return self._data[self.entity_description.field] in (1, True)

    async def _async_switch(self, value: int) -> None:
        """Turn it on or off."""
        await self._async_set(
            {self.entity_description.field: value}, self.entity_description.keep
        )

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the entity on."""
        await self._async_switch(1)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the entity off."""
        await self._async_switch(0)
