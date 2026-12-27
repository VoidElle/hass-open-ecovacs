"""ECOVACS app and Kinesis protocol of the live view.

Taken from ``live_view.py`` of ECOVACS Live View
(https://github.com/imcdo17-cyber/home-assistant-ecovacs-live, v0.8.4,
Copyright (c) 2026 ECOVACS Live View contributors, MIT License, see NOTICE).

Taken over through ha-ecovacs-t90s (Apache License 2.0, see NOTICE), which
made it use the shared login and pass the HTTP session as an argument.

Changes here: aiohttp gets real timeout objects, and only the signalling is
left, the video goes from the robot to the browser. How the requests are built
is unchanged.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
from datetime import datetime, timezone
import json
import logging
import secrets
import string
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, urlparse, urlunparse

import aiohttp

_LOGGER = logging.getLogger(__name__)

APP_ID = "ecovacs"
APP_VERSION = "3.14.0"
APP_CHANNEL = "google_play"
VIDEO_API_VERSION = "2.1.0"
SIGNING_PREFIX = "ecovacs2ea31cf06e6711eaa0aff7b9558a534e"
REALM = "ecouser.net"
# As in https://github.com/c4talyst/ecovacs-deebot-video-proxy
KEEP_ALIVE_SECONDS = 35


@dataclass(frozen=True)
class KinesisSession:
    region: str
    channel_name: str
    client_id: str
    access_key_id: str
    secret_access_key: str
    session_token: str


def _random_track_id(length: int = 10) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def _signature(timestamp_ms: str) -> str:
    return hashlib.sha1(
        f"{SIGNING_PREFIX}{timestamp_ms}".encode("utf-8")
    ).hexdigest()


async def async_start_watch(
    session: Any,
    *,
    rest_config: Any,
    login_client_id: str,
    credentials: Any,
    country: str,
    pin: str,
    robot: dict[str, Any],
) -> KinesisSession:
    """Create a fresh session using the exact GET flow proven on Windows."""
    track_id = _random_track_id()
    timestamp_ms = str(int(time.time() * 1000))

    auth = {
        "with": "users",
        "userid": credentials.user_id,
        "realm": REALM,
        "token": credentials.token,
        "resource": login_client_id,
    }

    params = {
        "videoTrackId": track_id,
        "lang": "en",
        "plat": "Android",
        "av": VIDEO_API_VERSION,
        "did": robot["did"],
        "mid": robot["class"],
        "res": robot["resource"],
        "pwd": hashlib.md5(f"eco_{pin}".encode("utf-8")).hexdigest().lower(),
        "auth": json.dumps(auth, separators=(",", ":")),
        "channel": APP_CHANNEL,
    }

    headers = {
        "country": country,
        "Accept": "application/json",
        "sign": _signature(timestamp_ms),
        "userid": credentials.user_id,
        "token": credentials.token,
        "Authorization": f"Bearer {credentials.token}",
        "v": APP_VERSION,
        "appid": APP_ID,
        "plat": "android",
        "lang": "EN",
        "Content-Type": "application/json",
        "ts": timestamp_ms,
    }

    # Match the proven Windows runner exactly: start_watch is sent through
    # the portal URL returned by create_rest_config after classic login.
    url = f"{rest_config.portal_url.rstrip('/')}/api/appsvr/akvs/start_watch/v2"

    # Public-build diagnostic: deliberately avoid logging account details,
    # robot identifiers, authentication material, PIN hashes, or AWS credentials.
    portal_host = urlparse(str(rest_config.portal_url)).hostname or "<unknown>"
    _LOGGER.debug(
        "ECOVACS start_watch request prepared: portal_host=%s",
        portal_host,
    )

    async with session.get(
        url,
        params=params,
        headers=headers,
        timeout=aiohttp.ClientTimeout(total=30),
    ) as response:
        raw = await response.text()
        status = response.status

    if status >= 400:
        # Do not include tokens, request URL, PIN hash, or credentials in logs.
        raise RuntimeError(f"ECOVACS start_watch failed with HTTP {status}")

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"ECOVACS start_watch returned invalid JSON (HTTP {status})"
        ) from exc

    if not isinstance(data, dict):
        raise RuntimeError("ECOVACS start_watch returned a non-object response")

    creds = data.get("credentials")

    if (
        str(data.get("ret", "")).lower() != "ok"
        or not isinstance(creds, dict)
    ):
        safe_keys = sorted(
            key
            for key in data.keys()
            if key not in {"credentials", "session", "token", "auth"}
        )
        raise RuntimeError(
            "ECOVACS start_watch did not return Kinesis credentials "
            f"(ret={data.get('ret')!r}, code={data.get('code')!r}, "
            f"message={(data.get('message') or data.get('msg'))!r}, "
            f"response_keys={safe_keys})"
        )

    required_top = ["region", "channel", "client_id", "session"]
    missing = [key for key in required_top if not data.get(key)]
    missing += [
        f"credentials.{key}"
        for key in ("AccessKeyId", "SecretAccessKey", "SessionToken")
        if not creds.get(key)
    ]
    if missing:
        raise RuntimeError(
            "ECOVACS start_watch response missing required fields: "
            + ", ".join(missing)
        )

    return KinesisSession(
        region=str(data["region"]),
        channel_name=str(data["channel"]),
        client_id=str(data["client_id"]),
        access_key_id=str(creds["AccessKeyId"]),
        secret_access_key=str(creds["SecretAccessKey"]),
        session_token=str(creds["SessionToken"]),
    )


async def async_send_app_ping(
    session: Any,
    *,
    credentials: Any,
    robot: dict[str, Any],
) -> None:
    """Send the app's stream-start appping command."""
    service = robot.get("service") or {}
    host = str(service.get("mqs") or "").strip()
    if not host:
        _LOGGER.debug("Robot did not advertise an NG-IoT mqs host")
        return

    service_id = _random_track_id(16)
    timestamp_ms = str(int(time.time() * 1000))
    params = {
        "si": service_id,
        "ct": "m",
        "eid": robot["did"],
        "et": robot["class"],
        "er": robot["resource"],
        "apn": "appping",
        "fmt": "j",
    }
    body = {
        "body": {},
        "header": {
            "channel": "Android",
            "m": "request",
            "pri": 2,
            "reqid": _random_track_id(6),
            "ts": timestamp_ms,
            "tzc": "UTC",
            "tzm": 0,
            "ver": "0.0.22",
        },
    }
    headers = {
        "Authorization": f"Bearer {credentials.token}",
        "X-ECO-REQUEST-ID": service_id,
        "Content-Type": "application/octet-stream",
        "Accept": "application/json",
        "User-Agent": "okhttp/4.9.1",
    }
    async with session.post(
        f"https://{host}/api/iot/endpoint/control",
        params=params,
        data=json.dumps(body, separators=(",", ":")).encode(),
        headers=headers,
        timeout=aiohttp.ClientTimeout(total=20),
    ) as response:
        await response.read()
        if response.status >= 400:
            _LOGGER.warning(
                "ECOVACS appping returned HTTP %s", response.status
            )


