"""分享目标只读接口（登录即可访问，供分享弹窗选择目标）

管理操作（增删改）见 admin.py，仅系统管理员可用。
"""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User, Organization, Department, Role, RoleMember, get_db
from app.api.deps import get_current_user
from app.schemas import OrganizationResponse, DepartmentResponse, RoleResponse, UserBriefResponse

router = APIRouter()


@router.get("/orgs", response_model=list[OrganizationResponse])
async def list_orgs(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    orgs = (await db.execute(select(Organization).order_by(Organization.id))).scalars().all()
    return orgs


@router.get("/departments", response_model=list[DepartmentResponse])
async def list_departments(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """全部部门平铺返回（含 org_id），前端按组织分组构建树"""
    depts = (await db.execute(select(Department).order_by(Department.id))).scalars().all()
    return depts


@router.get("/roles", response_model=list[RoleResponse])
async def list_roles(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    roles = (await db.execute(select(Role).order_by(Role.id))).scalars().all()
    members = (await db.execute(select(RoleMember))).scalars().all()
    counts: dict[int, int] = {}
    for m in members:
        counts[m.role_id] = counts.get(m.role_id, 0) + 1
    return [
        RoleResponse(
            id=r.id, name=r.name, description=r.description,
            member_count=counts.get(r.id, 0), created_at=r.created_at,
        )
        for r in roles
    ]


@router.get("/users", response_model=list[UserBriefResponse])
async def list_users(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    users = (await db.execute(
        select(User).where(User.is_active == True).order_by(User.id)  # noqa: E712
    )).scalars().all()
    return users
