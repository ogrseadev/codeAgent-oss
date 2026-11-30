from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models import WikiDocument, ApiEndpoint, User, get_db
from app.api.deps import get_current_user
from app.services.perm_service import user_has_perm
from app.schemas import WikiGenerateRequest, WikiResponse
from app.services.wiki_service import WikiService
from app.services.stats_service import log_operation
from app.core.logger import get_logger

router = APIRouter()
logger = get_logger("wiki")


async def _require_endpoint_perm(db: AsyncSession, user: User, endpoint_id: int, perm: str):
    """通过接口定位所属仓库并校验权限"""
    endpoint = await db.get(ApiEndpoint, endpoint_id)
    if not endpoint:
        raise HTTPException(status_code=404, detail="接口不存在")
    if not await user_has_perm(db, user, endpoint.repo_id, perm):
        raise HTTPException(status_code=403, detail="无该项目操作权限")


@router.post("/generate", response_model=WikiResponse)
async def generate_wiki(
    data: WikiGenerateRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    await _require_endpoint_perm(db, user, data.api_endpoint_id, "repo:edit")
    logger.info(f"生成Wiki文档, api_endpoint_id={data.api_endpoint_id}, user_id={user.id}")
    service = WikiService(db)
    wiki = await service.generate_wiki(data.api_endpoint_id)
    if not wiki:
        logger.error(f"Wiki文档生成失败, api_endpoint_id={data.api_endpoint_id}")
        raise HTTPException(status_code=500, detail="文档生成失败")
    logger.info(f"Wiki文档生成成功, api_endpoint_id={data.api_endpoint_id}")
    await log_operation("wiki_generate", repo_id=wiki.repo_id, api_endpoint_id=data.api_endpoint_id,
                         detail=f"生成 Wiki 文档 v{wiki.version}")
    return wiki


@router.get("/endpoints/{endpoint_id}", response_model=WikiResponse)
async def get_wiki(
    endpoint_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    await _require_endpoint_perm(db, user, endpoint_id, "repo:view")
    logger.info(f"获取Wiki文档, endpoint_id={endpoint_id}")
    result = await db.execute(
        select(WikiDocument)
        .where(WikiDocument.api_endpoint_id == endpoint_id)
        .order_by(WikiDocument.version.desc())
        .limit(1)
    )
    wiki = result.scalar_one_or_none()
    if not wiki:
        logger.warning(f"Wiki文档未找到, endpoint_id={endpoint_id}")
        raise HTTPException(status_code=404, detail="文档未找到")
    return wiki
