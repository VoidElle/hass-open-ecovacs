"""Camera platform for the robot live view.

Derived from ``camera.py`` of ECOVACS Live View
(https://github.com/imcdo17-cyber/home-assistant-ecovacs-live, v0.8.4, MIT
License) through ha-ecovacs-t90s (Apache License 2.0), see NOTICE.
"""

import asyncio
import base64
from datetime import datetime
import time
from typing import TYPE_CHECKING, override

from aiohttp import web
from deebot_client.device import Device
from webrtc_models import RTCIceCandidateInit

from homeassistant.components.camera import (
    Camera,
    CameraEntityCapabilities,
    CameraEntityFeature,
    WebRTCSendMessage,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_call_later

from .const import DOMAIN
from .controller import EcovacsConfigEntry
from .entity import EcovacsLiveViewEntity

if TYPE_CHECKING:
    from .live_view_runtime import LiveViewRuntime

# Small valid JPEG used only to keep an idle MJPEG connection alive when no
# previous robot frame exists.  Keeping the HTTP stream open prevents clients
# from entering a rapid connect/EOF/reconnect loop while Live View is idle.
_IDLE_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAA0JCgsKCA0LCgsODg0PEyAVExISEyccHhcgLikxMC4pLSwzOko+MzZGNywtQFdBRkxOUlNSMj5aYVpQYEpRUk//2wBDAQ4ODhMREyYVFSZPNS01T09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT0//wAARCAAJABADASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAf/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFAEBAAAAAAAAAAAAAAAAAAAAAP/EABQRAQAAAAAAAAAAAAAAAAAAAAD/2gAMAwEAAhEDEQA/AJgAD//Z"
)

