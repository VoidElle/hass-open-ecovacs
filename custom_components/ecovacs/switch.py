"""Ecovacs switch module."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, override

from deebot_client.capabilities import CapabilitySet
from deebot_client.command import CommandWithMessageHandling
from deebot_client.device import Device
from deebot_client.events import EnableEvent, OtaEvent
from deebot_client.events.auto_empty import AutoEmptyEvent

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .controller import EcovacsConfigEntry
from .entity import (
    EcovacsCapabilityEntityDescription,
    EcovacsDescriptionEntity,
    EcovacsEntity,
    EcovacsExtraEntity,
    EcovacsLiveViewEntity,
    async_add_extra_entities,
)
from .extras import DO_NOT_DISTURB
from .util import get_supported_entities

if TYPE_CHECKING:
    from .live_view_runtime import LiveViewRuntime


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

DO_NOT_DISTURB_DESCRIPTION = SwitchEntityDescription(
    key="do_not_disturb",
    translation_key="do_not_disturb",
    entity_category=EntityCategory.CONFIG,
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
    if (live_view := controller.live_view) is not None:
        async_add_entities(
            EcovacsVoiceCallSwitch(device, live_view) for device, _ in controller.extras
        )
    async_add_extra_entities(
        controller,
        async_add_entities,
        EcovacsDoNotDisturbSwitch,
        DO_NOT_DISTURB,
        DO_NOT_DISTURB_DESCRIPTION,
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


class EcovacsDoNotDisturbSwitch(EcovacsExtraEntity, SwitchEntity):
    """Switch for the do not disturb period."""

    @property
    @override
    def is_on(self) -> bool:
        """Return if the period is used."""
        return self._data["enable"] in (1, True)

    async def _async_enable(self, enable: int) -> None:
        """Turn the period on or off, keeping its times."""
        await self._async_set(
            {
                "enable": enable,
                "start": self._data["start"],
                "end": self._data["end"],
            }
        )

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the entity on."""
        await self._async_enable(1)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the entity off."""
        await self._async_enable(0)


class EcovacsVoiceCallSwitch(EcovacsLiveViewEntity, SwitchEntity):
    """Sound of the live view, also without the microphone of the browser."""

    def __init__(self, device: Device, live_view: LiveViewRuntime) -> None:
        """Initialize entity."""
        super().__init__(device, live_view, "voice_call")

    @property
    @override
    def available(self) -> bool:
        """Return if the video is open: the call belongs to it."""
        return super().available and self._live_view.is_streaming(self.did)

    @property
    @override
    def is_on(self) -> bool:
        """Return if the call runs."""
        session = self._live_view.answered_session(self.did)
        return session is not None and session.calling

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Start the call."""
        if (session := self._live_view.answered_session(self.did)) is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="live_view_closed"
            )
        await session.async_call()

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """End the call."""
        if session := self._live_view.answered_session(self.did):
            await session.async_hang_up()
