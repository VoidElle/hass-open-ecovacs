"""Ecovacs button module."""

from dataclasses import dataclass
from typing import override

from deebot_client.capabilities import (
    CapabilityExecute,
    CapabilityExecuteTypes,
    CapabilityLifeSpan,
)
from deebot_client.commands import StationAction
from deebot_client.device import Device
from deebot_client.events import LifeSpan

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .commands import VIDEO_JOB_CLASSES, async_execute, patrol, stop_station_action
from .const import SUPPORTED_LIFESPANS, SUPPORTED_STATION_ACTIONS
from .controller import EcovacsConfigEntry
from .drive import MOVE_CLASSES, Direction, Driver
from .entity import (
    EcovacsCapabilityEntityDescription,
    EcovacsDescriptionEntity,
    EcovacsEntity,
)
from .extras import DeviceExtras
from .util import get_supported_entities


@dataclass(kw_only=True, frozen=True)
class EcovacsButtonEntityDescription(
    ButtonEntityDescription,
    EcovacsCapabilityEntityDescription,
):
    """Ecovacs button entity description."""


@dataclass(kw_only=True, frozen=True)
class EcovacsLifespanButtonEntityDescription(ButtonEntityDescription):
    """Ecovacs lifespan button entity description."""

    component: LifeSpan


@dataclass(kw_only=True, frozen=True)
class EcovacsStationActionButtonEntityDescription(ButtonEntityDescription):
    """Ecovacs station action button entity description."""

    action: StationAction


@dataclass(kw_only=True, frozen=True)
class EcovacsDriveButtonEntityDescription(ButtonEntityDescription):
    """Ecovacs drive button entity description."""

    direction: Direction


ENTITY_DESCRIPTIONS: tuple[EcovacsButtonEntityDescription, ...] = (
    EcovacsButtonEntityDescription(
        capability_fn=lambda caps: caps.map.relocation if caps.map else None,
        key="relocate",
        translation_key="relocate",
        entity_category=EntityCategory.CONFIG,
    ),
)

STATION_ENTITY_DESCRIPTIONS = tuple(
    EcovacsStationActionButtonEntityDescription(
        action=action,
        key=f"station_action_{action.name.lower()}",
        translation_key=f"station_action_{action.name.lower()}",
    )
    for action in SUPPORTED_STATION_ACTIONS
)


# Actions of the station that take long enough to stop them
STATION_STOP_ENTITY_DESCRIPTIONS = tuple(
    EcovacsStationActionButtonEntityDescription(
        action=action,
        key=f"station_stop_{action.name.lower()}",
        translation_key=f"station_stop_{action.name.lower()}",
    )
    for action in (StationAction.WASH_MOP, StationAction.DRY_MOP)
)


DRIVE_ENTITY_DESCRIPTIONS = tuple(
    EcovacsDriveButtonEntityDescription(
        direction=direction,
        key=key,
        translation_key=key,
    )
    for key, direction in (
        ("move_forward", Direction.FORWARD),
        ("move_backward", Direction.BACKWARD),
        ("turn_left", Direction.LEFT),
        ("turn_right", Direction.RIGHT),
        ("move_stop", Direction.STOP),
    )
)


