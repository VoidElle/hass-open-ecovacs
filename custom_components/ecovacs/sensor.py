"""Ecovacs sensor module."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, fields, replace
from datetime import datetime
import logging
import math
from typing import Any, Self, override

from deebot_client.capabilities import (
    CapabilityEvent,
    CapabilityLifeSpan,
    CapabilityMap,
    DeviceType,
)
from deebot_client.const import ERROR_CODES
from deebot_client.device import Device
from deebot_client.events import (
    BatteryEvent,
    ErrorEvent,
    Event,
    LifeSpan,
    LifeSpanEvent,
    MapInfoEvent,
    NetworkInfoEvent,
    Position,
    PositionsEvent,
    RoomsEvent,
    StatsEvent,
    TotalStatsEvent,
    station,
)
from deebot_client.rs.map import PositionType
from sucks import VacBot

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    ATTR_BATTERY_LEVEL,
    CONF_DESCRIPTION,
    PERCENTAGE,
    EntityCategory,
    UnitOfArea,
    UnitOfLength,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.icon import icon_for_battery_level
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.typing import StateType, Undefined
from homeassistant.util import dt as dt_util

from .const import LEGACY_SUPPORTED_LIFESPANS, SUPPORTED_LIFESPANS
from .controller import EcovacsConfigEntry
from .entity import (
    EcovacsCapabilityEntityDescription,
    EcovacsDescriptionEntity,
    EcovacsEntity,
    EcovacsExtraEntity,
    EcovacsLegacyEntity,
    async_add_extra_entities,
)
from .errors import describe_error
from .extras import (
    JOB_ROOMS,
    MOP,
    STATION_INFO,
    STATION_STATE,
    VACUUM,
    WORK_PROGRESS,
    RoomWork,
    Setting,
    job_rooms,
    rooms_left,
    station_errors,
)
from .rooms import Outline, parse_map_info, parse_outline, room_at
from .util import get_name_key, get_options, get_supported_entities

_LOGGER = logging.getLogger(__name__)


@dataclass(kw_only=True, frozen=True)
class EcovacsSensorDeviceTypeOverride:
    """Description values, which differ for a specific device type."""

    native_unit_of_measurement: str | Undefined | None = Undefined
    translation_key: str | Undefined | None = Undefined


@dataclass(kw_only=True, frozen=True)
class EcovacsSensorEntityDescription[EventT: Event](
    EcovacsCapabilityEntityDescription,
    SensorEntityDescription,
):
    """Ecovacs sensor entity description."""

    value_fn: Callable[[EventT], StateType]
    device_type_overrides: Mapping[DeviceType, EcovacsSensorDeviceTypeOverride] = field(
        default_factory=dict
    )

    def get_for(self, device: DeviceType) -> Self:
        """Get entity description for specific device type."""
        if (overrides := self.device_type_overrides.get(device)) is None:
            return self

        return replace(
            self,
            **{
                f.name: value
                for f in fields(overrides)
                if (value := getattr(overrides, f.name)) is not Undefined
            },
        )


ENTITY_DESCRIPTIONS: tuple[EcovacsSensorEntityDescription, ...] = (
    # Stats
    EcovacsSensorEntityDescription[StatsEvent](
        key="stats_area",
        capability_fn=lambda caps: caps.stats.clean,
        value_fn=lambda e: e.area,
        translation_key="stats_area",
        device_class=SensorDeviceClass.AREA,
        native_unit_of_measurement=UnitOfArea.SQUARE_METERS,
        suggested_unit_of_measurement=UnitOfArea.SQUARE_METERS,
        device_type_overrides={
            DeviceType.MOWER: EcovacsSensorDeviceTypeOverride(
                native_unit_of_measurement=UnitOfArea.SQUARE_CENTIMETERS,
                translation_key="stats_area_mower",
            )
        },
    ),
    EcovacsSensorEntityDescription[StatsEvent](
        key="stats_time",
        capability_fn=lambda caps: caps.stats.clean,
        value_fn=lambda e: e.time,
        translation_key="stats_time",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.MINUTES,
        device_type_overrides={
            DeviceType.MOWER: EcovacsSensorDeviceTypeOverride(
                translation_key="stats_time_mower",
            )
        },
    ),
    # TotalStats
    EcovacsSensorEntityDescription[TotalStatsEvent](
        capability_fn=lambda caps: caps.stats.total,
        value_fn=lambda e: e.area,
        key="total_stats_area",
        translation_key="total_stats_area",
        device_class=SensorDeviceClass.AREA,
        native_unit_of_measurement=UnitOfArea.SQUARE_METERS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        device_type_overrides={
            DeviceType.MOWER: EcovacsSensorDeviceTypeOverride(
                translation_key="total_stats_area_mower",
            )
        },
    ),
    EcovacsSensorEntityDescription[TotalStatsEvent](
        capability_fn=lambda caps: caps.stats.total,
        value_fn=lambda e: e.time,
        key="total_stats_time",
        translation_key="total_stats_time",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.HOURS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        device_type_overrides={
            DeviceType.MOWER: EcovacsSensorDeviceTypeOverride(
                translation_key="total_stats_time_mower",
            )
        },
    ),
    EcovacsSensorEntityDescription[TotalStatsEvent](
        capability_fn=lambda caps: caps.stats.total,
        value_fn=lambda e: e.cleanings,
        key="total_stats_cleanings",
        translation_key="total_stats_cleanings",
        state_class=SensorStateClass.TOTAL_INCREASING,
        device_type_overrides={
            DeviceType.MOWER: EcovacsSensorDeviceTypeOverride(
                translation_key="total_stats_cleanings_mower",
            )
        },
    ),
    EcovacsSensorEntityDescription[BatteryEvent](
        capability_fn=lambda caps: caps.battery,
        value_fn=lambda e: e.value,
        key=ATTR_BATTERY_LEVEL,
        native_unit_of_measurement=PERCENTAGE,
        device_class=SensorDeviceClass.BATTERY,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    EcovacsSensorEntityDescription[NetworkInfoEvent](
        capability_fn=lambda caps: caps.network,
        value_fn=lambda e: e.ip,
        key="network_ip",
        translation_key="network_ip",
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    EcovacsSensorEntityDescription[NetworkInfoEvent](
        capability_fn=lambda caps: caps.network,
        value_fn=lambda e: e.rssi,
        key="network_rssi",
        translation_key="network_rssi",
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    EcovacsSensorEntityDescription[NetworkInfoEvent](
        capability_fn=lambda caps: caps.network,
        value_fn=lambda e: e.ssid,
        key="network_ssid",
        translation_key="network_ssid",
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # Station
    EcovacsSensorEntityDescription[station.StationEvent](
        capability_fn=lambda caps: caps.station.state if caps.station else None,
        value_fn=lambda e: get_name_key(e.state),
        key="station_state",
        translation_key="station_state",
        device_class=SensorDeviceClass.ENUM,
        options=get_options(station.State),
    ),
)


@dataclass(kw_only=True, frozen=True)
class EcovacsLifespanSensorEntityDescription(SensorEntityDescription):
    """Ecovacs lifespan sensor entity description."""

    component: LifeSpan
    value_fn: Callable[[LifeSpanEvent], int | float]


LIFESPAN_ENTITY_DESCRIPTIONS = tuple(
    EcovacsLifespanSensorEntityDescription(
        component=component,
        value_fn=lambda e: e.percent,
        key=f"lifespan_{component.name.lower()}",
        translation_key=f"lifespan_{component.name.lower()}",
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
    )
    for component in SUPPORTED_LIFESPANS
)


@dataclass(kw_only=True, frozen=True)
class EcovacsLegacyLifespanSensorEntityDescription(SensorEntityDescription):
    """Ecovacs lifespan sensor entity description."""

    component: str


LEGACY_LIFESPAN_SENSORS = tuple(
    EcovacsLegacyLifespanSensorEntityDescription(
        component=component,
        key=f"lifespan_{component}",
        translation_key=f"lifespan_{component}",
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
    )
    for component in LEGACY_SUPPORTED_LIFESPANS
)


STATION_ERROR_DESCRIPTION = SensorEntityDescription(
    key="station_error",
    translation_key="station_error",
    entity_category=EntityCategory.DIAGNOSTIC,
)


@dataclass(kw_only=True, frozen=True)
class EcovacsExtraSensorEntityDescription(SensorEntityDescription):
    """Description of a sensor deebot-client does not know."""

    setting: Setting
    value_fn: Callable[[Mapping[str, Any]], StateType]


# "dry" is left out: the T50 reports 0 also while it dries the mop
EXTRA_SENSOR_DESCRIPTIONS = (
    EcovacsExtraSensorEntityDescription(
        key="clean_progress",
        translation_key="clean_progress",
        native_unit_of_measurement=PERCENTAGE,
        setting=WORK_PROGRESS,
        value_fn=lambda data: data["clean"],
    ),
    EcovacsExtraSensorEntityDescription(
        key="wash_progress",
        translation_key="wash_progress",
        native_unit_of_measurement=PERCENTAGE,
        setting=WORK_PROGRESS,
        value_fn=lambda data: data["wash"],
    ),
    EcovacsExtraSensorEntityDescription(
        key="rooms_left",
        translation_key="rooms_left",
        setting=JOB_ROOMS,
        value_fn=rooms_left,
    ),
    EcovacsExtraSensorEntityDescription(
        key="station_firmware",
        translation_key="station_firmware",
        entity_category=EntityCategory.DIAGNOSTIC,
        setting=STATION_INFO,
        value_fn=lambda data: data["wkVer"],
    ),
)


ROOMS_UNFINISHED_DESCRIPTION = SensorEntityDescription(
    key="rooms_unfinished", translation_key="rooms_unfinished"
)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: EcovacsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add entities for passed config_entry in HA."""
    controller = config_entry.runtime_data

    entities: list[EcovacsEntity] = get_supported_entities(
        controller, EcovacsSensor, ENTITY_DESCRIPTIONS
    )
    entities.extend(
        EcovacsLifespanSensor(device, device.capabilities.life_span, description)
        for device in controller.devices
        for description in LIFESPAN_ENTITY_DESCRIPTIONS
        if description.component in device.capabilities.life_span.types
    )
    entities.extend(
        EcovacsErrorSensor(device, device.capabilities.error)
        for device in controller.devices
    )
    entities.extend(
        EcovacsRoomSensor(device, device.capabilities.map)
        for device in controller.devices
        if device.capabilities.device_type is DeviceType.VACUUM
        and device.capabilities.map
    )
    entities.extend(
        EcovacsStationDistanceSensor(device, device.capabilities.map)
        for device in controller.devices
        if device.capabilities.map
    )

    async_add_entities(entities)

    for device in controller.devices:
        if device.capabilities.map:
            _add_position_sensors(
                config_entry, async_add_entities, device, device.capabilities.map
            )

    async def _add_legacy_lifespan_entities() -> None:
        entities = []
        for device in controller.legacy_devices:
            for description in LEGACY_LIFESPAN_SENSORS:
                if (
                    description.component in device.components
                    and not controller.legacy_entity_is_added(
                        device, description.component
                    )
                ):
                    controller.add_legacy_entity(device, description.component)
                    entities.append(EcovacsLegacyLifespanSensor(device, description))

        if entities:
            async_add_entities(entities)

    def _fire_ecovacs_legacy_lifespan_event(_: Any) -> None:
        hass.create_task(_add_legacy_lifespan_entities())

    legacy_entities = []
    for device in controller.legacy_devices:
        config_entry.async_on_unload(
            device.lifespanEvents.subscribe(
                _fire_ecovacs_legacy_lifespan_event
            ).unsubscribe
        )
        if not controller.legacy_entity_is_added(device, "battery_status"):
            controller.add_legacy_entity(device, "battery_status")
            legacy_entities.append(EcovacsLegacyBatterySensor(device))

    if legacy_entities:
        async_add_entities(legacy_entities)
    async_add_extra_entities(
        controller,
        async_add_entities,
        EcovacsStationErrorSensor,
        STATION_STATE,
        STATION_ERROR_DESCRIPTION,
    )
    async_add_extra_entities(
        controller,
        async_add_entities,
        EcovacsRoomsUnfinishedSensor,
        JOB_ROOMS,
        ROOMS_UNFINISHED_DESCRIPTION,
    )
    for description in EXTRA_SENSOR_DESCRIPTIONS:
        async_add_extra_entities(
            controller,
            async_add_entities,
            EcovacsExtraSensor,
            description.setting,
            description,
        )


