"""Select entity to control HDMI output on Sony CISIP2 receiver."""

import logging

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


class SonyHdmiOutputSelect(SelectEntity):
    """Select entity to control HDMI output on Sony CISIP2 receiver."""

    def __init__(self, hass: HomeAssistant, controller):
        self._hass = hass
        self._controller = controller
        self._hdmi_output = None
        # Using _attr_ for newer Home Assistant versions for properties
        self._attr_name = "Sony Receiver HDMI Output"
        self._attr_options = ["A", "B", "AB", "OFF"]
        
        # Construct a unique ID for the entity.
        # It's good practice to base this on the device's unique identifier (e.g., MAC address).
        # We assume mac_address is stored in hass.data[DOMAIN]
        mac_address_for_id = self._hass.data[DOMAIN]["mac_address"].replace(":", "").lower()
        self._attr_unique_id = f"{DOMAIN}_{mac_address_for_id}_hdmi_output_select"

    @property
    def device_info(self):
        """Return device information for the associated device."""
        # This links the select entity to the main device created in __init__.py
        device = self._hass.data[DOMAIN].get("device")
        if device:
            return {
                "identifiers": device.identifiers,
                "name": device.name,
                "manufacturer": device.manufacturer,
                "model": device.model,
                "sw_version": device.sw_version,
            }
        return None # This should ideally not happen if __init__.py setup proceeds correctly

    async def async_added_to_hass(self):
        """Register callbacks for state updates and get initial states."""
        # Register a callback for notifications specific to this entity
        self._controller.register_notification_callback(self._handle_controller_notification)
        await self.async_update()

    async def _handle_controller_notification(self, message):
        """Handle notifications from the Sony receiver for this select entity."""
        feature = message.get("feature")
        value = message.get("value")

        if feature == "hdmi.out":
            self._hdmi_output = value
            self.async_write_ha_state()
            _LOGGER.debug("HDMI output updated by notification: %s", self._hdmi_output)
            
    async def async_update(self) -> None:
        """Fetch current HDMI output from the receiver."""
        try:
            self._hdmi_output = await self._controller.get_feature("hdmi.out")
            _LOGGER.debug("HDMI output updated: %s", self._hdmi_output)
        except Exception as e:
            _LOGGER.error("Error fetching HDMI output: %s", e)

    async def async_select_option(self, option: str) -> None:
        """Set the HDMI output on the receiver."""
        if option not in self._attr_options: # Use _attr_options here
            _LOGGER.error("Invalid HDMI output option: %s", option)
            return
        try:
            await self._controller.set_feature("hdmi.out", option)
            self._hdmi_output = option
            self.async_write_ha_state()
            _LOGGER.debug("HDMI output set to: %s", option)
        except Exception as e:
            _LOGGER.error("Failed to set HDMI output: %s", e)
            
async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up Sony CISIP2 select entity based on a config entry."""
    controller = hass.data[DOMAIN]["controller"]

    # Create the HDMI Output Select entity and add it
    hdmi_select_entity = SonyHdmiOutputSelect(hass, controller)
    async_add_entities([hdmi_select_entity])
