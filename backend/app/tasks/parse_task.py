"""Durable parse requests live in repos. Workers sharing storage use OS file locks."""
import asyncio

from filelock import Timeout
from sqlalchemy import select

from app.core.logger import get_logger
from app.models import Repo
from app.models.database import async_session
from app.services.repo_service import ACTIVE_PARSE_STATES, RepoService, repo_lock

logger = get_logger("parse_worker")


async def run_worker(stop: asyncio.Event):
    while not stop.is_set():
        try:
            async with async_session() as db:
                ids = list(await db.scalars(
                    select(Repo.id).where(Repo.status.in_(ACTIVE_PARSE_STATES)).order_by(Repo.id)
                ))
            for repo_id in ids:
                if stop.is_set():
                    return
                try:
                    with repo_lock(repo_id):
                        await RepoService._run_parse(repo_id)
                except Timeout:
                    continue
        except Exception:
            logger.exception("读取解析任务失败，稍后重试")
        try:
            await asyncio.wait_for(stop.wait(), timeout=2)
        except asyncio.TimeoutError:
            pass


if __name__ == "__main__":
    asyncio.run(run_worker(asyncio.Event()))