class EcovacsSensor(
    EcovacsDescriptionEntity[CapabilityEvent],
    SensorEntity,
):
    """Ecovacs sensor."""

    entity_description: EcovacsSensorEntityDescription

    def __init__(
        self,
        device: Device,
        capability: CapabilityEvent,
        entity_description: EcovacsSensorEntityDescription,
        **kwargs: Any,
    ) -> None:
        """Initialize entity."""
        super().__init__(
            device,
            capability,
            entity_description.get_for(device.capabilities.device_type),
            **kwargs,
        )

    @override
    async def async_added_to_hass(self) -> None:
        """Set up the event listeners now that hass is ready."""
        await super().async_added_to_hass()

        async def on_event(event: Event) -> None:
            value = self.entity_description.value_fn(event)
            if value is None:
                return

            self._attr_native_value = value
            self.async_write_ha_state()

        self._subscribe(self._capability.event, on_event)


class EcovacsLifespanSensor(
    EcovacsDescriptionEntity[CapabilityLifeSpan],
    SensorEntity,
):
    """Lifespan sensor."""

    entity_description: EcovacsLifespanSensorEntityDescription

    @override
    async def async_added_to_hass(self) -> None:
        """Set up the event listeners now that hass is ready."""
        await super().async_added_to_hass()

        async def on_event(event: LifeSpanEvent) -> None:
            if event.type == self.entity_description.component:
                self._attr_native_value = self.entity_description.value_fn(event)
                self.async_write_ha_state()

        self._subscribe(self._capability.event, on_event)


