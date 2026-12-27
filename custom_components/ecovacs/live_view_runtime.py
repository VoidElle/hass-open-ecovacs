"""Live view of the robots of one config entry.

Connects the live view of ECOVACS Live View (see NOTICE) to the login of this
integration. Adapted from ha-ecovacs-t90s (Apache License 2.0, see NOTICE).

Importing this module needs LIVE_VIEW_REQUIREMENTS, so only import it through
``async_setup_live_view``.
"""

import asyncio
from collections.abc import Callable, Mapping
from functools import partial
import logging
from typing import Any

import aiohttp
from deebot_client.authentication import Authenticator, RestConfiguration
from deebot_client.device import Device
from webrtc_models import RTCIceCandidateInit

from homeassistant.components.camera import WebRTCError, WebRTCSendMessage
from homeassistant.core import CALLBACK_TYPE, callback

from .live_view_client import async_get_global_device_list
from .live_view_webrtc import LiveViewWebRTCSession, is_microphone_only

_LOGGER = logging.getLogger(__name__)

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
        *,
        authenticator: Authenticator,
        rest_config: RestConfiguration,
        device_id: str,
        country: str,
        devices: list[Device],
        pin: str,
    ) -> None:
        """Initialize the live view."""
        self._authenticator = authenticator
        self.get_credentials = authenticator.authenticate
        self.rest_config = rest_config
        self.login_client_id = device_id
        self.country = country.upper()
        self.pin = pin
        self.http = aiohttp.ClientSession()
        self._records_complete = False
        # One per robot: it is not known if it serves two
        self._sessions: dict[str, LiveViewWebRTCSession] = {}
        self._listeners: list[Callable[[], None]] = []
        self.errors: dict[str, str] = {}
        self._devices = {device.device_info["did"]: device for device in devices}
        self.robots = {
            did: _robot_record(device.device_info)
            for did, device in self._devices.items()
        }

    @callback
    def subscribe(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        """Call the listener when a session changes."""
        self._listeners.append(listener)
        return partial(self._listeners.remove, listener)

    @callback
    def notify(self) -> None:
        """Tell the listeners."""
        for listener in list(self._listeners):
            listener()

    async def _async_complete_records(self) -> None:
        """Add the fields only the device list of the app has, once."""
        if self._records_complete:
            return
        try:
            records = await async_get_global_device_list(
                self.http,
                portal_url=self.rest_config.portal_url,
                credentials=await self._authenticator.authenticate(),
                login_client_id=self.login_client_id,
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

    def is_streaming(self, did: str) -> bool:
        """Return if a browser has the answer of the robot."""
        session = self._sessions.get(did)
        return session is not None and session.answered

    @callback
    def async_open_webrtc(
        self,
        did: str,
        session_id: str,
        offer_sdp: str,
        send_message: WebRTCSendMessage,
    ) -> None:
        """Connect a browser to a robot, in place of the one before."""
        # It would end the video, and without video there is nobody to watch
        if is_microphone_only(offer_sdp):
            send_message(
                WebRTCError(
                    "webrtc_offer_failed",
                    "Talking works only with Home Assistant opened over HTTPS",
                )
            )
            return
        replaced = self._sessions.pop(did, None)
        closing = replaced.close() if replaced else None

        async def prepare() -> None:
            if closing:
                await asyncio.wait([closing])
            await self._async_complete_records()

        self.errors.pop(did, None)
        self._sessions[did] = LiveViewWebRTCSession(
            self,
            self._devices[did],
            self.robots[did],
            session_id,
            offer_sdp,
            send_message,
            prepare=prepare,
            on_end=partial(self._ended, did),
        )
        self.notify()

    @callback
    def async_add_webrtc_candidate(
        self, did: str, session_id: str, candidate: RTCIceCandidateInit
    ) -> None:
        """Pass a candidate of the browser to its robot."""
        session = self._sessions.get(did)
        if session is not None and session.session_id == session_id:
            session.add_candidate(candidate)

    @callback
    def close_webrtc(
        self, did: str, session_id: str | None = None
    ) -> asyncio.Task[None] | None:
        """Close the session of a robot, if it is still the given one."""
        session = self._sessions.get(did)
        if session is None or session_id not in (None, session.session_id):
            return None
        task = session.close()
        self._ended(did, session)
        return task

    @callback
    def _ended(self, did: str, session: LiveViewWebRTCSession) -> None:
        if self._sessions.get(did) is session:
            del self._sessions[did]
            self.notify()

    async def async_shutdown(self) -> None:
        """Stop everything."""
        try:
            if closing := [self.close_webrtc(did) for did in list(self._sessions)]:
                await asyncio.wait(closing)
        finally:
            await self.http.close()

    def diagnostics(self) -> list[dict[str, Any]]:
        """Return the state per robot, without private values."""
        return [
            {
                "class": robot["class"],
                "has_mqs_service": bool(robot["service"].get("mqs")),
                "webrtc_open": did in self._sessions,
                "streaming": self.is_streaming(did),
                "last_error": self.errors.get(did),
            }
            for did, robot in self.robots.items()
        ]
