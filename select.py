"""Select entity to control HDMI output on Sony CISIP2 receiver."""

import logging

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, config_entry, async_add_entities) -> None:
    """Set up Sony CISIP2 select entity based on a config entry."""
    controller = hass.data[DOMAIN].get("controller")
    device = hass.data[DOMAIN].get("device")
    mac_address = hass.data[DOMAIN].get("mac_address")

    # Now 'device' is mandatory for proper linking
    if not all((controller, device, mac_address)):
        _LOGGER.error("Controller, device, or MAC address not found. Cannot set up select entity.")
        return

    entities = [SonyHdmiOutputSelect(controller, mac_address, device)]
    async_add_entities(entities)


class SonyHdmiOutputSelect(SelectEntity):
    """Select entity to control HDMI output on Sony CISIP2 receiver."""

    def __init__(self, controller, mac_address: str, device):
        self._controller = controller
        self._hdmi_output = None
        self._attr_name = "HDMI Output"
        # The options available for the hdmi.out feature
        self._attr_options = ["A", "B", "AB", "Off"]
        self._attr_icon = "mdi:hdmi-port"
        # Ensure a clean, unique ID from the MAC address
        self._attr_unique_id = f"{mac_address.replace(':', '')}_hdmi_output"
        # Link this entity to the parent device
        
        _LOGGER.debug(
        "Select __init__ Device Identifier: %s, Device Name: %s",device.identifiers,device.name,
         )
        self._attr_device_info = DeviceInfo(
            identifiers=device.identifiers, # Use the identifiers from the passed device object
            name=device.name,
            manufacturer=device.manufacturer,
            model=device.model,
            sw_version=device.sw_version,
            # No need for via_device or connections here if linking to an existing device by identifiers
        )
        
    @property
    def current_option(self) -> str | None:
        """Return the currently selected option."""
        return self._hdmi_output

    async def async_added_to_hass(self) -> None:
        """Register callbacks and fetch initial state when added to Home Assistant."""
        # Register the notification handler and ensure it's removed on shutdown
        self.async_on_remove(
            self._controller.register_notification_callback(self._handle_controller_notification)
        )
        # Fetch the initial state
        await self.async_update()

    async def async_update(self) -> None:
        """Fetch the latest state from the receiver."""
        _LOGGER.debug("Fetching HDMI output state")
        try:
            # Command to get HDMI status is "hdmi.out"
            state = await self._controller.get_feature("hdmi.out")
            # Normalize the state to match the options (e.g., 'a' to 'A')
            normalized_state = state.capitalize()
            if normalized_state in self.options:
                self._hdmi_output = normalized_state
            else:
                _LOGGER.warning("Received unknown HDMI output state: %s", state)
                self._hdmi_output = None
        except Exception as e:
            _LOGGER.error("Error fetching HDMI output state: %s", e)
            self._hdmi_output = None

    async def async_select_option(self, option: str) -> None:
        """Change the selected option."""
        _LOGGER.debug("Setting HDMI output to: %s", option)
        try:
            # The receiver expects lowercase commands
            await self._controller.set_feature("hdmi.out", option.lower())
            # Update the state in Home Assistant immediately for a responsive UI
            self._hdmi_output = option
            self.async_write_ha_state()
        except Exception as e:
            _LOGGER.error("Error setting HDMI output: %s", e)

    async def _handle_controller_notification(self, message: dict) -> None:
        """Handle real-time updates from the receiver."""
        feature = message.get("feature")
        value = message.get("value")

        if feature == "hdmi.out":
            _LOGGER.debug("Received HDMI output notification: %s", value)
            # Normalize the value received from the notification
            normalized_value = value.capitalize()
            if normalized_value in self.options:
                self._hdmi_output = normalized_value
                # Update the state in the frontend
                self.async_write_ha_state()
            else:
                _LOGGER.warning("Received unknown HDMI output notification: %s", value)
