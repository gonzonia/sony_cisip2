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


# Source mappings that handle multiple receiver source keys
SOURCE_MAPPINGS = {
    "dvd": "BD/DVD",
    "sat": "SAT/CATV",
    "stb": "STB",
    "fm": "FM",
    "catv": "SAT/CATV",  # Kept because it should map to 'SAT/CATV' as well
    "aux": "AUX",
    "tv": "TV",
    "game": "GAME",
    "video": "VIDEO",
    "sacd": "CD/SACD",
    "am": "AM",
    "tuner": "TUNER",
    "bd": "BD/DVD",
    "cd": "CD/SACD",  # Kept because it should map to 'CD/SACD' as well
}

# Reverse mapping for setting the source
REVERSE_SOURCE_MAPPINGS = {
    "BD/DVD": "bd",  # Preferred command string
    "SAT/CATV": "sat",  # Preferred command string
    "STB": "stb",
    "FM": "fm",
    "AUX": "aux",
    "TV": "tv",
    "GAME": "game",
    "VIDEO": "video",
    "CD/SACD": "cd",  # Preferred command string
    "AM": "am",
    "TUNER": "tuner",
}

MODEL_MAP = {
    "Z10": "STR-ZA1000ES",
    "Z11": "STR-ZA1100ES",
    "Z21": "STR-ZA2100ES",
    "Z31": "STR-ZA3100ES",
}

SOUND_MODE_MAP = {
    "2Ch Stereo": "2ch",
    "Analog Direct": "direct",
    "A.F.D. Auto": "afd",
    "Multi Stereo": "multi",
    "HD-D.C.S.": "hddcs",
    "Pro Logic II Movie": "pl2",
    "Pro Logic II Movie - Alternate": "pl2_movie",
    "Pro Logic IIx Movie": "pl2x",
    "Pro Logic IIx Movie - Alternate": "pl2x_movie",
    "Neo6 Cinema": "neo6",
    "Neo6 Cinema - Alternate": "neo6_movie",
    "Pro Logic II Music": "pl2_music",
    "Pro Logic IIx Music": "pl2x_music",
    "Neo6 Music": "neo6_music",
    "Jazz Club": "jazz",
    "Live Concert": "live",
    "Live Concert - Alternate": "concert",
    "Stadium": "stadium",
    "Sports": "sports",
    "Hall A": "hall_a",
    "Hall B": "hall_b",
    "Hall C": "hall_c",
    "Headphone 2-Channel": "headphone_2ch",
    "Headphone Direct": "headphone_direct",
    "Portable Audio": "portable_audio",
    "Audio Enhancer": "audio_enhancer",
    "Dolby Surround": "dolby_surround",
    "Neural X": "neural_x",
    "Front Surround": "front_surround",
    "No Soundfield Preset": "none",
}

REVERSE_SOUND_MODE_MAP = {v: k for k, v in SOUND_MODE_MAP.items()}


