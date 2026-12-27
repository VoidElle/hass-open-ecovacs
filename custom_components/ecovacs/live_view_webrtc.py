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
import re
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
from homeassistant.util.ssl import get_default_context

from . import live_view
from .commands import RawCommand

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


def _change_audio(sdp: str, changes: dict[str, str]) -> str:
    """Return the SDP with other directions of the audio."""
    sections = re.split(r"(?m)^(?=m=)", sdp)
    for index, section in enumerate(sections):
        if not section.startswith("m=audio "):
            continue
        found = re.search(rf"(?m)^a=({'|'.join(_DIRECTIONS)})(?=\r?$)", section)
        # An SDP without a direction means sendrecv
        new = changes.get(found[1] if found else "sendrecv")
        if new is None:
            continue
        sections[index] = (
            f"{section[: found.start()]}a={new}{section[found.end() :]}"
            if found
            else f"{section}a={new}\r\n"
        )
    return "".join(sections)


def _asks_both_ways(offer_sdp: str) -> str:
    """Return the offer of a listening browser as the app would make it.

    The app always offers sound in both directions. Without the microphone the
    browser only offers to listen.
    """
    return _change_audio(offer_sdp, {"recvonly": "sendrecv"})


def _answers_listener(answer_sdp: str) -> str:
    """Return the answer to it as the browser expects it.

    A browser refuses an answer that wants more than it offered.
    """
    return _change_audio(answer_sdp, {"sendrecv": "sendonly", "recvonly": "inactive"})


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
        self._call_sent = False
        self._robot = robot
        self._offer_sdp = _asks_both_ways(offer_sdp)
        self._listener = self._offer_sdp != offer_sdp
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
        websocket = sender = pinger = caller = None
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
                # Else as the browser made it: the codec numbers have to stay its own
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
                        if self.answered and caller is None:
                            deadline.reschedule(None)
                            caller = asyncio.create_task(self._call(info.client_id))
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
            if tasks := [task for task in (pinger, sender, caller) if task is not None]:
                for task in tasks:
                    task.cancel()
                await asyncio.wait(tasks)
            if self._call_sent:
                with contextlib.suppress(Exception):
                    async with asyncio.timeout(_HANG_UP_TIMEOUT):
                        await self._device.execute_command(
                            RawCommand("setAudioCallState", {"state": 0})
                        )
            if websocket is not None:
                with contextlib.suppress(Exception):
                    await websocket.close()
            self._on_end(self)

    async def _call(self, client_id: str) -> None:
        """Start the "voice call" of the app: without it there is no sound."""
        for delay in _CALL_DELAYS:
            await asyncio.sleep(delay)
            command = RawCommand(
                "setAudioCallState", {"state": 1, "clientId": client_id}
            )
            # Also without an answer the robot may have got it
            self._call_sent = True
            await self._device.execute_command(command)
            _LOGGER.debug(
                "Voice call: answered %s, code %s", command.answered, command.code
            )
            if command.ok:
                return
            if command.answered:
                self._call_sent = False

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
                    if self._listener:
                        answer = _answers_listener(answer)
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
