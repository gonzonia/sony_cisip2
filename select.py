"""Select entity to control HDMI output on Sony CISIP2 receiver."""

import logging

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


class SonyHdmiOutputSelect(SelectEntity):
    """Select entity to control HDMI output on Sony CISIP2 receiver."""

    def __init__(self, hass: HomeAssistant, controller):
        self._hass = hass
        self._controller = controller
        self._hdmi_output = None
        self._name = "Sony Receiver HDMI Output"
        self._options = ["A", "B", "AB", "OFF"]

    @property
    def name(self) -> str:
        return self._name

    @property
    def current_option(self) -> str | None:
        return self._hdmi_output

    @property
    def options(self) -> list[str]:
        return self._options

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
        if option not in self._options:
            _LOGGER.error("Invalid HDMI output option: %s", option)
            return
        try:
            await self._controller.set_feature("hdmi.out", option)
            self._hdmi_output = option
            self.async_write_ha_state()
            _LOGGER.debug("HDMI output set to: %s", option)
        except Exception as e:
            _LOGGER.error("Failed to set HDMI output: %s", e)
            
async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities) -> None:
    """Set up Sony CISIP2 select entity based on a config entry."""
    controller = hass.data[DOMAIN]["controller"]
    async_add_entities([SonyHdmiOutputSelect(hass, controller)])
