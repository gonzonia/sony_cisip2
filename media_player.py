"""Media player platform for Sony CISIP2 component."""

import logging
from typing import Any

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.util.unit_conversion import VolumeConverter as volume_util
from .const import DOMAIN
from .python_sonycisip2.variables import variables_dict

_LOGGER = logging.getLogger(__name__)

ZONES = ["main", "zone2", "zone3"]


# Define the base supported features that all zones might have
BASE_SUPPORTED_FEATURES = (
    MediaPlayerEntityFeature.TURN_ON
    | MediaPlayerEntityFeature.TURN_OFF
    | MediaPlayerEntityFeature.SELECT_SOURCE
    | MediaPlayerEntityFeature.VOLUME_MUTE
    | MediaPlayerEntityFeature.VOLUME_SET
    | MediaPlayerEntityFeature.VOLUME_STEP
)

# Features specifically for the main zone (including sound mode)
MAIN_ZONE_SUPPORTED_FEATURES = BASE_SUPPORTED_FEATURES | MediaPlayerEntityFeature.SELECT_SOUND_MODE


class SonyCISIP2MediaPlayer(MediaPlayerEntity):
    """Sony CIS-IP2 Media Player Entity."""
    def __init__(self, hass, controller, mac_address: str, zone: str, hw_version: str, sw_version: str, device) -> None:
        """Initialize the SonyCISIP2MediaPlayer."""
        self._hass = hass
        self._controller = controller
        self._zone = zone
        self._mac_address = mac_address
        self._sony_hwversion = hw_version
        self._sony_swversion = sw_version
        self._state = None
        self._volume_level = None
        self._is_volume_muted = False
        self._source = None
        self._sound_mode = None
        self._mute = None
        self._volume = None
        self._volumedisplay_mode = "step"
        self._hdmi_out = None
        
        # This will hold the mapping of raw source value to its friendly name (default or custom)
        self._source_name_mapping = {}

    
         # Add more robust logging to see what's being passed
        _LOGGER.debug(
            "Setting Entity Name to: '%s - %s'", device.model, zone.capitalize()
        )
        self._attr_name = f"{device.model} - {zone.capitalize()}"
        self._attr_unique_id = f"{mac_address.replace(':', '')}_{zone}"
        
        # Conditional supported features based on zone
        if self._zone == "main":
            self._attr_supported_features = MAIN_ZONE_SUPPORTED_FEATURES
        else:
            self._attr_supported_features = BASE_SUPPORTED_FEATURES
            
        self._attr_device_class = MediaPlayerDeviceClass.RECEIVER
        
       # Add more robust logging to see what's being passed
        _LOGGER.debug(
            "Media Player __init__ - Zone: %s, Entity Name (self._attr_name): '%s', "
            "DeviceInfo Name (device.name): '%s', DeviceInfo Model (device.model): '%s'",
            self._zone, self._attr_name, device.name, device.model
        )
        
        self._attr_device_info = DeviceInfo(
            identifiers=device.identifiers,
            name=device.name,
            manufacturer=device.manufacturer,
            model=device.model,
            sw_version=device.sw_version,
        )
                
        self.logger = logging.getLogger(__name__)

    @property
    def icon(self) -> str:
        """Return the icon to use in the frontend."""
        if self._state == "on":
            return "mdi:audio-video"
        else:
            return "mdi:audio-video-off"

    @property
    def device_class(self) -> MediaPlayerDeviceClass:
        """Return the device class of the media player."""
        return MediaPlayerDeviceClass.RECEIVER
    
    @property
    def unique_id(self) -> str:
        """Return a unique ID for the media player."""
        mac_for_id = (
            self._mac_address.replace(":", "").lower() if self._mac_address else None
        )
        return f"sony_cisip2_{mac_for_id}_{self._zone}"

    async def async_added_to_hass(self) -> None:
        """Register callbacks and fetch initial state and custom names."""
        _LOGGER.debug(
            "Setting up %s zone media player: Registering callback and retrieving initial state",
            self._zone,
        )
        try:
            self._controller.register_notification_callback(self.handle_notification)
            _LOGGER.debug(
                "Registering notification callback for '%s' with id %s",
                self._zone,
                id(self.handle_notification),
            )
            await self.retrieve_initial_states()
            # Fetch custom source names from the receiver
            await self.async_update_source_names()
            self.async_write_ha_state() # Update state after fetching names
        except Exception as e:
            _LOGGER.error("Error in async_added_to_hass for zone %s: %s", self._zone, e)

    async def retrieve_initial_states(self):
        """Retrieve initial states for power, volume, source, and mute."""
        _LOGGER.debug("Retrieving initial states for %s zone", self._zone)
        feature_prefix = f"{self._zone}." if self._zone != "main" else "main."
        try:
            power_state = await self._controller.get_feature(f"{feature_prefix}power")
            _LOGGER.debug(
                "Initial retrieved power state for %s is: %s", self._zone, power_state
            )
            if power_state == "on":
                self._state = "on"
            else:
                self._state = "off"
            
            self._source = await self._controller.get_feature(f"{feature_prefix}input")
            volumestep = await self._controller.get_feature(f"{feature_prefix}volumestep")
            mute_state = await self._controller.get_feature(f"{feature_prefix}mute")
            self._mute = mute_state == "on"

            if isinstance(volumestep, (int, float)):
                self._volume = volumestep / 100
            else:
                self._volume = None

            if self._zone == "main":
                self._sound_mode = await self._controller.get_feature("audio.soundfield")
                self._hdmi_out = await self._controller.get_feature("hdmi.out")
            
        except Exception as e:
            _LOGGER.error(
                "Error retrieving initial states for '%s' zone: %s", self._zone, e
            )

    async def async_update_source_names(self) -> None:
        """Fetch custom input names from receiver and update the source mapping."""
        _LOGGER.debug("Fetching custom source names for zone %s", self._zone)
        variable_key = f"{self._zone}.input" if self._zone != "main" else "main.input"
        source_options = variables_dict.get(variable_key, {}).get("options", [])
        
        new_mapping = {}
        for option in source_options:
            raw_value = option.get("value")
            default_name = option.get("name")
            
            if not raw_value or not default_name:
                continue

            try:
                # Fetch the custom name for the source from the receiver
                custom_name = await self._controller.get_feature(f"{raw_value}.inputname")
                
                # Use custom name if it's valid and not an error/default response
                if custom_name and custom_name.lower() != raw_value.lower() and custom_name != "ERR":
                    _LOGGER.debug("Using custom source name for '%s': '%s'", raw_value, custom_name)
                    new_mapping[raw_value] = custom_name
                else:
                    new_mapping[raw_value] = default_name
            except Exception as e:
                _LOGGER.warning(
                    "Error fetching input name for '%s'. Falling back to default. Error: %s",
                    raw_value, e
                )
                new_mapping[raw_value] = default_name
        
        self._source_name_mapping = new_mapping
        _LOGGER.debug("Updated source name mapping for zone %s: %s", self._zone, self._source_name_mapping)

    async def handle_notification(self, message):
        """Handle notifications from the Sony receiver."""
        feature = message.get("feature")
        value = message.get("value")
        zone_prefix = f"{self._zone}." if self._zone != "main" else "main."
        
        if feature.startswith(zone_prefix) or (self._zone == "main" and not '.' in feature):
            feature_key = feature.replace(zone_prefix, "")
            
            update = False
            if feature_key == "power":
                self._state = "on" if value == "on" else "off"
                update = True
            elif feature_key == "input":
                self._source = value
                update = True
            elif feature_key == "mute":
                self._mute = value == "on"
                update = True
            elif feature == "audio.soundfield":
                self._sound_mode = value
                update = True
            elif feature_key == "volumestep":
                self._volume = int(value) / 100
                update = True
            
            if update:
                self.async_write_ha_state()

    async def async_turn_on(self) -> None:
        """Turn On."""
        feature_prefix = f"{self._zone}." if self._zone != "main" else "main."
        self._attr_icon = "mdi:audio-video"
        await self._controller.set_feature(f"{feature_prefix}power", "on")
        
    async def async_turn_off(self) -> None:
        """Turn Off."""
        feature_prefix = f"{self._zone}." if self._zone != "main" else "main."
        self._attr_icon = "mdi:audio-video-off"
        await self._controller.set_feature(f"{feature_prefix}power", "off")
        
    async def async_mute_volume(self, mute: bool) -> None:
        """Mute."""
        feature_prefix = f"{self._zone}." if self._zone != "main" else "main."
        await self._controller.set_feature(f"{feature_prefix}mute", "on" if mute else "off")

    async def async_set_volume_level(self, volume: float) -> None:
        """Set Volume."""
        feature_prefix = f"{self._zone}." if self._zone != "main" else "main."
        step_volume = int(volume * 100)
        await self._controller.set_feature(f"{feature_prefix}volumestep", step_volume)

    async def async_volume_up(self) -> None:
        """Volume Up."""
        feature_prefix = f"{self._zone}." if self._zone != "main" else "main."
        await self._controller.set_feature(f"{feature_prefix}volume+", "pulse")

    async def async_volume_down(self) -> None:
        """Volume Down."""
        feature_prefix = f"{self._zone}." if self._zone != "main" else "main."
        await self._controller.set_feature(f"{feature_prefix}volume-", "pulse")

    @property
    def state(self) -> str | None:
        """Return the current state."""
        return self._state

    @property
    def source_list(self) -> list[str]:
        """Return the list of available input sources, including custom names."""
        if not self._source_name_mapping:
            # Fallback in case mapping isn't populated yet
            variable_key = f"{self._zone}.input" if self._zone != "main" else "main.input"
            return [opt["name"] for opt in variables_dict.get(variable_key, {}).get("options", [])]
        
        return list(self._source_name_mapping.values())

    @property
    def source(self) -> str | None:
        """Return the current source in its friendly name format."""
        if not self._source:
            return None
        # Get the friendly name from our mapping, falling back to the raw value if not found
        _LOGGER.debug(
            "Retrieving source %s",
            self._source
        )
        return self._source_name_mapping.get(self._source, self._source)

    async def async_select_source(self, source: str) -> None:
        """Set the input source using its friendly name."""
        _LOGGER.debug("async_select_source called for zone %s with source: %s", self._zone, source)

        command_value = None
        # Find the raw command value from the friendly name in our mapping
        for raw_val, friendly_name in self._source_name_mapping.items():
            if friendly_name == source:
                command_value = raw_val
                break

        if not command_value:
            _LOGGER.error("Unknown source '%s' selected for zone %s", source, self._zone)
            return

        feature_prefix = f"{self._zone}." if self._zone != "main" else "main."
        try:
            await self._controller.set_feature(f"{feature_prefix}input", command_value)
        except Exception as e:
            _LOGGER.error("Failed to set source for %s zone: %s", self._zone, e)

    @property
    def sound_mode_list(self) -> list[str]:
        """Return the list of supported sound modes."""
        raw_modes = variables_dict.get("audio.soundfield", {}).get("options", [])
        return sorted([mode["name"] for mode in raw_modes if "name" in mode])

    @property
    def sound_mode(self) -> str | None:
        """Return the currently active sound mode."""
        if not self._sound_mode:
            return None
        
        
        # Find the friendly name for the raw sound_mode value
        raw_options = variables_dict.get("audio.soundfield", {}).get("options", [])
        for option in raw_options:
            if option.get("value") == self._sound_mode:
                return option.get("name")
        _LOGGER.warning("No friendly name found for raw sound mode '%s'", self._sound_mode)
        return self._sound_mode # Fallback to raw value

    async def async_select_sound_mode(self, sound_mode: str) -> None:
        """Set the sound mode of the media player."""
        raw_modes = variables_dict.get("audio.soundfield", {}).get("options", [])
        selected = next((opt for opt in raw_modes if opt["name"] == sound_mode), None)

        if not selected:
            _LOGGER.error("Unsupported sound mode selected: %s", sound_mode)
            return

        command_value = selected["value"]
        try:
            await self._controller.set_feature("audio.soundfield", command_value)
        except Exception as e:
            _LOGGER.error("Error setting sound mode '%s': %s", sound_mode, e)

    @property
    def is_volume_muted(self) -> bool | None:
        """Return if volume is muted."""
        return self._mute

    @property
    def volume_level(self) -> float | None:
        """Return volume level."""
        return self._volume

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attrs = {"zone": self._zone}
        if self._zone == "main":
            attrs["hdmi_out"] = self._hdmi_out
        return attrs


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities) -> None:
    """Set up Sony CISIP2 media player based on a config entry."""
    controller = hass.data[DOMAIN]["controller"]
    mac_address = hass.data[DOMAIN]["mac_address"]
    sony_hwversion = hass.data[DOMAIN]["sony_hwversion"]
    sony_swversion = hass.data[DOMAIN]["sony_swversion"]
    device = hass.data[DOMAIN]["device"]
 
    
    # Retrieve user-defined names from the config entry, with sensible defaults.
    #zone_names = {
    #    zone: entry.data.get(f"name_{zone}", f"{model} - {zone.capitalize()}")
    #    for zone in ZONES
    #}

    entities = []
    for zone in ZONES:
        player = SonyCISIP2MediaPlayer(
            hass,
            controller,
            mac_address,
            zone,
            sony_hwversion,
            sony_swversion,
            device
        )
        
        entities.append(player)
      
    async_add_entities(entities)
