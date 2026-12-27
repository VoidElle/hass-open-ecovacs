"""Fixtures: a simulated DEEBOT T50 PRO OMNI Gen3. Nothing contacts Ecovacs."""

from collections.abc import AsyncGenerator, Generator
import copy
import json
from pathlib import Path
from types import MappingProxyType
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from deebot_client.api_client import Devices
from deebot_client.command import Command
from deebot_client.hardware.npwtuz import get_device_info
from deebot_client.models import Credentials, DeviceInfo
import pytest

from homeassistant import loader
from homeassistant.bootstrap import async_load_base_functionality
from homeassistant.config_entries import SOURCE_USER, ConfigEntries, ConfigEntry
from homeassistant.core import CoreState, HomeAssistant

ROBOT = {
    "did": "robot-id",
    "name": "serial",
    "class": "npwtuz",
    "resource": "res",
    "nick": "Robot",
    "deviceName": "DEEBOT T50 PRO OMNI Gen3",
    "company": "eco-ng",
}


class FakeRobot:
    """Answers commands the way the cloud passes on the answers of a robot."""

    def __init__(self) -> None:
        """Initialize the settings."""
        self.online = True
        self.sent: list[tuple[str, Any]] = []
        self.rejected: dict[str, tuple[int, str]] = {}
        self.settings: dict[str, dict[str, Any]] = {
            "WashInfo": {"mode": 1, "interval": 15, "dryMop": 0, "wiseMode": 0},
            "DryingDuration": {"duration": 180},
            "CustomAreaMode": {"sweepMode": 0},
            "MopExpandState": {"enable": 1, "level": 1},
            "TrueDetect": {"enable": 1, "level": 1},
            "Block": {"enable": 0, "start": "22:0", "end": "8:0"},
            "WorkProgressReport": {"clean": 21, "dry": 0, "wash": 0},
            "StationInfo": {"model": "OMNI", "sn": "station-serial", "wkVer": "0.6.0"},
            "CleanDataUpdate_V3": {"content": [], "type": ""},
            "ChargeState": {"isCharging": 1, "mode": "slot"},
            "CleanInfo_V2": {"state": "idle", "trigger": "none"},
            "WorkState": {
                "paused": 0,
                "robotState": {"state": "idle", "trigger": "app"},
                "stationState": {"state": "idle", "trigger": "app"},
            },
            "StationState": {"content": {"error": [314], "type": 0}, "state": 0},
            "FillLight": {"level": 1, "videoMode": 2, "workMode": 0},
            "AutoEmpty": {"enable": 1, "frequency": "auto", "intensity": 1},
            "ChargeTime": {"enable": 0, "start": "22:0", "end": "8:0"},
            "VideoStats": {"definition": 0, "onLineUsers": 1},
            "VideoRemind": {"state": 3, "supports": "1,2,3"},
            # Not every name the integration asks for
            "CfState": {"enable": 0, "error": [0], "state": 0},
            "SwitchState": {
                "floorDirectionClean": 0,
                "extremePassage": 1,
                "carpetCleaningFirst": 0,
                "carpetCleaningFine": 0,
            },
        }

    async def answer(self, command: Command, *_: Any) -> dict[str, Any]:
        """Answer a command."""
        name, args = command.NAME, copy.deepcopy(command._args)
        self.sent.append((name, args))
        if not self.online:
            return {"ret": "fail", "errno": 4200, "error": "endpoint offline"}
        if name in self.rejected:
            code, msg = self.rejected[name]
            return self._ok({"code": code, "msg": msg})
        key = name[3:]
        if name.startswith("set") and key in self.settings:
            self.settings[key] |= args
            return self._ok({"code": 0, "msg": "ok"})
        if name.startswith("get"):
            if key in self.settings:
                data = copy.deepcopy(self.settings[key])
                if names := (args or {}).get("funcs"):
                    data = {name: data[name] for name in names if name in data}
                return self._ok({"code": 0, "msg": "ok", "data": data})
            return self._ok({"code": 20003, "msg": "rcp not support"})
        return self._ok({"code": 0, "msg": "ok"})

    @staticmethod
    def _ok(body: dict[str, Any]) -> dict[str, Any]:
        return {"ret": "ok", "resp": {"header": {}, "body": body}}

    def push(self, client: AsyncMock, name: str, data: dict[str, Any]) -> None:
        """Send a message on its own."""
        subscriber = client.subscribe.call_args.args[0]
        subscriber.callback(name, json.dumps({"header": {}, "body": {"data": data}}))


@pytest.fixture
async def hass(tmp_path: Path) -> AsyncGenerator[HomeAssistant]:
    """Return a running Home Assistant that finds this repository."""
    hass = HomeAssistant(str(tmp_path))
    hass.config.skip_pip = True
    hass.config.language = "it"
    loader.async_setup(hass)
    hass.config_entries = ConfigEntries(hass, {})
    await async_load_base_functionality(hass)
    # Cameras and images only need to register their pages
    hass.http = MagicMock()
    hass.config.components.add("http")
    hass.set_state(CoreState.running)
    yield hass
    await hass.async_stop(force=True)


@pytest.fixture
def robot() -> Generator[FakeRobot]:
    """Return a robot that receives all commands."""
    fake = FakeRobot()

    async def api_request(command: Command, *args: Any) -> dict[str, Any]:
        return await fake.answer(command, *args)

    with patch(
        "deebot_client.command.Command._execute_api_request",
        autospec=True,
        side_effect=api_request,
    ):
        yield fake


@pytest.fixture
def entry() -> ConfigEntry:
    """Return the config entry."""
    return ConfigEntry(
        domain="ecovacs",
        title="Robot",
        version=1,
        minor_version=2,
        source=SOURCE_USER,
        unique_id=None,
        options={},
        discovery_keys=MappingProxyType({}),
        subentries_data=None,
        data={
            "username": "user@example.com",
            "password": "not-a-password",
            "country": "IT",
            "device_id": "ABCDEFGH",
        },
    )


@pytest.fixture
async def mqtt(
    hass: HomeAssistant, robot: FakeRobot, entry: ConfigEntry
) -> AsyncGenerator[AsyncMock]:
    """Set up the integration and return its connection to the cloud."""
    client = AsyncMock()
    client.subscribe.return_value = lambda: None
    base = "custom_components.ecovacs.controller."
    devices = Devices([DeviceInfo(ROBOT, get_device_info())], [], [])
    with (
        patch(f"{base}ApiClient.get_devices", return_value=devices),
        patch(
            f"{base}Authenticator.authenticate",
            return_value=Credentials("token", "user", 0),
        ),
        patch(f"{base}MqttClient", return_value=client),
        patch(f"{base}aiohttp_client.async_get_clientsession"),
    ):
        await hass.config_entries.async_add(entry)
        for _ in range(20):
            await hass.async_block_till_done()
        yield client
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
