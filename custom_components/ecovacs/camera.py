"""Camera platform for the robot live view.

Derived from ``camera.py`` of ECOVACS Live View
(https://github.com/imcdo17-cyber/home-assistant-ecovacs-live, v0.8.4, MIT
License) through ha-ecovacs-t90s (Apache License 2.0), see NOTICE.
"""

import asyncio
import base64
from typing import TYPE_CHECKING, override

from deebot_client.device import Device
from webrtc_models import RTCIceCandidateInit

from homeassistant.components.camera import (
    Camera,
    CameraEntityCapabilities,
    CameraEntityFeature,
    WebRTCSendMessage,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .controller import EcovacsConfigEntry
from .entity import EcovacsLiveViewEntity

if TYPE_CHECKING:
    from .live_view_runtime import LiveViewRuntime

# Small valid JPEG, the still picture: a real one would need the camera on
_IDLE_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAA0JCgsKCA0LCgsODg0PEyAVExISEyccHhcgLikxMC4pLSwzOko+MzZGNywtQFdBRkxOUlNSMj5aYVpQYEpRUk//2wBDAQ4ODhMREyYVFSZPNS01T09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT0//wAARCAAJABADASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAf/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFAEBAAAAAAAAAAAAAAAAAAAAAP/EABQRAQAAAAAAAAAAAAAAAAAAAAD/2gAMAwEAAhEDEQA/AJgAD//Z"
)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: EcovacsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the live view camera entities."""
    controller = config_entry.runtime_data
    if (live_view := controller.live_view) is None:
        return
    # Up to 2026.12.3.2 there was a switch too, 2026.12.3.9 had a second camera
    registry = er.async_get(hass)
    for device, _ in controller.extras:
        did = device.device_info["did"]
        for platform, unique_id in (
            ("switch", f"{did}_live_view"),
            ("camera", f"{did}_live_view_audio"),
        ):
            if entity_id := registry.async_get_entity_id(platform, DOMAIN, unique_id):
                registry.async_remove(entity_id)
    async_add_entities(
        EcovacsWebRTCCamera(device, live_view) for device, _ in controller.extras
    )


class EcovacsWebRTCCamera(EcovacsLiveViewEntity, Camera):
    """Live view from the robot to the browser, with sound and microphone."""

    _attr_supported_features = CameraEntityFeature.STREAM
    # Shows the microphone, with the two-way audio preview feature of Home Assistant
    _attr_camera_entity_capabilities = CameraEntityCapabilities(two_way_audio=True)
    # shortcut: no TURN server, so browsers that cannot reach the robot directly
    # get no video. Add the ones of Kinesis when that turns out to happen; they
    # need a network request, the client configuration is synchronous.

    def __init__(self, device: Device, live_view: LiveViewRuntime) -> None:
        """Initialize the camera."""
        Camera.__init__(self)
        EcovacsLiveViewEntity.__init__(self, device, live_view, "live_view")

    @property
    @override
    def is_streaming(self) -> bool:
        """Return whether a browser is connected."""
        return self._live_view.is_streaming(self.did)

    @override
    async def async_camera_image(
        self,
        width: int | None = None,
        height: int | None = None,
    ) -> bytes:
        """Return a picture without starting the camera of the robot."""
        return _IDLE_JPEG

    @override
    async def async_handle_async_webrtc_offer(
        self, offer_sdp: str, session_id: str, send_message: WebRTCSendMessage
    ) -> None:
        """Start the camera of the robot for this browser."""
        self._live_view.async_open_webrtc(self.did, session_id, offer_sdp, send_message)

    @override
    async def async_on_webrtc_candidate(
        self, session_id: str, candidate: RTCIceCandidateInit
    ) -> None:
        """Pass a candidate of the browser to the robot."""
        self._live_view.async_add_webrtc_candidate(self.did, session_id, candidate)

    @callback
    @override
    def close_webrtc_session(self, session_id: str) -> None:
        """Stop when the browser stops watching."""
        self._live_view.close_webrtc(self.did, session_id)

    @override
    async def async_will_remove_from_hass(self) -> None:
        """Stop with the entity."""
        await super().async_will_remove_from_hass()
        if closing := self._live_view.close_webrtc(self.did):
            await asyncio.wait([closing])
