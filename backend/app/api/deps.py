"""认证与鉴权依赖"""
from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_access_token
from app.models import User, get_db
from app.services.perm_service import PERM_REQUIRE, user_has_perm


async def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> User:
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="未登录")
    user_id = decode_access_token(auth.removeprefix("Bearer ").strip())
    if user_id is None:
        raise HTTPException(status_code=401, detail="登录已过期，请重新登录")
    user = await db.get(User, user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="账号不存在或已禁用")
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user


def require_repo_perm(perm: str):
    """工厂：返回校验项目权限的依赖。

    依赖函数声明 repo_id 参数，FastAPI 自动从路径 `{repo_id}` 解析。
    perm 取值见 perm_service.PERM_REQUIRE（repo:view / repo:edit / repo:share / repo:delete）。
    """
    if perm not in PERM_REQUIRE:
        raise ValueError(f"未知权限点: {perm}")

    async def _checker(
        repo_id: int,
        db: AsyncSession = Depends(get_db),
        user: User = Depends(get_current_user),
    ) -> User:
        if not await user_has_perm(db, user, repo_id, perm):
            raise HTTPException(status_code=403, detail="无该项目操作权限")
        return user

    return _checker
