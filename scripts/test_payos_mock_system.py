"""Run Backend/Gateway/Flutter mocks with isolated DBs and preserve local data.

Usage: .venv/bin/python scripts/test_payos_mock_system.py --output /tmp/payos-mock
This does not start the operator's backend, run a live migration or call a bank.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
PROTECTED = (".env", "backend/.env", "smart_vending_demo.db",
             "backend/smart_vending_demo.db", "edge/pi_gateway/pi_gateway_queue.db")


def fingerprints():
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
            for name in PROTECTED if (ROOT / name).is_file()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--skip-mobile", action="store_true")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    before = fingerprints()
    environment = {k: v for k, v in os.environ.items()
                   if not k.endswith("_POSTGRES_URL") and "E2E" not in k and not k.startswith("PAYOS_")}
    environment.update(DATABASE_URL="sqlite://", AUTO_CREATE_TABLES="false",
        ACADEMIC_DEMO_MODE="false", RUNTIME_ENVIRONMENT="production", REDIS_ENABLED="false",
        PAYOS_ENABLED="false", PAYOS_CLIENT_ID="", PAYOS_API_KEY="", PAYOS_CHECKSUM_KEY="",
        DEBT_SETTLEMENT_ENABLED="false", DEBT_PROCESSING_JOB_ENABLED="false",
        REGISTRATION_CONSENT_ENABLED="false", REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED="false")
    commands = [("backend-edge", ROOT, [sys.executable, "-m", "pytest", "-q",
        "backend/tests", "edge/pi_gateway/tests", "--disable-warnings", "--tb=short",
        f"--junitxml={output / 'backend-edge.xml'}"])]
    if not args.skip_mobile:
        flutter = shutil.which("flutter")
        if not flutter:
            parser.error("Flutter is required, or explicitly use --skip-mobile.")
        commands.append(("flutter", ROOT / "mobile", [flutter, "test", "--no-pub", "--machine"]))
    results = {}
    try:
        for name, cwd, command in commands:
            print(f"Running {name} mocks; logs: {output / (name + '.log')}", flush=True)
            with (output / (name + ".log")).open("w") as log:
                run = subprocess.run(command, cwd=cwd, env=environment, stdout=log, stderr=subprocess.STDOUT)
            results[name] = {"exit_code": run.returncode}
            if name == "backend-edge" and (output / "backend-edge.xml").exists():
                xml = ET.parse(output / "backend-edge.xml")
                suites = list(xml.iter("testsuite"))
                counts = {key: sum(int(s.attrib.get(key, 0)) for s in suites)
                          for key in ("tests", "failures", "errors", "skipped")}
                counts["passed"] = counts["tests"] - counts["failures"] - counts["errors"] - counts["skipped"]
                results[name].update(counts)
            if name == "flutter":
                events = []
                for line in (output / "flutter.log").read_text().splitlines():
                    try:
                        event = json.loads(line)
                        if isinstance(event, dict):
                            events.append(event)
                    except ValueError:
                        pass
                tests = {e["test"]["id"]: e["test"] for e in events if e.get("type") == "testStart"}
                outcomes = [e for e in events if e.get("type") == "testDone"
                            and not tests.get(e["testID"], {}).get("name", "").startswith("loading ")]
                results[name].update(passed=sum(e["result"] == "success" and not e.get("skipped") for e in outcomes),
                    skipped=sum(bool(e.get("skipped")) for e in outcomes),
                    failed=sum(e["result"] != "success" for e in outcomes))
            print(f"{name}: {json.dumps(results[name])}", flush=True)
    finally:
        after = fingerprints()
        summary = {"created_at_utc": datetime.now(timezone.utc).isoformat(),
            "base_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
            "mode": "isolated mocks; no real bank payments or operator DB migrations",
            "protected_files_unchanged": before == after, "results": results}
        (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        print(f"Protected local files unchanged: {before == after}", flush=True)
    return 0 if before == after and all(r["exit_code"] == 0 for r in results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
