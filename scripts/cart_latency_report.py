#!/usr/bin/env python3
"""Summarize correlated Pi/Backend/Flutter logs; no third-party dependencies.

Local stage pairs use monotonic clocks when both are recorded. Cross-process
pairs require synchronized Unix clocks. Missing/negative durations are excluded.
"""
import argparse
import json
import math
import re
from pathlib import Path

METRICS = {
    'onset_to_settled': ('weight_onset', 'weight_settled'),
    'onset_to_ai_complete': ('weight_onset', 'ai_completed'),
    'ai_queue_wait': 'queue_wait_ms',
    'ai_inference': 'inference_ms',
    'onset_to_fusion': ('weight_onset', 'fusion_confirmed'),
    'fusion_to_http_send': ('fusion_confirmed', 'http_send_started'),
    'http_to_backend_receive': ('http_send_started', 'backend_received'),
    'backend_receive_to_cart_commit': ('backend_received', 'backend_cart_committed'),
    'backend_commit_to_websocket': ('backend_cart_committed', 'websocket_broadcast'),
    'onset_to_websocket': ('weight_onset', 'websocket_broadcast'),
    'onset_to_flutter_apply': ('weight_onset', 'flutter_applied'),
    'capture_wait': 'capture_wait_ms',
    'ai_preprocess': 'preprocess_ms',
}
LOCAL_PAIRS = {'onset_to_settled', 'onset_to_ai_complete', 'onset_to_fusion',
               'fusion_to_http_send', 'backend_receive_to_cart_commit', 'backend_commit_to_websocket'}
ALIASES = {'physical_trigger': 'weight_onset', 'weight_event_created': 'weight_settled',
           'vision_completed': 'ai_completed', 'http_send_start': 'http_send_started'}


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def parse(lines):
    records = []
    for line in lines:
        if 'LATENCY_RECORD ' in line or 'LATENCY_AI ' in line:
            try:
                raw = line[line.index('{'):]
                data = json.JSONDecoder().raw_decode(raw)[0]
            except (ValueError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict) or data.get('duplicate') is True:
                continue
            data['_source'] = 'ai' if 'LATENCY_AI ' in line else 'record'
            if 'LATENCY_AI ' in line:
                match = re.search(r'onset=(\S+)', line)
                if match:
                    data['onset_id'] = match[1]
            records.append(data)
        elif 'LATENCY_STAGE ' in line:
            fields = dict(re.findall(r'(\w+)=(\S+)', line))
            stage = ALIASES.get(fields.get('stage'), fields.get('stage'))
            if not stage:
                continue
            data = {'onset_id': fields.get('onset'), 'event_id': fields.get('event'), '_source': 'stage'}
            for input_key, suffix in [('at_ms', 'unix_ms'), ('monotonic_ms', 'monotonic_ms')]:
                try:
                    data[f'{stage}_at_{suffix}'] = float(fields[input_key])
                except (KeyError, ValueError):
                    pass
            records.append(data)
    return records


def summarize(records):
    event_onsets = {row['event_id']: row['onset_id'] for row in records
                    if row.get('event_id') not in (None, 'None') and row.get('onset_id') not in (None, 'None')}
    grouped = {}
    selected_ai = {}
    terminal_transport = {}
    for row in records:
        if row.get('duplicate') is True:
            continue
        event = row.get('event_id')
        onset = row.get('onset_id')
        identity = onset if onset not in (None, 'None') else event_onsets.get(event, event)
        if identity in (None, 'None'):
            continue
        target = grouped.setdefault(identity, {})
        if row.get('_source') == 'record' and finite(row.get('websocket_broadcast_at_unix_ms')):
            previous = terminal_transport.get(identity)
            if previous is None or row['websocket_broadcast_at_unix_ms'] >= previous['websocket_broadcast_at_unix_ms']:
                terminal_transport[identity] = row
        if row.get('_source') == 'record' and 'ai_completed_at_unix_ms' in row:
            previous = selected_ai.get(identity)
            if previous is None or row.get('websocket_broadcast_at_unix_ms', 0) >= previous.get('websocket_broadcast_at_unix_ms', 0):
                selected_ai[identity] = row
        for key, value in row.items():
            for old, new in ALIASES.items():
                key = key.replace(old + '_at_', new + '_at_')
            if not finite(value):
                continue
            if key not in target:
                target[key] = value
            elif key.startswith(('weight_onset_', 'weight_settled_', 'fusion_confirmed_', 'http_send_started_', 'backend_received_')):
                target[key] = min(target[key], value)
            else:
                # Bundle completion and selected retry evidence use the last
                # completed stage. Count each physical onset once.
                target[key] = max(target[key], value)
    # A rejected preview may have different timings from the AI evidence
    # ultimately accepted by fusion. Prefer the accepted trace where present.
    for identity, row in selected_ai.items():
        for key, value in row.items():
            if finite(value) and (key.startswith(('ai_', 'first_frame_')) or key in
                                  {'queue_wait_ms', 'capture_wait_ms', 'preprocess_ms', 'inference_ms'}):
                grouped[identity][key] = value
    # Bundle latency ends at the last cart publication. Backend processing
    # durations must still belong to that same request, not span child ACKs.
    for identity, row in terminal_transport.items():
        for key, value in row.items():
            if finite(value) and key.startswith(('backend_', 'websocket_', 'flutter_')):
                grouped[identity][key] = value
    samples = {name: [] for name in METRICS}
    rejected = {name: 0 for name in METRICS}
    for identity, row in grouped.items():
        for name, stage in METRICS.items():
            if isinstance(stage, str):
                value = row.get(stage)
            else:
                start, end = stage
                suffix = 'monotonic_ms' if name in LOCAL_PAIRS and all(
                    f'{part}_at_monotonic_ms' in row for part in stage) else 'unix_ms'
                before, after = row.get(f'{start}_at_{suffix}'), row.get(f'{end}_at_{suffix}')
                if name == 'http_to_backend_receive' and identity in terminal_transport:
                    hop = terminal_transport[identity]
                    before, after = hop.get('http_send_started_at_unix_ms'), hop.get('backend_received_at_unix_ms')
                value = after - before if finite(before) and finite(after) else None
            if finite(value) and value >= 0:
                samples[name].append(value)
            elif finite(value):
                rejected[name] += 1
    result = {}
    for name, values in samples.items():
        values.sort()
        def percentile(fraction):
            position = (len(values) - 1) * fraction
            lower, upper = math.floor(position), math.ceil(position)
            return round(values[lower] + (values[upper] - values[lower]) * (position - lower), 3)
        result[name] = {'count': len(values), 'p50_ms': percentile(.5) if values else None,
                        'p95_ms': percentile(.95) if values else None,
                        'max_ms': round(max(values), 3) if values else None,
                        'negative_excluded': rejected[name]}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('logs', type=Path, nargs='+')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    result = summarize(parse(line for path in args.logs for line in path.read_text(errors='replace').splitlines()))
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print('metric                              count     p50 ms     p95 ms     max ms')
        for metric, stats in result.items():
            def display(key):
                return f'{stats[key]:10.3f}' if stats[key] is not None else '       n/a'
            print(f"{metric:35} {stats['count']:5d} {display('p50_ms')} {display('p95_ms')} {display('max_ms')}")
        print('Missing stages show n/a. Cross-process durations require synchronized clocks.')


if __name__ == '__main__':
    main()
