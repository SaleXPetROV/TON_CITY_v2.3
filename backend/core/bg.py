"""Fire-and-forget background writes (game hooks: leagues, City Pass…).

asyncio keeps only weak references to tasks: an unreferenced task may be collected before it is done, and the write
is lost. `spawn_bg` keeps the task referenced until it finishes and logs its failure.
"""
import asyncio
import logging

logger = logging.getLogger(__name__)
_TASKS: set = set()


def spawn_bg(coro, label: str) -> None:
    """Run `coro` in the background; with no running loop it is closed (never awaited, no warning)."""
    try:
        task = asyncio.get_running_loop().create_task(coro)
    except RuntimeError:
        coro.close()
        return
    _TASKS.add(task)

    def _done(t: asyncio.Task) -> None:
        _TASKS.discard(t)
        if not t.cancelled() and t.exception():
            logger.warning(f"{label} failed: {t.exception()}")
    task.add_done_callback(_done)
