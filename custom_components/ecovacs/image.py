"""Ecovacs image entities."""

from datetime import UTC, datetime
import logging
from typing import cast, override

from deebot_client.capabilities import CapabilityEvent, CapabilityMap
from deebot_client.device import Device
from deebot_client.events import CleanLogEntry, CleanLogEvent
from deebot_client.events.map import CachedMapInfoEvent, MapChangedEvent
from deebot_client.map import Map
import httpx2

from homeassistant.components.image import Image, ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .controller import EcovacsConfigEntry
from .entity import EcovacsEntity

_LOGGER = logging.getLogger(__name__)

# The URL comes from the cloud: only its own servers are asked
_IMAGE_DOMAINS = ("ecouser.net", "ecovacs.com")
# No SVG, which could run scripts when opened from Home Assistant
_IMAGE_TYPES = ("image/png", "image/jpeg")


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: EcovacsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add entities for passed config_entry in HA."""
    controller = config_entry.runtime_data
    entities = [
        EcovacsMap(device, caps, hass)
        for device in controller.devices
        if (caps := device.capabilities.map)
    ]

    if entities:
        async_add_entities(entities)

    for device in controller.devices:
        if log := device.capabilities.clean.log:
            _add_last_cleaning_map(hass, config_entry, async_add_entities, device, log)


def _add_last_cleaning_map(
    hass: HomeAssistant,
    config_entry: EcovacsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    device: Device,
    capability: CapabilityEvent[CleanLogEvent],
) -> None:
    """Add the entity once the cloud has a map of a cleaning."""
    added = False

    async def on_log(event: CleanLogEvent) -> None:
        nonlocal added
        if not added and _latest_map(event):
            added = True
            async_add_entities([EcovacsLastCleaningMap(device, capability, hass)])

    config_entry.async_on_unload(device.events.subscribe(capability.event, on_log))


def _latest_map(event: CleanLogEvent) -> tuple[datetime, str] | None:
    """Return time and URL of the newest usable map."""
    maps = (entry for log in event.logs if (entry := _usable_map(log)))
    return max(maps, default=None)


def _usable_map(log: CleanLogEntry) -> tuple[datetime, str] | None:
    """Return time and URL, if both can be trusted."""
    try:
        url = httpx2.URL(log.image_url)
        when = datetime.fromtimestamp(log.timestamp, UTC)
    except httpx2.InvalidURL, TypeError, ValueError, OverflowError, OSError:
        return None
    if url.scheme != "https" or not any(
        url.host == domain or url.host.endswith(f".{domain}")
        for domain in _IMAGE_DOMAINS
    ):
        if log.image_url:
            _LOGGER.debug("Ignoring a map image of host %s", url.host)
        return None
    return when, log.image_url


class EcovacsMap(
    EcovacsEntity[CapabilityMap],
    ImageEntity,
):
    """Ecovacs map."""

    _attr_content_type = "image/svg+xml"

    def __init__(
        self,
        device: Device,
        capability: CapabilityMap,
        hass: HomeAssistant,
    ) -> None:
        """Initialize entity."""
        super().__init__(device, capability, hass=hass)
        self._attr_extra_state_attributes = {}
        self._map = cast(Map, self._device.map)

    entity_description = EntityDescription(
        key="map",
        translation_key="map",
    )

    @override
    def image(self) -> bytes | None:
        """Return bytes of image or None."""
        if svg := self._map.get_svg_map():
            return svg.encode()

        return None

    @override
    async def async_added_to_hass(self) -> None:
        """Set up the event listeners now that hass is ready."""
        await super().async_added_to_hass()

        async def on_info(event: CachedMapInfoEvent) -> None:
            for map_obj in event.maps:
                if map_obj.using:
                    self._attr_extra_state_attributes["map_name"] = map_obj.name

        async def on_changed(event: MapChangedEvent) -> None:
            self._attr_image_last_updated = event.when
            self.async_write_ha_state()

        self._subscribe(self._capability.cached_info.event, on_info)
        self._subscribe(self._capability.changed.event, on_changed)

    @override
    async def async_update(self) -> None:
        """Update the entity.

        Only used by the generic entity update service.
        """
        await super().async_update()
        self._map.refresh()


class EcovacsLastCleaningMap(
    EcovacsEntity[CapabilityEvent[CleanLogEvent]],
    ImageEntity,
):
    """Map of the last cleaning, as the Ecovacs cloud drew it."""

    # A past cleaning stays visible while the robot is offline
    _always_available = True
    entity_description = EntityDescription(
        key="last_cleaning_map",
        translation_key="last_cleaning_map",
    )

    def __init__(
        self,
        device: Device,
        capability: CapabilityEvent[CleanLogEvent],
        hass: HomeAssistant,
    ) -> None:
        """Initialize entity."""
        super().__init__(device, capability, hass=hass, verify_ssl=True)

    @override
    async def async_added_to_hass(self) -> None:
        """Set up the event listeners now that hass is ready."""
        await super().async_added_to_hass()

        async def on_log(event: CleanLogEvent) -> None:
            self._set_map(event)

        self._subscribe(self._capability.event, on_log)

    @callback
    def _set_map(self, event: CleanLogEvent) -> None:
        if not (latest := _latest_map(event)):
            return
        when, url = latest
        if url == self._attr_image_url:
            return
        self._cached_image = None
        self._attr_image_url = url
        self._attr_image_last_updated = when
        self.async_write_ha_state()

    @override
    async def _async_load_image_from_url(self, url: str) -> Image | None:
        """Load the image and accept only a picture."""
        image = await super()._async_load_image_from_url(url)
        if image and image.content_type.split(";")[0].lower() in _IMAGE_TYPES:
            return image
        return None
