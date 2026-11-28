"""Concurrent normal HTTP lanes, exclusive administrative cleanup."""
from contextlib import contextmanager
import threading


class SessionDeliveryGate:
    def __init__(self):
        self._condition = threading.Condition()
        self._local = threading.local()
        self._readers = 0
        self._writer = False
        self._waiting_writers = 0
        self._poll_reset_waiting = False

    def try_reset(self):
        """Poll-thread friendly: stop new deliveries, never wait through HTTP."""
        with self._condition:
            if not self._poll_reset_waiting:
                self._poll_reset_waiting = True
                self._waiting_writers += 1
            if self._writer or self._readers:
                return False
            self._poll_reset_waiting = False
            self._waiting_writers -= 1
            self._writer = True
            self._local.writer_depth = 1
            return True

    def cancel_pending_reset(self):
        with self._condition:
            if self._poll_reset_waiting:
                self._poll_reset_waiting = False
                self._waiting_writers -= 1
                self._condition.notify_all()

    @contextmanager
    def delivery(self):
        nested = getattr(self._local, 'delivery_depth', 0) or getattr(self._local, 'writer_depth', 0)
        if not nested:
            with self._condition:
                self._condition.wait_for(lambda: not self._writer and not self._waiting_writers)
                self._readers += 1
        self._local.delivery_depth = getattr(self._local, 'delivery_depth', 0) + 1
        try:
            yield
        finally:
            self._local.delivery_depth -= 1
            if not nested:
                with self._condition:
                    self._readers -= 1
                    self._condition.notify_all()

    def __enter__(self):
        depth = getattr(self._local, 'writer_depth', 0)
        if depth:
            self._local.writer_depth += 1
            return self
        if getattr(self._local, 'delivery_depth', 0):
            raise RuntimeError('Cannot upgrade an active delivery into a reset')
        with self._condition:
            self._waiting_writers += 1
            try:
                self._condition.wait_for(lambda: not self._writer and not self._readers)
                self._writer = True
                self._local.writer_depth = 1
            finally:
                self._waiting_writers -= 1
        return self

    def __exit__(self, *args):
        self._local.writer_depth -= 1
        if not self._local.writer_depth:
            with self._condition:
                self._writer = False
                self._condition.notify_all()
