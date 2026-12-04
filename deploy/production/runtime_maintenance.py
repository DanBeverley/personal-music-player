"""Run bounded retention and check its timer from the independent daily backup."""
from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from runtime_backup import RESERVE_BYTES, _is_sqlite_sidecar


LOG = logging.getLogger("neatie.storage")


def watch_retention() -> dict:
    timer, service = ("neatie-retention.timer", "neatie-retention.service")
    output = subprocess.run(
        ["systemctl", "show", timer, service, "--property=Id,ActiveState,Result"],
        check=True, capture_output=True, text=True, timeout=5,
    ).stdout
    units = {}
    for block in output.strip().split("\n\n"):
        values = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        units[values["Id"]] = values
    last = subprocess.run(
        ["busctl", "get-property", "org.freedesktop.systemd1",
         "/org/freedesktop/systemd1/unit/neatie_2dretention_2etimer",
         "org.freedesktop.systemd1.Timer", "LastTriggerUSecMonotonic"],
        check=True, capture_output=True, text=True, timeout=5,
    ).stdout
    age = max(0, time.monotonic() - int(last.split()[1]) / 1_000_000)
    healthy = (units[timer].get("ActiveState") == "active"
               and units[service].get("Result") == "success"
               and age < 6 * 3600)
    if not healthy:
        LOG.error("retention_watch_failed timer=%s result=%s seconds_since_trigger=%d",
                  units[timer].get("ActiveState"), units[service].get("Result"), age)
    return {"retention_healthy": healthy, "seconds_since_trigger": int(age)}


def storage_status(runtime: Path, backups: Path, staging: Path) -> dict:
    required = sum(p.stat().st_size for p in runtime.rglob("*")
                   if p.is_file() and not _is_sqlite_sidecar(p))
    return {
        'runtime_bytes': required,
        'runtime_free_bytes': shutil.disk_usage(runtime).free,
        'archive_free_bytes': shutil.disk_usage(backups).free,
        'staging_free_bytes': shutil.disk_usage(staging).free,
        'staging_required_bytes': required + RESERVE_BYTES,
    }


def run(runtime: Path, backups: Path, staging: Path | None = None, *,
        budget_seconds: int = 60, max_payload_bytes: int = 256 * 1024**2,
        home_caches_only: bool = False) -> dict:
    marker = runtime / 'background-demand.touch'
    status = storage_status(runtime, backups, staging or Path(tempfile.gettempdir()))
    pressure = (status['staging_free_bytes'] < status['staging_required_bytes']
                or status['runtime_free_bytes'] < RESERVE_BYTES * 2)
    if pressure or status['archive_free_bytes'] < RESERVE_BYTES:
        LOG.warning("backup_space_low %s", json.dumps(status, sort_keys=True))
    # Recent/unknown demand is a deliberate no-op, not a retention failure.
    if not pressure and (not marker.is_file() or time.time() - marker.stat().st_mtime < 3600):
        return {'skipped': 'recent_or_unknown_demand'}
    receipts = sorted(backups.glob('neatie-runtime-*.tar.gz.verified.json'), reverse=True)
    if not receipts:
        return {'failed': 'no_verified_backup', 'exit_code': 1}
    command = [sys.executable, str(Path(__file__).with_name('runtime_retention.py')),
               '--db', str(runtime / 'recommendation_store.sqlite'), '--apply', '--online',
               '--max-rows', '500', '--budget-seconds', str(budget_seconds),
               '--max-payload-bytes', str(max_payload_bytes), '--verified-backup', str(receipts[0])]
    if home_caches_only:
        command.append('--home-caches-only')
    for attempt in range(2):
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=budget_seconds+15)
        except subprocess.TimeoutExpired:
            return {'failed': 'retention_timeout', 'exit_code': 1}
        if not result.returncode:
            outcome = json.loads(result.stdout)
            pending = sum(max(0, table['remove'] - table.get('removed', 0))
                          for table in outcome.get('tables', {}).values())
            if pending:
                LOG.warning("retention_backlog rows=%s", pending)
            return outcome
        if 'backup receipt is missing, stale or belongs to another database' in result.stderr:
            return {'failed': 'backup_receipt_stale_or_mismatched', 'exit_code': result.returncode}
        # A fresh transaction can reuse verified reference projections even
        # when the first expansion lost its WAL snapshot to a heartbeat.
        if not any(error in result.stderr for error in ('database is locked', 'interrupted', 'retention_budget_exceeded')):
            break
    return {'failed': 'retention_refused_or_failed', 'exit_code': result.returncode}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, default=Path('/var/lib/neatie/runtime'))
    parser.add_argument('--backups', type=Path,
                        default=os.environ.get("NEATIE_BACKUP_DESTINATION", "/var/backups/neatie"))
    parser.add_argument('--staging-dir', type=Path,
                        default=os.environ.get("NEATIE_BACKUP_STAGING_DIR") or None)
    parser.add_argument('--watch-retention', action='store_true')
    parser.add_argument('--budget-seconds', type=int, default=60)
    parser.add_argument('--max-payload-bytes', type=int, default=256*1024**2)
    parser.add_argument('--home-caches-only', action='store_true')
    args = parser.parse_args()
    outcome = (watch_retention() if args.watch_retention else
               run(args.runtime, args.backups, args.staging_dir, budget_seconds=args.budget_seconds,
                   max_payload_bytes=args.max_payload_bytes, home_caches_only=args.home_caches_only))
    print(json.dumps(outcome, sort_keys=True), flush=True)
    raise SystemExit(int(outcome.get('exit_code') or 0))
