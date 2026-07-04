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
