"""Support for Ecovacs Ecovacs Vacuums."""

from collections.abc import Mapping, Sequence
import logging
from typing import TYPE_CHECKING, Any, override

from deebot_client.capabilities import Capabilities
from deebot_client.command import Command
from deebot_client.device import Device
from deebot_client.events import (
    CachedMapInfoEvent,
    CleanCountEvent,
    FanSpeedEvent,
    RoomsEvent,
    StateEvent,
)
from deebot_client.events.map import Map
from deebot_client.models import CleanAction, CleanMode, State
import sucks

from homeassistant.components.vacuum import (
    Segment,
    StateVacuumEntity,
    StateVacuumEntityDescription,
    VacuumActivity,
    VacuumEntityFeature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import slugify

from .commands import (
    ROOM_SEQUENCE_CLASSES,
    VIDEO_JOB_CLASSES,
    RawCommand,
    async_execute,
    free_clean_rooms,
    free_clean_zones,
    get_map_rooms,
    go_to_point,
    needs_free_clean,
    set_room_sequence,
    video_job_command,
)
from .const import DOMAIN
from .controller import EcovacsConfigEntry
from .drive import async_start_video_job
from .entity import EcovacsEntity, EcovacsLegacyEntity
from .extras import DeviceExtras
from .rooms import parse_sequence
from .util import get_name_key

_LOGGER = logging.getLogger(__name__)
_SEGMENTS_SEPARATOR = "_"

ATTR_ERROR = "error"


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: EcovacsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Ecovacs vacuums."""

    controller = config_entry.runtime_data
    vacuums: list[EcovacsVacuum | EcovacsLegacyVacuum] = [
        EcovacsVacuum(device, extras) for device, extras in controller.extras
    ]
    vacuums.extend(
        [EcovacsLegacyVacuum(device) for device in controller.legacy_devices]
    )
    _LOGGER.debug("Adding Ecovacs Vacuums to Home Assistant: %s", vacuums)
    async_add_entities(vacuums)


class EcovacsLegacyVacuum(EcovacsLegacyEntity, StateVacuumEntity):
    """Legacy Ecovacs vacuums."""

    _attr_fan_speed_list = [sucks.FAN_SPEED_NORMAL, sucks.FAN_SPEED_HIGH]
    _attr_supported_features = (
        VacuumEntityFeature.RETURN_HOME
        | VacuumEntityFeature.CLEAN_SPOT
        | VacuumEntityFeature.STOP
        | VacuumEntityFeature.START
        | VacuumEntityFeature.LOCATE
        | VacuumEntityFeature.STATE
        | VacuumEntityFeature.SEND_COMMAND
        | VacuumEntityFeature.FAN_SPEED
    )

    @override
    async def async_added_to_hass(self) -> None:
        """Set up the event listeners now that hass is ready."""
        self._event_listeners.append(
            self.device.statusEvents.subscribe(
                lambda _: self.schedule_update_ha_state()
            )
        )
        self._event_listeners.append(
            self.device.lifespanEvents.subscribe(
                lambda _: self.schedule_update_ha_state()
            )
        )
        self._event_listeners.append(self.device.errorEvents.subscribe(self.on_error))

    def on_error(self, error: str) -> None:
        """Handle an error event from the robot.

        This will not change the entity's state. If the error caused the state
        to change, that will come through as a separate on_status event
        """
        if error in ["no_error", sucks.ERROR_CODES["100"]]:
            self.error = None
        else:
            self.error = error

        self.hass.bus.fire(
            "ecovacs_error", {"entity_id": self.entity_id, "error": error}
        )
        self.schedule_update_ha_state()

    @property
    @override
    def activity(self) -> VacuumActivity | None:
        """Return the state of the vacuum cleaner."""
        if self.error is not None:
            return VacuumActivity.ERROR

        if self.device.is_cleaning:
            return VacuumActivity.CLEANING

        if self.device.is_charging:
            return VacuumActivity.DOCKED

        if self.device.vacuum_status == sucks.CLEAN_MODE_STOP:
            return VacuumActivity.IDLE

        if self.device.vacuum_status == sucks.CHARGE_MODE_RETURNING:
            return VacuumActivity.RETURNING

        return None

    @property
    @override
    def fan_speed(self) -> str | None:
        """Return the fan speed of the vacuum cleaner."""
        return self.device.fan_speed  # type: ignore[no-any-return]

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the device-specific state attributes of this vacuum."""
        data: dict[str, Any] = {}
        data[ATTR_ERROR] = self.error

        return data

    @override
    def return_to_base(self, **kwargs: Any) -> None:
        """Set the vacuum cleaner to return to the dock."""

        self.device.run(sucks.Charge())

    @override
    def start(self, **kwargs: Any) -> None:
        """Turn the vacuum on and start cleaning."""

        self.device.run(sucks.Clean())

    @override
    def stop(self, **kwargs: Any) -> None:
        """Stop the vacuum cleaner."""

        self.device.run(sucks.Stop())

    @override
    def clean_spot(self, **kwargs: Any) -> None:
        """Perform a spot clean-up."""

        self.device.run(sucks.Spot())

    @override
    def locate(self, **kwargs: Any) -> None:
        """Locate the vacuum cleaner."""

        self.device.run(sucks.PlaySound())

    @override
    def set_fan_speed(self, fan_speed: str, **kwargs: Any) -> None:
        """Set fan speed."""
        if self.state == VacuumActivity.CLEANING:
            self.device.run(sucks.Clean(mode=self.device.clean_status, speed=fan_speed))

    @override
    def send_command(
        self,
        command: str,
        params: dict[str, Any] | list[Any] | None = None,
        **kwargs: Any,
    ) -> None:
        """Send a command to a vacuum cleaner."""
        self.device.run(sucks.VacBotCommand(command, params))

    async def async_raw_get_positions(
        self,
    ) -> None:
        """Get bot and chargers positions."""
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="vacuum_raw_get_positions_not_supported",
        )

    async def async_clean_zone(self, zones: list[list[int]]) -> None:
        """Clean rectangles of the map."""
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="vacuum_send_command_not_supported",
            translation_placeholders={
                "command": "clean_zone",
                "name": self.device.vacuum.get("nick") or self.device.vacuum["did"],
            },
        )

    async def async_set_room_sequence(self, rooms: list[int]) -> None:
        """Save the order in which the robot cleans rooms."""
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="vacuum_send_command_not_supported",
            translation_placeholders={
                "command": "set_room_sequence",
                "name": self.device.vacuum.get("nick") or self.device.vacuum["did"],
            },
        )

    async def async_go_to_point(self, x: int, y: int) -> None:
        """Go to a point of the map."""
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="vacuum_send_command_not_supported",
            translation_placeholders={
                "command": "go_to_point",
                "name": self.device.vacuum.get("nick") or self.device.vacuum["did"],
            },
        )