class SonyCISIP2MediaPlayer(MediaPlayerEntity):
    """Sony CIS-IP2 Media Player Entity."""

    def __init__(self, hass, controller, mac_address: str, zone: str, hw_version: str, sw_version: str, device) -> None:
        """Initialize the SonyCISIP2MediaPlayer."""
        self._hass = hass
        self._controller = controller
        self._zone = zone  # Add a zone attribute
        self._mac_address = mac_address
        self._sony_hwversion = hw_version
        self._sony_swversion = sw_version
        self._state = None
        self._volume_level = None
        self._is_volume_muted = False
        self._source = None
        self._source_list = []
        self._sound_mode = None
        self._sound_modes = []
        self._mute = None
        self._volume = None
        self._volumedisplay_mode = "step"  # Default to 'step' until updated
        self._hdmi_out = None
        self._attr_icon = "mdi:audio-video"
        self._attr_name = f"Sony Receiver {zone.capitalize()}"
        self._attr_unique_id = f"{mac_address.replace(':', '')}_{zone}"
        
        # Conditional supported features based on zone
        if self._zone == "main":
            self._attr_supported_features = MAIN_ZONE_SUPPORTED_FEATURES
        else:
            self._attr_supported_features = BASE_SUPPORTED_FEATURES
            
        self._attr_device_class = MediaPlayerDeviceClass.RECEIVER
        
        _LOGGER.debug(
        "Media Player __init__ Device Identifier: %s, Device Name: %s",device.identifiers,device.name,
         )
        
         # Link this entity to the main device created in __init__.py
        self._attr_device_info = DeviceInfo(
            identifiers=device.identifiers, # Use the identifiers from the passed device object
            name=device.name,
            manufacturer=device.manufacturer,
            model=device.model,
            sw_version=device.sw_version,
        )
              
        # Initialize logger
        self.logger = logging.getLogger(__name__)
        
      

    # Properties to set default name and entity_id from mac address
    @property
    def name(self) -> str:
        """Return the name of the media player with a unique identifier."""
        mac_for_name = (
            self._mac_address.replace(":", "").lower() if self._mac_address else None
        )
        return f"Sony Receiver {mac_for_name}-{self._zone}"

    @property
    def icon(self) -> str:
        """Return the icon to use in the frontend."""
        return "mdi:audio-video"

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
        """Register callbacks for state updates and get initial states."""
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
        except Exception as e:
            _LOGGER.error("Error in async_added_to_hass: %s", e)

    async def retrieve_initial_states(self):
        """Retrieve initial states for power, volume, source, and mute."""
        _LOGGER.debug("Retrieving initial states for %s zone", self._zone)
        feature_prefix = f"{self._zone}." if self._zone != "main" else "main."
        try:
            power_state = await self._controller.get_feature(f"{feature_prefix}power")
            _LOGGER.debug(
                "Initial retrieved state for %s is: %s", self._zone, power_state
            )
            if power_state == "on":
                self._state = "on"
                self._source = await self._controller.get_feature(f"{feature_prefix}input")
                _LOGGER.debug(
                    "Retrieved source for zone %s: %s", self._zone, self._source
                )
                self._volumestep = await self._controller.get_feature(
                    f"{feature_prefix}volumestep"
                )
                
                if self._zone == "main":
                    self._sound_mode = await self._controller.get_feature("audio.soundfield")
                    _LOGGER.debug(
                        "Initial sound_mode is: %s", self._sound_mode
                        )
                        
                mute_state = await self._controller.get_feature(f"{feature_prefix}mute")

                # Update rest of the states based on retrieved values.
                self._mute = mute_state == "on"
                if isinstance(self._volumestep, (int, float)):
                    self._volume = self._volumestep / 100
                else:
                    self._volume = None

                self._hdmi_out = await self._controller.get_feature("hdmi.out")

                # Log all the retrieved initial states for the zone.
                _LOGGER.debug(
                    "Initial state for %s.input is: %s", self._zone, self._source
                )

                _LOGGER.debug("Initial state for hdmi.out is: %s", self._hdmi_out)

                _LOGGER.debug(
                    "Initial state for %s.mute' is: %s ", self._zone, mute_state
                )
              
                _LOGGER.debug(
                    "Initial state for %s.volumestep' is: %s",
                    self._zone,
                    self._volumestep,
                )
            elif power_state == "off":
                # Zone is off, set the power state and log it.
                self._state = "off"
                _LOGGER.debug("Zone %s is off, setting power state to off", self._zone)
            else:
                _LOGGER.error(
                    "Unexpected power state value %s for %s zone",
                    power_state,
                    self._zone,
                )

            # Update HA state after initial state retrieval.
            _LOGGER.debug("Saving State for %s", self._zone)
            self.async_write_ha_state()
        except Exception as e:
            _LOGGER.error(
                "Error retrieving initial states for %s' zone: %s", self._zone, e
            )

    async def handle_notification(self, message):
        """Handle notifications from the Sony receiver."""
        feature = message.get("feature")
        value = message.get("value")
        zone_prefix = f"{self._zone}." if self._zone != "main" else "main."
        
        _LOGGER.debug(
            "Processing notification for %s with feature %s: %s",
            self._zone,
            feature,
            value,
        )

        # Check if the feature starts with the zone prefix.
        if feature.startswith(zone_prefix):
            feature_key = feature.replace(zone_prefix, "")
            _LOGGER.debug("Mapping &s in %s zone to: %s", feature_key, self._zone, value)
            # Map the feature key to the correct attribute of the entity
            if feature_key == "power":
                self._state = "on" if value == "on" else "off"
            elif feature_key == "input":
                self._source = value
            elif feature_key == "mute":
                self._mute = value == "on"
            elif feature == "audio.soundfield":
                self._sound_mode = value
            elif feature_key == "volumestep":
                self._volume = int(value) / 100  # Convert to percentage
            # After processing, update the state in Home Assistant.
            self.async_write_ha_state()
            _LOGGER.debug("Updated %s zone state to: %s", self._zone, self._state)

        else:
            # Log ignored notifications not for this zone
            _LOGGER.debug(
                "Ignoring notification for %s, not for zone %s", feature, self._zone
            )

    async def async_turn_on(self) -> None:
        """Turn On."""
        feature_prefix = f"{self._zone}." if self._zone != "main" else "main."
        await self._controller.set_feature(f"{feature_prefix}power", "on")

    async def async_turn_off(self) -> None:
        """Turn Off."""
        feature_prefix = f"{self._zone}." if self._zone != "main" else "main."
        await self._controller.set_feature(f"{feature_prefix}power", "off")

    async def async_mute_volume(self, mute: bool) -> None:
        """Mute."""
        feature_prefix = f"{self._zone}." if self._zone != "main" else "main."
        await self._controller.set_feature(
            f"{feature_prefix}mute", "on" if mute else "off"
        )

    async def async_set_volume_level(self, volume: float) -> None:
        """Set Volume."""
        feature_prefix = f"{self._zone}." if self._zone != "main" else "main."
        if self._volumedisplay_mode == "db":
            db_volume = volume_util.percentage_to_db(volume, -92.0, 23.0)
            await self._controller.set_feature(f"{feature_prefix}volumedb", db_volume)
        elif self._volumedisplay_mode == "step":
            step_volume = int(volume * 100)
            await self._controller.set_feature(
                f"{feature_prefix}volumestep", step_volume
            )

    async def async_volume_up(self) -> None:
        """Volume Up."""
        feature_prefix = f"{self._zone}." if self._zone != "main" else "main."
        await self._controller.set_feature(f"{feature_prefix}volume+", "pulse")

    async def async_volume_down(self) -> None:
        """Volume Up."""
        feature_prefix = f"{self._zone}." if self._zone != "main" else "main."
        await self._controller.set_feature(f"{feature_prefix}volume-", "pulse")

    @property
    def state(self) -> None:
        """Return the current state."""
        return self._state

    @property
    def source_list(self) -> list[str]:
        """Return the list of available input sources for the current zone."""
        try:
            variable_key = f"{self._zone}.input" if self._zone != "main" else "main.input"
            raw_options = variables_dict.get(variable_key, {}).get("options", [])
            #_LOGGER.debug("Zone %s source list - raw_options: %s", self._zone, raw_options)
            return [opt["name"] for opt in raw_options]
        except Exception as e:
            _LOGGER.error("Error building source list for %s: %s", self._zone, e)
            return []

    @property
    def sound_mode(self) -> str | None:
        """Return the currently active sound mode."""
        if not self._sound_mode:
            _LOGGER.debug("Sound mode not set for zone %s. Current value: %s", self._zone, self._sound_mode)
            return None

        # Access the options directly from the variables_dict for 'audio.soundfield'
        # This ensures we are always looking up against the defined options
        raw_options = variables_dict.get("audio.soundfield", {}).get("options", [])

        # Iterate through the defined options to find a match for the raw sound mode value
        for option in raw_options:
            if option.get("value") == self._sound_mode:
                _LOGGER.debug(
                    "Found matching sound mode: raw='%s', friendly='%s' for zone: %s",
                    self._sound_mode,
                    option.get("name"),
                    self._zone
                )
                return option.get("name")
        
        # If no direct match is found in variables_dict, try to map from SOUND_MODE_MAP
        # This acts as a secondary fallback if the direct lookup fails,
        # useful if _sound_mode comes in a different format than variables_dict expects
        if self._sound_mode in REVERSE_SOUND_MODE_MAP:
            friendly_name = REVERSE_SOUND_MODE_MAP[self._sound_mode]
            _LOGGER.debug(
                "Mapped sound mode from REVERSE_SOUND_MODE_MAP: raw='%s', friendly='%s' for zone: %s",
                self._sound_mode,
                friendly_name,
                self._zone
            )
            return friendly_name

        # If no mapping is found through either method, log a warning and return None
        _LOGGER.warning(
            "No friendly name found for raw sound mode '%s' for zone %s. "
            "This might indicate an unmapped sound mode in 'variables_dict' or 'SOUND_MODE_MAP', "
            "or an unexpected value from the receiver.",
            self._sound_mode,
            self._zone
        )
        return "none" # Explicitly return None if no match is found
            
    @property
    def sound_mode_list(self) -> list[str]:
        """Return the list of supported sound modes."""
        try:
            raw_modes = variables_dict.get("audio.soundfield", {}).get("options", [])
            #_LOGGER.debug("Zone %s sound mode list - raw_modes: %s", self._zone, raw_modes)
            return sorted([mode["name"] for mode in raw_modes if "name" in mode])
        except Exception as e:
            _LOGGER.error("Error in setting up sound mode list: %s", e)
            return []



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
            _LOGGER.debug("Set sound mode to %s (command: %s)", sound_mode, command_value)
        except Exception as e:
            _LOGGER.error("Error setting sound mode '%s': %s", sound_mode, e)

    @property
    def source(self) -> str | None:
        """Return the current source in friendly name format."""
        if not self._source:
            return None
        variable_key = f"{self._zone}.input" if self._zone != "main" else "main.input"
        raw_options = variables_dict.get(variable_key, {}).get("options", [])
        for option in raw_options:
            if option.get("value") == self._source:
                return option.get("name")
        return self._source  # fallback

    async def async_select_source(self, source: str) -> None:
        """Set the input source."""
        _LOGGER.debug("async_select_source called for zone %s with source: %s", self._zone, source)

        variable_key = f"{self._zone}.input" if self._zone != "main" else "main.input"
        raw_options = variables_dict.get(variable_key, {}).get("options", [])

        # Look up command value based on selected friendly name
        selected = next((opt for opt in raw_options if opt["name"] == source), None)
        if not selected:
            _LOGGER.error("Unknown source '%s' selected for zone %s", source, self._zone)
            return

        command_value = selected["value"]
        feature_prefix = f"{self._zone}." if self._zone != "main" else "main."

        try:
            result = await self._controller.set_feature(f"{feature_prefix}input", command_value)
            _LOGGER.debug("Set source to %s for %s zone. Result: %s", command_value, self._zone, result)
        except Exception as e:
            _LOGGER.error("Failed to set source for %s zone: %s", self._zone, e)

    @property
    def is_volume_muted(self) -> bool | None:
        """Return if volume is muted."""
        return self._mute

    @property
    def volume_level(self) -> float | None:
        """Return volume level."""
        return self._volume

    @property
    def supported_features(self):
         # This property is now dynamic based on the zone set in __init__
        return self._attr_supported_features
        
    @property
    def extra_state_attributes(self):
        return {
            "zone": self._zone,
            "sound_mode": self.sound_mode,
            "input": self._source,
            "volume": self._volume,
            "mute": self._mute,
            "hdmi_out": self._hdmi_out,
        }

