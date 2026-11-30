from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Repo, User, Organization, Department, Role, RepoShare, get_db
from app.api.deps import get_current_user, require_repo_perm
from app.schemas import (
    RepoCreate, RepoResponse, ShareItem, ShareResponse, MyPermResponse,
)
from app.services.repo_service import RepoService
from app.services.perm_service import get_user_repo_perm, get_visible_repo_ids
from app.services.stats_service import log_operation
from app.core.logger import get_logger

router = APIRouter()
logger = get_logger("repo")


async def _repo_response(repo: Repo, db: AsyncSession, user: User) -> RepoResponse:
    resp = RepoResponse.model_validate(repo)
    resp.my_perm = await get_user_repo_perm(db, user, repo.id)
    return resp


@router.get("", response_model=list[RepoResponse])
async def list_repos(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    logger.info(f"获取仓库列表, user_id={user.id}")
    visible_ids = await get_visible_repo_ids(db, user)
    result = await db.execute(
        select(Repo).where(Repo.id.in_(visible_ids or {0})).order_by(Repo.updated_at.desc())
    )
    repos = result.scalars().all()
    logger.info(f"获取仓库列表完成, 共 {len(repos)} 个, user_id={user.id}")
    return [await _repo_response(r, db, user) for r in repos]


@router.get("/{repo_id}", response_model=RepoResponse)
async def get_repo(
    repo_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_repo_perm("repo:view")),
):
    logger.info(f"获取仓库详情, repo_id={repo_id}")
    repo = await db.get(Repo, repo_id)
    if not repo:
        logger.warning(f"仓库不存在, repo_id={repo_id}")
        raise HTTPException(status_code=404, detail="仓库不存在")
    return await _repo_response(repo, db, user)


@router.post("", response_model=RepoResponse)
async def create_repo(
    data: RepoCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    logger.info(f"创建仓库, git_url={data.git_url}, branch={data.branch}, user_id={user.id}")
    service = RepoService(db)
    repo = await service.create_repo(data, created_by=user.id)
    logger.info(f"创建仓库成功, repo_id={repo.id}, name={repo.name}")
    await log_operation("repo_create", repo_id=repo.id, detail=f"创建仓库 {repo.name}")
    return await _repo_response(repo, db, user)


@router.delete("/{repo_id}")
async def delete_repo(
    repo_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_repo_perm("repo:delete")),
):
    logger.info(f"删除仓库, repo_id={repo_id}, user_id={user.id}")
    repo = await db.get(Repo, repo_id)
    repo_name = repo.name if repo else None
    service = RepoService(db)
    await service.delete_repo(repo_id)
    logger.info(f"删除仓库成功, repo_id={repo_id}")
    await log_operation("repo_delete", repo_id=repo_id, detail=f"删除仓库 {repo_name or repo_id}")
    return {"message": "删除成功"}


@router.post("/{repo_id}/parse")
async def trigger_parse(
    repo_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_repo_perm("repo:edit")),
):
    logger.info(f"触发解析, repo_id={repo_id}, user_id={user.id}")
    service = RepoService(db)
    await service.trigger_parse(repo_id)
    await log_operation("parse_trigger", repo_id=repo_id, detail=f"触发解析仓库 {repo_id}")
    return {"message": "解析任务已提交"}


@router.get("/{repo_id}/status", response_model=RepoResponse)
async def get_repo_status(
    repo_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_repo_perm("repo:view")),
):
    logger.debug(f"查询仓库状态, repo_id={repo_id}")
    repo = await db.get(Repo, repo_id)
    if not repo:
        logger.warning(f"仓库不存在, repo_id={repo_id}")
        raise HTTPException(status_code=404, detail="仓库不存在")
    return await _repo_response(repo, db, user)


@router.patch("/{repo_id}/claim", response_model=RepoResponse)
async def claim_repo(
    repo_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """认领无主项目：仅系统管理员可操作，将 created_by 设为自己"""
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="仅管理员可认领无主项目")
    repo = await db.get(Repo, repo_id)
    if not repo:
        raise HTTPException(status_code=404, detail="仓库不存在")
    if repo.created_by is not None:
        raise HTTPException(status_code=400, detail="该项目已有创建者，无需认领")
    repo.created_by = user.id
    db.add(repo)
    await db.commit()
    await db.refresh(repo)
    logger.info(f"管理员认领无主项目, repo_id={repo_id}, user_id={user.id}")
    return await _repo_response(repo, db, user)


@router.get("/{repo_id}/my-perm", response_model=MyPermResponse)
async def get_my_perm(
    repo_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return MyPermResponse(perm_level=await get_user_repo_perm(db, user, repo_id))


async def _validate_share_targets(db: AsyncSession, items: list[ShareItem]):
    """校验分享目标存在且类型合法"""
    for item in items:
        if item.target_type not in ("org", "dept", "role", "user"):
            raise HTTPException(status_code=400, detail=f"无效的分享目标类型: {item.target_type}")
        if item.perm_level not in ("viewer", "editor", "manager"):
            raise HTTPException(status_code=400, detail=f"无效的权限级别: {item.perm_level}")
        model = {"org": Organization, "dept": Department, "role": Role, "user": User}[item.target_type]
        target = await db.get(model, item.target_id)
        if not target:
            raise HTTPException(
                status_code=400,
                detail=f"分享目标不存在: {item.target_type}#{item.target_id}",
            )


@router.get("/{repo_id}/shares", response_model=list[ShareResponse])
async def get_repo_shares(
    repo_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_repo_perm("repo:share")),
):
    repo = await db.get(Repo, repo_id)
    if not repo:
        raise HTTPException(status_code=404, detail="仓库不存在")
    shares = (await db.execute(
        select(RepoShare).where(RepoShare.repo_id == repo_id)
    )).scalars().all()

    # 解析目标名称
    name_map: dict[tuple[str, int], str] = {}
    for s in shares:
        model = {"org": Organization, "dept": Department, "role": Role, "user": User}[s.target_type]
        target = await db.get(model, s.target_id)
        if target:
            name = target.display_name if s.target_type == "user" else target.name
            name_map[(s.target_type, s.target_id)] = name

    return [
        ShareResponse(
            target_type=s.target_type,
            target_id=s.target_id,
            perm_level=s.perm_level,
            target_name=name_map.get((s.target_type, s.target_id)),
        )
        for s in shares
    ]


@router.put("/{repo_id}/shares")
async def put_repo_shares(
    repo_id: int,
    items: list[ShareItem],
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_repo_perm("repo:share")),
):
    """全量覆盖保存分享配置"""
    repo = await db.get(Repo, repo_id)
    if not repo:
        raise HTTPException(status_code=404, detail="仓库不存在")

    # 去重校验
    seen: set[tuple[str, int]] = set()
    for item in items:
        key = (item.target_type, item.target_id)
        if key in seen:
            raise HTTPException(
                status_code=400,
                detail=f"分享目标重复: {item.target_type}#{item.target_id}",
            )
        seen.add(key)
    await _validate_share_targets(db, items)

    # 全量覆盖
    result = await db.execute(select(RepoShare).where(RepoShare.repo_id == repo_id))
    for old in result.scalars().all():
        await db.delete(old)
    for item in items:
        db.add(RepoShare(
            repo_id=repo_id,
            target_type=item.target_type,
            target_id=item.target_id,
            perm_level=item.perm_level,
            created_by=user.id,
        ))
    await db.commit()
    logger.info(f"保存分享配置, repo_id={repo_id}, count={len(items)}, user_id={user.id}")
    return {"message": "分享配置已保存", "count": len(items)}