LIFESPAN_ENTITY_DESCRIPTIONS = tuple(
    EcovacsLifespanButtonEntityDescription(
        component=component,
        key=f"reset_lifespan_{component.name.lower()}",
        translation_key=f"reset_lifespan_{component.name.lower()}",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
    )
    for component in SUPPORTED_LIFESPANS
)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: EcovacsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add entities for passed config_entry in HA."""
    controller = config_entry.runtime_data
    entities: list[EcovacsEntity] = get_supported_entities(
        controller, EcovacsButtonEntity, ENTITY_DESCRIPTIONS
    )
    entities.extend(
        EcovacsResetLifespanButtonEntity(
            device, device.capabilities.life_span, description
        )
        for device in controller.devices
        for description in LIFESPAN_ENTITY_DESCRIPTIONS
        if description.component in device.capabilities.life_span.types
    )
    entities.extend(
        EcovacsStationActionButtonEntity(
            device, device.capabilities.station.action, description
        )
        for device in controller.devices
        if device.capabilities.station
        for description in STATION_ENTITY_DESCRIPTIONS
        if description.action in device.capabilities.station.action.types
    )
    entities.extend(
        EcovacsStationStopButtonEntity(
            device, device.capabilities.station.action, description
        )
        for device in controller.devices
        if device.capabilities.station
        for description in STATION_STOP_ENTITY_DESCRIPTIONS
        if description.action in device.capabilities.station.action.types
    )
    for device, extras in controller.extras:
        if device.device_info["class"] in MOVE_CLASSES:
            driver = Driver(hass, config_entry, device, extras)
            entities.extend(
                EcovacsDriveButtonEntity(device, driver, description)
                for description in DRIVE_ENTITY_DESCRIPTIONS
            )
    entities.extend(
        EcovacsPatrolButtonEntity(device, extras)
        for device, extras in controller.extras
        if device.device_info["class"] in VIDEO_JOB_CLASSES
    )
    async_add_entities(entities)


class EcovacsButtonEntity(
    EcovacsDescriptionEntity[CapabilityExecute],
    ButtonEntity,
):
    """Ecovacs button entity."""

    entity_description: EcovacsLifespanButtonEntityDescription

    @override
    async def async_press(self) -> None:
        """Press the button."""
        await self._device.execute_command(self._capability.execute())


class EcovacsResetLifespanButtonEntity(
    EcovacsDescriptionEntity[CapabilityLifeSpan],
    ButtonEntity,
):
    """Ecovacs reset lifespan button entity."""

    entity_description: EcovacsLifespanButtonEntityDescription

    @override
    async def async_press(self) -> None:
        """Press the button."""
        await self._device.execute_command(
            self._capability.reset(self.entity_description.component)
        )


class EcovacsStationActionButtonEntity(
    EcovacsDescriptionEntity[CapabilityExecuteTypes[StationAction]],
    ButtonEntity,
):
    """Ecovacs station action button entity."""

    entity_description: EcovacsStationActionButtonEntityDescription

    @override
    async def async_press(self) -> None:
        """Press the button."""
        await self._device.execute_command(
            self._capability.execute(self.entity_description.action)
        )


class EcovacsStationStopButtonEntity(EcovacsStationActionButtonEntity):
    """Button that stops an action of the station."""

    @override
    async def async_press(self) -> None:
        """Press the button."""
        await async_execute(
            self._device, stop_station_action(self.entity_description.action)
        )


class EcovacsDriveButtonEntity(EcovacsDescriptionEntity[None], ButtonEntity):
    """Button that moves the robot a little."""

    entity_description: EcovacsDriveButtonEntityDescription

    def __init__(
        self,
        device: Device,
        driver: Driver,
        entity_description: EcovacsDriveButtonEntityDescription,
    ) -> None:
        """Initialize entity."""
        super().__init__(device, None, entity_description)
        self._driver = driver

    @override
    async def async_press(self) -> None:
        """Press the button."""
        if (direction := self.entity_description.direction) is Direction.STOP:
            await self._driver.async_stop()
        else:
            await self._driver.async_move(direction)

    @override
    async def async_will_remove_from_hass(self) -> None:
        """Do not leave the robot moving. The connection is still up here."""
        await self._driver.async_flush()


class EcovacsPatrolButtonEntity(EcovacsEntity[None], ButtonEntity):
    """Button that starts a patrol, which moves the robot."""

    entity_description = ButtonEntityDescription(key="patrol", translation_key="patrol")

    def __init__(self, device: Device, extras: DeviceExtras) -> None:
        """Initialize entity."""
        super().__init__(device, None)
        self._extras = extras

    @override
    async def async_press(self) -> None:
        """Press the button."""
        await async_execute(self._device, patrol())
        # It replaces a room cleaning
        self._extras.async_forget_room_job()