class EcovacsErrorSensor(
    EcovacsEntity[CapabilityEvent[ErrorEvent]],
    SensorEntity,
):
    """Error sensor."""

    _always_available = True
    _unrecorded_attributes = frozenset({CONF_DESCRIPTION})
    entity_description: SensorEntityDescription = SensorEntityDescription(
        key="error",
        translation_key="error",
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
    )

    @override
    async def async_added_to_hass(self) -> None:
        """Set up the event listeners now that hass is ready."""
        await super().async_added_to_hass()

        async def on_event(event: ErrorEvent) -> None:
            self._attr_native_value = event.code
            self._attr_extra_state_attributes = {
                CONF_DESCRIPTION: describe_error(
                    self.hass, event.code, event.description
                )
            }

            self.async_write_ha_state()

        self._subscribe(self._capability.event, on_event)


class EcovacsRoomSensor(EcovacsEntity[CapabilityMap], SensorEntity):
    """Room the robot is in, unknown outside of all rooms."""

    entity_description = SensorEntityDescription(
        key="current_room", translation_key="current_room"
    )

    def __init__(self, device: Device, capability: CapabilityMap) -> None:
        """Initialize entity."""
        super().__init__(device, capability)
        self._position: Position | None = None
        self._rooms: RoomsEvent | None = None
        self._map_id: str | None = None
        self._outlines: dict[int, Outline] = {}

    @override
    async def async_added_to_hass(self) -> None:
        """Set up the event listeners now that hass is ready."""
        await super().async_added_to_hass()

        async def on_positions(event: PositionsEvent) -> None:
            for position in event.positions:
                if position.type == PositionType.DEEBOT:
                    self._position = position
                    self._update_room()

        async def on_rooms(event: RoomsEvent) -> None:
            self._rooms = event
            self._update_room()

        async def on_map_info(event: MapInfoEvent) -> None:
            try:
                outlines = parse_map_info(event.info)
            except (AttributeError, TypeError, ValueError) as err:
                _LOGGER.debug("Could not read the room outlines: %r", err)
                return
            # A message of the same map may come without the rooms
            if outlines or event.map_id != self._map_id:
                self._map_id = event.map_id
                self._outlines = outlines
                self._update_room()

        self._subscribe(self._capability.rooms.event, on_rooms)
        self._subscribe(MapInfoEvent, on_map_info)
        self._subscribe(self._capability.position.event, on_positions)

    def _update_room(self) -> None:
        """Find the room. The robot moves often, so only write changes."""
        name = None
        if self._position and self._rooms:
            if self._rooms.map_id == self._map_id:
                outlines = self._outlines
            else:
                # Older robots send the outline together with the room
                outlines = {
                    room.id: parse_outline(room.coordinates.split(";"))
                    for room in self._rooms.rooms
                }
            room_id = room_at(outlines, self._position.x, self._position.y)
            name = next((r.name for r in self._rooms.rooms if r.id == room_id), None)
        if name != self._attr_native_value:
            self._attr_native_value = name
            self.async_write_ha_state()


