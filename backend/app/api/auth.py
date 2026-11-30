"""认证接口：登录、当前用户、修改密码"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, hash_password, verify_password
from app.models import User, get_db
from app.api.deps import get_current_user
from app.schemas import (
    LoginRequest, LoginResponse, UserResponse,
    ChangePasswordRequest,
)
from app.core.logger import get_logger

router = APIRouter()
logger = get_logger("auth")


@router.post("/login", response_model=LoginResponse)
async def login(data: LoginRequest, db: AsyncSession = Depends(get_db)):
    user = (await db.execute(
        select(User).where(User.username == data.username)
    )).scalar_one_or_none()

    if not user or not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="账号已禁用，请联系管理员")

    token = create_access_token(user.id)
    logger.info(f"用户登录成功, user_id={user.id}, username={user.username}")
    return LoginResponse(access_token=token, user=UserResponse.model_validate(user))


@router.get("/me", response_model=UserResponse)
async def get_me(user: User = Depends(get_current_user)):
    return user


@router.post("/change-password")
async def change_password(
    data: ChangePasswordRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not verify_password(data.old_password, user.password_hash):
        raise HTTPException(status_code=400, detail="原密码错误")
    if len(data.new_password) < 6:
        raise HTTPException(status_code=400, detail="新密码长度不能少于 6 位")

    user.password_hash = hash_password(data.new_password)
    db.add(user)
    await db.commit()
    logger.info(f"用户修改密码成功, user_id={user.id}")
    return {"message": "密码修改成功"}