_STATE_TO_VACUUM_STATE = {
    State.IDLE: VacuumActivity.IDLE,
    State.CLEANING: VacuumActivity.CLEANING,
    State.RETURNING: VacuumActivity.RETURNING,
    State.DOCKED: VacuumActivity.DOCKED,
    State.ERROR: VacuumActivity.ERROR,
    State.PAUSED: VacuumActivity.PAUSED,
}

_ATTR_ROOMS = "rooms"
_ATTR_ROOM_SEQUENCE = "room_sequence"


class EcovacsVacuum(
    EcovacsEntity[Capabilities],
    StateVacuumEntity,
):
    """Ecovacs vacuum."""

    _unrecorded_attributes = frozenset({_ATTR_ROOMS, _ATTR_ROOM_SEQUENCE})

    _attr_supported_features = (
        VacuumEntityFeature.PAUSE
        | VacuumEntityFeature.STOP
        | VacuumEntityFeature.RETURN_HOME
        | VacuumEntityFeature.SEND_COMMAND
        | VacuumEntityFeature.LOCATE
        | VacuumEntityFeature.STATE
        | VacuumEntityFeature.START
    )

    entity_description = StateVacuumEntityDescription(
        key="vacuum", translation_key="vacuum", name=None
    )

    def __init__(self, device: Device, extras: DeviceExtras) -> None:
        """Initialize the vacuum."""
        super().__init__(device, device.capabilities)
        self._extras = extras

        self._room_event: RoomsEvent | None = None
        # None as long as it is not known
        self._room_sequence: list[int] | None = None
        self._sequence_map: str | None = None
        self._maps: dict[str, Map] = {}
        self._clean_count = 1

        if fan_speed := self._capability.fan_speed:
            self._attr_supported_features |= VacuumEntityFeature.FAN_SPEED
            self._attr_fan_speed_list = [
                get_name_key(level) for level in fan_speed.types
            ]

        if self._capability.map and self._capability.clean.action.area:
            self._attr_supported_features |= VacuumEntityFeature.CLEAN_AREA

    @override
    async def async_added_to_hass(self) -> None:
        """Set up the event listeners now that hass is ready."""
        await super().async_added_to_hass()

        async def on_status(event: StateEvent) -> None:
            self._attr_activity = _STATE_TO_VACUUM_STATE[event.state]
            self.async_write_ha_state()

        self._subscribe(self._capability.state.event, on_status)

        if self._capability.fan_speed:

            async def on_fan_speed(event: FanSpeedEvent) -> None:
                self._attr_fan_speed = get_name_key(event.speed)
                self.async_write_ha_state()

            self._subscribe(self._capability.fan_speed.event, on_fan_speed)

        if clean_count := self._capability.clean.count:

            async def on_clean_count(event: CleanCountEvent) -> None:
                self._clean_count = event.count

            self._subscribe(clean_count.event, on_clean_count)

        if map_caps := self._capability.map:

            async def on_rooms(event: RoomsEvent) -> None:
                self._room_event = event
                self._check_segments_changed()
                self.async_write_ha_state()
                await self._read_room_sequence()

            if self._device.device_info["class"] in ROOM_SEQUENCE_CLASSES:
                self._extras.on_map_rooms = self._update_room_sequence
                self.async_on_remove(self._forget_map_rooms)
            self._subscribe(map_caps.rooms.event, on_rooms)

            async def on_map_info(event: CachedMapInfoEvent) -> None:
                self._maps = {map_obj.id: map_obj for map_obj in event.maps}
                self._check_segments_changed()

            self._subscribe(map_caps.cached_info.event, on_map_info)

    @callback
    def _forget_map_rooms(self) -> None:
        """Stop following the rooms."""
        self._extras.on_map_rooms = None

    async def _read_room_sequence(self) -> None:
        """Ask for the saved order of the rooms, once for each map.

        deebot-client reads it with the names of the rooms and drops it. Changes
        are sent by the robot.
        """
        if (
            self._room_event is None
            or self._sequence_map == self._room_event.map_id
            or self._device.device_info["class"] not in ROOM_SEQUENCE_CLASSES
        ):
            return
        self._sequence_map = map_id = self._room_event.map_id
        self._room_sequence = None
        command = get_map_rooms(map_id)
        await self._device.execute_command(command)
        if command.ok and isinstance(command.data, Mapping):
            self._update_room_sequence(command.data)
        else:
            self._sequence_map = None

    @callback
    def _update_room_sequence(self, data: Mapping[str, Any]) -> None:
        """Take the saved order of the rooms of the map in use."""
        if self._room_event is None or data.get("mid") != self._room_event.map_id:
            return
        try:
            self._room_sequence = parse_sequence(data["subsets"])
        except (KeyError, IndexError, TypeError, ValueError) as err:
            _LOGGER.debug("Could not read the room sequence: %r", err)
            return
        self.async_write_ha_state()

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """Return entity specific state attributes.

        Implemented by platform classes. Convention for attribute names
        is lowercase snake_case.
        """
        rooms: dict[str, Any] = {}
        if self._room_event is None:
            return rooms

        for room in self._room_event.rooms:
            # convert room name to snake_case to meet the convention
            room_name = slugify(room.name)
            room_values = rooms.get(room_name)
            if room_values is None:
                rooms[room_name] = room.id
            elif isinstance(room_values, list):
                room_values.append(room.id)
            else:
                # Convert from int to list
                rooms[room_name] = [room_values, room.id]

        attributes: dict[str, Any] = {_ATTR_ROOMS: rooms}
        if self._room_sequence is not None:
            attributes[_ATTR_ROOM_SEQUENCE] = self._room_sequence
        return attributes

    @override
    async def async_set_fan_speed(self, fan_speed: str, **kwargs: Any) -> None:
        """Set fan speed."""
        if TYPE_CHECKING:
            assert self._capability.fan_speed
        await self._device.execute_command(self._capability.fan_speed.set(fan_speed))

    @override
    async def async_return_to_base(self, **kwargs: Any) -> None:
        """Set the vacuum cleaner to return to the dock."""
        if self._extras.video_job:
            # The app stops go to point and patrol before it sends the robot back
            await async_execute(self._device, video_job_command("stop"))
        await self._end_job(self._capability.charge.execute())

    @override
    async def async_stop(self, **kwargs: Any) -> None:
        """Stop the vacuum cleaner."""
        if self._extras.video_job:
            await async_execute(self._device, video_job_command("stop"))
            return
        await self._end_job(self._capability.clean.action.command(CleanAction.STOP))

    @override
    async def async_pause(self) -> None:
        """Pause the vacuum cleaner."""
        if self._extras.video_job:
            await async_execute(self._device, video_job_command("pause"))
            return
        await self._clean_command(CleanAction.PAUSE)

    @override
    async def async_start(self) -> None:
        """Start the vacuum cleaner."""
        state = self._device.events.get_last_event(StateEvent)
        if self._extras.video_job and state and state.state == State.PAUSED:
            # How to resume is not known, deebot-client would send a guess
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="video_job_paused"
            )
        if not self._extras.room_job:
            await self._clean_command(CleanAction.START)
            return

        # A start would replace the room cleaning with one of the whole home
        if not self._extras.room_job_paused and (
            state is None or state.state != State.PAUSED
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="room_cleaning_running",
            )
        # deebot-client would turn its resume into a start if a later message
        # replaced the paused state
        await async_execute(
            self._device, RawCommand("clean_V2", {"act": "resume", "content": {}})
        )

    async def _end_job(self, command: Command) -> None:
        """Execute a command that ends a room cleaning."""
        response = await self._device.execute_command(command)
        if response.get("ret") == "ok" and (
            response.get("resp", {}).get("body", {}).get("code", 0) == 0
        ):
            self._extras.async_forget_room_job()

    async def _clean_command(self, action: CleanAction) -> None:
        await self._device.execute_command(
            self._capability.clean.action.command(action)
        )

    @override
    async def async_locate(self, **kwargs: Any) -> None:
        """Locate the vacuum cleaner."""
        await self._device.execute_command(self._capability.play_sound.execute())

    @override
    async def async_send_command(
        self,
        command: str,
        params: dict[str, Any] | list[Any] | None = None,
        **kwargs: Any,
    ) -> None:
        """Send a command to a vacuum cleaner."""
        _LOGGER.debug("async_send_command %s with %s", command, params)
        if params is None:
            params = {}
        elif isinstance(params, list):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="vacuum_send_command_params_dict",
            )

        if command in ["spot_area", "custom_area"]:
            if params is None:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="vacuum_send_command_params_required",
                    translation_placeholders={"command": command},
                )
            if self._capability.clean.action.area is None:
                info = self._device.device_info
                name = info.get("nick", info["name"])
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="vacuum_send_command_not_supported",
                    translation_placeholders={"command": command, "name": name},
                )

            if command == "spot_area" and needs_free_clean(self._device):
                rooms = params["rooms"]
                if isinstance(rooms, str):
                    rooms = rooms.split(",")
                elif not isinstance(rooms, (list, tuple)):
                    rooms = [rooms]
                await self._clean_rooms(rooms)
            elif command == "spot_area":
                await self._device.execute_command(
                    self._capability.clean.action.area(
                        CleanMode.SPOT_AREA,
                        params["rooms"],
                        params.get("cleanings", 1),
                    )
                )
            elif command == "custom_area":
                await self._device.execute_command(
                    self._capability.clean.action.area(
                        CleanMode.CUSTOM_AREA,
                        params["coordinates"],
                        params.get("cleanings", 1),
                    )
                )
        else:
            await self._device.execute_command(
                self._capability.custom.set(command, params)
            )

    async def _clean_rooms(self, rooms: Sequence[float | str]) -> None:
        """Clean rooms with freeClean."""
        await async_execute(self._device, free_clean_rooms(rooms))
        self._extras.async_room_job_sent()

    async def async_clean_zone(self, zones: list[list[int]]) -> None:
        """Clean rectangles of the map."""
        if not needs_free_clean(self._device):
            info = self._device.device_info
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="vacuum_send_command_not_supported",
                translation_placeholders={
                    "command": "clean_zone",
                    "name": info.get("nick", info["name"]),
                },
            )
        await async_execute(self._device, free_clean_zones(zones))
        self._extras.async_room_job_sent()

    async def async_go_to_point(self, x: int, y: int) -> None:
        """Go to a point of the map."""
        if self._device.device_info["class"] not in VIDEO_JOB_CLASSES:
            info = self._device.device_info
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="vacuum_send_command_not_supported",
                translation_placeholders={
                    "command": "go_to_point",
                    "name": info.get("nick", info["name"]),
                },
            )
        await async_start_video_job(self._device, self._extras, go_to_point(x, y))

    async def async_set_room_sequence(self, rooms: list[int]) -> None:
        """Save the order in which the robot cleans rooms."""
        if self._device.device_info["class"] not in ROOM_SEQUENCE_CLASSES:
            info = self._device.device_info
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="vacuum_send_command_not_supported",
                translation_placeholders={
                    "command": "set_room_sequence",
                    "name": info.get("nick", info["name"]),
                },
            )
        if self._room_event is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="room_map_unknown"
            )
        known = [room.id for room in self._room_event.rooms]
        if len(set(rooms)) != len(rooms):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="room_sequence_duplicate"
            )
        if unknown := [room for room in rooms if room not in known]:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="room_unknown",
                translation_placeholders={"rooms": ", ".join(map(str, unknown))},
            )
        await async_execute(
            self._device, set_room_sequence(self._room_event.map_id, known, rooms)
        )

    async def async_raw_get_positions(
        self,
    ) -> dict[str, Any]:
        """Get bot and chargers positions."""
        _LOGGER.debug("async_raw_get_positions")

        if not (map_cap := self._capability.map) or not (
            position_commands := map_cap.position.get
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="vacuum_raw_get_positions_not_supported",
            )

        return await self._device.execute_command(position_commands[0])

    @callback
    def _check_segments_changed(self) -> None:
        """Check if segments have changed and create repair issue."""
        last_seen = self.last_seen_segments
        if last_seen is None:
            return

        last_seen_ids = {seg.id for seg in last_seen}
        current_ids = {seg.id for seg in self._get_segments()}

        if current_ids != last_seen_ids:
            self.async_create_segments_issue()

    def _get_segments(self) -> list[Segment]:
        """Get the segments that can be cleaned."""
        last_seen = self.last_seen_segments or []
        if self._room_event is None or not self._maps:
            # If we don't have the necessary information to
            # determine segments, return the last seen segments to
            # avoid temporarily losing all segments until we get
            # the necessary information, which could cause
            # unnecessary issues to be created
            return last_seen

        map_id = self._room_event.map_id
        if (map_obj := self._maps.get(map_id)) is None:
            _LOGGER.warning("Map ID %s not found in available maps", map_id)
            return []

        id_prefix = f"{map_id}{_SEGMENTS_SEPARATOR}"
        other_map_ids = {
            map_obj.id
            for map_obj in self._maps.values()
            if map_obj.id != self._room_event.map_id
        }
        # Include segments from the current map and any segments
        # from other maps that were previously seen, as we want
        # to continue showing segments from other maps for
        # mapping purposes
        segments = [
            seg for seg in last_seen if _split_composite_id(seg.id)[0] in other_map_ids
        ]
        segments.extend(
            Segment(
                id=f"{id_prefix}{room.id}",
                name=room.name,
                group=map_obj.name,
            )
            for room in self._room_event.rooms
        )
        return segments

    @override
    async def async_get_segments(self) -> list[Segment]:
        """Get the segments that can be cleaned."""
        return self._get_segments()

    @override
    async def async_clean_segments(self, segment_ids: list[str], **kwargs: Any) -> None:
        """Perform an area clean.

        Only cleans segments from the currently selected map.
        """
        if not self._maps:
            _LOGGER.warning("No map information available, cannot clean segments")
            return

        valid_room_ids: list[int | float] = []
        for composite_id in segment_ids:
            map_id, segment_id = _split_composite_id(composite_id)
            if (map_obj := self._maps.get(map_id)) is None:
                _LOGGER.warning("Map ID %s not found in available maps", map_id)
                continue

            if not map_obj.using:
                room_name = next(
                    (
                        segment.name
                        for segment in self.last_seen_segments or []
                        if segment.id == composite_id
                    ),
                    "",
                )
                _LOGGER.warning(
                    'Map "%s" is not currently selected, skipping segment "%s" (%s)',
                    map_obj.name,
                    room_name,
                    segment_id,
                )
                continue

            valid_room_ids.append(int(segment_id))

        if not valid_room_ids:
            _LOGGER.warning(
                "No valid segments to clean after validation,"
                " skipping clean segments command"
            )
            return

        if TYPE_CHECKING:
            # Supported feature is only added if clean.action.area is not None
            assert self._capability.clean.action.area is not None

        if needs_free_clean(self._device):
            await self._clean_rooms(valid_room_ids)
            return

        await self._device.execute_command(
            self._capability.clean.action.area(
                CleanMode.SPOT_AREA,
                valid_room_ids,
                self._clean_count,
            )
        )


@callback
def _split_composite_id(composite_id: str) -> tuple[str, str]:
    """Split a composite ID into its components."""
    map_id, _, segment_id = composite_id.partition(_SEGMENTS_SEPARATOR)
    return map_id, segment_id
