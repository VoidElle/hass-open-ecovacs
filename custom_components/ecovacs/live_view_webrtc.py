"""Live view with sound and microphone for one browser.

The browser connects to the robot itself, Home Assistant only passes the
signalling on. The video session of the robot is opened like in ``live_view``.

Importing this module needs LIVE_VIEW_REQUIREMENTS.
"""

import asyncio
from collections.abc import Awaitable, Callable
import contextlib
import json
import logging
from typing import Any
import uuid

from webrtc_models import RTCIceCandidateInit
import websockets

from homeassistant.components.camera import (
    WebRTCAnswer,
    WebRTCCandidate,
    WebRTCError,
    WebRTCSendMessage,
)

from . import live_view

_LOGGER = logging.getLogger(__name__)

# At debug level websockets logs the signed URL and the messages
_WIRE_LOGGER = logging.getLogger(f"{__name__}.wire")
_WIRE_LOGGER.setLevel(logging.INFO)

ANSWER_TIMEOUT = 30


class LiveViewWebRTCSession:
    """Signalling between one browser and one robot."""

    def __init__(
        self,
        manager: live_view.LiveViewManager,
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
        # Ends the pings of the manager
        self.stop_event = asyncio.Event()
        self._manager = manager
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
        self.stop_event.set()
        if not self._closed:
            # A second cancel would interrupt the cleanup
            self._closed = True
            self._task.cancel()
        return self._task

    async def _run(self) -> None:
        websocket = sender = None
        try:
            async with asyncio.timeout(ANSWER_TIMEOUT) as deadline:
                await self._prepare()
                manager = self._manager
                credentials = await manager.get_credentials()
                info = await live_view.async_start_watch(
                    manager.http,
                    rest_config=manager.rest_config,
                    login_client_id=manager.login_client_id,
                    credentials=credentials,
                    country=manager.country,
                    pin=manager.pin,
                    robot=self._robot,
                )
                await live_view.async_send_app_ping(
                    manager.http, credentials=credentials, robot=self._robot
                )
                manager._keep_alive(self._robot, self)
                arn = await live_view._describe_channel(manager.http, info)
                endpoint, _ = await live_view._endpoints(manager.http, info, arn)
                websocket = await websockets.connect(
                    live_view._signed_wss(info, arn, endpoint),
                    ping_interval=20,
                    ping_timeout=20,
                    close_timeout=10,
                    max_size=8 * 1024 * 1024,
                    logger=_WIRE_LOGGER,
                )
                # As the browser made it: rewriting would renumber its codecs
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
                        if self.answered:
                            deadline.reschedule(None)
                if not self.answered:
                    raise ConnectionError("Signalling closed before the answer")
                # The media does not need the signalling any more
                _LOGGER.debug("Signalling closed after the answer")
                await asyncio.Event().wait()
        except Exception as err:
            # Not the text of the error: it can hold signed URLs
            _LOGGER.warning("The live video with audio failed (%s)", type(err).__name__)
            self._send_message(
                WebRTCError(
                    "webrtc_offer_failed",
                    "The live video failed. Check the video PIN and that the robot"
                    " is online",
                )
            )
        finally:
            self.stop_event.set()
            if sender is not None:
                sender.cancel()
                await asyncio.wait([sender])
            if websocket is not None:
                with contextlib.suppress(Exception):
                    await websocket.close()
            self._on_end(self)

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
                    self._send_message(WebRTCAnswer(str(payload["sdp"])))
                    self.answered = True
                    for early in self._early:
                        self._send_message(early)
                    self._early.clear()
                    self._manager._notify()
        except Exception as err:
            _LOGGER.debug(
                "Ignoring a malformed signalling message (%s)", type(err).__name__
            )
            return
        if kind == "GO_AWAY":
            raise ConnectionError("The signalling ended the session")