def _aws_quote(value: str) -> str:
    from urllib.parse import quote
    return quote(value, safe="-_.~")


def _signing_key(secret_key: str, date_stamp: str, region: str, service: str) -> bytes:
    k_date = hmac.new(("AWS4" + secret_key).encode(), date_stamp.encode(), hashlib.sha256).digest()
    k_region = hmac.new(k_date, region.encode(), hashlib.sha256).digest()
    k_service = hmac.new(k_region, service.encode(), hashlib.sha256).digest()
    return hmac.new(k_service, b"aws4_request", hashlib.sha256).digest()


def _sigv4_headers(
    info: KinesisSession,
    *,
    method: str,
    url: str,
    service: str,
    body: bytes = b"",
    extra_headers: dict[str, str] | None = None,
) -> dict[str, str]:
    parsed = urlparse(url)
    now = datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")

    query_pairs = sorted(parse_qsl(parsed.query, keep_blank_values=True))
    canonical_query = "&".join(
        f"{_aws_quote(str(k))}={_aws_quote(str(v))}"
        for k, v in query_pairs
    )

    signing_headers: dict[str, str] = {
        "host": parsed.netloc,
        "x-amz-date": amz_date,
        "x-amz-security-token": info.session_token,
    }
    if extra_headers:
        signing_headers.update(
            {k.lower(): str(v).strip() for k, v in extra_headers.items()}
        )

    names = sorted(signing_headers)
    canonical_headers = "".join(
        f"{name}:{' '.join(signing_headers[name].split())}\n"
        for name in names
    )
    signed_headers = ";".join(names)
    payload_hash = hashlib.sha256(body).hexdigest()

    canonical_request = "\n".join(
        [
            method.upper(),
            parsed.path or "/",
            canonical_query,
            canonical_headers,
            signed_headers,
            payload_hash,
        ]
    )
    scope = f"{date_stamp}/{info.region}/{service}/aws4_request"
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            scope,
            hashlib.sha256(canonical_request.encode()).hexdigest(),
        ]
    )
    signature = hmac.new(
        _signing_key(info.secret_access_key, date_stamp, info.region, service),
        string_to_sign.encode(),
        hashlib.sha256,
    ).hexdigest()

    output = {
        "Host": parsed.netloc,
        "X-Amz-Date": amz_date,
        "X-Amz-Security-Token": info.session_token,
        "Authorization": (
            "AWS4-HMAC-SHA256 "
            f"Credential={info.access_key_id}/{scope}, "
            f"SignedHeaders={signed_headers}, "
            f"Signature={signature}"
        ),
    }
    if extra_headers:
        output.update(extra_headers)
    return output


