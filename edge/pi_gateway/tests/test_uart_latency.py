from types import SimpleNamespace
from unittest.mock import Mock


import esp32_bridge
from esp32_bridge import Esp32Bridge


class SerialBuffer:
    def __init__(self, data=b''):
        self.data = bytearray(data)
        self.is_open = True
        self.readline = Mock(side_effect=AssertionError('Blocking readline must not be called'))

    @property
    def in_waiting(self):
        return len(self.data)

    def read(self, size):
        assert 0 < size <= len(self.data)
        result = self.data[:size]
        del self.data[:size]
        return result

    def close(self):
        self.is_open = False


def bridge(data=b''):
    value = Esp32Bridge('/dev/fake', 115200)
    value._serial = SerialBuffer(data)
    return value


def test_idle_uart_never_calls_blocking_readline():
    value = bridge()
    assert value.read_available_line() is None
    value._serial.readline.assert_not_called()


def test_partial_frames_and_multiple_lines_preserve_order():
    value = bridge(b'WEIGHT: 18')
    assert value.read_available_line() is None
    value._serial.data.extend(b'10\r\nDOOR: closed\n\nWEIGHT: 20')
    assert value.read_available_line() == 'WEIGHT: 1810'
    assert value.read_available_line() == 'DOOR: closed'
    assert value.read_available_line() == ''
    assert value.read_available_line() is None
    value._serial.data.extend(b'00\n')
    assert value.read_available_line() == 'WEIGHT: 2000'


def test_disconnected_uart_uses_backoff_without_sleep(monkeypatch):
    value = bridge()
    value._serial = None
    value.connect = Mock(return_value=False)
    sleep = Mock(side_effect=AssertionError('Reader must not sleep'))
    monkeypatch.setattr(esp32_bridge.time, 'sleep', sleep)
    for _ in range(10):
        assert value.read_available_line() is None
    value.connect.assert_called_once()
    sleep.assert_not_called()


def test_snapshot_write_failure_closes_uart_without_sleep(monkeypatch):
    value = bridge()
    monkeypatch.setattr(esp32_bridge, 'serial', SimpleNamespace())
    value._serial.write = Mock(side_effect=esp32_bridge.SerialException('USB unplugged'))
    value._serial.flush = Mock()
    sleep = Mock(side_effect=AssertionError('Snapshot request must not sleep'))
    monkeypatch.setattr(esp32_bridge.time, 'sleep', sleep)
    assert value.send_command('WEIGHT_SNAPSHOT', wait_on_failure=False) is False
    sleep.assert_not_called()
    assert not value.is_connected


def test_serial_failure_clears_partial_frame_and_recovers_without_deadlock(monkeypatch):
    value = bridge(b'WEIGHT: ')
    assert value.read_available_line() is None
    def failed(size):
        raise esp32_bridge.SerialException('USB unplugged')
    value._serial.data.extend(b'broken')
    value._serial.read = failed
    assert value.read_available_line() is None
    assert value._receive_buffer == b''
    assert not value.is_connected
    value._serial = SerialBuffer(b'WEIGHT: 1810\n')
    assert value.read_available_line() == 'WEIGHT: 1810'


def test_gateway_drains_uart_in_bounded_batch_then_advances_fusion(monkeypatch):
    from session_controller import SessionController
    value = SessionController.__new__(SessionController)
    reader = Mock(return_value='a valid line')
    value._bridge = SimpleNamespace(read_available_line=reader)
    value._settings = SimpleNamespace(background_sync_enabled=True)
    value._edge_event_processor = None
    value._cart = None
    value._sessions = SimpleNamespace(current=None)
    value._hardware = None
    value._telemetry = SimpleNamespace(push_if_needed=Mock())
    for name in ('_resample_quiet_weight', '_expire_weight_onsets', '_advance_vision_workflow',
                 '_drain_vision_candidates', '_check_pending_unlock', '_handle_heartbeat', '_maybe_finalize_session'):
        setattr(value, name, Mock())
    value._handle_uart_message = Mock()
    monkeypatch.setattr('session_controller.parse_uart_line', lambda raw: raw)
    value.poll_once()
    assert reader.call_count == value._handle_uart_message.call_count == 64
    value._advance_vision_workflow.assert_called_once()
    value._expire_weight_onsets.assert_called_once()
