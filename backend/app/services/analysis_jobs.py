"""Runs the analysis of an assessment in the background so the page can show its progress."""

from __future__ import annotations

import logging
import threading
from dataclasses import asdict, dataclass, field

from ..database import SessionLocal
from ..models import Assessment
from . import sheet_reading
from .diagnosis_engine import AnalysisFailedError, AnalyzerUnavailableError, run_assessment_diagnosis

logger = logging.getLogger(__name__)


@dataclass
class Job:
    assessment_id: int
    state: str = "queued"  # queued | running | done | failed
    phase: str = "reading"  # reading | checking | grouping
    done: int = 0
    total: int = 0
    error: str = ""
    result: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


_jobs: dict[int, Job] = {}
_jobs_lock = threading.Lock()
# OCR and the local model already use every core, so assessments are analyzed one at a time.
_one_at_a_time = threading.Lock()


def get(assessment_id: int) -> Job | None:
    return _jobs.get(assessment_id)


def start(assessment_id: int) -> Job:
    with _jobs_lock:
        job = _jobs.get(assessment_id)
        if job is not None and job.state in ("queued", "running"):
            return job
        job = _jobs[assessment_id] = Job(assessment_id)
    threading.Thread(target=_run, args=(job,), daemon=True, name=f"analysis-{assessment_id}").start()
    return job


def _run(job: Job) -> None:
    with _one_at_a_time:
        job.state = "running"
        db = SessionLocal()
        try:
            assessment = db.get(Assessment, job.assessment_id)
            if assessment is None:
                raise AnalysisFailedError("The assessment was deleted.")
            notes: list[str] = []
            sheets = sheet_reading.unread(assessment)
            job.phase, job.done, job.total = "reading", 0, sum(sheet_reading.solution_count(s) for s in sheets)

            def tick() -> None:
                job.done += 1

            for sheet in sheets:
                sheet_reading.read_sheet(db, sheet, notes, tick)
                db.commit()

            def progress(done: int, total: int) -> None:
                job.phase, job.done, job.total = "checking", done, total

            job.phase, job.done, job.total = "checking", 0, 0

            def phase(name: str) -> None:
                job.phase = name

            result = run_assessment_diagnosis(db, assessment, progress=progress, phase=phase)
            result["notes"] = [*notes, *result.get("notes", [])]
            job.result, job.state = result, "done"
        except (AnalyzerUnavailableError, AnalysisFailedError) as exc:
            db.rollback()
            job.error, job.state = str(exc), "failed"
        except Exception:
            logger.exception("Analysis of assessment %s failed", job.assessment_id)
            db.rollback()
            job.error, job.state = "The analysis stopped because of an unexpected error. Check the backend logs.", "failed"
        finally:
            db.close()
