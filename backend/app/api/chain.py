from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from sqlalchemy import select, or_, and_, func, update, delete, case
from pydantic import BaseModel, Field
from app.models.models import CoreEntry, FlowBinding
from app.models import CallEdge
import hashlib
import json
import re
from app.models import ApiEndpoint, Symbol, Repo, User, get_db
from app.api.deps import get_current_user, require_repo_perm
from app.services.perm_service import user_has_perm, get_visible_repo_ids
from app.schemas import ChainGraphResponse, ApiEndpointResponse
from app.services.chain_service import ChainService
from app.core.logger import get_logger
from app.services.stats_service import log_operation

router = APIRouter()
logger = get_logger("chain")


def endpoint_module(ep: ApiEndpoint) -> str:
    """接口所属功能模块：优先类名（控制器/类），否则取路由首个有语义的非参数段（跳过 api/版本号）"""
    if ep.class_name:
        return ep.class_name
    for seg in (ep.route_path or "").strip("/").split("/"):
        if not seg or seg.startswith("{"):
            continue
        if seg.lower() == "api" or re.fullmatch(r"v\d+", seg, re.IGNORECASE):
            continue
        return seg
    return "其他"


@router.get("/repos/{repo_id}/endpoints", response_model=list[ApiEndpointResponse])
async def list_endpoints(
    repo_id: int,
    search: str | None = Query(None, description="模糊搜索关键词（支持 类名.方法名 格式）"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_repo_perm("repo:view")),
):
    logger.info(f"获取接口列表, repo_id={repo_id}, search={search}")
    stmt = select(ApiEndpoint, Symbol.file_path, Symbol.name, Symbol.signature).outerjoin(
        Symbol, and_(Symbol.id == ApiEndpoint.symbol_id, Symbol.repo_id == repo_id)
    ).where(ApiEndpoint.repo_id == repo_id)

    if search:
        search_pattern = f"%{search}%"

        # 支持 "类名.方法名" 格式搜索
        if "." in search:
            class_part, method_part = search.split(".", 1)
            class_pattern = f"%{class_part}%"
            method_pattern = f"%{method_part}%"
            # route_path 包含 "类名/方法名" 的模式
            stmt = stmt.where(
                or_(
                    # 精确匹配: 类名+方法名
                    and_(
                        ApiEndpoint.class_name.ilike(class_pattern),
                        or_(
                            ApiEndpoint.route_path.ilike(method_pattern),
                            ApiEndpoint.description.ilike(method_pattern),
                            ApiEndpoint.bean_name.ilike(method_pattern),
                        ),
                    ),
                    # 兜底: 整体模糊
                    ApiEndpoint.route_path.ilike(search_pattern),
                    ApiEndpoint.description.ilike(search_pattern),
                )
            )
        else:
            stmt = stmt.where(
                or_(
                    ApiEndpoint.route_path.ilike(search_pattern),
                    ApiEndpoint.description.ilike(search_pattern),
                    ApiEndpoint.class_name.ilike(search_pattern),
                    ApiEndpoint.bean_name.ilike(search_pattern),
                )
            )

    result = await db.execute(stmt)
    pins = {p.entry_key: p.module for p in await db.scalars(select(CoreEntry).where(CoreEntry.repo_id == repo_id))}
    endpoints = []
    for ep, path, name, signature in result:
        item = ApiEndpointResponse.model_validate(ep)
        item.core_module = pins.get(entry_key(ep, path, name, signature))
        endpoints.append(item)
    return sorted(endpoints, key=lambda ep: (ep.core_module is None, ep.core_module or endpoint_module(ep), ep.route_path or ""))


def entry_key(ep, path, name, signature):
    identity = [ep.http_method, ep.route_path, ep.class_name, path, name, signature]
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()


class EntryModule(BaseModel):
    module: str = Field(max_length=120)


