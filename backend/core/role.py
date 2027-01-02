"""What this process does: answers players (web), runs the background jobs, or both.

Normally the background jobs run in a process of their own (jobs.py): a heavy tick or a mailing never slows an answer
to a player. JOBS=inline in the environment keeps everything in one process (local development)."""
import os


def is_jobs_process() -> bool:
    return os.environ.get("GRAM_ROLE") == "jobs"


def runs_jobs() -> bool:
    return is_jobs_process() or os.environ.get("JOBS", "").strip().lower() == "inline"
