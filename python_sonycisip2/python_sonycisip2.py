"""Python Library for CISIP2."""

import asyncio
from asyncio import Queue, Semaphore
import json
import logging

# Importing required modules
import socket

from ..const import DOMAIN
from .commandset import commands_dict
from .variables import variables_dict

# Defining constants for message types
SET = "set"
GET = "get"
NOTIFY = "notify"
RESULT = "result"

_LOGGER = logging.getLogger(__name__)


class SonyCISIP2:
    """SonyCISIP2 Class."""

    _semaphore = Semaphore(2)

    def __init__(self, host, port=33336, loop=None) -> None:
        """Initialize the SonyCISIP2 class with the IP address and port of the Sony receiver."""
        self.host = host
        self.port = port
        self.loop = loop if loop else asyncio.get_event_loop()
        self.socket = None
        self.logger = logging.getLogger(__name__)
        self.response_queue = Queue()
        self.listen_task = None
        self.notification_callbacks = []  # Changed to a list for multiple callbacks

    async def connect(self):
        """Asynchronously establish a TCP socket connection to the Sony receiver."""
        try:
            self.reader, self.writer = await asyncio.open_connection(
                self.host, self.port
            )

            # Cancel previous listener task if running
            if self.listen_task and not self.listen_task.done():
                self.listen_task.cancel()
                try:
                    await self.listen_task
                except asyncio.CancelledError:
                    _LOGGER.info("Previous listen task cancelled cleanly")

            # Start a new listener task
            self.listen_task = asyncio.create_task(self.listen_for_incoming_messages())
            _LOGGER.info("Started listening for incoming messages")

        except Exception as e:
            _LOGGER.error("Failed to connect: %s", e)
            return False

        return True

    async def is_connected(self):
        """Check if the connection to the Sony receiver is still active. Returns True if connected, False otherwise."""
        if not self.writer or not self.reader:
            return False
        try:
            # Attempt a simple command to check the connection
            await self.get_feature("main.power")
            response = await self.receive_message()
            return response is not None
        except Exception as e:
            _LOGGER.error("Connection check failed: %s", e)
            return False

    async def send_message(self, message_type, feature, value=None):
        """Send a message to the Sony receiver.Constructs a JSON message based on the type, feature, and value provided."""
        message = {"type": message_type, "feature": feature}
        if value is not None:
            message["value"] = value

        json_message = json.dumps(message)
        try:
            self.writer.write(json_message.encode("utf-8"))
            await self.writer.drain()  # Ensure the message is sent
        except Exception as e:
            _LOGGER.error("Failed to send message: %s", e)

    async def listen_for_incoming_messages(self) -> None:
        _LOGGER.info("Listening for incoming messages")
        try:
            while True:
                try:
                    data = await asyncio.wait_for(self.reader.read(1024), timeout=10)
                    if not data:
                        _LOGGER.warning("No data received; connection may be closed")
                        break

                    message = json.loads(data.decode("utf-8"))
                    if message["type"] == NOTIFY:
                        await self.handle_notification(message)
                    elif message["type"] == RESULT:
                        await self.response_queue.put(message)

                except asyncio.TimeoutError:
                    continue
                except asyncio.CancelledError:
                    _LOGGER.info("listen_for_incoming_messages was cancelled safely")
                    break
                except Exception as e:
                    _LOGGER.exception("Error in listen_for_incoming_messages: %s", e)
                    break
        finally:
            _LOGGER.info("Exiting listen_for_incoming_messages loop cleanly")

    async def receive_message(self):
        """Receive a message from the queue."""
        try:
            return await self.response_queue.get()
        except Exception as e:
            _LOGGER.error("Failed to receive message: %s", e)
            return None

    async def send_and_receive_message(self, message_type, feature, value=None):
        """Asynchronously send a message to the Sony receiver and wait for a reply. Constructs a JSON message based on the type, feature, and value provided. Returns the received response."""
        async with self._semaphore:
            await self.send_message(message_type, feature, value)
            return await self.receive_message()

    async def set_feature(self, feature, value):
        """Asynchronously send a 'set' command to the Sony receiver to set a feature to a specific value.Returns the result as 'ACK', 'NAK', or 'ERR'."""
        async with self._semaphore:
            await self.send_message(SET, feature, value)
            response = await self.receive_message()
            result_value = (
                response.get("value", "Unknown Response")
                if response
                else "Unknown Response"
            )
            return result_value

    async def get_feature(self, feature):
        """Asynchronously send a 'get' command to the Sony receiver to get the value of a feature.Returns the value of the feature."""
        async with self._semaphore:
            await self.send_message(GET, feature)
            response = await self.receive_message()
            return (
                response.get("value", "Unknown Value") if response else "Unknown Value"
            )

    def register_notification_callback(self, callback):
        """Register a callback function to be called when a notification is received."""
        if callback not in self.notification_callbacks:
            self.notification_callbacks.append(callback)

    async def handle_notification(self, message):
        """Handle received notification messages.Call all registered notification callback functions."""
        _LOGGER.info("NOTIFICATION: %s", message)
        for callback in self.notification_callbacks:
            await callback(message)

    async def close(self):
        """Close the connection and cancel background tasks."""
        _LOGGER.debug(
            "Writer is closing: %s",
            self.writer.is_closing() if self.writer else "No writer",
        )
        if self.listen_task:
            self.listen_task.cancel()
            try:
                await self.listen_task
            except asyncio.CancelledError:
                _LOGGER.info("Listen_for_incoming_messages was cancelled")

        if self.writer:
            self.writer.close()
            await self.writer.wait_closed()
            _LOGGER.info("Socket connection closed")


async def async_unload_entry(hass, entry):
    """Unload."""
    controller = hass.data[DOMAIN]["controller"]
    await controller.close()
    # Perform other unload tasks as needed
    return True


# Additional utility function remains the same (future use)
def replace_command_placeholders(command_str):
    """Replaces placeholders in the command string with actual values from the variables dictionary."""
    for placeholder, value in variables_dict.items():
        command_str = command_str.replace(f"{{{{{placeholder}}}}}", value)
    return command_str
