"""Live view of the robots of one config entry.

Connects the live view of ECOVACS Live View (see NOTICE) to the login of this
integration. Adapted from ha-ecovacs-t90s (Apache License 2.0, see NOTICE).

Importing this module needs LIVE_VIEW_REQUIREMENTS, so only import it through
``async_setup_live_view``.
"""

import asyncio
from collections.abc import Mapping
import logging
from typing import Any

import aiohttp
from deebot_client.authentication import Authenticator, RestConfiguration

from homeassistant.core import HomeAssistant

from .live_view import LiveViewManager
from .live_view_client import async_get_global_device_list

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
        hass: HomeAssistant,
        *,
        authenticator: Authenticator,
        rest_config: RestConfiguration,
        device_id: str,
        country: str,
        robots: list[Mapping[str, Any]],
        pin: str,
        auto_stop_minutes: int,
    ) -> None:
        """Initialize the live view."""
        self._authenticator = authenticator
        self._rest_config = rest_config
        self._device_id = device_id
        self._session = aiohttp.ClientSession()
        self._records_complete = False
        self._starts: dict[str, asyncio.Task[bool]] = {}
        self.robots = {robot["did"]: _robot_record(robot) for robot in robots}
        self.manager = LiveViewManager(
            hass,
            aiohttp_session=self._session,
            rest_config=rest_config,
            get_credentials=authenticator.authenticate,
            login_client_id=device_id,
            country=country.upper(),
            pin=pin,
            auto_stop_minutes=auto_stop_minutes,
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
        """Return if the live view of a robot is starting or running."""
        return did in self._starts or self.manager.is_streaming(did)

    async def async_start(self, did: str) -> bool:
        """Start the live view of a robot, once for all who ask for it."""
        if (task := self._starts.get(did)) is None:
            if self.manager.is_streaming(did):
                return True
            task = asyncio.create_task(self._async_start(did))
            self._starts[did] = task
            self.manager._notify()  # noqa: SLF001
        # Who gives up waiting does not stop it for the others
        await asyncio.wait([task])
        return not task.cancelled() and task.result()

    async def _async_start(self, did: str) -> bool:
        """Start the live view of a robot."""
        try:
            await self._async_complete_records()
            return await self.manager.start(self.robots[did])
        finally:
            del self._starts[did]
            self.manager._notify()  # noqa: SLF001

    async def async_stop(self, did: str) -> None:
        """Stop the live view of a robot, also while it is starting."""
        await self._async_cancel_start(did)
        await self.manager.stop(self.robots[did])

    async def _async_cancel_start(self, did: str) -> None:
        """Stop starting the live view of a robot."""
        if task := self._starts.get(did):
            task.cancel()
            await asyncio.wait([task])

    async def async_shutdown(self) -> None:
        """Stop everything."""
        try:
            for did in list(self._starts):
                await self._async_cancel_start(did)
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
            }
            for did, robot in self.robots.items()
        ]