class EcovacsStationDistanceSensor(EcovacsEntity[CapabilityMap], SensorEntity):
    """Straight line from the robot to the nearest station."""

    entity_description = SensorEntityDescription(
        key="station_distance",
        translation_key="station_distance",
        device_class=SensorDeviceClass.DISTANCE,
        # Map coordinates. deebot-client does not name their unit, taken as mm
        native_unit_of_measurement=UnitOfLength.MILLIMETERS,
        suggested_unit_of_measurement=UnitOfLength.CENTIMETERS,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    )

    def __init__(self, device: Device, capability: CapabilityMap) -> None:
        """Initialize entity."""
        super().__init__(device, capability)
        self._robot: Position | None = None
        self._chargers: list[Position] = []

    @override
    async def async_added_to_hass(self) -> None:
        """Set up the event listeners now that hass is ready."""
        await super().async_added_to_hass()

        async def on_positions(event: PositionsEvent) -> None:
            # A pushed message may hold only the robot, so keep the chargers
            self._robot = next(
                (p for p in event.positions if p.type == PositionType.DEEBOT),
                self._robot,
            )
            self._chargers = [
                p for p in event.positions if p.type == PositionType.CHARGER
            ] or self._chargers
            if not self._robot or not self._chargers:
                return
            nearest = min(
                math.dist((self._robot.x, self._robot.y), (p.x, p.y))
                for p in self._chargers
            )
            # Positions arrive often: only write a change of a whole centimetre
            if (value := round(nearest / 10) * 10) != self._attr_native_value:
                self._attr_native_value = value
                self.async_write_ha_state()

        self._subscribe(self._capability.position.event, on_positions)


