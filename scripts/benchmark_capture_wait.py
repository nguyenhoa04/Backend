#!/usr/bin/env python3
"""Host microbenchmark of queued-job frame selection, using a synthetic camera.

This measures real elapsed capture waits in the production scheduler. It does
not measure Raspberry Pi inference, commerce latency, or phone rendering.
"""
import argparse
import json
import logging
from pathlib import Path
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'edge/pi_gateway'))
from camera_pipeline import CapturedFrame, FrameSource, ShelfCameraManager
from inference_scheduler import InferenceJob, InferenceWorker
from shelf_config import load_default_shelf_configuration
from product_catalog import load_default_catalog
from cart_latency_report import summarize


class SyntheticCamera(FrameSource):
    def __init__(self, shelf, fps):
        super().__init__(shelf)
        self.fps = fps
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.capture, daemon=True)

    def start(self):
        self.thread.start()
        assert self.buffer.latest_after(0, timeout_seconds=1) is not None

    def stop(self):
        self.stop_event.set()
        self.thread.join(1)
        self.buffer.close()

    def capture(self):
        sequence = 0
        while not self.stop_event.is_set():
            sequence += 1
            self.buffer.publish(CapturedFrame(sequence, time.monotonic(), None))
            self.stop_event.wait(1 / self.fps)


class SyntheticModel:
    def infer(self, image):
        return []

    def close(self):
        pass


def benchmark(fps_values, samples, queue_wait_ms):
    result = {'environment': 'host synthetic camera; no .eim, UART, HTTP, or Flutter',
              'queue_delay_ms': queue_wait_ms, 'samples_per_mode': samples, 'fps': {}}
    shelves = load_default_shelf_configuration()
    shelf = next(iter(shelves.shelves))
    engine = SyntheticModel()
    for fps in fps_values:
        source = SyntheticCamera(shelf, fps)
        manager = ShelfCameraManager({shelf: source})
        manager.start()
        worker = InferenceWorker(cameras=manager, catalog=load_default_catalog(shelves),
                                 shelves=shelves, engine_factory=lambda: engine)
        worker._engine = engine
        rows = {'before': [], 'after': []}
        try:
            # Alternate modes to reduce phase/order bias. Both use the same
            # persistent synthetic engine and fresh-frame validation.
            for index in range(samples):
                for mode in ('before', 'after'):
                    requested = time.monotonic()
                    sequence = manager.latest_sequence(shelf)
                    job = InferenceJob(shelf, 'interaction', 1, requested,
                                       onset_id=f'{fps}-{mode}-{index}',
                                       after_frame_sequence=sequence if mode == 'after' else None)
                    time.sleep(queue_wait_ms / 1000)
                    inventory = worker._execute(job)
                    if not inventory.valid:
                        raise RuntimeError('Synthetic capture failed')
                    rows[mode].append({'onset_id': job.onset_id, **inventory.latency_trace})
        finally:
            manager.stop()
        result['fps'][str(fps)] = {mode: summarize(records)['capture_wait'] for mode, records in rows.items()}
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fps', default='10,15,30')
    parser.add_argument('--samples', type=int, default=30)
    parser.add_argument('--queue-delay-ms', type=float, default=110)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.samples < 1 or args.queue_delay_ms <= 0:
        parser.error('samples and queue delay must be positive')
    fps_values = [float(value) for value in args.fps.split(',')]
    if any(value <= 0 for value in fps_values):
        parser.error('FPS must be positive')
    logging.basicConfig(level=logging.WARNING)
    result = benchmark(fps_values, args.samples, args.queue_delay_ms)
    encoded = json.dumps(result, indent=2)
    if args.output:
        args.output.write_text(encoded + '\n')
    print(encoded)
