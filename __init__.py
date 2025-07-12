"""Sony CISIP2 integration for Home Assistant."""

import asyncio
import logging

from .python_sonycisip2 import SonyCISIP2
import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DEFAULT_PORT, DOMAIN

# Define a connection check interval (in seconds)
CONNECTION_CHECK_INTERVAL = 60
PLATFORMS = ["media_player", "select"]

MODEL_MAP = {
    "STR-AZ1000ES": "Z10",
    "STR-ZA1100ES": "Z11",
    "STR-ZA2100ES": "Z21",
    "STR-ZA3100ES": "Z31",
}

# Configuration schema for the 'configuration.yaml' entry
CONFIG_SCHEMA = vol.Schema(
    {
        DOMAIN: vol.Schema(
            {
                vol.Required("host"): cv.string,
                vol.Optional("port", default=DEFAULT_PORT): cv.port,
            }
        )
    },
    extra=vol.ALLOW_EXTRA,
)


_LOGGER = logging.getLogger(__name__)


def initialize_hass_data(hass, domain):
    """Initialize the Home Assistant data structure for Sony CISIP2 if not already initialized."""
    if domain not in hass.data:
        hass.data[domain] = {}


# In __init__.py, modify the try_connect function:

async def try_connect(controller, max_retries=3, delay=1):
    """Attempt to connect to the Sony CISIP2 receiver and retrieve initial features."""
    for i in range(max_retries):
        try:
            _LOGGER.debug("Attempting to connect to Sony CISIP2 controller.")
            # This connect method now handles cancelling previous listen_task
            await controller.connect()

            # Ensure the read_loop is running AFTER a successful connection
            # The 'listen_task' might have been cancelled by controller.connect()
            # if it was running on an old connection.
            if controller.listen_task is None or controller.listen_task.done():
                controller.listen_task = controller.loop.create_task(controller._read_loop())
                _LOGGER.info("Started listening for incoming messages task (after connect).")
            else:
                _LOGGER.debug("Listener task already running and healthy.")

            # Request initial features
            mac_address = await asyncio.wait_for(
                controller.get_feature("network.macaddress"), timeout=10.0
            )
            sony_hwversion = await asyncio.wait_for(
                controller.get_feature("system.modeltype"), timeout=10.0
            )
            sony_swversion = await asyncio.wait_for(
                controller.get_feature("system.version"), timeout=10.0
            )
        
            controller.mac_address = mac_address
            controller.sony_hwversion = MODEL_MAP.get(sony_hwversion, "STR-ZAxx00ES")
            controller.sony_swversion = sony_swversion

            _LOGGER.debug("Connection successful. MAC: %s", mac_address)
            return True

        except ConnectionError as e:
            _LOGGER.warning(
                "Connection failed on attempt %d: %s", i + 1, e
            )
            if i < max_retries - 1:
                await asyncio.sleep(delay)  # Wait before retrying
            else:
                _LOGGER.error("Unable to connect to Sony CISIP2 after retries")
                return False
        except asyncio.TimeoutError:
            _LOGGER.warning(
                "Timeout waiting for response on attempt %d", i + 1
            )
            if i < max_retries - 1:
                await asyncio.sleep(delay)
            else:
                _LOGGER.error("Timeout waiting for response after retries")
                return False
        except Exception as e:
            _LOGGER.error(
                "An unexpected error occurred during connection attempt %d: %s",
                i + 1,
                e,
            )
            return False
    return False


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Sony CISIP2 from a config entry."""
    _LOGGER.debug("Setting up Sony CISIP2 integration from config entry.")

    initialize_hass_data(hass, DOMAIN)

    host = entry.data["host"]
    port = entry.data["port"]

    controller = SonyCISIP2(host, port, hass.loop)
    hass.data[DOMAIN]["controller"] = controller
   
    # Attempt to connect and retrieve initial features
    connection_successful = await try_connect(controller)

    if not connection_successful:
        _LOGGER.error("Failed to establish initial connection or retrieve required features.")
        # If setup fails, cancel the listener task as it's no longer needed
        if controller.listen_task and not controller.listen_task.done():
            controller.listen_task.cancel()
            try:
                await controller.listen_task
            except asyncio.CancelledError:
                _LOGGER.debug("Listener task was cancelled during failed setup.")
        return False

    # Retrieve MAC address, HW and SW versions for device registration
    # These calls should now use the _pending_requests mechanism and return results
    mac_address_response = await controller.get_feature("network.macaddress")
    hw_version_response = await controller.get_feature("system.modeltype")
    sw_version_response = await controller.get_feature("system.version")

 #   mac_address = mac_address_response.get("value") if mac_address_response else None
    mac_address = mac_address_response if mac_address_response else None
    sony_hwversion = hw_version_response if hw_version_response else None
    sony_swversion = sw_version_response if sw_version_response else None

    # Store these in hass.data for use by platforms
    hass.data[DOMAIN]["mac_address"] = mac_address
    hass.data[DOMAIN]["sony_hwversion"] = MODEL_MAP.get(sony_hwversion, "STR-ZAxx00ES")
    hass.data[DOMAIN]["sony_swversion"] = sony_swversion

    _LOGGER.debug(
        "Retrieved Device Info - MAC: %s, HW: %s, SW: %s",
        mac_address,
        sony_hwversion,
        sony_swversion,
    )

    if mac_address:
        # Register the device using the MAC address
        device_registry = dr.async_get(hass)
        device = device_registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            connections={(dr.CONNECTION_NETWORK_MAC, mac_address)},
            manufacturer="Sony",
            model=MODEL_MAP.get(sony_hwversion, "Sony CISIP2 Receiver"),
            name=entry.title,
            sw_version=sony_swversion,
            hw_version=sony_hwversion,
        )
        hass.data[DOMAIN]["device"] = device
    else:
        _LOGGER.warning("Could not retrieve MAC address. Device will not be registered.")
        # Decide if this should block setup. For now, we allow it but log a warning.

    # Start a background task to periodically check connection health (optional but recommended)
    async def connection_monitor_task():
        while True:
            await asyncio.sleep(CONNECTION_CHECK_INTERVAL)
            if not controller.reader or not controller.writer:
                _LOGGER.warning("Connection lost. Attempting to reconnect...")
                try:
                    await controller.connect()
                    # If reconnected, restart listener if it's not running
                    if controller.listen_task is None or controller.listen_task.done():
                        controller.listen_task = hass.loop.create_task(controller._read_loop())
                        _LOGGER.info("Re-started listening for incoming messages task after reconnect.")

                except ConnectionError:
                    _LOGGER.error("Failed to re-establish connection to Sony CISIP2.")
                except Exception as e:
                    _LOGGER.error("Unexpected error during connection monitor: %s", e)

    hass.data[DOMAIN]["connection_monitor"] = hass.loop.create_task(
        connection_monitor_task()
    )

    # Forward the setup to all platforms
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a Sony CISIP2 config entry."""
    _LOGGER.debug("Unloading Sony CISIP2 integration.")
    controller = hass.data[DOMAIN].get("controller")

    if "connection_monitor" in hass.data[DOMAIN]:
        hass.data[DOMAIN]["connection_monitor"].cancel()
        try:
            await hass.data[DOMAIN]["connection_monitor"]
        except asyncio.CancelledError:
            _LOGGER.debug("Connection monitor task was cancelled during unload.")
        hass.data[DOMAIN].pop("connection_monitor")

    if controller:
        await controller.close()
        _LOGGER.debug("SonyCISIP2 controller closed during unload.")

    unload_successful = await hass.config_entries.async_unload_platforms(
        entry, PLATFORMS
    )

    domain_data = hass.data[DOMAIN]
    domain_data.pop("controller", None)
    domain_data.pop("mac_address", None)
    domain_data.pop("sony_hwversion", None)
    domain_data.pop("sony_swversion", None)
    domain_data.pop("device", None) # Also remove device

    if not domain_data:
        hass.data.pop(DOMAIN)

    _LOGGER.debug("Sony CISIP2 integration unloaded successfully: %s", unload_successful)
    return unload_successful
