from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import delete, update
from app.models.models import FileParseCache, CoreEntry, FlowBinding
from uuid import uuid4
from fastapi import HTTPException
from filelock import FileLock, Timeout
from app.models import Repo
from app.models.database import async_session
from app.schemas import RepoCreate
from app.core.logger import get_logger
import asyncio
import git
import os
from app.config import settings
from pathlib import Path

logger = get_logger("repo_service")


ACTIVE_PARSE_STATES = ("cloning", "parsing")


def repo_lock(repo_id: int) -> FileLock:
    directory = Path(settings.REPO_STORAGE_PATH).resolve() / ".locks"
    directory.mkdir(parents=True, exist_ok=True)
    return FileLock(directory / f"{repo_id}.lock", timeout=0)


def repo_directory(repo: Repo) -> Path:
    root = Path(settings.REPO_STORAGE_PATH).resolve()
    path = Path(repo.local_path) if repo.local_path else root / str(repo.id)
    # Older installations used a single directory named <id>_<display name>.
    if (path.parent.resolve() != root or path.is_symlink()
            or not (path.name == str(repo.id) or path.name.startswith(f"{repo.id}_"))):
        raise ValueError("仓库存储路径无效")
    return root / path.name


class RepoService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_repo(self, data: RepoCreate, created_by: int | None = None) -> Repo:
        name = data.name or data.git_url.rstrip("/").split("/")[-1].replace(".git", "")
        logger.info(
            f"创建仓库, name={name}, git_url={data.git_url}, branch={data.branch}, "
            f"auth_type={data.auth_type}, has_token={bool(data.auth_token)}"
        )
        repo = Repo(
            name=name,
            git_url=data.git_url,
            branch=data.branch,
            status="pending",
            auth_type=data.auth_type or "none",
            auth_username=data.auth_username,
            auth_token=data.auth_token,
            created_by=created_by,
        )
        self.db.add(repo)
        await self.db.commit()
        await self.db.refresh(repo)
        logger.info(f"仓库创建成功, repo_id={repo.id}, name={name}")
        return repo

    async def delete_repo(self, repo_id: int):
        logger.info(f"删除仓库, repo_id={repo_id}")
        repo = await self.db.get(Repo, repo_id)
        if not repo:
            logger.warning(f"删除仓库: 仓库不存在, repo_id={repo_id}")
            return
        try:
            with repo_lock(repo_id):
                path = repo_directory(repo)
                if path.exists():
                    import shutil
                    await asyncio.to_thread(shutil.rmtree, path)
                for model in (FileParseCache, CoreEntry, FlowBinding):
                    await self.db.execute(delete(model).where(model.repo_id == repo_id))
                await self.db.delete(repo)
                await self.db.commit()
        except Timeout:
            raise HTTPException(409, "解析进行中，请稍后删除")

    async def trigger_parse(self, repo_id: int):
        """Persist the request before returning. Workers resume active rows after restart."""
        await self.db.execute(
            update(Repo).where(Repo.id == repo_id, Repo.status.not_in(ACTIVE_PARSE_STATES))
            .values(status="cloning", progress=0, error_message=None)
        )
        await self.db.commit()

    @staticmethod
    async def _run_parse(repo_id: int):
        """后台执行克隆+解析，使用独立的数据库会话"""
        async with async_session() as db:
            try:
                repo = await db.get(Repo, repo_id)
                if not repo or repo.status not in ACTIVE_PARSE_STATES:
                    logger.debug(f"后台解析: 仓库不存在, repo_id={repo_id}")
                    return

                # 克隆仓库（阻塞操作放到线程池）
                local_path = str(repo_directory(repo))
                git_url = repo.git_url
                branch = repo.branch
                auth_url = RepoService._build_auth_url(
                    git_url, repo.auth_type, repo.auth_username, repo.auth_token
                )
                if not os.path.exists(local_path):
                    logger.info(
                        f"开始克隆仓库, repo_id={repo_id}, git_url={git_url}, branch={branch}, "
                        f"private={auth_url != git_url}"
                    )
                    await asyncio.to_thread(
                        RepoService._clone_with_retry, git_url, auth_url, local_path, branch
                    )
                    logger.info(f"仓库克隆完成, repo_id={repo_id}, path={local_path}")
                else:
                    # 仓库已存在，增量拉取
                    logger.info(f"仓库已存在, 尝试增量更新, repo_id={repo_id}, path={local_path}")
                    try:
                        updated = await asyncio.to_thread(
                            RepoService._incremental_pull, local_path, git_url, auth_url, branch
                        )
                        if updated:
                            logger.info(f"增量更新完成, repo_id={repo_id}")
                        else:
                            logger.info(f"重新克隆完成, repo_id={repo_id}")
                    except Exception as pull_err:
                        logger.warning(f"增量更新失败, 回退到全量克隆, repo_id={repo_id}, error={pull_err}")
                        import shutil
                        await asyncio.to_thread(shutil.rmtree, local_path, ignore_errors=True)
                        await asyncio.to_thread(
                            RepoService._clone_with_retry, git_url, auth_url, local_path, branch
                        )

                repo.local_path = local_path
                repo.status = "parsing"
                await db.commit()
                logger.info(f"状态更新为解析中, repo_id={repo_id}")

                # 触发解析
                from app.services.parser_service import ParserService
                parser = ParserService(db)
                await parser.parse_repo(repo_id, local_path)

                repo.analysis_commit = git.Repo(local_path).head.commit.hexsha
                repo.analysis_id = uuid4().hex
                repo.status = "completed"
                repo.progress = 100
                await db.commit()
                logger.info(f"解析完成, repo_id={repo_id}")

            except Exception as e:
                # 重新获取 repo 以确保 session 有效
                try:
                    await db.rollback()
                    repo = await db.get(Repo, repo_id)
                    if repo:
                        repo.status = "failed"
                        repo.error_message = str(e)
                        await db.commit()
                except Exception as commit_err:
                    logger.error(f"更新失败状态异常, repo_id={repo_id}, error={commit_err}")
                logger.error(f"解析失败, repo_id={repo_id}, error={e}")

    @staticmethod
    def _build_auth_url(git_url: str, auth_type: str | None,
                        auth_username: str | None, auth_token: str | None) -> str:
        """构造带凭据的 HTTPS URL 用于克隆/拉取私有仓库。

        - 仅对 HTTP(S) 地址且配置了 token 时生效；SSH 地址（git@host:xx）走本机密钥，原样返回。
        - 返回值仅用于 git 命令，禁止写入日志/数据库。
        """
        if auth_type != "token" or not auth_token:
            return git_url
        if not git_url.startswith(("http://", "https://")):
            return git_url
        from urllib.parse import urlparse, urlunparse, quote
        p = urlparse(git_url)
        user = quote(auth_username or "oauth2", safe="")
        token = quote(auth_token, safe="")
        netloc = f"{user}:{token}@{p.netloc}"
        return urlunparse((p.scheme, netloc, p.path, p.params, p.query, p.fragment))

    @staticmethod
    def _sanitize_err(msg: str, git_url: str, auth_url: str) -> str:
        """从错误信息中移除内嵌凭据，避免 token 写入日志/数据库/前端"""
        if auth_url != git_url and auth_url in msg:
            return msg.replace(auth_url, git_url)
        return msg

    @staticmethod
    def _clone_with_retry(git_url: str, auth_url: str, local_path: str, branch: str | None,
                          max_attempts: int = 3):
        """克隆仓库，网络临时故障（exit 128 等）自动重试；每次重试前清理残留半成品目录。

        git_url 用于日志与错误信息，auth_url 实际执行克隆（两者相同则无认证）。
        """
        import shutil
        import time
        last_err: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            try:
                git.Repo.clone_from(auth_url, local_path, branch=branch)
                # 克隆成功后将 origin 还原为干净 URL，避免 token 残留在 .git/config
                try:
                    cloned = git.Repo(local_path)
                    if cloned.remotes and cloned.remotes.origin.url != git_url:
                        cloned.remotes.origin.set_url(git_url)
                except Exception:
                    pass
                if attempt > 1:
                    logger.info(f"克隆第 {attempt} 次尝试成功, git_url={git_url}")
                return
            except Exception as e:
                last_err = Exception(RepoService._sanitize_err(str(e), git_url, auth_url))
                shutil.rmtree(local_path, ignore_errors=True)
                if attempt < max_attempts:
                    wait = attempt * 3
                    logger.warning(
                        f"克隆失败(第 {attempt}/{max_attempts} 次), {wait}s 后重试, "
                        f"git_url={git_url}, error={last_err}"
                    )
                    time.sleep(wait)
        raise last_err

    @staticmethod
    def _incremental_pull(local_path: str, git_url: str, auth_url: str,
                          branch: str | None) -> bool:
        """同步执行增量拉取，返回 True 表示增量成功，False 表示重新克隆"""
        import shutil
        existing_repo = git.Repo(local_path)
        remote_url = existing_repo.remotes.origin.url if existing_repo.remotes else ""
        if remote_url == git_url:
            # 拉取前临时切换为带凭据 URL，结束后还原，避免 token 残留在 .git/config
            use_auth = auth_url != git_url
            if use_auth:
                existing_repo.remotes.origin.set_url(auth_url)
            try:
                existing_repo.remotes.origin.fetch()
                if branch:
                    existing_repo.git.checkout(branch)
                    existing_repo.remotes.origin.pull(branch)
                else:
                    existing_repo.remotes.origin.pull()
            except Exception as e:
                raise Exception(RepoService._sanitize_err(str(e), git_url, auth_url)) from e
            finally:
                if use_auth:
                    try:
                        existing_repo.remotes.origin.set_url(git_url)
                    except Exception:
                        pass
            return True
        else:
            shutil.rmtree(local_path, ignore_errors=True)
            git.Repo.clone_from(auth_url, local_path, branch=branch)
            # 还原干净 URL
            try:
                cloned = git.Repo(local_path)
                if cloned.remotes and cloned.remotes.origin.url != git_url:
                    cloned.remotes.origin.set_url(git_url)
            except Exception:
                pass
            return False

    async def get_repo(self, repo_id: int) -> Repo | None:
        return await self.db.get(Repo, repo_id)

    async def update_repo(self, repo_id: int, **kwargs):
        logger.info(f"更新仓库, repo_id={repo_id}, fields={list(kwargs.keys())}")
        repo = await self.db.get(Repo, repo_id)
        if repo:
            for key, value in kwargs.items():
                setattr(repo, key, value)
            await self.db.commit()
            await self.db.refresh(repo)
        return repo
