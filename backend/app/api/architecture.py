from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.models import User, get_db
from app.schemas import ArchitectureAnalyzeRequest
from app.services.architecture_service import ArchitectureService
from app.core.logger import get_logger

router = APIRouter()
logger = get_logger("architecture")


def _parse_repo_ids(repo_ids: str) -> list[int]:
    try:
        ids = [int(x) for x in repo_ids.split(",") if x.strip()]
    except ValueError:
        raise HTTPException(status_code=400, detail="repo_ids 格式错误，应为逗号分隔的数字")
    if not ids:
        raise HTTPException(status_code=400, detail="repo_ids 不能为空")
    return ids


@router.post("/analyze")
async def analyze_architecture(
    data: ArchitectureAnalyzeRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """发起架构分析。存在未解析仓库时返回 202 并自动触发解析。"""
    logger.info(f"发起架构分析, repo_ids={data.repo_ids}, user_id={user.id}")
    service = ArchitectureService(db)
    try:
        result = await service.analyze(data.repo_ids)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if result.get("status") == "parsing":
        logger.info(f"仓库解析中，返回 202, repo_ids={data.repo_ids}")
        return JSONResponse(status_code=202, content=result)
    logger.info(f"架构分析完成, repo_ids={data.repo_ids}")
    return result


@router.get("")
async def get_architecture(
    repo_ids: str = Query(..., description="逗号分隔的仓库 ID 列表"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """查询已生成的最新架构分析结果"""
    ids = _parse_repo_ids(repo_ids)
    logger.info(f"查询架构分析结果, repo_ids={ids}")
    service = ArchitectureService(db)
    result = await service.get_analysis(ids)
    if not result:
        raise HTTPException(status_code=404, detail="暂无分析结果，请先发起分析")
    return result


@router.get("/progress")
async def get_architecture_progress(
    repo_ids: str = Query(..., description="逗号分隔的仓库 ID 列表"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """查询各仓库解析状态与进度（供前端轮询）"""
    ids = _parse_repo_ids(repo_ids)
    service = ArchitectureService(db)
    return await service.get_progress(ids)
