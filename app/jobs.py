"""In-memory job store. Jobs vanish on restart: export your CSV before shutting down."""
from __future__ import annotations

import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field

from .models import LeadResult


@dataclass
class JobRecord:
    id: str
    total: int
    status: str = "queued"  # queued | running | done | failed
    completed: int = 0
    error: str = ""
    warnings: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    results: dict[int, LeadResult] = field(default_factory=dict)  # keyed by CSV row order

    def add_result(self, row: int, result: LeadResult) -> None:
        self.results[row] = result
        self.completed = len(self.results)

    def ordered_results(self) -> list[LeadResult]:
        return [self.results[i] for i in sorted(self.results)]

    def view(self) -> dict:
        """JSON-ready snapshot for the API and the UI."""
        return {
            "job_id": self.id,
            "status": self.status,
            "total": self.total,
            "completed": self.completed,
            "error": self.error,
            "warnings": self.warnings,
            "results": [{"row": i, **self.results[i].model_dump()} for i in sorted(self.results)],
        }


class JobStore:
    def __init__(self, max_jobs: int) -> None:
        self._jobs: OrderedDict[str, JobRecord] = OrderedDict()
        self._max = max_jobs

    def create(self, total: int, warnings: list[str] | None = None) -> JobRecord:
        job = JobRecord(id=uuid.uuid4().hex[:12], total=total, warnings=warnings or [])
        self._jobs[job.id] = job
        self._prune()
        return job

    def get(self, job_id: str) -> JobRecord | None:
        return self._jobs.get(job_id)

    def _prune(self) -> None:
        """Drop the oldest finished jobs once we exceed the cap (never running ones)."""
        for job_id in list(self._jobs):
            if len(self._jobs) <= self._max:
                break
            if self._jobs[job_id].status in ("done", "failed"):
                del self._jobs[job_id]
