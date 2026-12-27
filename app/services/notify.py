"""Hand an email task to Celery (normal), or run it inside the request (benchmark only)."""
from fastapi.concurrency import run_in_threadpool

from app.config import settings


async def notify(task, *args) -> None:
    if settings.NOTIFY_MODE == "sync":
        await run_in_threadpool(task, *args)
    else:
        task.delay(*args)
