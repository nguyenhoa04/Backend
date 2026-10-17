#!/usr/bin/env python3
"""TEST ONLY: future approved one-shot response-loss proxy. Never started by preflight.

Pi HTTP only; Flutter WebSockets connect directly to the test Backend. The real
Backend receives an unmodified request. A matched successful response can be lost
AFTER commit; no fake ACK or payment result is created. No remote control route.
"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.client import HTTPConnection
import hashlib
import json
from pathlib import Path
import socket
import threading
from uuid import UUID
from task7b_preflight import check_database, write_private

HOP = {'connection', 'proxy-connection', 'keep-alive', 'transfer-encoding', 'upgrade', 'te', 'trailer', 'proxy-authorization', 'proxy-authenticate'}
LOCK = threading.Lock()


def eligible(rule, method, path, key, status, body):
    if not rule.get('armed') or method != 'POST' or path != rule['path'] or status != 200:
        return False
    if rule.get('idempotency_key') and key != rule['idempotency_key']:
        return False
    try:
        result = json.loads(body)
    except (ValueError, TypeError):
        return False
    if not isinstance(result, dict):
        return False
    if rule['kind'] == 'final':
        return result.get('ack_state') == 'COMPLETED' and result.get('session_id') == rule['target_id']
    return (result.get('wallet', {}).get('user_id') == rule['target_id']
            and result.get('transaction', {}).get('transaction_type') == 'topup')


def save_rule(path, rule):
    temp = path.with_name(path.name + '.' + __import__('uuid').uuid4().hex)
    write_private(temp, rule)
    temp.replace(path)


def verify_upstream(args, marker):
    credentials = json.loads((args.workspace / 'private-credentials.json').read_text())
    connection = HTTPConnection('127.0.0.1', args.backend_port, timeout=5)
    try:
        connection.request('GET', '/api/v1/device/cabinet', headers={
            'X-Device-Code': credentials['device_code'], 'X-Device-Key': credentials['device_key']})
        response = connection.getresponse()
        body = json.loads(response.read())
        if response.status != 200 or body.get('id') != marker['cabinet_id'] or body.get('cabinet_code') != marker['cabinet_code']:
            raise ValueError('Upstream is not the isolated TEST cabinet/database')
    finally:
        connection.close()


def serve(args):
    marker = check_database(args.workspace)
    if not args.execute_approved:
        raise ValueError('Requires separate fault-injection approval and --execute-approved; this flag is not approval itself.')
    verify_upstream(args, marker)
    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        def log_message(self, *_):
            pass  # Never log authorization/device headers or URLs with tokens.
        def do_GET(self): self.forward()
        def do_POST(self): self.forward()
        def do_PATCH(self): self.forward()
        def do_PUT(self): self.forward()
        def do_DELETE(self): self.forward()
        def forward(self):
            if self.headers.get('Upgrade') or self.headers.get('Transfer-Encoding'):
                self.send_error(400, 'HTTP-only test proxy; no WebSocket/chunked requests')
                return
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 <= size <= 4194304 or not self.path.startswith('/api/v1/') or '?' in self.path and 'token=' in self.path:
                self.send_error(400, 'Invalid test request')
                return
            try:
                verify_upstream(args, marker)
            except (OSError, ValueError):
                self.send_error(503, 'TEST upstream identity unavailable; request not forwarded')
                return
            request_body = self.rfile.read(size)
            headers = {name: value for name, value in self.headers.items() if name.lower() not in HOP | {'host', 'content-length'}}
            headers['Content-Length'] = str(len(request_body))
            connection = HTTPConnection('127.0.0.1', args.backend_port, timeout=30)
            try:
                connection.request(self.command, self.path, body=request_body, headers=headers)
                response = connection.getresponse()
                response_body = response.read()
                with LOCK:
                    control = args.workspace / 'fault-rule.json'
                    rule = json.loads(control.read_text()) if control.exists() else {'armed': False}
                    lose = eligible(rule, self.command, self.path,
                        self.headers.get('Idempotency-Key'), response.status, response_body)
                    if lose:
                        # Consume exactly once in this one proxy process before closing the response socket.
                        save_rule(control, {**rule, 'armed': False, 'consumed': True})
                        with (args.workspace / 'fault-evidence.ndjson').open('a') as evidence:
                            evidence.write(json.dumps({'event': 'TEST_RESPONSE_LOST_AFTER_BACKEND_SUCCESS',
                                'test_id': marker['test_id'], 'rule_id': rule['rule_id'], 'path': self.path,
                                'status': response.status, 'request_sha256': hashlib.sha256(request_body).hexdigest(),
                                'response_sha256': hashlib.sha256(response_body).hexdigest()}) + '\n')
                if lose:
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                self.send_response(response.status)
                for key, value in response.getheaders():
                    if key.lower() not in HOP | {'content-length', 'server', 'date'}:
                        self.send_header(key, value)
                self.send_header('Content-Length', str(len(response_body)))
                self.end_headers()
                self.wfile.write(response_body)
            except (OSError, ValueError):
                # No invented application success. Request may already have committed: retry original identity.
                self.close_connection = True
            finally:
                connection.close()
    ThreadingHTTPServer((args.bind, args.port), Handler).serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', required=True, type=Path)
    commands = parser.add_subparsers(dest='command', required=True)
    command = commands.add_parser('serve')
    command.add_argument('--bind', default='127.0.0.1')
    command.add_argument('--port', required=True, type=int)
    command.add_argument('--backend-port', required=True, type=int)
    command.add_argument('--execute-approved', action='store_true')
    command = commands.add_parser('arm')
    command.add_argument('--kind', choices=('final', 'topup'), required=True)
    command.add_argument('--target-id', required=True, type=UUID)
    command.add_argument('--idempotency-key')
    command.add_argument('--execute-approved', action='store_true')
    commands.add_parser('disarm')
    args = parser.parse_args()
    args.workspace = args.workspace.resolve(strict=True)
    check_database(args.workspace)
    if args.command == 'serve': return serve(args)
    control = args.workspace / 'fault-rule.json'
    if args.command == 'disarm':
        save_rule(control, {'armed': False})
        return
    if not args.execute_approved:
        parser.error('Obtain explicit fault approval first; --execute-approved does not grant approval.')
    if args.kind == 'topup' and not args.idempotency_key:
        parser.error('Top-up response loss requires the original stable idempotency key.')
    if control.exists() and json.loads(control.read_text()).get('armed'):
        parser.error('Existing rule still armed; disarm and inspect evidence first.')
    target = str(args.target_id)
    path = f'/api/v1/sessions/{target}/session-final' if args.kind == 'final' else f'/api/v1/wallets/users/{target}/topup'
    save_rule(control, {'armed': True, 'rule_id': __import__('uuid').uuid4().hex,
        'target_id': target, 'kind': args.kind, 'path': path, 'idempotency_key': args.idempotency_key})


if __name__ == '__main__':
    main()
