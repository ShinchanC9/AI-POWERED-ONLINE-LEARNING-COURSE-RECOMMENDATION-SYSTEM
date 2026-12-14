"""Pipeline run context: run id, per-stage timing/row counts, JSONL event log."""
from __future__ import annotations

import json
import logging
import secrets
import subprocess
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from .settings import PROJECT_ROOT

log = logging.getLogger("pipeline")


def new_run_id() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(2)


def code_version() -> str:
    try:
        out = subprocess.run(["git", "-C", str(PROJECT_ROOT), "rev-parse", "--short", "HEAD"],
                             capture_output=True, text=True, timeout=5)
        sha = out.stdout.strip()
        if out.returncode != 0 or not sha:
            return "uncommitted"
        dirty = subprocess.run(["git", "-C", str(PROJECT_ROOT), "status", "--porcelain"],
                               capture_output=True, text=True, timeout=5).stdout.strip()
        return sha + ("-dirty" if dirty else "")
    except (OSError, subprocess.SubprocessError):
        return "unknown"


@dataclass
class StageRecord:
    stage: str
    status: str = "running"
    started_at: str = ""
    finished_at: str | None = None
    duration_ms: int | None = None
    rows_in: int | None = None
    rows_out: int | None = None
    rows_rejected: int | None = None
    details: dict = field(default_factory=dict)
    error: str | None = None


class RunContext:
    def __init__(self, logs_dir: Path, run_id: str | None = None):
        self.run_id = run_id or new_run_id()
        self.started_at = datetime.now(UTC)
        self.code_version = code_version()
        self.stages: list[StageRecord] = []
        self.inputs: dict = {}
        logs_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = logs_dir / f"{self.run_id}.jsonl"

    def event(self, kind: str, **payload) -> None:
        rec = {"ts": datetime.now(UTC).isoformat(timespec="milliseconds"), "run_id": self.run_id,
               "event": kind, **payload}
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, default=str) + "\n")

    @contextmanager
    def stage(self, name: str):
        rec = StageRecord(stage=name, started_at=datetime.now(UTC).isoformat(timespec="milliseconds"))
        self.stages.append(rec)
        self.event("stage_started", stage=name)
        log.info("stage %-18s started", name)
        t0 = time.perf_counter()
        try:
            yield rec
            rec.status = "succeeded"
        except Exception as exc:
            rec.status = "failed"
            rec.error = f"{type(exc).__name__}: {exc}"[:2000]
            raise
        finally:
            rec.duration_ms = int((time.perf_counter() - t0) * 1000)
            rec.finished_at = datetime.now(UTC).isoformat(timespec="milliseconds")
            self.event("stage_finished", **asdict(rec))
            log.info("stage %-18s %s in %d ms (in=%s out=%s)", name, rec.status, rec.duration_ms,
                     rec.rows_in, rec.rows_out)