async def _aws_json_post(
    http: Any,
    info: KinesisSession,
    *,
    url: str,
    payload: dict[str, Any],
    service: str,
) -> dict[str, Any]:
    body = json.dumps(payload, separators=(",", ":")).encode()
    extra = {"Content-Type": "application/json"}
    headers = _sigv4_headers(
        info,
        method="POST",
        url=url,
        service=service,
        body=body,
        extra_headers=extra,
    )
    async with http.post(url, data=body, headers=headers, timeout=aiohttp.ClientTimeout(total=30)) as response:
        raw = await response.text()
        if response.status >= 400:
            raise RuntimeError(
                f"AWS {service} request failed HTTP {response.status}: {raw[:200]}"
            )
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise RuntimeError("AWS response was not a JSON object")
        return value


async def _describe_channel(http: Any, info: KinesisSession) -> str:
    response = await _aws_json_post(
        http,
        info,
        url=f"https://kinesisvideo.{info.region}.amazonaws.com/describeSignalingChannel",
        payload={"ChannelName": info.channel_name},
        service="kinesisvideo",
    )
    arn = (response.get("ChannelInfo") or {}).get("ChannelARN")
    if not arn:
        raise RuntimeError("Kinesis did not return ChannelARN")
    return str(arn)


async def _endpoints(
    http: Any,
    info: KinesisSession,
    arn: str,
) -> tuple[str, str]:
    response = await _aws_json_post(
        http,
        info,
        url=f"https://kinesisvideo.{info.region}.amazonaws.com/getSignalingChannelEndpoint",
        payload={
            "ChannelARN": arn,
            "SingleMasterChannelEndpointConfiguration": {
                "Protocols": ["WSS", "HTTPS"],
                "Role": "VIEWER",
            },
        },
        service="kinesisvideo",
    )
    values = {
        str(item["Protocol"]): str(item["ResourceEndpoint"])
        for item in response.get("ResourceEndpointList", [])
        if item.get("Protocol") and item.get("ResourceEndpoint")
    }
    return values["WSS"], values["HTTPS"]


def _signed_wss(info: KinesisSession, arn: str, endpoint: str) -> str:
    parsed = urlparse(endpoint)
    now = datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    service = "kinesisvideo"
    scope = f"{date_stamp}/{info.region}/{service}/aws4_request"

    params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    params.update(
        {
            "X-Amz-Algorithm": "AWS4-HMAC-SHA256",
            "X-Amz-ChannelARN": arn,
            "X-Amz-ClientId": info.client_id,
            "X-Amz-Credential": f"{info.access_key_id}/{scope}",
            "X-Amz-Date": amz_date,
            "X-Amz-Expires": "299",
            "X-Amz-Security-Token": info.session_token,
            "X-Amz-SignedHeaders": "host",
        }
    )

    canonical_query = "&".join(
        f"{_aws_quote(str(k))}={_aws_quote(str(v))}"
        for k, v in sorted(params.items())
    )
    canonical_request = "\n".join(
        [
            "GET",
            parsed.path or "/",
            canonical_query,
            f"host:{parsed.netloc}\n",
            "host",
            hashlib.sha256(b"").hexdigest(),
        ]
    )
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            scope,
            hashlib.sha256(canonical_request.encode()).hexdigest(),
        ]
    )
    signature = hmac.new(
        _signing_key(info.secret_access_key, date_stamp, info.region, service),
        string_to_sign.encode(),
        hashlib.sha256,
    ).hexdigest()

    return urlunparse(
        (
            "wss",
            parsed.netloc,
            parsed.path,
            parsed.params,
            f"{canonical_query}&X-Amz-Signature={signature}",
            parsed.fragment,
        )
    )


def _encode(value: str) -> str:
    return base64.b64encode(value.encode()).decode("ascii")


def _decode(value: str) -> str:
    return base64.b64decode(value).decode("utf-8", errors="replace")


def _message(
    action: str,
    payload: str,
    correlation_id: str | None = None,
) -> str:
    data = {
        "action": action,
        "recipientClientId": "MASTER",
        "messagePayload": _encode(payload),
    }
    if correlation_id:
        data["correlationId"] = correlation_id
    return json.dumps(data, separators=(",", ":"))


def _candidate_payload(candidate: str, mid: str, index: int) -> str:
    return json.dumps(
        {
            "candidate": candidate,
            "sdpMid": mid,
            "sdpMLineIndex": index,
        },
        separators=(",", ":"),
    )
