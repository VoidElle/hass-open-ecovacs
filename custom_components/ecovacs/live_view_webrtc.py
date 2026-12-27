"""Live view with sound and microphone for one browser.

The browser connects to the robot itself, Home Assistant only passes the
signalling on. The protocol is in ``live_view``.

Importing this module needs LIVE_VIEW_REQUIREMENTS.
"""

import asyncio
from collections.abc import Awaitable, Callable
import contextlib
import json
import logging
from typing import TYPE_CHECKING, Any
import uuid

from deebot_client.device import Device
from webrtc_models import RTCIceCandidateInit
import websockets

from homeassistant.components.camera import (
    WebRTCAnswer,
    WebRTCCandidate,
    WebRTCError,
    WebRTCSendMessage,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util.ssl import get_default_context

from . import live_view
from .commands import RawCommand, async_execute

if TYPE_CHECKING:
    from .live_view_runtime import LiveViewRuntime

_LOGGER = logging.getLogger(__name__)

# At debug level websockets logs the signed URL and the messages
_WIRE_LOGGER = logging.getLogger(f"{__name__}.wire")
_WIRE_LOGGER.setLevel(logging.INFO)

ANSWER_TIMEOUT = 30
# Pauses before each try to start the voice call: it needs a running video
_CALL_DELAYS = (2, 3, 5)
_HANG_UP_TIMEOUT = 5

_KINDS = ("audio", "video", "application")
_DIRECTIONS = ("sendrecv", "recvonly", "sendonly", "inactive")


def _media_summary(sdp: str) -> str:
    """Return kind, direction and port 0 of each media, nothing else of the SDP."""
    default = "sendrecv"
    media: list[list[str]] = []
    for line in sdp.splitlines():
        if line.startswith("m="):
            kind, _, port = line[2:].partition(" ")
            off = " port 0" if port.split(" ")[0] == "0" else ""
            media.append([kind if kind in _KINDS else "other", "", off])
        elif line.startswith("a=") and line[2:] in _DIRECTIONS:
            if media:
                media[-1][1] = line[2:]
            else:
                default = line[2:]
    return ", ".join(
        f"{kind} {direction or default}{off}" for kind, direction, off in media
    )


def _has_microphone(offer_sdp: str) -> bool:
    """Return if the browser sends sound. Without it it only offers to listen."""
    return "audio sendrecv" in _media_summary(offer_sdp).split(", ")


def is_microphone_only(offer_sdp: str) -> bool:
    """Return if only sound is sent: the second session of the companion apps.

    Without HTTPS they send the microphone next to the video. The video of a
    browser never offers "sendonly".
    """
    return "audio sendonly" in _media_summary(offer_sdp).split(", ")


class LiveViewWebRTCSession:
    """Signalling between one browser and one robot."""

    def __init__(
        self,
        runtime: LiveViewRuntime,
        device: Device,
        robot: dict[str, Any],
        session_id: str,
        offer_sdp: str,
        send_message: WebRTCSendMessage,
        *,
        prepare: Callable[[], Awaitable[None]],
        on_end: Callable[[LiveViewWebRTCSession], None],
    ) -> None:
        """Start the session."""
        self.session_id = session_id
        self.answered = False
        self._runtime = runtime
        self._device = device
        self.calling = False
        self._client_id: str | None = None
        self._caller: asyncio.Task[None] | None = None
        self._robot = robot
        self._offer_sdp = offer_sdp
        self._send_message = send_message
        self._prepare = prepare
        self._on_end = on_end
        self._candidates: asyncio.Queue[str] = asyncio.Queue()
        # A browser refuses candidates that come before the answer
        self._early: list[WebRTCCandidate] = []
        self._closed = False
        self._task = asyncio.create_task(self._run())

    def add_candidate(self, candidate: RTCIceCandidateInit) -> None:
        """Pass a candidate of the browser on, after the offer."""
        if not candidate.candidate:
            # The robot's protocol has no known end-of-candidates message
            return
        index = candidate.sdp_m_line_index or 0
        payload = live_view._candidate_payload(
            candidate.candidate, candidate.sdp_mid or str(index), index
        )
        self._candidates.put_nowait(live_view._message("ICE_CANDIDATE", payload))

    def close(self) -> asyncio.Task[None]:
        """Close at once. The task ends when everything is cleaned up."""
        if not self._closed:
            # A second cancel would interrupt the cleanup
            self._closed = True
            self._task.cancel()
        return self._task

    async def _run(self) -> None:
        websocket = sender = pinger = None
        try:
            async with asyncio.timeout(ANSWER_TIMEOUT) as deadline:
                await self._prepare()
                runtime = self._runtime
                credentials = await runtime.get_credentials()
                info = await live_view.async_start_watch(
                    runtime.http,
                    rest_config=runtime.rest_config,
                    login_client_id=runtime.login_client_id,
                    credentials=credentials,
                    country=runtime.country,
                    pin=runtime.pin,
                    robot=self._robot,
                )
                self._client_id = info.client_id
                await live_view.async_send_app_ping(
                    runtime.http, credentials=credentials, robot=self._robot
                )
                pinger = asyncio.create_task(self._keep_alive())
                arn = await live_view._describe_channel(runtime.http, info)
                endpoint, _ = await live_view._endpoints(runtime.http, info, arn)
                websocket = await websockets.connect(
                    live_view._signed_wss(info, arn, endpoint),
                    ping_interval=20,
                    ping_timeout=20,
                    close_timeout=10,
                    max_size=8 * 1024 * 1024,
                    logger=_WIRE_LOGGER,
                    # Without it the certificates are loaded in the event loop
                    ssl=get_default_context(),
                )
                _LOGGER.debug("Offer: %s", _media_summary(self._offer_sdp))
                # As the browser made it: the codec numbers have to stay its own
                await websocket.send(
                    live_view._message(
                        "SDP_OFFER",
                        json.dumps({"type": "offer", "sdp": self._offer_sdp}),
                        correlation_id=str(uuid.uuid4()),
                    )
                )
                sender = asyncio.create_task(self._send_candidates(websocket))
                with contextlib.suppress(websockets.ConnectionClosed):
                    async for raw in websocket:
                        self._handle(raw)
                        if not self.answered:
                            continue
                        deadline.reschedule(None)
                        # Home Assistant does not tell when the sound is turned
                        # on, only a new offer when the microphone is
                        if self._caller is None and _has_microphone(self._offer_sdp):
                            self._caller = asyncio.create_task(self._call_soon())
                if not self.answered:
                    raise ConnectionError("Signalling closed before the answer")
                # The media does not need the signalling any more
                _LOGGER.debug("Signalling closed after the answer")
                await asyncio.Event().wait()
        except Exception as err:
            # Not the text of the error: it can hold signed URLs
            _LOGGER.warning("The live view failed (%s)", type(err).__name__)
            self._runtime.errors[self._robot["did"]] = type(err).__name__
            self._send_message(
                WebRTCError(
                    "webrtc_offer_failed",
                    "The live video failed. Check the video PIN and that the robot"
                    " is online",
                )
            )
        finally:
            if tasks := [
                task for task in (pinger, sender, self._caller) if task is not None
            ]:
                for task in tasks:
                    task.cancel()
                await asyncio.wait(tasks)
            if self.calling:
                with contextlib.suppress(Exception):
                    async with asyncio.timeout(_HANG_UP_TIMEOUT):
                        await self.async_hang_up()
            if websocket is not None:
                with contextlib.suppress(Exception):
                    await websocket.close()
            self._on_end(self)

    async def async_call(self) -> None:
        """Start the "voice call" of the app: without it there is no sound."""
        command = RawCommand(
            "setAudioCallState", {"state": 1, "clientId": self._client_id}
        )
        # Before the answer: also without one the robot may have got it
        self.calling = True
        try:
            await async_execute(self._device, command)
        except HomeAssistantError:
            self.calling = not command.answered
            raise
        finally:
            _LOGGER.debug(
                "Voice call: answered %s, code %s", command.answered, command.code
            )
            self._runtime.notify()

    async def async_hang_up(self) -> None:
        """End the voice call."""
        if self._caller is not None:
            self._caller.cancel()
        await async_execute(self._device, RawCommand("setAudioCallState", {"state": 0}))
        self.calling = False
        self._runtime.notify()

    async def _call_soon(self) -> None:
        """Start the voice call once the video runs."""
        for delay in _CALL_DELAYS:
            await asyncio.sleep(delay)
            if self.calling:
                return
            with contextlib.suppress(HomeAssistantError):
                await self.async_call()

    async def _keep_alive(self) -> None:
        """Repeat the start ping: without it the robot turns its camera off."""
        while True:
            await asyncio.sleep(live_view.KEEP_ALIVE_SECONDS)
            try:
                await live_view.async_send_app_ping(
                    self._runtime.http,
                    credentials=await self._runtime.get_credentials(),
                    robot=self._robot,
                )
            except Exception as err:
                _LOGGER.debug("Live view keep alive failed (%s)", type(err).__name__)

    async def _send_candidates(self, websocket: Any) -> None:
        with contextlib.suppress(websockets.ConnectionClosed):
            while True:
                await websocket.send(await self._candidates.get())

    def _handle(self, raw: str | bytes) -> None:
        """Pass an answer or a candidate of the robot on to the browser."""
        try:
            message = json.loads(raw)
            kind = str(
                message.get("messageType") or message.get("action") or ""
            ).upper()
            if kind in ("SDP_ANSWER", "ICE_CANDIDATE"):
                payload = json.loads(live_view._decode(message["messagePayload"]))
                if kind == "ICE_CANDIDATE":
                    candidate = RTCIceCandidateInit.from_dict(payload)
                    if candidate.candidate and self.answered:
                        self._send_message(WebRTCCandidate(candidate))
                    elif candidate.candidate:
                        self._early.append(WebRTCCandidate(candidate))
                elif not self.answered:
                    answer = str(payload["sdp"])
                    _LOGGER.debug("Answer: %s", _media_summary(answer))
                    self._send_message(WebRTCAnswer(answer))
                    self.answered = True
                    for early in self._early:
                        self._send_message(early)
                    self._early.clear()
                    self._runtime.notify()
        except Exception as err:
            _LOGGER.debug(
                "Ignoring a malformed signalling message (%s)", type(err).__name__
            )
            return
        if kind == "GO_AWAY":
            raise ConnectionError("The signalling ended the session")