def _robot_position(event: PositionsEvent) -> Position | None:
    return next((p for p in event.positions if p.type == PositionType.DEEBOT), None)


def _add_position_sensors(
    config_entry: EcovacsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    device: Device,
    capability: CapabilityMap,
) -> None:
    """Add the sensors once the robot told where it is."""
    added = False

    async def on_positions(event: PositionsEvent) -> None:
        nonlocal added
        if not added and _robot_position(event):
            added = True
            async_add_entities(
                EcovacsPositionSensor(device, capability, axis) for axis in ("x", "y")
            )

    config_entry.async_on_unload(
        device.events.subscribe(capability.position.event, on_positions)
    )


class EcovacsPositionSensor(EcovacsDescriptionEntity[CapabilityMap], SensorEntity):
    """Coordinate of the robot on its map."""

    def __init__(self, device: Device, capability: CapabilityMap, axis: str) -> None:
        """Initialize entity."""
        super().__init__(
            device,
            capability,
            SensorEntityDescription(
                key=f"position_{axis}",
                translation_key=f"position_{axis}",
                # Same coordinates as the station distance, taken as mm
                native_unit_of_measurement=UnitOfLength.MILLIMETERS,
                entity_category=EntityCategory.DIAGNOSTIC,
                entity_registry_enabled_default=False,
            ),
        )
        self._axis = axis

    @override
    async def async_added_to_hass(self) -> None:
        """Set up the event listeners now that hass is ready."""
        await super().async_added_to_hass()

        async def on_positions(event: PositionsEvent) -> None:
            if not (position := _robot_position(event)):
                return
            value = getattr(position, self._axis)
            if value != self._attr_native_value:
                self._attr_native_value = value
                self.async_write_ha_state()

        self._subscribe(self._capability.position.event, on_positions)


class EcovacsExtraSensor(EcovacsExtraEntity, SensorEntity):
    """Value deebot-client does not report."""

    entity_description: EcovacsExtraSensorEntityDescription

    @property
    @override
    def native_value(self) -> StateType:
        """Return the value."""
        return self.entity_description.value_fn(self._data)


ATTR_LAST_INTERRUPTED = "last_interrupted"


