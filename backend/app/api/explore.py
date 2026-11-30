import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.logger import get_logger
from app.models import Repo
from app.models.database import async_session
from app.services.explore_service import ExploreService
from app.services.stats_service import log_operation

router = APIRouter()
logger = get_logger("explore")


@router.websocket("/ws")
async def websocket_explore(websocket: WebSocket):
    """实时探索分析（路线3：LLM Agentic 探索）。

    客户端发送: {"question": str, "repo_ids": [int]}
    服务端推送: step(工具调用) / chunk(回答分片) / done / error
    """
    from app.core.security import decode_access_token
    from app.models import User

    token = websocket.query_params.get("token")
    user_id = decode_access_token(token) if token else None
    if not user_id:
        await websocket.accept()
        await websocket.send_text(json.dumps({"type": "error", "content": "未登录或登录已过期，请重新登录"}))
        await websocket.close()
        return

    async with async_session() as auth_db:
        user = await auth_db.get(User, user_id)
        if not user or not user.is_active:
            await websocket.accept()
            await websocket.send_text(json.dumps({"type": "error", "content": "账号不存在或已禁用"}))
            await websocket.close()
            return

    await websocket.accept()
    logger.info(f"实时探索 WebSocket 连接建立, user_id={user_id}")

    try:
        while True:
            data = await websocket.receive_text()
            request = json.loads(data)
            question = (request.get("question") or "").strip()
            repo_ids = sorted(set(request.get("repo_ids") or []))

            if not question or not repo_ids:
                await websocket.send_text(json.dumps({
                    "type": "error", "content": "请选择仓库并输入问题",
                }))
                continue

            logger.info(f"收到探索请求, repo_ids={repo_ids}, question={question[:50]}")

            async with async_session() as db:
                repos = []
                for rid in repo_ids:
                    repo = await db.get(Repo, rid)
                    if repo:
                        repos.append(repo)
                if len(repos) != len(repo_ids):
                    await websocket.send_text(json.dumps({
                        "type": "error", "content": "存在无效的仓库，请刷新后重试",
                    }))
                    continue
                not_ready = [r.name for r in repos if r.status != "completed"]
                if not_ready:
                    await websocket.send_text(json.dumps({
                        "type": "error",
                        "content": f"仓库 {', '.join(not_ready)} 尚未完成解析，请先在仓库列表触发解析",
                    }))
                    continue

                service = ExploreService(db=db, repo_ids=repo_ids)
                try:
                    async for event in service.explore(question):
                        await websocket.send_text(json.dumps(event, ensure_ascii=False))
                    await log_operation("explore_query", detail=f"实时探索: {question[:100]}")
                except Exception as e:
                    logger.error(f"探索处理异常, error={e}")
                    await websocket.send_text(json.dumps({
                        "type": "error", "content": "探索分析失败，请稍后重试",
                    }))

    except WebSocketDisconnect:
        logger.info("实时探索 WebSocket 连接断开")
