"""Python Library for CISIP2."""

import asyncio
from asyncio import Queue, Semaphore
import json
import logging
import uuid
from typing import Any

# Importing required modules (no socket import needed explicitly as asyncio handles it)

from ..const import DOMAIN # This might not be strictly necessary here

# Defining constants for message types
SET = "set"
GET = "get"
NOTIFY = "notify"
RESULT = "result"

_LOGGER = logging.getLogger(__name__)


class SonyCISIP2:
    """SonyCISIP2 Class."""

    _semaphore = Semaphore(5)

    def __init__(self, host, port=33336, loop=None) -> None:
        """Initialize the SonyCISIP2 class with the IP address and port of the Sony receiver."""
        self.host = host
        self.port = port
        self.loop = loop if loop else asyncio.get_event_loop()
        self.reader = None
        self.writer = None
        self.logger = logging.getLogger(__name__)
        self.response_queue = Queue() # Not actively used for request-response, but kept if needed
        self._pending_requests: dict[str, asyncio.Future] = {}  # For 'set' requests with IDs
        self._get_feature_futures: dict[str, asyncio.Future] = {} # For 'get' requests without IDs, mapped by feature_name
        self.listen_task = None
        self.notification_callbacks = []  # Changed to a list for multiple callbacks

    # In the SonyCISIP2 class, update the 'connect' method:
    async def connect(self):
        """Asynchronously establish a TCP socket connection to the Sony receiver."""
        try:
            # If a listen_task is running, cancel it before re-establishing connection
            if self.listen_task and not self.listen_task.done():
                self.listen_task.cancel()
                try:
                    await self.listen_task # Wait for it to finish cancelling
                except asyncio.CancelledError:
                    _LOGGER.debug("Existing listen_task was cancelled during connect.")
                self.listen_task = None # Clear the reference

            # Close existing connection if any
            if self.writer:
                self.writer.close()
                await self.writer.wait_closed()
                _LOGGER.debug("Closed existing connection before new connect attempt.")

            self.reader, self.writer = await asyncio.open_connection(
                self.host, self.port
            )
            _LOGGER.debug("Connection established to %s:%d", self.host, self.port)

        except ConnectionRefusedError:
            _LOGGER.error(
                "Connection refused to %s:%d. Ensure the device is on and accessible.",
                self.host,
                self.port,
            )
            raise ConnectionError("Connection refused")
        except asyncio.TimeoutError:
            _LOGGER.error("Connection timed out to %s:%d.", self.host, self.port)
            raise ConnectionError("Connection timed out")
        except OSError as e:
            _LOGGER.error(
                "OS Error during connection to %s:%d: %s", self.host, self.port, e
            )
            raise ConnectionError(f"OS Error: {e}")
        except Exception as e:
            _LOGGER.error(
                "An unexpected error occurred during connection to %s:%d: %s",
                self.host,
                self.port,
                e,
            )
            raise ConnectionError(f"Unexpected error: {e}")

    async def _read_loop(self):
        _LOGGER.debug("Starting _read_loop to listen for incoming messages.")
        while True:
            try:
                if self.reader is None:
                    _LOGGER.warning("Reader is None in _read_loop, waiting for connection.")
                    await asyncio.sleep(0.5)
                    continue

                data = await asyncio.wait_for(self.reader.read(4096), timeout=5.0)

                if not data:
                    _LOGGER.info("Connection closed by peer during _read_loop (empty data).")
                    break

                message_str = data.decode().strip()
                _LOGGER.debug("Received raw: %s", message_str) # Log raw received string for debugging

                # Handle concatenated JSON objects
                # Split by '}{' and reconstruct valid JSON strings
                json_strings = []
                if '}{' in message_str:
                    parts = message_str.split('}{')
                    for i, part in enumerate(parts):
                        if i == 0:
                            json_strings.append(part + '}')
                        elif i == len(parts) - 1:
                            json_strings.append('{' + part)
                        else:
                            json_strings.append('{' + part + '}')
                else:
                    json_strings.append(message_str)

                for json_s in json_strings:
                    if not json_s: # Skip empty strings that might result from splitting
                        continue
                    try:
                        message_dict = json.loads(json_s)
                        _LOGGER.debug("Parsed message: %s", message_dict) # Log parsed dictionary
                        await self._process_incoming_message(message_dict)
                    except json.JSONDecodeError as e:
                        _LOGGER.error("Error decoding JSON from received message: %s - Data: %s", e, json_s)
                        # Log the problematic string for further analysis
                        continue # Skip this message if it's not valid JSON and continue listening

            except asyncio.TimeoutError:
                _LOGGER.debug("No data received from read within timeout in _read_loop.")
                continue
            except asyncio.CancelledError:
                _LOGGER.info("_read_loop cancelled.")
                break
            except Exception as e:
                _LOGGER.error("Error in _read_loop: %s", e)
                break

    # ... (rest of your class methods remain the same for now) ...

    async def _process_incoming_message(self, message: dict): # Changed type hint from str to dict
        """Process an incoming JSON message from the receiver."""
        try:
            # The 'message' parameter is already a parsed dictionary,
            # so there's no need to call json.loads() here again.
            parsed_message = message # Assign message directly to parsed_message

            message_id = parsed_message.get("id")
            message_type = parsed_message.get("type")
            feature_name = parsed_message.get("feature") # Extract feature name for 'get' responses

            if message_type == RESULT:
                if message_id and message_id in self._pending_requests: # Handle 'set' responses with ID
                    future = self._pending_requests.pop(message_id)
                    if not future.done():
                        future.set_result(parsed_message)
                        _LOGGER.debug(
                            "Resolved pending 'set' request for ID %s with result: %s",
                            message_id,
                            parsed_message,
                        )
                    else:
                        _LOGGER.warning(
                            "Future for ID %s was already done, ignoring duplicate 'set' result.",
                            message_id,
                            parsed_message,
                        )
                elif not message_id and feature_name and feature_name in self._get_feature_futures: # Handle 'get' responses without ID
                    future = self._get_feature_futures.pop(feature_name)
                    if not future.done():
                        future.set_result(parsed_message)
                        _LOGGER.debug(
                            "Resolved pending 'get' request for feature %s with result: %s",
                            feature_name,
                            parsed_message,
                        )
                    else:
                        _LOGGER.warning(
                            "Future for feature %s was already done, ignoring duplicate 'get' result.",
                            feature_name,
                            parsed_message,
                        )
                else:
                    _LOGGER.warning("Received result message without matching pending request: %s", parsed_message)
            elif message_type == NOTIFY:
                # Handle notification messages (e.g., state changes)
                _LOGGER.debug("Received notification: %s", parsed_message)
                await self.handle_notification(parsed_message)
            else:
                _LOGGER.warning("Received unhandled message type or format: %s", parsed_message)
        # Removed json.JSONDecodeError block as json.loads() is no longer called here
        except Exception as e:
            _LOGGER.error("Error processing incoming message %s: %s", message, e)

    async def get_feature(self, feature_name: str, timeout: float = 10.0): # Reverted to 10.0
        """Asynchronously get a feature from the receiver."""
        _LOGGER.debug("Requesting feature: %s", feature_name)
        command = {"type": GET, "feature": feature_name}
        try:
            future = self.loop.create_future()
            self._get_feature_futures[feature_name] = future

            await self.send_command(command)

            response = await asyncio.wait_for(future, timeout=timeout)

            _LOGGER.debug("Feature '%s' response received: %s", feature_name, response)
            return response.get("value")
        except asyncio.TimeoutError:
            _LOGGER.error("Timeout waiting for response for feature: %s after %s seconds", feature_name, timeout)
            if feature_name in self._get_feature_futures:
                self._get_feature_futures.pop(feature_name)
            raise ConnectionError(f"Timeout waiting for response for {feature_name}")
        except Exception as e:
            _LOGGER.error("Error getting feature %s: %s", feature_name, e)
            if feature_name in self._get_feature_futures:
                self._get_feature_futures.pop(feature_name)
            raise



    async def set_feature(self, feature_name: str, value: Any, timeout: int = 10) -> dict | None:
        """Asynchronously send a 'set' command for a specific feature and wait for its response."""
        command_id = str(uuid.uuid4()) # Keep ID for 'set' requests
        _LOGGER.debug("Setting feature: %s to %s with ID: %s", feature_name, value, command_id)

        command = {"type": SET, "feature": feature_name, "id": command_id, "value": value}
        future = self.loop.create_future()
        self._pending_requests[command_id] = future # Store future with generated ID for 'set'

        try:
            await self.send_command(command)
            return await asyncio.wait_for(future, timeout)
        except asyncio.TimeoutError:
            _LOGGER.error(
                "Timeout waiting for response for setting feature: %s (ID: %s) after %d seconds",
                feature_name,
                command_id,
                timeout,
            )
            return None
        finally:
            self._pending_requests.pop(command_id, None)


    async def send_command(self, command: dict):
        """Asynchronously send a command to the Sony receiver."""
        async with self._semaphore:
            if not self.writer or self.writer.is_closing():
                _LOGGER.error("No active connection to send command. Attempting to reconnect...")
                try:
                    await self.connect() # Attempt to reconnect
                except ConnectionError:
                    _LOGGER.error("Failed to re-establish connection to send command.")
                    raise # Re-raise if reconnect fails

                if not self.writer or self.writer.is_closing():
                    raise ConnectionError("No active connection after reconnect attempt.")

            json_command = json.dumps(command)
            _LOGGER.debug("Sending command: %s", json_command)
            # Add a newline character to terminate the command as per protocol
            self.writer.write(json_command.encode() + b"\n")
            await self.writer.drain()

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


# This utility function appears unused in the current integration logic, but kept for completeness
def replace_command_placeholders(command_str):
    """Replaces placeholders in the command string with actual values from the variables dictionary."""
    # Assuming variables_dict is defined elsewhere or imported
    from .variables import variables_dict
    for placeholder, value in variables_dict.items():
        command_str = command_str.replace(f"{{{placeholder}}}", value)
    return command_str
