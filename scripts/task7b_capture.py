#!/usr/bin/env python3
"""Read-only evidence for an identified isolated TEST database; no production writes."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from http.client import HTTPConnection, HTTPSConnection
import json
from pathlib import Path
import sqlite3
import time
from urllib.parse import urlsplit
from uuid import UUID
from task7b_preflight import check_database, write_private


def backend_snapshot(workspace, session_id, user_id, output):
    marker = check_database(workspace)
    with closing(sqlite3.connect(Path(marker['database']).as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')  # One consistent committed read snapshot.
        user = user_id.hex
        session = session_id.hex if session_id else None
        if session:
            owner = db.execute('SELECT user_id,cabinet_id FROM shopping_sessions WHERE id=?', (session,)).fetchone()
            if owner and (owner['user_id'] != user or owner['cabinet_id'] != marker['cabinet_id'].replace('-', '')):
                raise ValueError('Session does not belong to the selected TEST customer/cabinet')
        queries = {
            'wallets': ('SELECT * FROM wallets WHERE user_id=?', (user,)),
            'ledger': ('SELECT * FROM wallet_transactions WHERE user_id=? ORDER BY created_at,id', (user,)),
            'orders': ('SELECT * FROM orders WHERE user_id=? ORDER BY created_at,id', (user,)),
            'order_items': ('SELECT i.* FROM order_items i JOIN orders o ON o.id=i.order_id WHERE o.user_id=? ORDER BY i.id', (user,)),
            'debts': ('SELECT * FROM debts WHERE user_id=? ORDER BY created_at,id', (user,)),
            'repayments': ('SELECT r.* FROM debt_repayments r JOIN debts d ON d.id=r.debt_id WHERE d.user_id=? ORDER BY r.repaid_at,r.id', (user,)),
            'inventory': ('SELECT * FROM cabinet_inventory WHERE cabinet_id=? ORDER BY sku', (marker['cabinet_id'].replace('-', ''),)),
            'inventory_movements': ('SELECT * FROM inventory_movements WHERE cabinet_id=? ORDER BY created_at,id', (marker['cabinet_id'].replace('-', ''),)),
        }
        if session:
            queries.update(sessions=('SELECT * FROM shopping_sessions WHERE id=?', (session,)),
                finalization=('SELECT * FROM session_finalizations WHERE session_id=?', (session,)),
                cart=('SELECT * FROM session_carts WHERE session_id=?', (session,)),
                cart_items=('SELECT i.* FROM session_cart_items i JOIN session_carts c ON c.id=i.cart_id WHERE c.session_id=? ORDER BY i.id', (session,)),
                events=('SELECT * FROM device_events WHERE session_id=? ORDER BY created_at,id', (session,)))
        payload = {name: [dict(row) for row in db.execute(sql, args)] for name, (sql, args) in queries.items()}
        db.rollback()
    write_private(output, {'test_id': marker['test_id'], 'captured_at_utc': datetime.now(timezone.utc).isoformat(),
        'session_id': str(session_id) if session_id else None, 'user_id': str(user_id), 'tables': payload})


def verify_remote(workspace, origin):
    marker = check_database(workspace)
    parsed = urlsplit(origin)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password or parsed.path not in ('', '/') or parsed.query or parsed.fragment:
        raise ValueError('Use the isolated Backend origin only, without credentials/path/query.')
    creds = json.loads((workspace / 'private-credentials.json').read_text())
    connection = (HTTPSConnection if parsed.scheme == 'https' else HTTPConnection)(parsed.hostname, parsed.port, timeout=10)
    try:
        connection.request('GET', '/api/v1/device/cabinet', headers={'X-Device-Code': creds['device_code'], 'X-Device-Key': creds['device_key']})
        response = connection.getresponse()
        data = json.loads(response.read())
        assert response.status == 200 and data['id'] == marker['cabinet_id'] and data['cabinet_code'] == marker['cabinet_code'], 'Wrong Backend database/cabinet'
    finally:
        connection.close()
    return parsed


def websocket_capture(args):
    if not args.execute_approved:
        raise ValueError('Obtain explicit network/reconnect test approval; flag is an operator acknowledgement only.')
    parsed = verify_remote(args.workspace, args.origin)
    token = json.loads(args.token_file.read_text())['access_token']
    from websockets.sync.client import connect
    from websockets.exceptions import ConnectionClosed
    uri = ('wss' if parsed.scheme == 'https' else 'ws') + '://' + parsed.netloc + f'/api/v1/ws/sessions/{args.session_id}/temp-cart'
    descriptor = __import__('os').open(args.output, __import__('os').O_WRONLY | __import__('os').O_CREAT | __import__('os').O_EXCL, 0o600)
    with __import__('os').fdopen(descriptor, 'w') as output:
        def record(payload):
            output.write(json.dumps({'received_at_utc': datetime.now(timezone.utc).isoformat(), 'frame': payload}, ensure_ascii=False) + '\n')
            output.flush()
        for cycle in range(args.cycles):
            try:
                with connect(uri, open_timeout=10, max_size=4194304) as socket:
                    socket.send(json.dumps({'type': 'authenticate', 'access_token': token, 'include_lifecycle': True, 'include_balance': True}))
                    end = time.monotonic() + args.seconds
                    while time.monotonic() < end:
                        try:
                            record(json.loads(socket.recv(timeout=min(1, max(.01, end-time.monotonic())))))
                        except TimeoutError:
                            pass
                    record({'type': 'TEST_CLIENT_CLOSE', 'cycle': cycle})
            except (ConnectionClosed, OSError) as exc:
                record({'type': 'TEST_DISCONNECTED', 'exception_type': type(exc).__name__, 'cycle': cycle})
            time.sleep(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', required=True, type=Path)
    commands = parser.add_subparsers(dest='command', required=True)
    command = commands.add_parser('snapshot')
    command.add_argument('--user-id', type=UUID, required=True)
    command.add_argument('--session-id', type=UUID)
    command.add_argument('--output', type=Path, required=True)
    command = commands.add_parser('verify-origin')
    command.add_argument('--origin', required=True)
    command = commands.add_parser('websocket')
    command.add_argument('--origin', required=True)
    command.add_argument('--session-id', type=UUID, required=True)
    command.add_argument('--token-file', type=Path, required=True)
    command.add_argument('--output', type=Path, required=True)
    command.add_argument('--cycles', type=int, default=2)
    command.add_argument('--seconds', type=int, default=30)
    command.add_argument('--execute-approved', action='store_true')
    args = parser.parse_args()
    args.workspace = args.workspace.resolve(strict=True)
    if args.command == 'snapshot': backend_snapshot(args.workspace, args.session_id, args.user_id, args.output)
    elif args.command == 'verify-origin':
        verify_remote(args.workspace, args.origin)
        print('Isolated test Backend cabinet identity matched; check process DB/flags separately before activation.')
    else: websocket_capture(args)


if __name__ == '__main__':
    main()
