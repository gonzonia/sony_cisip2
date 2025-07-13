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

_LOGGER = logging.getLogger(__name__)

ZONES = ["main", "zone2", "zone3"]


SUPPORTED_FEATURES = (
    MediaPlayerEntityFeature.TURN_ON
    | MediaPlayerEntityFeature.TURN_OFF
    | MediaPlayerEntityFeature.SELECT_SOURCE
    | MediaPlayerEntityFeature.SELECT_SOUND_MODE
    | MediaPlayerEntityFeature.VOLUME_MUTE
    | MediaPlayerEntityFeature.VOLUME_SET
    | MediaPlayerEntityFeature.VOLUME_STEP
)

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
    "2ch Stereo": "2ch",
    "Analog Direct": "direct",
    "Auto Format Decode": "afd",
    "Multi-Channel Stereo": "multi",
    "Dolby Surround": "dolby",
    "DTS Neural:X": "neuralx",
}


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
        self._mute = None
        self._volume = None
        self._volumedisplay_mode = "step"  # Default to 'step' until updated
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
        self._attr_supported_features = SUPPORTED_FEATURES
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
    def device_info(self) -> dict[str, Any]:
        """Return device information about this Sony CISIP2 receiver."""
        # Use the consistent naming convention for the device name
        mac_for_id = (
            self._mac_address.replace(":", "").lower() if self._mac_address else None
        )
        sony_hwversion = self._sony_hwversion if self._sony_hwversion else None
        sony_swversion = self._sony_swversion if self._sony_swversion else "Unknown"
        sony_hwversion = MODEL_MAP.get(sony_hwversion, "STR-ZAxx00ES")
        unique_name = f"Sony Receiver {mac_for_id}"
        return {
            "identifiers": {(DOMAIN, mac_for_id)}
            if mac_for_id
            else {(DOMAIN, self._controller.host)},
            "name": unique_name,
            "manufacturer": "Sony",
            "model": sony_hwversion,
            "sw_version": sony_swversion,
            # "via_device": (DOMAIN, self._hass.data[DOMAIN]["device"].id),
        }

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
                self._source = await self._controller.get_feature(
                    f"{feature_prefix}input"
                )
                _LOGGER.debug(
                    "Retrieved source for zone %s: %s", self._zone, self._source
                )
                self._volumestep = await self._controller.get_feature(
                    f"{feature_prefix}volumestep"
                )
                self._sound_mode = await self._controller.get_feature(f"{self._source}.soundfield"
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
                    "Initial state for %s.mute' is: %s ", self._sound_mode, _sound_mode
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

            # Map the feature key to the correct attribute of the entity
            if feature_key == "power":
                self._state = "on" if value == "on" else "off"
            elif feature_key == "input":
                self._source = value
            elif feature_key == "mute":
                self._mute = value == "on"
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
        """Return the list of available input sources."""
        # Adjust source list based on zone
        if self._zone in ["zone2", "zone3"]:
            return ["MAIN SOURCE", *sorted(set(SOURCE_MAPPINGS.values()))]
        return sorted(set(SOURCE_MAPPINGS.values()))

    @property
    def sound_mode(self) -> str | Any | None:
        """Return the current sound mode."""
        if self._sound_mode is None:
            return None
        for readable, command in SOUND_MODE_MAP.items():
            if command == self._sound_mode:
                return readable
        return self._sound_mode  # If not found in the mapping, return the raw source

    @property
    def sound_mode_list(self) -> list[str]:
        """Return the list of available sound modes."""
        return sorted(set(SOUND_MODE_MAP.keys()))

    async def async_select_sound_mode(self, sound_mode) -> None:
        """Set the sound mode of the media player."""
        command_value = SOUND_MODE_MAP.get(sound_mode)
        if command_value is None:
            # Handle the error: the sound_mode is not recognized
            _LOGGER.error("Unsupported sound mode: %s", sound_mode)
            return

        # Use the command to set the sound mode
        try:
            await self._controller.set_feature("audio.soundfield", command_value)
        except Exception as e:
            _LOGGER.error("Error setting sound mode: %s", e)
            # Handle any exceptions, possibly re-throwing them or logging them as needed

    @property
    def source(self) -> str | None:
        """Return the current input source from the mapping or raw if not mapped."""
        if self._source is None:
            return None  # If source is None, return None without trying to map it
        # Check for 'source' and return 'MAIN SOURCE' if it matches
        if self._source == "source":
            return "MAIN SOURCE"

        # Use the cleaned-up mapping to convert the source command to a human-readable source name
        # Handling multiple receiver source keys mapping to a single Home Assistant source value
        for command, readable in SOURCE_MAPPINGS.items():
            if command == self._source:
                return readable
        return self._source  # If not found in the mapping, return the raw source

    async def async_select_source(self, source: str) -> None:
        """Select the input source."""
        _LOGGER.debug(
            "async_select_source called for zone %s with source: %s", self._zone, source
        )
        feature_prefix = f"{self._zone}." if self._zone != "main" else "main."
        command_value = None

        if source == "MAIN SOURCE" and self._zone in ["zone2", "zone3"]:
            command_value = await self._controller.get_feature("main.input")
            _LOGGER.debug(
                "Source 'MAIN SOURCE' selected, setting %sinput' to follow the main zone",
                feature_prefix,
            )
        else:
            for readable, command in REVERSE_SOURCE_MAPPINGS.items():
                if source == readable:
                    command_value = command
                    _LOGGER.debug(
                        "Setting source %s for %s to command value %s",
                        source,
                        self._zone,
                        command_value,
                    )
                    break

        if command_value:
            result = await self._controller.set_feature(
                f"{feature_prefix}input", command_value
            )
            _LOGGER.debug("Source set result: %s", result)
            _LOGGER.debug(
                "Command %sinput': %s' sent to receiver", feature_prefix, command_value
            )
        else:
            _LOGGER.error("Unknown source %s selected for %s zone", source, self._zone)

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
        return SUPPORTED_FEATURES

    @property
    def extra_state_attributes(self):
        return {
            "zone": self._zone,
            "sound_mode": self._sound_mode,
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
