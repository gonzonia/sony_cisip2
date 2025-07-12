"""Python Library for CISIP2."""

import asyncio
from asyncio import Queue, Semaphore, Future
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
        self.reader = None
        self.writer = None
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
            _LOGGER.debug("Connection established to %s:%s", self.host, self.port)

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
    
    @property
    def is_connected(self) -> bool:
        """Check if the connection to the Sony receiver is still active."""
        return self.writer is not None and not self.writer.is_closing() and self.reader is not None
        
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

    async def listen_for_incoming_messages(self):
        """Listen for and process incoming messages from the receiver."""
        self.listen_task = asyncio.create_task(self._read_loop())
       
    async def _read_loop(self):
        """Internal loop to read data from the socket and parse JSON messages."""
        buffer = b""  # Initialize a buffer to accumulate incoming bytes
        while True:
            # IMPORTANT: Check if reader is initialized before attempting to use it
            if not self.reader:
                _LOGGER.warning("Reader not initialized or connection closed. Exiting read loop.")
                break # Exit the loop if the reader is not available

            try:
                # Read a chunk of data from the socket
                data = await self.reader.read(4096)
                if not data:
                    _LOGGER.warning("Connection closed by peer. Exiting read loop.")
                    break # Exit loop if connection is closed

                buffer += data  # Add new data to the buffer

                # Keep trying to decode JSON objects from the buffer until no more are found
                # The loop continues only if the buffer is not empty
                while buffer: # <--- NEW: Loop only if there's data in the buffer
                    try:
                        decoded_string = buffer.decode("utf-8")

                        # NEW: If the decoded string is empty or just whitespace after stripping,
                        # clear the buffer and break from the inner loop to wait for more data.
                        if not decoded_string.strip():
                            buffer = b"" # Clear the buffer if it's effectively empty
                            break

                        decoder = json.JSONDecoder()
                        # Use `raw_decode` to get the message and the index where it ends
                        message, end_idx = decoder.raw_decode(decoded_string)

                        _LOGGER.debug("Received message: %s", message)
                        # Process the successfully parsed message
                        await self.handle_notification(message) # Ensure this is awaited if async

                        # Update the buffer to remove the consumed part.
                        # `strip()` is important here to remove any delimiters/whitespace
                        # that might be left right after the parsed JSON.
                        remaining_string = decoded_string[end_idx:].strip()
                        buffer = remaining_string.encode("utf-8")

                    except json.JSONDecodeError as e:
                        # If a JSON object cannot be fully decoded from the current buffer,
                        # it means we either have a partial message or non-JSON data at the start.
                        # Break out of the inner loop to read more data.
                        _LOGGER.debug(
                            "Partial JSON or non-JSON data in buffer. Waiting for more data. Error: %s",
                            e,
                        )
                        break  # Exit inner loop to read more data from the socket

                    except UnicodeDecodeError:
                        _LOGGER.error("UnicodeDecodeError: Could not decode buffer as UTF-8. Clearing buffer to prevent further issues.")
                        buffer = b"" # Clear buffer to avoid getting stuck on bad data
                        break

                    except Exception as e:
                        _LOGGER.error("Unexpected error in JSON parsing loop: %s", e)
                        break

            except ConnectionResetError:
                _LOGGER.warning("Connection reset by peer. Exiting read loop.")
                break # Exit outer loop if connection is reset
            except Exception as e:
                _LOGGER.error("Error in listen_for_incoming_messages (outer loop): %s", e)
                break
                                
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

# Additional utility function remains the same (future use)
def replace_command_placeholders(command_str):
    """Replaces placeholders in the command string with actual values from the variables dictionary."""
    for placeholder, value in variables_dict.items():
        command_str = command_str.replace(f"{{{{{placeholder}}}}}", value)
    return command_str
