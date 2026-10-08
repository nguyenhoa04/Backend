#!/usr/bin/env python3
"""Join CHECKOUT_RECORD/STAGE logs. Unix cross-host metrics need synced clocks."""
import argparse
import json
import math
from pathlib import Path
import re

PAIRS = {
    "door_close_to_local_final": ("door_closed_detected", "session_final_committed", True),
    "door_close_to_backend_receive": ("door_closed_detected", "backend_final_received", False),
    "door_close_to_payment_commit": ("door_closed_detected", "backend_payment_committed", False),
    "door_close_to_flutter_receipt": ("door_closed_detected", "flutter_receipt_received", False),
    "door_close_to_processing": ("door_closed_detected", "flutter_processing_received", False),
    "backend_receive_to_payment_commit": ("backend_final_received", "backend_payment_committed", True),
    "payment_commit_to_websocket": ("backend_payment_committed", "websocket_receipt_broadcast", True),
    "door_close_to_websocket": ("door_closed_detected", "websocket_receipt_broadcast", False),
}


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def parse(lines):
    for line in lines:
        if "CHECKOUT_RECORD " in line:
            try:
                row = json.JSONDecoder().raw_decode(line[line.index("{"):])[0]
                if isinstance(row, dict): yield row
            except (ValueError, json.JSONDecodeError): pass
        elif "CHECKOUT_STAGE " in line:
            fields = dict(re.findall(r"(\w+)=(\S+)", line))
            if not fields.get("stage"): continue
            row = {"session_id": fields.get("session"), "edge_clock_id": fields.get("edge_clock_id")}
            for key, suffix in [("at_ms", "unix_ms"), ("monotonic_ms", "monotonic_ms")]:
                try: row[f'{fields["stage"]}_at_{suffix}'] = float(fields[key])
                except (KeyError, ValueError): pass
            yield row


def percentile(values, fraction):
    position = (len(values) - 1) * fraction
    lower = int(position); upper = math.ceil(position)
    return values[lower] + (values[upper] - values[lower]) * (position - lower)


def summarize(records):
    grouped = {}
    clocks = {}
    for row in records:
        if not row.get("session_id") or row.get("duplicate"): continue
        target = grouped.setdefault(row["session_id"], {})
        for name, value in row.items():
            if finite(value) and name.endswith(("_at_unix_ms", "_at_monotonic_ms")):
                # Stable attempt identity: keep first observation across ACK retries.
                if name not in target or value < target[name]:
                    target[name] = value
                    owner = "backend" if name.startswith(("backend_", "websocket_")) else "edge"
                    clocks[(row["session_id"], name)] = row.get(f"{owner}_clock_id")
    result = {}
    for metric, (start, end, local) in PAIRS.items():
        values = []
        for identity, row in grouped.items():
            suffix = "monotonic_ms" if local else "unix_ms"
            a_key, b_key = f"{start}_at_{suffix}", f"{end}_at_{suffix}"
            if local and clocks.get((identity, a_key)) != clocks.get((identity, b_key)): continue
            a, b = row.get(a_key), row.get(b_key)
            if finite(a) and finite(b) and b >= a: values.append(b - a)
        values.sort()
        result[metric] = {"count": len(values), "p50_ms": round(percentile(values, .5), 3) if values else None,
            "p95_ms": round(percentile(values, .95), 3) if values else None,
            "max_ms": round(max(values), 3) if values else None}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="+", type=Path)
    args = parser.parse_args()
    rows = []
    for path in args.logs: rows.extend(parse(path.read_text(errors="replace").splitlines()))
    print(json.dumps(summarize(rows), indent=2))


if __name__ == "__main__": main()
