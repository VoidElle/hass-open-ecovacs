"""Live view of the robots of one config entry.

Connects the live view of ECOVACS Live View (see NOTICE) to the login of this
integration. Adapted from ha-ecovacs-t90s (Apache License 2.0, see NOTICE).

Importing this module needs LIVE_VIEW_REQUIREMENTS, so only import it through
``async_setup_live_view``.
"""

import asyncio
from collections.abc import Mapping
from functools import partial
import logging
from typing import Any

import aiohttp
from deebot_client.authentication import Authenticator, RestConfiguration
from webrtc_models import RTCIceCandidateInit

from homeassistant.components.camera import WebRTCSendMessage
from homeassistant.core import HomeAssistant, callback

from .live_view import LiveViewManager
from .live_view_client import async_get_global_device_list
from .live_view_webrtc import LiveViewWebRTCSession

_LOGGER = logging.getLogger(__name__)

# Seconds before starting again
_RETRY_DELAYS = (5, 30, 60, 300)

# Fields of the device record the live view uses
_ROBOT_FIELDS = ("did", "class", "resource", "name", "deviceName", "nick")


def _robot_record(device_info: Mapping[str, Any]) -> dict[str, Any]:
    """Return the robot record the live view expects."""
    record: dict[str, Any] = {
        key: str(device_info.get(key, "")) for key in _ROBOT_FIELDS
    }
    service = device_info.get("service")
    record["service"] = dict(service) if isinstance(service, Mapping) else {}
    return record


class LiveViewRuntime:
    """Live view of the robots of one config entry."""

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        authenticator: Authenticator,
        rest_config: RestConfiguration,
        device_id: str,
        country: str,
        robots: list[Mapping[str, Any]],
        pin: str,
    ) -> None:
        """Initialize the live view."""
        self._authenticator = authenticator
        self._rest_config = rest_config
        self._device_id = device_id
        self._session = aiohttp.ClientSession()
        self._records_complete = False
        self._tasks: dict[str, asyncio.Task[None]] = {}
        # Only one kind of video per robot: it is not known if it serves two
        self._webrtc: dict[str, LiveViewWebRTCSession] = {}
        # Video wanted again once the one with audio is closed
        self._waiting: set[str] = set()
        self.robots = {robot["did"]: _robot_record(robot) for robot in robots}
        self.manager = LiveViewManager(
            hass,
            aiohttp_session=self._session,
            rest_config=rest_config,
            get_credentials=authenticator.authenticate,
            login_client_id=device_id,
            country=country.upper(),
            pin=pin,
            # It stops with its last viewer instead
            auto_stop_minutes=0,
        )

    async def _async_complete_records(self) -> None:
        """Add the fields only the device list of the app has, once."""
        if self._records_complete:
            return
        try:
            records = await async_get_global_device_list(
                self._session,
                portal_url=self._rest_config.portal_url,
                credentials=await self._authenticator.authenticate(),
                login_client_id=self._device_id,
            )
        except Exception:
            _LOGGER.warning(
                "Could not get the device list of the app, trying the live view"
                " without it",
                exc_info=True,
            )
            return
        for record in records:
            if robot := self.robots.get(str(record.get("did", ""))):
                robot.update(_robot_record(record))
        self._records_complete = True

    def is_active(self, did: str) -> bool:
        """Return if the live view of a robot is wanted."""
        return did in self._tasks

    def start(self, did: str) -> None:
        """Keep the live view of a robot running until it is stopped."""
        if did in self._webrtc:
            self._waiting.add(did)
        elif did not in self._tasks:
            self._tasks[did] = asyncio.create_task(self._async_run(did))

    async def _async_run(self, did: str) -> None:
        """Start the live view and start it again when it ends on its own."""
        failures = 0
        try:
            while True:
                await self._async_complete_records()
                if await self.manager.start(self.robots[did]):
                    failures = 0
                    await self.manager.async_wait_ended(did)
                    _LOGGER.debug("The live view ended, starting it again")
                    await asyncio.sleep(_RETRY_DELAYS[0])
                    continue
                if failures == len(_RETRY_DELAYS):
                    # Such as a wrong PIN: do not send it forever
                    _LOGGER.warning(
                        "The live view does not start (%s). Open the video again"
                        " to retry",
                        self.manager.errors.get(did),
                    )
                    return
                await asyncio.sleep(_RETRY_DELAYS[failures])
                failures += 1
        finally:
            if self._tasks.get(did) is asyncio.current_task():
                del self._tasks[did]

    async def async_stop(self, did: str) -> None:
        """Stop the live view of a robot, also while it is starting."""
        self._waiting.discard(did)
        await self._async_stop_video(did)

    async def _async_stop_video(self, did: str) -> None:
        if task := self._tasks.pop(did, None):
            task.cancel()
            await asyncio.wait([task])
        await self.manager.stop(self.robots[did])

    def webrtc_streaming(self, did: str) -> bool:
        """Return if a browser has the answer of the robot."""
        session = self._webrtc.get(did)
        return session is not None and session.answered

    @callback
    def async_open_webrtc(
        self,
        did: str,
        session_id: str,
        offer_sdp: str,
        send_message: WebRTCSendMessage,
    ) -> None:
        """Connect a browser to a robot, in place of every other video."""
        replaced = self._webrtc.pop(did, None)
        closing = replaced.close() if replaced else None
        if did in self._tasks:
            self._waiting.add(did)

        async def prepare() -> None:
            if closing:
                await asyncio.wait([closing])
            # Half stopped video would leave the camera on
            await asyncio.shield(self._async_stop_video(did))
            await self._async_complete_records()

        self._webrtc[did] = LiveViewWebRTCSession(
            self.manager,
            self.robots[did],
            session_id,
            offer_sdp,
            send_message,
            prepare=prepare,
            on_end=partial(self._webrtc_ended, did),
        )
        self.manager._notify()

    @callback
    def async_add_webrtc_candidate(
        self, did: str, session_id: str, candidate: RTCIceCandidateInit
    ) -> None:
        """Pass a candidate of the browser to its robot."""
        session = self._webrtc.get(did)
        if session is not None and session.session_id == session_id:
            session.add_candidate(candidate)

    @callback
    def close_webrtc(
        self, did: str, session_id: str | None = None
    ) -> asyncio.Task[None] | None:
        """Close the session of a robot, if it is still the given one."""
        session = self._webrtc.get(did)
        if session is None or session_id not in (None, session.session_id):
            return None
        task = session.close()
        self._webrtc_ended(did, session)
        return task

    @callback
    def _webrtc_ended(self, did: str, session: LiveViewWebRTCSession) -> None:
        if self._webrtc.get(did) is not session:
            return
        del self._webrtc[did]
        if did in self._waiting:
            self._waiting.discard(did)
            self.start(did)
        self.manager._notify()

    async def async_shutdown(self) -> None:
        """Stop everything."""
        try:
            self._waiting.clear()
            if closing := [self.close_webrtc(did) for did in list(self._webrtc)]:
                await asyncio.wait(closing)
            for did in list(self._tasks):
                await self.async_stop(did)
            await self.manager.stop_all()
        finally:
            await self._session.close()

    def diagnostics(self) -> list[dict[str, Any]]:
        """Return the state per robot, without private values."""
        manager = self.manager
        return [
            {
                "class": robot["class"],
                "has_mqs_service": bool(robot["service"].get("mqs")),
                "status": manager.status.get(did, "idle"),
                "video_frames": manager.frames.get(did, 0),
                "last_error": manager.errors.get(did),
                "webrtc_open": did in self._webrtc,
            }
            for did, robot in self.robots.items()
        ]
