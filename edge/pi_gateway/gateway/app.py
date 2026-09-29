from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable

from .backend_client import BackendClient
from .config import load_settings
from .esp32_bridge import Esp32Bridge
from .product_catalog import load_default_catalog
from .session_controller import SessionController
from .telemetry_service import TelemetryService
from .utils import setup_logging


logger = logging.getLogger(__name__)

# Longest the loop waits for UART data before running periodic work (heartbeat, finalize, telemetry).
IDLE_POLL_TIMEOUT_SECONDS = 0.02
QUIT_COMMANDS = {"quit", "exit"}


def main() -> None:
    settings = load_settings()
    setup_logging(settings.log_level)

    bridge = Esp32Bridge(
        port=settings.serial_port,
        baud_rate=settings.baud_rate,
        timeout_seconds=settings.serial_timeout_seconds,
        reconnect_delay_seconds=settings.serial_reconnect_delay_seconds,
    )
    backend = BackendClient(settings)
    # Telemetry gets its own HTTP client and worker thread so it never blocks the UART loop.
    telemetry_backend = BackendClient(settings)
    controller = SessionController(
        settings=settings,
        bridge=bridge,
        backend=backend,
        catalog=load_default_catalog(),
        telemetry=TelemetryService(settings, telemetry_backend, background=True),
    )

    commands: queue.Queue[str] = queue.Queue()
    threading.Thread(target=_console_input_loop, args=(commands,), daemon=True).start()

    logger.info("Starting Raspberry Pi gateway")
    logger.info("Type 'qr <token>' to create a session, 'status', 'unlock', 'finalize', or 'quit'")
    controller.bootstrap()
    bridge.start()

    try:
        run_loop(controller, threading.Event(), commands)
    except KeyboardInterrupt:
        logger.info("Gateway stopped by user")
    finally:
        bridge.close()
        backend.close()
        telemetry_backend.close()


def run_loop(
    controller: SessionController,
    stop: threading.Event,
    commands: queue.Queue[str] | None = None,
) -> None:
    """Main loop. poll_once blocks only until UART data arrives (or the idle timeout), so a
    weight change is handled within milliseconds instead of waiting for a fixed sleep."""
    commands = commands or queue.Queue()
    while not stop.is_set():
        if not _drain_commands(commands, controller):
            return
        controller.poll_once(timeout=IDLE_POLL_TIMEOUT_SECONDS)


def _console_input_loop(commands: queue.Queue[str]) -> None:
    while True:
        try:
            command = input("> ").strip()
        except EOFError:
            break
        commands.put(command)


def _drain_commands(commands: queue.Queue[str], controller: SessionController) -> bool:
    """Run every queued console command. Returns False once the user asked to quit."""
    simple_commands: dict[str, Callable[[], object]] = {
        "status": controller.request_status,
        "unlock": controller.request_unlock,
        "finalize": controller.force_finalize,
    }

    keep_running = True
    while True:
        try:
            command = commands.get_nowait()
        except queue.Empty:
            return keep_running

        if not command:
            continue
        if command in QUIT_COMMANDS:
            keep_running = False
        elif command in simple_commands:
            simple_commands[command]()
        elif command.startswith("qr "):
            token = command[3:].strip()
            if token:
                controller.start_session_from_qr(token)
        else:
            logger.warning("Unknown command: %s", command)
