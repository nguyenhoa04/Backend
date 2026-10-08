from uart_parser import parse_uart_line


def test_plain_lock_message_means_locked() -> None:
    message = parse_uart_line("LOCK")

    assert message is not None
    assert message.kind == "lock"
    assert message.text == "locked"


def test_lock_colon_locked_message() -> None:
    message = parse_uart_line("LOCK: locked")

    assert message is not None
    assert message.kind == "lock"
    assert message.text == "locked"


def test_plain_unlocked_message_means_unlocked() -> None:
    message = parse_uart_line("UNLOCKED")

    assert message is not None
    assert message.kind == "lock"
    assert message.text == "unlocked"


def test_lock_tag_open_door_message_means_door_open() -> None:
    message = parse_uart_line("LOCK_TAG: OPEN DOOR")

    assert message is not None
    assert message.kind == "door"
    assert message.text == "open"


def test_lock_tag_close_door_message_means_door_closed() -> None:
    message = parse_uart_line("LOCK_TAG: CLOSE DOOR")

    assert message is not None
    assert message.kind == "door"
    assert message.text == "closed"


def test_shelf_multi_loadcell_message_uses_total_weight() -> None:
    message = parse_uart_line("SHELF_1: LC1=125.2;LC2=126.8;LC3=124.9;LC4=127.1;TOTAL=504.0")

    assert message is not None
    assert message.kind == "weight"
    assert message.value == 504.0


def test_shelf_total_only_message_uses_total_weight() -> None:
    message = parse_uart_line("SHELF_1: TOTAL=504.0")

    assert message is not None
    assert message.kind == "weight"
    assert message.value == 504.0
    assert message.payload["shelf_id"] == 1


def test_second_shelf_preserves_shelf_identifier() -> None:
    message = parse_uart_line("SHELF_2: TOTAL=250.0")

    assert message is not None
    assert message.kind == "weight"
    assert message.value == 250.0
    assert message.payload["shelf_id"] == 2


def test_esp32_node_1_opened_message_is_normalized_to_open() -> None:
    message = parse_uart_line("DOOR: opened")

    assert message is not None
    assert message.kind == "door"
    assert message.text == "open"


def test_esp32_node_1_session_messages_are_supported() -> None:
    started = parse_uart_line("SESSION: started")
    ended = parse_uart_line("SESSION: ended")

    assert started is not None
    assert started.kind == "session"
    assert started.text == "started"
    assert ended is not None
    assert ended.kind == "session"
    assert ended.text == "ended"


def test_esp32_node_1_closed_message_is_physical_door_event() -> None:
    message = parse_uart_line("DOOR: closed")
    assert message is not None
    assert message.kind == "door" and message.text == "closed"


def test_open_before_unlock_rejection_is_error_without_door_event() -> None:
    message = parse_uart_line("ERROR: DOOR_OPEN_BEFORE_UNLOCK")
    assert message is not None
    assert message.kind == "error" and message.text == "DOOR_OPEN_BEFORE_UNLOCK"
