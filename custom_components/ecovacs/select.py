"""Ecovacs select entity module."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, override

from deebot_client.capabilities import CapabilityMap, CapabilitySet, CapabilitySetTypes
from deebot_client.command import CommandWithMessageHandling
from deebot_client.device import Device
from deebot_client.events import EfficiencyModeEvent, WorkModeEvent, auto_empty
from deebot_client.events.base import Event
from deebot_client.events.map import CachedMapInfoEvent, MajorMapEvent
from deebot_client.events.water_info import WaterAmountEvent

from homeassistant.components.select import SelectEntity, SelectEntityDescription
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
    AUTO_EMPTY,
    CLEANING_SPEED,
    DRYING_DURATION,
    FILL_LIGHT,
    MOP_EXTENSION,
    OBSTACLE_SENSITIVITY,
    VIDEO_REMIND,
    VIDEO_STATS,
    WASH_INFO,
    Setting,
)
from .util import get_name_key, get_supported_entities


@dataclass(kw_only=True, frozen=True)
class EcovacsSelectEntityDescription[EventT: Event](
    SelectEntityDescription,
    EcovacsCapabilityEntityDescription,
):
    """Ecovacs select entity description."""

    current_option_fn: Callable[[EventT], str | None]
    options_fn: Callable[[CapabilitySetTypes], list[str]]
    set_option_fn: Callable[[CapabilitySetTypes, str], CommandWithMessageHandling] = (
        lambda cap, option: cap.set(option)
    )


ENTITY_DESCRIPTIONS: tuple[EcovacsSelectEntityDescription, ...] = (
    EcovacsSelectEntityDescription[WaterAmountEvent](
        capability_fn=lambda caps: (
            caps.water.amount
            if caps.water and isinstance(caps.water.amount, CapabilitySetTypes)
            else None
        ),
        current_option_fn=lambda e: get_name_key(e.value),
        options_fn=lambda water: [get_name_key(amount) for amount in water.types],
        key="water_amount",
        translation_key="water_amount",
        entity_category=EntityCategory.CONFIG,
    ),
    EcovacsSelectEntityDescription[WorkModeEvent](
        capability_fn=lambda caps: caps.clean.work_mode,
        current_option_fn=lambda e: get_name_key(e.mode),
        options_fn=lambda cap: [get_name_key(mode) for mode in cap.types],
        key="work_mode",
        translation_key="work_mode",
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.CONFIG,
    ),
    EcovacsSelectEntityDescription[auto_empty.AutoEmptyEvent](
        capability_fn=lambda caps: caps.station.auto_empty if caps.station else None,
        current_option_fn=lambda e: get_name_key(e.frequency) if e.frequency else None,
        options_fn=lambda cap: [get_name_key(freq) for freq in cap.types],
        set_option_fn=lambda cap, option: cap.set(None, option),
        key="auto_empty",
        translation_key="auto_empty",
    ),
    EcovacsSelectEntityDescription[EfficiencyModeEvent](
        capability_fn=lambda caps: caps.settings.efficiency_mode,
        current_option_fn=lambda e: get_name_key(e.efficiency),
        options_fn=lambda cap: [get_name_key(mode) for mode in cap.types],
        key="efficiency_mode",
        translation_key="efficiency_mode",
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.CONFIG,
    ),
)


@dataclass(kw_only=True, frozen=True)
class EcovacsExtraSelectEntityDescription(SelectEntityDescription):
    """Description of a select for a setting deebot-client does not know."""

    entity_category: EntityCategory | None = EntityCategory.CONFIG
    setting: Setting
    # Option and the values the robot has with it. The first match is current.
    values: Mapping[str, Mapping[str, int]]
    # Values to send back unchanged, if the robot reported them
    keep: tuple[str, ...] = ()
    # The entity needs the robot to report this value
    field: str | None = None
    # Brings the values of the robot into the form of ``values``
    read_fn: Callable[[Mapping[str, Any]], Mapping[str, Any]] = lambda data: data


EXTRA_ENTITY_DESCRIPTIONS = (
    EcovacsExtraSelectEntityDescription(
        setting=CLEANING_SPEED,
        values={
            "quick": {"sweepMode": 2},
            "standard": {"sweepMode": 0},
            "deep": {"sweepMode": 1},
        },
        key="cleaning_speed",
        translation_key="cleaning_speed",
    ),
    # The washing method, not a temperature. The key is kept for the unique id
    EcovacsExtraSelectEntityDescription(
        setting=WASH_INFO,
        values={"eco": {"mode": 0}, "standard": {"mode": 1}, "deep": {"mode": 2}},
        # deebot-client expects the interval in this command
        keep=("interval",),
        key="wash_temperature",
        translation_key="wash_method",
    ),
    # "wiseMode" 1 is per room. Another robot reports it as
    # "roomwise" (deebot-client issue #555)
    EcovacsExtraSelectEntityDescription(
        setting=WASH_INFO,
        values={
            "per_room": {"wiseMode": 1},
            "min_10": {"wiseMode": 0, "interval": 10},
            "min_15": {"wiseMode": 0, "interval": 15},
            "min_25": {"wiseMode": 0, "interval": 25},
        },
        keep=("interval",),
        read_fn=lambda data: {
            **data,
            "wiseMode": data.get("roomwise", data.get("wiseMode", 0)),
        },
        key="mop_wash_frequency",
        translation_key="mop_wash_frequency",
    ),
    EcovacsExtraSelectEntityDescription(
        setting=DRYING_DURATION,
        values={
            "hours_2": {"duration": 120},
            "hours_3": {"duration": 180},
            "hours_4": {"duration": 240},
        },
        key="drying_duration",
        translation_key="drying_duration",
    ),
    EcovacsExtraSelectEntityDescription(
        setting=MOP_EXTENSION,
        values={
            "off": {"enable": 0},
            "standard": {"enable": 1, "level": 1},
            "extreme": {"enable": 1, "level": 0},
        },
        keep=("level", "frequency"),
        key="mop_extension",
        translation_key="mop_extension",
    ),
    EcovacsExtraSelectEntityDescription(
        setting=OBSTACLE_SENSITIVITY,
        values={"standard": {"level": 1}, "high": {"level": 0}},
        keep=("enable",),
        key="obstacle_sensitivity",
        translation_key="obstacle_sensitivity",
    ),
    EcovacsExtraSelectEntityDescription(
        setting=AUTO_EMPTY,
        values={"standard": {"intensity": 1}, "silent": {"intensity": 0}},
        keep=("enable", "frequency"),
        key="dust_collection_power",
        translation_key="dust_collection_power",
    ),
    EcovacsExtraSelectEntityDescription(
        setting=VIDEO_STATS,
        values={"hd": {"definition": 0}, "sd": {"definition": 1}},
        key="video_quality",
        translation_key="video_quality",
    ),
    EcovacsExtraSelectEntityDescription(
        setting=FILL_LIGHT,
        values={
            "off": {"videoMode": 0},
            "on": {"videoMode": 1},
            "auto": {"videoMode": 2},
        },
        keep=("level", "workMode"),
        field="videoMode",
        key="video_light",
        translation_key="video_light",
    ),
    EcovacsExtraSelectEntityDescription(
        setting=VIDEO_REMIND,
        values={"voice": {"state": 1}, "light": {"state": 2}, "both": {"state": 3}},
        key="video_reminder",
        translation_key="video_reminder",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: EcovacsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add entities for passed config_entry in HA."""
    controller = config_entry.runtime_data
    entities = get_supported_entities(
        controller, EcovacsSelectEntity, ENTITY_DESCRIPTIONS
    )
    entities.extend(
        EcovacsActiveMapSelectEntity(device, map_cap, major)
        for device in controller.devices
        if (map_cap := device.capabilities.map)
        and isinstance(major := map_cap.major, CapabilitySet)
    )
    if entities:
        async_add_entities(entities)
    for description in EXTRA_ENTITY_DESCRIPTIONS:
        async_add_extra_entities(
            controller,
            async_add_entities,
            EcovacsExtraSelectEntity,
            description.setting,
            description,
        )


