import queue

from gateway.app import _drain_commands


class RecordingController:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def request_status(self):
        self.calls.append(("status",))

    def request_unlock(self):
        self.calls.append(("unlock",))

    def force_finalize(self):
        self.calls.append(("finalize",))

    def start_session_from_qr(self, token):
        self.calls.append(("qr", token))


def run(*lines):
    commands = queue.Queue()
    for line in lines:
        commands.put(line)
    controller = RecordingController()
    keep_running = _drain_commands(commands, controller)
    return keep_running, controller.calls


def test_commands_are_dispatched_in_order():
    keep_running, calls = run("status", "", "qr abc123", "unlock", "finalize", "bogus", "qr   ")
    assert keep_running is True
    assert calls == [("status",), ("qr", "abc123"), ("unlock",), ("finalize",)]


def test_quit_stops_after_draining_queue():
    keep_running, calls = run("quit", "status")
    assert keep_running is False
    assert calls == [("status",)]
