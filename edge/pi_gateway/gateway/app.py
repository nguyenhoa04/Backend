from __future__ import annotations

import logging
import queue
import threading
import time

from .backend_client import BackendClient
from .config import load_settings
from .esp32_bridge import Esp32Bridge
from .product_catalog import load_default_catalog
from .session_controller import SessionController
from .utils import setup_logging


logger = logging.getLogger(__name__)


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
    catalog = load_default_catalog()
    controller = SessionController(
        settings=settings,
        bridge=bridge,
        backend=backend,
        catalog=catalog,
    )

    commands: queue.Queue[str] = queue.Queue()
    input_thread = threading.Thread(target=_console_input_loop, args=(commands,), daemon=True)
    input_thread.start()

    logger.info("Starting Raspberry Pi gateway")
    logger.info("Type 'qr <token>' to create a session, 'status', 'unlock', 'finalize', or 'quit'")
    controller.bootstrap()

    try:
        running = True
        while running:
            running = _drain_commands(commands, controller)
            controller.poll_once()
            time.sleep(0.05)
    except KeyboardInterrupt:
        logger.info("Gateway stopped by user")
    finally:
        bridge.close()
        backend.close()


def _console_input_loop(commands: queue.Queue[str]) -> None:
    while True:
        try:
            command = input("> ").strip()
        except EOFError:
            break
        commands.put(command)


def _drain_commands(commands: queue.Queue[str], controller: SessionController) -> bool:
    keep_running = True
    while True:
        try:
            command = commands.get_nowait()
        except queue.Empty:
            break

        if not command:
            continue

        if command in {"quit", "exit"}:
            keep_running = False
            continue

        if command == "status":
            controller.request_status()
            continue

        if command == "unlock":
            controller.request_unlock()
            continue

        if command == "finalize":
            controller.force_finalize()
            continue

        if command.startswith("qr "):
            token = command[3:].strip()
            if token:
                controller.start_session_from_qr(token)
            continue

        logger.warning("Unknown command: %s", command)

    return keep_running


if __name__ == "__main__":
    main()