class EcovacsSelectEntity[EventT: Event](
    EcovacsDescriptionEntity[CapabilitySetTypes[EventT, [str], str]],
    SelectEntity,
):
    """Ecovacs select entity."""

    _attr_current_option: str | None = None
    entity_description: EcovacsSelectEntityDescription

    def __init__(
        self,
        device: Device,
        capability: CapabilitySetTypes[EventT, [str], str],
        entity_description: EcovacsSelectEntityDescription,
        **kwargs: Any,
    ) -> None:
        """Initialize entity."""
        super().__init__(device, capability, entity_description, **kwargs)
        self._attr_options = entity_description.options_fn(capability)

    @override
    async def async_added_to_hass(self) -> None:
        """Set up the event listeners now that hass is ready."""
        await super().async_added_to_hass()

        async def on_event(event: EventT) -> None:
            if (option := self.entity_description.current_option_fn(event)) is not None:
                self._attr_current_option = option
                self.async_write_ha_state()

        self._subscribe(self._capability.event, on_event)

    @override
    async def async_select_option(self, option: str) -> None:
        """Change the selected option."""
        await self._device.execute_command(
            self.entity_description.set_option_fn(self._capability, option)
        )


class EcovacsActiveMapSelectEntity(
    EcovacsEntity[CapabilityMap],
    SelectEntity,
):
    """Ecovacs active map select entity."""

    entity_description = SelectEntityDescription(
        key="active_map",
        translation_key="active_map",
        entity_category=EntityCategory.CONFIG,
    )

    def __init__(
        self,
        device: Device,
        capability: CapabilityMap,
        major: CapabilitySet[MajorMapEvent, [str]],
        **kwargs: Any,
    ) -> None:
        """Initialize entity."""
        super().__init__(device, capability, **kwargs)
        self._major = major
        self._option_to_id: dict[str, str] = {}
        self._id_to_option: dict[str, str] = {}

        self._handle_on_cached_map(
            device.events.get_last_event(CachedMapInfoEvent)
            or CachedMapInfoEvent(set())
        )

    def _handle_on_cached_map(self, event: CachedMapInfoEvent) -> None:
        self._id_to_option.clear()
        self._option_to_id.clear()

        for map_info in event.maps:
            name = map_info.name or map_info.id
            self._id_to_option[map_info.id] = name
            self._option_to_id[name] = map_info.id

            if map_info.using:
                self._attr_current_option = name

        if self._attr_current_option not in self._option_to_id:
            self._attr_current_option = None

        # Sort named maps first, then numeric IDs
        # (unnamed maps during building) in ascending order.
        self._attr_options = sorted(
            self._option_to_id.keys(), key=lambda x: (x.isdigit(), x.lower())
        )

    @override
    async def async_added_to_hass(self) -> None:
        """Set up the event listeners now that hass is ready."""
        await super().async_added_to_hass()

        async def on_cached_map(event: CachedMapInfoEvent) -> None:
            self._handle_on_cached_map(event)
            self.async_write_ha_state()

        self._subscribe(self._capability.cached_info.event, on_cached_map)

        async def on_major_map(event: MajorMapEvent) -> None:
            self._attr_current_option = self._id_to_option.get(event.map_id)
            self.async_write_ha_state()

        self._subscribe(self._major.event, on_major_map)

    @override
    async def async_select_option(self, option: str) -> None:
        """Change the selected option."""
        await self._device.execute_command(self._major.set(self._option_to_id[option]))


class EcovacsExtraSelectEntity(EcovacsExtraEntity, SelectEntity):
    """Select for a setting deebot-client does not know."""

    entity_description: EcovacsExtraSelectEntityDescription

    @property
    @override
    def options(self) -> list[str]:
        """Return the options."""
        return list(self.entity_description.values)

    @property
    @override
    def current_option(self) -> str | None:
        """Return the option that matches the values of the robot."""
        data = self.entity_description.read_fn(self._data)
        return next(
            (
                option
                for option, values in self.entity_description.values.items()
                if values.items() <= data.items()
            ),
            None,
        )

    @override
    async def async_select_option(self, option: str) -> None:
        """Change the selected option."""
        await self._async_set(
            dict(self.entity_description.values[option]), self.entity_description.keep
        )
