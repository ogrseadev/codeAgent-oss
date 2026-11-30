from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.logger import get_logger
from app.models import User, get_db
from app.schemas.schemas import FeatureFlowAnalyzeRequest
from app.services.feature_flow_service import FeatureFlowService
from app.services.stats_service import log_operation

router = APIRouter()
logger = get_logger("feature_flow")


def _parse_repo_ids(repo_ids: str) -> list[int]:
    try:
        ids = [int(x) for x in repo_ids.split(",") if x.strip()]
    except ValueError:
        raise HTTPException(status_code=400, detail="repo_ids 格式错误，应为逗号分隔的数字")
    if not ids:
        raise HTTPException(status_code=400, detail="repo_ids 不能为空")
    return ids


@router.post("/analyze")
async def analyze_feature_flow(
    data: FeatureFlowAnalyzeRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """发起功能流程切片分析。存在未解析仓库时返回 202 并自动触发解析。"""
    logger.info(f"发起功能流程分析, repo_ids={data.repo_ids}, query={data.query[:50]}, user_id={user.id}")
    service = FeatureFlowService(db)
    try:
        result = await service.analyze(data.repo_ids, data.query, data.anchor_limit)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if result.get("status") == "parsing":
        logger.info(f"仓库解析中，返回 202, repo_ids={data.repo_ids}")
        return JSONResponse(status_code=202, content=result)

    await log_operation("feature_flow_analyze", detail=f"功能流程分析: {data.query[:100]}")
    return result


@router.get("/list")
async def list_feature_flows(
    repo_ids: str = Query(..., description="逗号分隔的仓库 ID 列表"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """查询某仓库组合下的历史功能流程列表"""
    ids = _parse_repo_ids(repo_ids)
    service = FeatureFlowService(db)
    return await service.list_flows(ids)


@router.get("/{flow_id}")
async def get_feature_flow(
    flow_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """查询单个功能流程的完整内容"""
    service = FeatureFlowService(db)
    result = await service.get_flow(flow_id)
    if not result:
        raise HTTPException(status_code=404, detail="功能流程不存在")
    return result


@router.delete("/{flow_id}")
async def delete_feature_flow(
    flow_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """删除一条功能流程记录"""
    service = FeatureFlowService(db)
    if not await service.delete_flow(flow_id):
        raise HTTPException(status_code=404, detail="功能流程不存在")
    return {"status": "deleted"}