_IDLE_KEEPALIVE_SECONDS = 10.0
_IDLE_CHECK_SECONDS = 0.5
_LIVE_CHECK_SECONDS = 0.05
# A phone that went to sleep does not close its stream, it stops reading
_WRITE_TIMEOUT_SECONDS = 15
# Reloading a page closes the stream for a moment
_LAST_VIEWER_GRACE_SECONDS = 10


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: EcovacsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the live view camera entities."""
    controller = config_entry.runtime_data
    if (live_view := controller.live_view) is None:
        return
    # Up to 2026.12.3.2 there was a switch too
    registry = er.async_get(hass)
    for device, _ in controller.extras:
        if entity_id := registry.async_get_entity_id(
            "switch", DOMAIN, f"{device.device_info['did']}_live_view"
        ):
            registry.async_remove(entity_id)
    async_add_entities(
        camera(device, live_view)
        for device, _ in controller.extras
        for camera in (EcovacsLiveCamera, EcovacsWebRTCCamera)
    )


class EcovacsLiveCamera(EcovacsLiveViewEntity, Camera):
    """Live camera backed by the robot Kinesis/WebRTC video track."""

    _attr_content_type = "image/jpeg"

    def __init__(self, device: Device, live_view: LiveViewRuntime) -> None:
        """Initialize the camera."""
        Camera.__init__(self)
        EcovacsLiveViewEntity.__init__(self, device, live_view, "live_view")
        self._viewers = 0
        self._cancel_stop: CALLBACK_TYPE | None = None

    @callback
    def _viewer_opened(self) -> None:
        """Run the live view while somebody has the stream open."""
        self._viewers += 1
        if self._cancel_stop is not None:
            self._cancel_stop()
            self._cancel_stop = None
        self._live_view.start(self.did)

    @callback
    def _viewer_closed(self) -> None:
        """Stop it after the last one left."""
        self._viewers -= 1
        if self._viewers:
            return

        async def stop(_: datetime) -> None:
            self._cancel_stop = None
            await self._live_view.async_stop(self.did)

        self._cancel_stop = async_call_later(
            self.hass, _LAST_VIEWER_GRACE_SECONDS, stop
        )

    @override
    async def async_will_remove_from_hass(self) -> None:
        """Forget the pending stop."""
        await super().async_will_remove_from_hass()
        if self._cancel_stop is not None:
            self._cancel_stop()
            self._cancel_stop = None

    @property
    @override
    def is_streaming(self) -> bool:
        """Return whether the ECOVACS WebRTC session is active."""
        return self._live_view.manager.is_streaming(self.did)

    @override
    async def async_camera_image(
        self,
        width: int | None = None,
        height: int | None = None,
    ) -> bytes:
        """Return a valid JPEG without starting Live View.

        Home Assistant exposes this method through /api/camera_proxy and uses
        that URL as the camera entity picture.  Returning None while idle makes
        the proxy request fail, which can cause frontends to retry the thumbnail
        repeatedly.  Return the latest robot frame when available, otherwise a
        tiny static JPEG.
        """
        return self._live_view.manager.get_latest_image(self.did) or _IDLE_JPEG

    @staticmethod
    async def _write_mjpeg_frame(
        response: web.StreamResponse,
        jpeg: bytes,
    ) -> None:
        """Write one complete MJPEG part."""
        header = (
            b"--frame\r\n"
            b"Content-Type: image/jpeg\r\n"
            + f"Content-Length: {len(jpeg)}\r\n\r\n".encode()
        )
        async with asyncio.timeout(_WRITE_TIMEOUT_SECONDS):
            await response.write(header)
            await response.write(jpeg)
            await response.write(b"\r\n")

    @override
    async def handle_async_mjpeg_stream(
        self,
        request: web.Request,
    ) -> web.StreamResponse:
        """Serve robot frames while keeping the MJPEG connection stable when idle.

        Ending the HTTP response immediately whenever the robot's WebRTC session
        is idle makes camera clients reconnect in a loop. This handler keeps
        each client connection open. While idle it sleeps cheaply and sends only
        an occasional cached/placeholder JPEG to keep intermediaries from timing
        the stream out. Once Live View starts, new robot frames are forwarded
        without requiring the client to reconnect.
        """
        manager = self._live_view.manager
        response = web.StreamResponse(
            status=200,
            headers={
                "Content-Type": "multipart/x-mixed-replace; boundary=frame",
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
            },
        )
        await response.prepare(request)

        last_sequence = -1
        last_keepalive = 0.0

        self._viewer_opened()
        try:
            while True:
                transport = request.transport
                if transport is None or transport.is_closing():
                    break

                if manager.is_streaming(self.did):
                    sequence = manager.get_image_sequence(self.did)
                    if sequence != last_sequence:
                        jpeg = manager.get_latest_image(self.did)
                        if jpeg:
                            await self._write_mjpeg_frame(response, jpeg)
                            last_sequence = sequence
                            last_keepalive = time.monotonic()
                    await asyncio.sleep(_LIVE_CHECK_SECONDS)
                    continue

                # Idle: do not terminate the response.  Ending it immediately can
                # make dashboards reconnect continuously.  Send a very infrequent
                # frame only to keep the established HTTP stream healthy.
                now = time.monotonic()
                if now - last_keepalive >= _IDLE_KEEPALIVE_SECONDS:
                    jpeg = manager.get_latest_image(self.did) or _IDLE_JPEG
                    await self._write_mjpeg_frame(response, jpeg)
                    last_keepalive = now

                await asyncio.sleep(_IDLE_CHECK_SECONDS)

        except TimeoutError:
            if request.transport is not None:
                request.transport.abort()
        except ConnectionResetError, BrokenPipeError, asyncio.CancelledError:
            pass
        except RuntimeError:
            # aiohttp may raise RuntimeError when a client closes during a write.
            pass
        finally:
            self._viewer_closed()
            try:
                await response.write_eof()
            except ConnectionResetError, BrokenPipeError, RuntimeError:
                pass

        return response


class EcovacsWebRTCCamera(EcovacsLiveViewEntity, Camera):
    """Live view with sound and microphone, from the robot to the browser."""

    # Not proven on a real robot yet
    _attr_entity_registry_enabled_default = False
    _attr_supported_features = CameraEntityFeature.STREAM
    # Shows the microphone, with the two-way audio preview feature of Home Assistant
    _attr_camera_entity_capabilities = CameraEntityCapabilities(two_way_audio=True)
    # shortcut: no TURN server, so browsers that cannot reach the robot directly
    # get no video. Add the ones of Kinesis when that turns out to happen; they
    # need a network request, the client configuration is synchronous.

    def __init__(self, device: Device, live_view: LiveViewRuntime) -> None:
        """Initialize the camera."""
        Camera.__init__(self)
        EcovacsLiveViewEntity.__init__(self, device, live_view, "live_view_audio")

    @property
    @override
    def is_streaming(self) -> bool:
        """Return whether a browser is connected."""
        return self._live_view.webrtc_streaming(self.did)

    @override
    async def async_camera_image(
        self,
        width: int | None = None,
        height: int | None = None,
    ) -> bytes:
        """Return a picture without starting the camera of the robot."""
        return self._live_view.manager.get_latest_image(self.did) or _IDLE_JPEG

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
