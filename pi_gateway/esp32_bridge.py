from __future__ import annotations

import logging
import threading
import time

try:
    import serial
    from serial import SerialException
except ImportError:  # pragma: no cover
    serial = None
    SerialException = Exception


logger = logging.getLogger(__name__)


class Esp32Bridge:
    def __init__(
        self,
        port: str,
        baud_rate: int,
        timeout_seconds: float = 0.5,
        reconnect_delay_seconds: float = 2.0,
    ) -> None:
        self._port = port
        self._baud_rate = baud_rate
        self._timeout_seconds = timeout_seconds
        self._reconnect_delay_seconds = reconnect_delay_seconds
        self._serial: serial.Serial | None = None if serial else None
        self._lock = threading.Lock()
        self._last_connect_error: str | None = None

    @property
    def is_connected(self) -> bool:
        return bool(self._serial and self._serial.is_open)

    def connect(self) -> bool:
        if serial is None:
            logger.error("pyserial is not installed. Install dependencies before running the gateway.")
            return False

        with self._lock:
            if self.is_connected:
                return True

            try:
                self._serial = serial.Serial(
                    port=self._port,
                    baudrate=self._baud_rate,
                    timeout=self._timeout_seconds,
                )
                self._last_connect_error = None
                logger.info("ESP32 serial connected on %s @ %d baud", self._port, self._baud_rate)
                return True
            except SerialException as exc:
                message = str(exc)
                if message != self._last_connect_error:
                    logger.warning("Unable to open serial port %s: %s", self._port, exc)
                    self._last_connect_error = message
                self._serial = None
                return False

    def close(self) -> None:
        with self._lock:
            if self._serial and self._serial.is_open:
                self._serial.close()
                logger.info("ESP32 serial connection closed")
            self._serial = None

    def send_command(self, command: str) -> bool:
        if not self.connect():
            return False

        payload = f"{command.strip()}\n".encode("utf-8")
        with self._lock:
            try:
                assert self._serial is not None
                self._serial.write(payload)
                self._serial.flush()
                logger.info("UART -> ESP32 | %s", command.strip())
                return True
            except SerialException as exc:
                logger.error("Failed to send command '%s': %s", command, exc)
                self.close()
                time.sleep(self._reconnect_delay_seconds)
                return False

    def read_line(self) -> str | None:
        if not self.connect():
            time.sleep(self._reconnect_delay_seconds)
            return None

        with self._lock:
            try:
                assert self._serial is not None
                raw = self._serial.readline()
            except SerialException as exc:
                logger.error("Serial read failed: %s", exc)
                self.close()
                time.sleep(self._reconnect_delay_seconds)
                return None

        if not raw:
            return None

        line = raw.decode("utf-8", errors="ignore").strip()
        if line:
            logger.debug("UART <- ESP32 | %s", line)
        return line or None

    def ping(self) -> bool:
        return self.send_command("PING")
