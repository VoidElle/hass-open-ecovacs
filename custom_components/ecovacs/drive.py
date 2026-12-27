"""Drive the robot with short moves that always end with a stop.

Seen on a DEEBOT T50 PRO OMNI Gen3: without a stop a move lasts about 4 s. A
stop that arrives while the robot leaves its station is lost, the move then goes
on for more than a metre.
"""

import asyncio
from enum import StrEnum
import logging

from deebot_client.device import Device
from deebot_client.events import StateEvent, StationEvent
from deebot_client.events.station import State as StationState
from deebot_client.models import State

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .commands import RawCommand, async_execute, video_job_command
from .const import DOMAIN
from .extras import DeviceExtras

_LOGGER = logging.getLogger(__name__)

# Robots that answer the move command: DEEBOT T50 PRO OMNI Gen3
MOVE_CLASSES = frozenset({"npwtuz"})

_MOVE_SECONDS = 1.0
# While the robot leaves its station the stop is repeated until it stands still
_LEAVE_STOP_SECONDS = 1.0
_LEAVE_STOPS = 20
# Pauses before each new try of an automatic stop that failed
_STOP_RETRY_DELAYS = (0.5, 1.0, 2.0)


class Direction(StrEnum):
    """Values of the move command."""

    FORWARD = "forward"
    BACKWARD = "backward"
    LEFT = "SpinLeft"
    RIGHT = "SpinRight"
    STOP = "stop"


def _move(direction: Direction) -> RawCommand:
    return RawCommand("move", {"act": direction.value})


async def async_start_video_job(
    device: Device, extras: DeviceExtras, command: RawCommand
) -> None:
    """Send the robot to a point or on patrol, unless it or its station works.

    The app does not patrol over a running cleaning either, it asks to end it
    first. With a paused cleaning or a busy station it was not seen: refusing
    then is our choice.
    """
    event = device.events.get_last_event(StateEvent)
    station = device.events.get_last_event(StationEvent)
    key = None
    if event is None:
        key = "drive_state_unknown"
    elif (
        event.state in (State.CLEANING, State.RETURNING)
        or extras.room_job
        or not (extras.video_job or event.state in (State.IDLE, State.DOCKED))
    ):
        key = "video_job_robot_busy"
    elif station and station.state != StationState.IDLE:
        key = "video_job_station_busy"
    if key:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key=key)
    if extras.video_job:
        # The app stops the running job right before it starts another
        await async_execute(device, video_job_command("stop"))
    await async_execute(device, command)


class Driver:
    """Moves of one robot."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device: Device,
        extras: DeviceExtras,
    ) -> None:
        """Initialize."""
        self._hass = hass
        self._entry = entry
        self._device = device
        self._extras = extras
        # Held while sending, so the pending stop is never cancelled mid-send
        self._lock = asyncio.Lock()
        self._stop_task: asyncio.Task[None] | None = None
        self._leaving = False

    @property
    def _stop_pending(self) -> bool:
        return self._stop_task is not None and not self._stop_task.done()

    async def async_move(self, direction: Direction) -> None:
        """Move, and stop shortly after."""
        async with self._lock:
            self._check(direction)
            state = self._device.events.get_last_event(StateEvent)
            self._leaving = (state is not None and state.state == State.DOCKED) or (
                self._leaving and self._stop_pending
            )
            command = _move(direction)
            try:
                await async_execute(self._device, command)
            except BaseException:
                # Without an explicit refusal the robot may have got it
                if not (command.answered and not command.ok):
                    self._schedule_stop(0)
                raise
            self._schedule_stop(_MOVE_SECONDS)

    async def async_stop(self) -> None:
        """Stop now."""
        async with self._lock:
            self._check(Direction.STOP)
            # A failure leaves the pending stop, which retries
            await async_execute(self._device, _move(Direction.STOP))
            if self._leaving and self._stop_pending:
                self._schedule_stop(_LEAVE_STOP_SECONDS)
            else:
                self._cancel_stop()

    async def async_flush(self) -> None:
        """Send a pending stop now."""
        async with self._lock:
            if self._stop_pending:
                self._cancel_stop()
                await self._async_send_stop()

    def _check(self, direction: Direction) -> None:
        """Raise if the robot must not get this command now."""
        if direction is Direction.STOP and self._stop_pending:
            return
        events = self._device.events
        event = events.get_last_event(StateEvent)
        station = events.get_last_event(StationEvent)
        key = None
        if event is None:
            key = "drive_state_unknown"
        elif event.state in (State.CLEANING, State.RETURNING) or (
            self._extras.room_job and not self._extras.room_job_paused
        ):
            key = "drive_robot_busy"
        elif event.state == State.IDLE and self._extras.video_job:
            # Going to a point or patrolling, shown as idle
            key = "drive_robot_busy"
        elif event.state == State.DOCKED:
            if direction is not Direction.FORWARD:
                key = "drive_robot_docked"
            elif station and station.state != StationState.IDLE:
                key = "drive_station_busy"
        if key:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key=key)

    def _cancel_stop(self) -> None:
        if self._stop_task:
            self._stop_task.cancel()
            self._stop_task = None

    def _schedule_stop(self, delay: float) -> None:
        self._cancel_stop()
        # Not a background task: Home Assistant waits for it when shutting down
        self._stop_task = self._entry.async_create_task(
            self._hass, self._async_stop_after(delay), "ecovacs stop move"
        )

    async def _async_stop_after(self, delay: float) -> None:
        await asyncio.sleep(delay)
        async with self._lock:
            await self._async_send_stop()
        if not self._leaving:
            return
        for _ in range(_LEAVE_STOPS):
            await asyncio.sleep(_LEAVE_STOP_SECONDS)
            if not self._extras.moving:
                break
            async with self._lock:
                await self._async_send_stop()
        self._leaving = False

    async def _async_send_stop(self) -> None:
        for pause in (*_STOP_RETRY_DELAYS, None):
            try:
                await async_execute(self._device, _move(Direction.STOP))
            except HomeAssistantError as err:
                if pause is None:
                    _LOGGER.warning("Could not stop the robot after a move: %s", err)
                    return
                await asyncio.sleep(pause)
            else:
                return
