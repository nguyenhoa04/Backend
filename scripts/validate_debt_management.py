"""Run regression/migration rehearsals only in newly created disposable stores.

Uses the invoking Python environment. Optional PostgreSQL is a private, Unix
socket-only cluster; it is always stopped, and no existing server is contacted.
Logs/databases are retained in the reported temporary directory for inspection.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]


def run_logged(command, *, directory, name, env, cwd=ROOT):
    path = directory / f"{name}.log"
    with path.open("w") as log:
        result = subprocess.run(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT)
    print(f"{name}: exit={result.returncode}; log={path}", flush=True)
    print(path.read_text()[-5000:], flush=True)
    return result.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--postgres", action="store_true", help="Create a private disposable PostgreSQL cluster")
    parser.add_argument("--flutter", action="store_true", help="Also run Flutter analysis and all Flutter tests")
    args = parser.parse_args()
    # macOS's default temporary root is too long for PostgreSQL Unix sockets.
    short_tmp = "/private/tmp" if Path("/private/tmp").is_dir() else None
    directory = Path(tempfile.mkdtemp(prefix="debt-validation-", dir=short_tmp))
    print(f"Disposable validation directory: {directory}", flush=True)
    env = os.environ.copy()
    # Explicitly remove caller-provided test database URLs. An inherited URL
    # must never redirect tests towards an existing test/production server.
    for key in list(env):
        if key.startswith("DEBT_") and key.endswith("POSTGRES_URL"):
            del env[key]
    env.update(DATABASE_URL=f"sqlite:///{directory / 'isolated-app.db'}",
               AUTO_CREATE_TABLES="false", REDIS_ENABLED="false",
               DEBT_SETTLEMENT_ENABLED="false", PYTHONDONTWRITEBYTECODE="1")
    env.pop("CHECKOUT_BENCH_LOG", None)
    env["DEBT_PROCESSING_JOB_ENABLED"] = "false"
    env["DEBT_RUN_FLUTTER_E2E"] = "true" if args.flutter else "false"
    env["DEBT_VALIDATION_OUTPUT_DIR"] = str(directory)
    results = {}
    started = False
    cluster = directory / "postgres-data"
    pg_ctl = None
    try:
        if args.postgres:
            binaries = {name: shutil.which(name) for name in ("initdb", "pg_ctl", "createdb")}
            if not all(binaries.values()):
                raise RuntimeError(f"PostgreSQL executables unavailable: {binaries}")
            pg_ctl = binaries["pg_ctl"]
            socket = directory / "socket"
            socket.mkdir(mode=0o700)
            init = run_logged([binaries["initdb"], "-D", str(cluster), "-U", "debt_test",
                               "-A", "trust", "--no-locale", "-E", "UTF8"],
                              directory=directory, name="postgres-init", env=env)
            if init:
                raise RuntimeError("Disposable PostgreSQL initdb failed; see the log")
            command = [pg_ctl, "-D", str(cluster), "-l", str(directory / "postgres-server.log"),
                       "-w", "-t", "20", "start", "-o",
                       f"-h '' -k {socket} -p 55476 -c unix_socket_permissions=0700"]
            # Mark attempted start so a partial startup is cleaned up as well.
            started = True
            if run_logged(command, directory=directory, name="postgres-start", env=env):
                raise RuntimeError("Disposable PostgreSQL startup failed")

            def database(prefix):
                name = prefix + uuid4().hex[:12]
                subprocess.run([binaries["createdb"], "-h", str(socket), "-p", "55476",
                                "-U", "debt_test", name], env=env, check=True)
                return f"postgresql+psycopg://debt_test@/{name}?host={socket}&port=55476"

            for key, prefix in (
                ("DEBT_SCHEMA_TEST_POSTGRES_URL", "debt_schema_test_"),
                ("DEBT_REPAYMENT_TEST_POSTGRES_URL", "debt_repayment_test_"),
                ("DEBT_REPAYMENT_MIGRATION_POSTGRES_URL", "debt_schema_test_"),
                ("DEBT_PARTIAL_TEST_POSTGRES_URL", "partial_settlement_test_"),
                ("DEBT_PARTIAL_MIGRATION_POSTGRES_URL", "debt_schema_test_"),
                ("DEBT_PROCESSING_TEST_POSTGRES_URL", "debt_processing_test_"),
            ):
                env[key] = database(prefix)
            # Rehearse the entire historical chain separately. A pre-existing
            # bootstrap defect must not be confused with successful delta tests.
            bootstrap_env = {**env, "DATABASE_URL": database("debt_bootstrap_test_")}
            results["postgres_fresh_bootstrap"] = run_logged(
                [sys.executable, "-B", "-m", "alembic", "upgrade", "head"],
                directory=directory, name="postgres-fresh-bootstrap", env=bootstrap_env,
                cwd=ROOT / "backend")

        results["backend_pi"] = run_logged(
            [sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider",
             "--basetemp", str(directory / "pytest"), "--junitxml", str(directory / "backend-pi.xml"),
             "-q", "-ra", "backend/tests", "edge/pi_gateway/tests"],
            directory=directory, name="backend-pi", env=env)
        if args.flutter:
            flutter = shutil.which("flutter")
            if flutter is None:
                raise RuntimeError("Flutter executable unavailable")
            for name, arguments in (("flutter-analyze", ["analyze"]),
                                    ("flutter-test", ["test", "--reporter", "expanded"])):
                results[name] = run_logged([flutter, *arguments], directory=directory,
                                          name=name, env=env, cwd=ROOT / "mobile")
    finally:
        if started and pg_ctl:
            results["postgres_stop"] = run_logged(
                [pg_ctl, "-D", str(cluster), "-w", "-t", "20", "stop", "-m", "fast"],
                directory=directory, name="postgres-stop", env=env)
        (directory / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results, indent=2), flush=True)
    print("The bootstrap result is a separate deployment gate; review every log before activation.", flush=True)
    return 1 if any(results.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
