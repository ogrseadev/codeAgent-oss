import asyncio

import git
import pytest
from sqlalchemy import select

from app.config import settings
from app.core.analyzer.cross_repo_detector import CrossRepoDetector
from app.models import ApiEndpoint, Repo, Symbol, WikiDocument
from app.models.database import async_session
from app.services.repo_service import RepoService, repo_directory, repo_lock
from app.tasks.parse_task import run_worker


def test_repository_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "REPO_STORAGE_PATH", str(tmp_path))
    repo = Repo(id=7, name="unused/name")
    assert repo_directory(repo) == tmp_path / "7"
    repo.local_path = str(tmp_path / "7_legacy")
    assert repo_directory(repo) == tmp_path / "7_legacy"
    repo.local_path = str(tmp_path / "8_other")
    with pytest.raises(ValueError):
        repo_directory(repo)
    link = tmp_path / "7_link"
    link.symlink_to(tmp_path, target_is_directory=True)
    repo.local_path = str(link)
    with pytest.raises(ValueError):
        repo_directory(repo)


async def test_worker_recovery_and_atomic_publication(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "REPO_STORAGE_PATH", str(tmp_path / "storage"))
    source = git.Repo.init(tmp_path / "source", initial_branch="main")
    (tmp_path / "source" / "api.py").write_text(
        'from fastapi import FastAPI\napp = FastAPI()\n@app.get("/items")\ndef items():\n    return []\n'
    )
    source.index.add(["api.py"])
    author = git.Actor("test", "test@example.org")
    head = source.index.commit("fixture", author=author, committer=author)
    async with async_session() as db:
        db.add(Repo(id=1, name="unused/name", git_url=source.working_dir, status="parsing"))
        await db.commit()

    async def wait_for_status(expected):
        async with asyncio.timeout(20):
            while True:
                async with async_session() as db:
                    repo = await db.get(Repo, 1)
                    if repo.status == expected:
                        return repo
                await asyncio.sleep(0.05)

    stop = asyncio.Event()
    with repo_lock(1):
        worker = asyncio.create_task(run_worker(stop))
        await asyncio.sleep(0.1)
        async with async_session() as db:
            assert (await db.get(Repo, 1)).status == "parsing"
    try:
        published = await wait_for_status("completed")
        assert published.analysis_commit == head.hexsha
        assert published.analysis_id
        async with async_session() as db:
            endpoint = (await db.scalars(select(ApiEndpoint))).one()
            symbols = list(await db.scalars(select(Symbol.id).order_by(Symbol.id)))
            assert symbols
            db.add(WikiDocument(repo_id=1, api_endpoint_id=endpoint.id, content="saved"))
            await db.commit()

        async def fail_after_endpoint_replacement(*args):
            raise RuntimeError("injected publication failure")

        monkeypatch.setattr(CrossRepoDetector, "detect_call_sites", fail_after_endpoint_replacement)
        async with async_session() as db:
            await RepoService(db).trigger_parse(1)
        failed = await wait_for_status("failed")
        assert "injected publication failure" in failed.error_message
        assert failed.analysis_id == published.analysis_id
        async with async_session() as db:
            assert (await db.scalars(select(WikiDocument.content))).one() == "saved"
            assert (await db.scalars(select(ApiEndpoint.id))).one() == endpoint.id
            assert list(await db.scalars(select(Symbol.id).order_by(Symbol.id))) == symbols
    finally:
        stop.set()
        await worker
