import pytest

from gateway.uart_parser import parse_uart_line


@pytest.mark.parametrize("line", ["", "   ", "\n"])
def test_blank_lines_are_ignored(line):
    assert parse_uart_line(line) is None


def test_ready():
    message = parse_uart_line("READY\n")
    assert message.kind == "ready"
    assert message.raw == "READY"


@pytest.mark.parametrize(
    ("line", "value"),
    [("WEIGHT:1234.5", 1234.5), ("weight: 12g", 12.0), ("WEIGHT:-3.2G", -3.2)],
)
def test_weight(line, value):
    message = parse_uart_line(line)
    assert message.kind == "weight"
    assert message.value == value


def test_malformed_weight_is_ignored():
    assert parse_uart_line("WEIGHT:abc") is None


@pytest.mark.parametrize(
    ("line", "kind", "text"),
    [
        ("DOOR:OPEN", "door", "open"),
        ("DOOR:closed", "door", "closed"),
        ("LOCK:opened", "lock", "opened"),
        ("LOCK:FAILED", "lock", "failed"),
        ("RELAY:on", "relay", "on"),
        ("RELAY:unlocked", "relay", "unlocked"),
    ],
)
def test_state_messages(line, kind, text):
    message = parse_uart_line(line)
    assert message.kind == kind
    assert message.text == text


@pytest.mark.parametrize("line", ["DOOR:ajar", "LOCK:maybe", "RELAY:blink"])
def test_unknown_states_are_ignored(line):
    assert parse_uart_line(line) is None


def test_error_keeps_original_text():
    message = parse_uart_line("ERROR: HX711 Timeout")
    assert message.kind == "error"
    assert message.text == "HX711 Timeout"


def test_status_payload_is_parsed_into_lowercase_keys():
    message = parse_uart_line("STATUS: Door=closed; LOCK=locked;relay=off; weight=512.3; junk")
    assert message.kind == "status"
    assert message.payload == {"door": "closed", "lock": "locked", "relay": "off", "weight": "512.3"}


def test_unknown_prefix_is_ignored():
    assert parse_uart_line("HELLO") is None