@router.put("/repos/{repo_id}/endpoints/{endpoint_id}/core")
async def set_core(repo_id: int, endpoint_id: int, body: EntryModule,
                   db: AsyncSession = Depends(get_db), user: User = Depends(require_repo_perm("repo:edit"))):
    ep = await db.get(ApiEndpoint, endpoint_id)
    if not ep or ep.repo_id != repo_id:
        raise HTTPException(404, "接口不存在")
    sym = await db.get(Symbol, ep.symbol_id)
    if not sym or sym.repo_id != repo_id:
        raise HTTPException(409, "请先重新解析入口")
    key = entry_key(ep, sym.file_path, sym.name, sym.signature)
    module = body.module.strip()
    where = (CoreEntry.repo_id == repo_id, CoreEntry.entry_key == key)
    if not module:
        await db.execute(delete(CoreEntry).where(*where))
    else:
        result = await db.execute(update(CoreEntry).where(*where).values(module=module))
        if not result.rowcount:
            try:
                async with db.begin_nested():
                    db.add(CoreEntry(repo_id=repo_id, entry_key=key, module=module))
                    await db.flush()
            except IntegrityError:
                await db.execute(update(CoreEntry).where(*where).values(module=module))
    await db.commit()
    return {"core_module": module or None}


@router.get("/repos/{repo_id}/symbols/{symbol_id}/calls")
async def direct_calls(repo_id: int, symbol_id: int, search: str = Query("", max_length=200),
                       offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                       analysis_id: str | None = Query(None, max_length=32),
                       db: AsyncSession = Depends(get_db), user: User = Depends(require_repo_perm("repo:view"))):
    published = await db.scalar(select(Repo.analysis_id).where(Repo.id == repo_id))
    if analysis_id and published != analysis_id:
        raise HTTPException(409, "仓库已重新解析，请重新打开接口或重新生成切片")
    caller = await db.get(Symbol, symbol_id)
    if not caller or caller.repo_id != repo_id:
        raise HTTPException(404, "符号不存在")
    query = select(CallEdge.id, Symbol.id.label("symbol_id"), Symbol.name, Symbol.parent_name,
                   Symbol.file_path, Symbol.start_line, Symbol.code_snippet, CallEdge.call_type,
                   CallEdge.call_site_line, CallEdge.condition).join(Symbol, Symbol.id == CallEdge.callee_id).where(
        CallEdge.repo_id == repo_id, Symbol.repo_id == repo_id, CallEdge.caller_id == symbol_id)
    if search.strip():
        query = query.where(or_(*(c.icontains(search.strip(), autoescape=True) for c in (
            Symbol.name, Symbol.parent_name, Symbol.file_path, CallEdge.condition, Symbol.description))))
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = await db.execute(query.order_by(CallEdge.call_site_line, CallEdge.id).offset(offset).limit(limit))
    bindings = list(await db.scalars(select(FlowBinding).where(
        FlowBinding.repo_id == repo_id, FlowBinding.symbol_id == symbol_id, FlowBinding.direction == "send")))
    boundaries = []
    if bindings:
        visible = await get_visible_repo_ids(db, user)
        for binding in bindings:
            targets = select(Symbol.id, Symbol.repo_id, Symbol.name, Symbol.file_path, FlowBinding.line,
                             FlowBinding.evidence, Repo.analysis_id, Repo.name.label("repo_name")).join(
                FlowBinding, and_(FlowBinding.symbol_id == Symbol.id, FlowBinding.repo_id == Symbol.repo_id)
            ).join(Repo, Repo.id == Symbol.repo_id).where(
                FlowBinding.direction == "receive", FlowBinding.transport == binding.transport,
                FlowBinding.channel == binding.channel)
            if visible is not None:
                targets = targets.where(Symbol.repo_id.in_(visible))
            candidates = await db.execute(targets.order_by(Repo.id, Symbol.id))
            boundaries.append({"transport": binding.transport, "channel": binding.channel,
                               "line": binding.line, "evidence": binding.evidence,
                               "targets": [dict(row) for row in candidates.mappings()]})
    return {"total": total, "analysis_id": published, "caller_file": caller.file_path, "boundaries": boundaries,
            "items": [dict(row) for row in rows.mappings()]}


