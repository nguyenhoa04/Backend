from __future__ import annotations

import logging
import queue
import threading
import time

try:
    import serial
    from serial import SerialException
except ImportError:  # pragma: no cover
    serial = None
    SerialException = Exception


logger = logging.getLogger(__name__)

# Lines buffered between the reader thread and the main loop. At 80 Hz this is ~25 s of data;
# if the main loop ever falls that far behind, the oldest lines are dropped instead of growing forever.
MAX_BUFFERED_LINES = 2048


class Esp32Bridge:
    """Serial link to the ESP32.

    A background thread reads lines as they arrive, so the main loop can drain everything
    received since its last poll in one call (read_lines) instead of one line per iteration.
    Reads and writes use separate locks: a blocking readline never delays an UNLOCK command.
    """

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
        self._serial = None
        self._connect_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._last_connect_error: str | None = None
        self._lines: queue.Queue[str] = queue.Queue(maxsize=MAX_BUFFERED_LINES)
        self._dropped_lines = 0
        self._stop = threading.Event()
        self._reader: threading.Thread | None = None

    @property
    def is_connected(self) -> bool:
        return bool(self._serial and self._serial.is_open)

    def connect(self) -> bool:
        if serial is None:
            logger.error("pyserial is not installed. Install dependencies before running the gateway.")
            return False

        with self._connect_lock:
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

    def start(self) -> None:
        """Start the background reader thread (idempotent)."""
        if self._reader and self._reader.is_alive():
            return
        self._stop.clear()
        self._reader = threading.Thread(target=self._read_forever, name="esp32-reader", daemon=True)
        self._reader.start()

    def close(self) -> None:
        self._stop.set()
        with self._connect_lock:
            if self._serial and self._serial.is_open:
                self._serial.close()
                logger.info("ESP32 serial connection closed")
            self._serial = None
        if self._reader and self._reader is not threading.current_thread():
            self._reader.join(timeout=self._timeout_seconds + 0.5)

    def send_command(self, command: str) -> bool:
        if not self.connect():
            return False

        payload = f"{command.strip()}\n".encode("utf-8")
        with self._write_lock:
            try:
                assert self._serial is not None
                self._serial.write(payload)
                self._serial.flush()
                logger.info("UART -> ESP32 | %s", command.strip())
                return True
            except SerialException as exc:
                logger.error("Failed to send command '%s': %s", command, exc)
                self._drop_connection()
                return False

    def read_lines(self, max_lines: int = 256, timeout: float = 0.02) -> list[str]:
        """Return every buffered line (up to max_lines), waiting at most `timeout` for the first one."""
        self.start()
        try:
            lines = [self._lines.get(timeout=timeout)]
        except queue.Empty:
            return []
        while len(lines) < max_lines:
            try:
                lines.append(self._lines.get_nowait())
            except queue.Empty:
                break
        return lines

    def _read_forever(self) -> None:
        while not self._stop.is_set():
            if not self.connect():
                self._stop.wait(self._reconnect_delay_seconds)
                continue
            try:
                raw = self._serial.readline() if self._serial else b""
            except (SerialException, OSError, TypeError) as exc:
                if self._stop.is_set():
                    break
                logger.error("Serial read failed: %s", exc)
                self._drop_connection()
                self._stop.wait(self._reconnect_delay_seconds)
                continue

            line = raw.decode("utf-8", errors="ignore").strip() if raw else ""
            if line:
                logger.debug("UART <- ESP32 | %s", line)
                self._enqueue(line)

    def _enqueue(self, line: str) -> None:
        while True:
            try:
                self._lines.put_nowait(line)
                return
            except queue.Full:
                try:
                    self._lines.get_nowait()
                except queue.Empty:
                    pass
                self._dropped_lines += 1
                if self._dropped_lines % 100 == 1:
                    logger.warning("UART buffer full, dropped %d oldest line(s) so far", self._dropped_lines)

    def _drop_connection(self) -> None:
        with self._connect_lock:
            if self._serial:
                try:
                    self._serial.close()
                except (SerialException, OSError):
                    pass
            self._serial = None
