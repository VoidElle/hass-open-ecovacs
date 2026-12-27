"""Ecovacs services."""

from enum import StrEnum

import voluptuous as vol

from homeassistant.components.vacuum import DOMAIN as VACUUM_DOMAIN
from homeassistant.core import HomeAssistant, SupportsResponse, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import service

from .const import DOMAIN


class EcovacsService(StrEnum):
    """Store keys for Ecovacs services."""

    RAW_GET_POSITIONS = "raw_get_positions"
    CLEAN_ZONE = "clean_zone"
    GO_TO_POINT = "go_to_point"
    SET_ROOM_SEQUENCE = "set_room_sequence"


_COORDINATE = vol.All(
    vol.Coerce(float), vol.Range(-1_000_000, 1_000_000), vol.Coerce(int)
)
# x1, y1, x2, y2 in map coordinates
_ZONE = vol.ExactSequence([_COORDINATE] * 4)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Set up services."""

    # Vacuum Services
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        EcovacsService.RAW_GET_POSITIONS,
        entity_domain=VACUUM_DOMAIN,
        schema=None,
        func="async_raw_get_positions",
        supports_response=SupportsResponse.ONLY,
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        EcovacsService.CLEAN_ZONE,
        entity_domain=VACUUM_DOMAIN,
        schema={vol.Required("zones"): vol.All(cv.ensure_list, vol.Length(1), [_ZONE])},
        func="async_clean_zone",
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        EcovacsService.GO_TO_POINT,
        entity_domain=VACUUM_DOMAIN,
        schema={vol.Required("x"): _COORDINATE, vol.Required("y"): _COORDINATE},
        func="async_go_to_point",
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        EcovacsService.SET_ROOM_SEQUENCE,
        entity_domain=VACUUM_DOMAIN,
        # No ensure_list: an empty value must not reset the saved sequence
        schema={vol.Required("rooms"): [cv.positive_int]},
        func="async_set_room_sequence",
    )