@router.get("/endpoints/{endpoint_id}/graph", response_model=ChainGraphResponse)
async def get_chain_graph(
    endpoint_id: int,
    depth: int | None = Query(None, ge=0, le=256),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    endpoint = await db.get(ApiEndpoint, endpoint_id)
    if endpoint and not await user_has_perm(db, user, endpoint.repo_id, "repo:view"):
        raise HTTPException(status_code=403, detail="无该项目操作权限")
    logger.info(f"获取链路图, endpoint_id={endpoint_id}")
    service = ChainService(db)
    graph = await service.build_chain_graph(endpoint_id, depth)
    if not graph:
        logger.warning(f"链路图未找到, endpoint_id={endpoint_id}")
        raise HTTPException(status_code=404, detail="链路图未找到")
    logger.info(f"获取链路图完成, endpoint_id={endpoint_id}")
    # 统计埋点：记录一次接口链路图查看
    await log_operation(
        "endpoint_view",
        repo_id=endpoint.repo_id if endpoint else None,
        api_endpoint_id=endpoint_id,
        detail=f"查看链路图 {endpoint.route_path or endpoint_id}" if endpoint else f"查看链路图 {endpoint_id}",
    )
    return graph


@router.get("/repos/{repo_id}/symbols", response_model=list[dict])
async def list_symbols(
    repo_id: int,
    search: str | None = Query(None, description="模糊搜索类名.方法名"),
    kind: str | None = Query(None, description="符号类型过滤: class/method/function"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_repo_perm("repo:view")),
):
    """搜索符号列表，支持 类名.方法名 格式"""
    logger.info(f"搜索符号, repo_id={repo_id}, search={search}, kind={kind}")

    stmt = select(Symbol).where(Symbol.repo_id == repo_id)

    if kind:
        kinds = [k.strip() for k in kind.split(",")]
        stmt = stmt.where(Symbol.kind.in_(kinds))

    if search:
        search_pattern = f"%{search}%"
        if "." in search:
            class_part, method_part = search.split(".", 1)
            stmt = stmt.where(
                or_(
                    and_(
                        Symbol.parent_name.ilike(f"%{class_part}%"),
                        Symbol.name.ilike(f"%{method_part}%"),
                    ),
                    Symbol.name.ilike(search_pattern),
                    Symbol.file_path.ilike(search_pattern),
                )
            )
        else:
            stmt = stmt.where(
                or_(
                    Symbol.name.ilike(search_pattern),
                    Symbol.parent_name.ilike(search_pattern),
                    Symbol.file_path.ilike(search_pattern),
                )
            )

        exact = Symbol.name.ilike(search)
        if "." in search:
            exact = and_(Symbol.parent_name.ilike(class_part), Symbol.name.ilike(method_part))
        stmt = stmt.order_by(case((exact, 0), else_=1))
    stmt = stmt.order_by(Symbol.file_path, Symbol.start_line, Symbol.id).limit(100)
    result = await db.execute(stmt)
    symbols = result.scalars().all()

    return [
        {
            "id": s.id,
            "name": s.name,
            "kind": s.kind,
            "parent_name": s.parent_name,
            "file_path": s.file_path,
            "start_line": s.start_line,
            "end_line": s.end_line,
            "display_name": f"{s.parent_name}.{s.name}" if s.parent_name else s.name,
        }
        for s in symbols
    ]


@router.get("/repos/{repo_id}/symbols/{symbol_id}/graph", response_model=ChainGraphResponse)
async def get_symbol_chain_graph(
    repo_id: int,
    symbol_id: int,
    max_depth: int = Query(10, description="最大追踪深度"),
    max_nodes: int = Query(50, description="最大节点数"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_repo_perm("repo:view")),
):
    """根据符号 ID 直接生成下游链路图"""
    logger.info(f"获取符号链路图, repo_id={repo_id}, symbol_id={symbol_id}")

    # 验证符号存在
    symbol = await db.get(Symbol, symbol_id)
    if not symbol or symbol.repo_id != repo_id:
        raise HTTPException(status_code=404, detail="符号未找到")

    service = ChainService(db)
    graph = await service.build_symbol_chain_graph(symbol_id, repo_id, max_depth, max_nodes)
    if not graph:
        raise HTTPException(status_code=404, detail="链路图未找到")
    return graph