'''async def async_setup_platform(
    hass: HomeAssistant, config, async_add_entities, discovery_info=None
) -> None:
    """Set up the Sony CISIP2 media player platform."""
    if discovery_info is None:
        return  # Discovery info is missing, so we can't proceed

    zone = discovery_info.get("zone", "main")

    controller = hass.data[DOMAIN]["controller"]
    mac_address = hass.data[DOMAIN]["mac_address"]  # Use the MAC address from hass.data
    sony_hwversion = hass.data[DOMAIN]["sony_hwversion"]
    sony_swversion = hass.data[DOMAIN]["sony_swversion"]
    entities = []
    for zone in ZONES:
        player = SonyCISIP2MediaPlayer(
            hass, controller, mac_address, zone, sony_hwversion, sony_swversion
        )
        entities.append(player)

    async_add_entities(entities)'''


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities) -> None:
    """Set up Sony CISIP2 media player based on a config entry."""

    controller = hass.data[DOMAIN]["controller"]
    mac_address = hass.data[DOMAIN]["mac_address"]  # Use the MAC address from hass.data
    sony_hwversion = hass.data[DOMAIN]["sony_hwversion"]
    sony_swversion = hass.data[DOMAIN]["sony_swversion"]
    device = hass.data[DOMAIN]["device"] # <-- Retrieve the device object from hass.data

    entities = []
    for zone in ZONES:
        player = SonyCISIP2MediaPlayer(
            hass, controller, mac_address, zone, sony_hwversion, sony_swversion, device
        )
        entities.append(player)

    async_add_entities(entities)