class EcovacsRoomsUnfinishedSensor(EcovacsExtraEntity, RestoreEntity, SensorEntity):
    """Rooms that the jobs of today ended without finishing.

    The attributes hold the room ids to vacuum and to mop, and when the last job
    was cut short. A later job that does the work takes the room out again, and
    so does a new day.
    """

    def __init__(self, *args: Any) -> None:
        """Initialize entity."""
        super().__init__(*args)
        self._job: dict[RoomWork, bool] = {}
        self._job_id: Any = None
        self._unfinished: set[RoomWork] = set()
        self._interrupted: datetime | None = None

    @override
    async def async_added_to_hass(self) -> None:
        """Restore the rooms and follow the jobs."""
        if (
            (state := await self.async_get_last_state())
            and (last := state.attributes.get(ATTR_LAST_INTERRUPTED))
            and (interrupted := dt_util.parse_datetime(last))
            and dt_util.as_local(interrupted).date() == dt_util.now().date()
        ):
            self._interrupted = interrupted
            self._unfinished = {
                (room, kind)
                for kind in (VACUUM, MOP)
                for room in state.attributes.get(kind) or ()
            }
        self._follow_job()
        # Before the listener that writes the state
        self.async_on_remove(self._extras.async_listen(self._setting, self._follow_job))
        self.async_on_remove(
            async_track_time_change(
                self.hass, self._start_day, hour=0, minute=0, second=0
            )
        )
        await super().async_added_to_hass()

    @callback
    def _start_day(self, _: datetime) -> None:
        """Forget the rooms of the day before, but not the running job."""
        self._unfinished.clear()
        self.async_write_ha_state()

    @callback
    def _follow_job(self) -> None:
        """Keep the rooms of the running job, and count them when it ended."""
        job = job_rooms(self._data)
        job_id = self._data.get("cid")
        if self._job and (not job or job_id != self._job_id):
            for work, done in self._job.items():
                if done:
                    self._unfinished.discard(work)
                else:
                    self._unfinished.add(work)
            if not all(self._job.values()):
                self._interrupted = dt_util.now()
        self._job = job
        self._job_id = job_id

    def _rooms(self, kind: str) -> list[int]:
        """Return the rooms a kind of work is missing in."""
        return sorted(room for room, work in self._unfinished if work == kind)

    @property
    @override
    def native_value(self) -> int:
        """Return the number of rooms."""
        return len({room for room, _ in self._unfinished})

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the rooms of each kind of work and when the last job was cut short."""
        return {
            **{kind: self._rooms(kind) for kind in (VACUUM, MOP)},
            ATTR_LAST_INTERRUPTED: self._interrupted.isoformat()
            if self._unfinished and self._interrupted
            else None,
        }


class EcovacsStationErrorSensor(EcovacsExtraEntity, SensorEntity):
    """Error of the station, which deebot-client does not report."""

    _unrecorded_attributes = frozenset({CONF_DESCRIPTION})

    @property
    @override
    def native_value(self) -> int:
        """Return the first error code, 0 without errors."""
        return next(iter(station_errors(self._data)), 0)

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the descriptions of all errors."""
        return {
            CONF_DESCRIPTION: ", ".join(
                describe_error(self.hass, code, ERROR_CODES.get(code)) or str(code)
                for code in station_errors(self._data) or [0]
            )
        }


class EcovacsLegacyBatterySensor(EcovacsLegacyEntity, SensorEntity):
    """Legacy battery sensor."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        device: VacBot,
    ) -> None:
        """Initialize the entity."""
        super().__init__(device)
        self._attr_unique_id = f"{device.vacuum['did']}_battery_status"

    @override
    async def async_added_to_hass(self) -> None:
        """Set up the event listeners now that hass is ready."""
        self._event_listeners.append(
            self.device.batteryEvents.subscribe(
                lambda _: self.schedule_update_ha_state()
            )
        )

    @property
    @override
    def native_value(self) -> StateType:
        """Return the value reported by the sensor."""
        if (status := self.device.battery_status) is not None:
            return status * 100  # type: ignore[no-any-return]
        return None

    @property
    @override
    def icon(self) -> str | None:
        """Return the icon to use in the frontend, if any."""
        return icon_for_battery_level(
            battery_level=self.native_value, charging=self.device.is_charging
        )


class EcovacsLegacyLifespanSensor(EcovacsLegacyEntity, SensorEntity):
    """Legacy Lifespan sensor."""

    entity_description: EcovacsLegacyLifespanSensorEntityDescription

    def __init__(
        self,
        device: VacBot,
        description: EcovacsLegacyLifespanSensorEntityDescription,
    ) -> None:
        """Initialize the entity."""
        super().__init__(device)
        self.entity_description = description
        self._attr_unique_id = f"{device.vacuum['did']}_{description.key}"

        if (value := device.components.get(description.component)) is not None:
            value = int(value * 100)
        self._attr_native_value = value

    @override
    async def async_added_to_hass(self) -> None:
        """Set up the event listeners now that hass is ready."""

        def on_event(_: Any) -> None:
            if (
                value := self.device.components.get(self.entity_description.component)
            ) is not None:
                value = int(value * 100)
            self._attr_native_value = value
            self.schedule_update_ha_state()

        self._event_listeners.append(self.device.lifespanEvents.subscribe(on_event))
