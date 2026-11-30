"""管理后台接口（仅系统管理员）：用户 / 组织 / 部门 / 用户组"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, delete as sa_delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models import (
    User, Organization, Department, Role, RoleMember, RepoShare, get_db,
)
from app.api.deps import require_admin
from app.schemas import (
    UserCreate, UserUpdate, UserResponse,
    OrganizationCreate, OrganizationUpdate, OrganizationResponse,
    DepartmentCreate, DepartmentUpdate, DepartmentResponse,
    RoleCreate, RoleUpdate, RoleResponse, RoleMembersUpdate,
)
from app.core.logger import get_logger

router = APIRouter()
logger = get_logger("admin")


# ===== 用户管理 =====

@router.get("/users", response_model=list[UserResponse])
async def admin_list_users(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    users = (await db.execute(select(User).order_by(User.id))).scalars().all()
    return users


@router.post("/users", response_model=UserResponse, status_code=201)
async def admin_create_user(
    data: UserCreate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    exists = (await db.execute(
        select(User.id).where(User.username == data.username)
    )).scalar_one_or_none()
    if exists:
        raise HTTPException(status_code=400, detail="用户名已存在")
    if len(data.password) < 6:
        raise HTTPException(status_code=400, detail="初始密码长度不能少于 6 位")

    user = User(
        username=data.username,
        password_hash=hash_password(data.password),
        display_name=data.display_name,
        email=data.email,
        dept_id=data.dept_id,
        is_admin=data.is_admin,
        is_active=True,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    logger.info(f"管理员创建用户, user_id={user.id}, username={user.username}, operator={admin.username}")
    return user


@router.patch("/users/{user_id}", response_model=UserResponse)
async def admin_update_user(
    user_id: int,
    data: UserUpdate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    if data.display_name is not None:
        user.display_name = data.display_name
    if data.email is not None:
        user.email = data.email
    if data.dept_id is not None:
        user.dept_id = data.dept_id
    if data.is_admin is not None:
        if user.id == admin.id and not data.is_admin:
            raise HTTPException(status_code=400, detail="不能取消自己的管理员权限")
        user.is_admin = data.is_admin
    if data.is_active is not None:
        if user.id == admin.id and not data.is_active:
            raise HTTPException(status_code=400, detail="不能禁用自己")
        user.is_active = data.is_active
    if data.password is not None:
        if len(data.password) < 6:
            raise HTTPException(status_code=400, detail="密码长度不能少于 6 位")
        user.password_hash = hash_password(data.password)

    db.add(user)
    await db.commit()
    await db.refresh(user)
    logger.info(f"管理员更新用户, user_id={user_id}, operator={admin.username}")
    return user


@router.delete("/users/{user_id}")
async def admin_delete_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user.id == admin.id:
        raise HTTPException(status_code=400, detail="不能删除自己")

    # 清理关联：用户组成员、以该用户为目标的分享
    await db.execute(sa_delete(RoleMember).where(RoleMember.user_id == user_id))
    await db.execute(sa_delete(RepoShare).where(
        (RepoShare.target_type == "user") & (RepoShare.target_id == user_id)
    ))
    await db.delete(user)
    await db.commit()
    logger.info(f"管理员删除用户, user_id={user_id}, operator={admin.username}")
    return {"message": "删除成功"}


# ===== 组织管理 =====

@router.get("/organizations", response_model=list[OrganizationResponse])
async def admin_list_orgs(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    orgs = (await db.execute(select(Organization).order_by(Organization.id))).scalars().all()
    return orgs


@router.post("/organizations", response_model=OrganizationResponse, status_code=201)
async def admin_create_org(
    data: OrganizationCreate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    org = Organization(name=data.name, code=data.code)
    db.add(org)
    await db.commit()
    await db.refresh(org)
    return org


@router.patch("/organizations/{org_id}", response_model=OrganizationResponse)
async def admin_update_org(
    org_id: int,
    data: OrganizationUpdate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    org = await db.get(Organization, org_id)
    if not org:
        raise HTTPException(status_code=404, detail="组织不存在")
    if data.name is not None:
        org.name = data.name
    if data.code is not None:
        org.code = data.code
    db.add(org)
    await db.commit()
    await db.refresh(org)
    return org


@router.delete("/organizations/{org_id}")
async def admin_delete_org(
    org_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    org = await db.get(Organization, org_id)
    if not org:
        raise HTTPException(status_code=404, detail="组织不存在")

    dept_ids = [d.id for d in (await db.execute(
        select(Department.id).where(Department.org_id == org_id)
    )).scalars().all()]

    # 清理关联：该组织下所有部门的分享、部门；用户归属置空
    if dept_ids:
        await db.execute(sa_delete(RepoShare).where(
            (RepoShare.target_type == "dept") & RepoShare.target_id.in_(dept_ids)
        ))
        await db.execute(sa_delete(Department).where(Department.id.in_(dept_ids)))
        await db.execute(sa_delete(RepoShare).where(
            (RepoShare.target_type == "org") & (RepoShare.target_id == org_id)
        ))
    await db.delete(org)
    await db.commit()
    logger.info(f"管理员删除组织, org_id={org_id}, operator={admin.username}")
    return {"message": "删除成功"}


# ===== 部门管理 =====

@router.get("/organizations/{org_id}/departments", response_model=list[DepartmentResponse])
async def admin_list_departments(
    org_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """返回某组织的部门树"""
    depts = (await db.execute(
        select(Department).where(Department.org_id == org_id).order_by(Department.id)
    )).scalars().all()
    nodes = {d.id: DepartmentResponse(
        id=d.id, org_id=d.org_id, parent_id=d.parent_id, name=d.name, children=[],
    ) for d in depts}
    roots: list[DepartmentResponse] = []
    for d in depts:
        node = nodes[d.id]
        if d.parent_id and d.parent_id in nodes:
            nodes[d.parent_id].children.append(node)
        else:
            roots.append(node)
    return roots


async def _check_parent_cycle(db: AsyncSession, dept_id: int, new_parent_id: int) -> bool:
    """校验新父部门不会形成环（新父的祖先链上不能出现自己）"""
    cur = new_parent_id
    for _ in range(100):
        if cur == dept_id:
            return False
        if cur is None:
            return True
        dept = await db.get(Department, cur)
        cur = dept.parent_id if dept else None
    return False


@router.post("/departments", response_model=DepartmentResponse, status_code=201)
async def admin_create_dept(
    data: DepartmentCreate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    org = await db.get(Organization, data.org_id)
    if not org:
        raise HTTPException(status_code=400, detail="所属组织不存在")
    if data.parent_id:
        parent = await db.get(Department, data.parent_id)
        if not parent or parent.org_id != data.org_id:
            raise HTTPException(status_code=400, detail="父部门不存在或不属于该组织")

    dept = Department(org_id=data.org_id, parent_id=data.parent_id, name=data.name)
    db.add(dept)
    await db.commit()
    await db.refresh(dept)
    return dept


@router.patch("/departments/{dept_id}", response_model=DepartmentResponse)
async def admin_update_dept(
    dept_id: int,
    data: DepartmentUpdate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    dept = await db.get(Department, dept_id)
    if not dept:
        raise HTTPException(status_code=404, detail="部门不存在")
    if data.name is not None:
        dept.name = data.name
    if data.parent_id is not None:
        if data.parent_id == dept_id:
            raise HTTPException(status_code=400, detail="父部门不能是自己")
        if data.parent_id:
            parent = await db.get(Department, data.parent_id)
            if not parent or parent.org_id != dept.org_id:
                raise HTTPException(status_code=400, detail="父部门不存在或不属于同一组织")
            if not await _check_parent_cycle(db, dept_id, data.parent_id):
                raise HTTPException(status_code=400, detail="不能将部门移动到自己的子部门下")
        dept.parent_id = data.parent_id
    db.add(dept)
    await db.commit()
    await db.refresh(dept)
    return dept


async def _collect_subtree_ids(db: AsyncSession, root_id: int) -> list[int]:
    """收集部门及其全部子孙 ID"""
    all_depts = (await db.execute(select(Department))).scalars().all()
    children_map: dict[int, list[int]] = {}
    for d in all_depts:
        if d.parent_id:
            children_map.setdefault(d.parent_id, []).append(d.id)
    ids: list[int] = []
    stack = [root_id]
    while stack:
        cur = stack.pop()
        ids.append(cur)
        stack.extend(children_map.get(cur, []))
    return ids


@router.delete("/departments/{dept_id}")
async def admin_delete_dept(
    dept_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    dept = await db.get(Department, dept_id)
    if not dept:
        raise HTTPException(status_code=404, detail="部门不存在")

    subtree = await _collect_subtree_ids(db, dept_id)
    # 子部门上提一级（保留人员与下级结构），仅删除当前部门
    children = (await db.execute(
        select(Department).where(Department.parent_id == dept_id)
    )).scalars().all()
    for c in children:
        c.parent_id = dept.parent_id
        db.add(c)
    # 该部门用户的归属置空
    users = (await db.execute(select(User).where(User.dept_id == dept_id))).scalars().all()
    for u in users:
        u.dept_id = None
        db.add(u)
    # 清理以该部门（及子树，防御性）为目标的分享
    await db.execute(sa_delete(RepoShare).where(
        (RepoShare.target_type == "dept") & RepoShare.target_id.in_(subtree)
    ))
    await db.delete(dept)
    await db.commit()
    logger.info(f"管理员删除部门, dept_id={dept_id}, operator={admin.username}")
    return {"message": "删除成功"}


# ===== 用户组管理 =====

@router.get("/roles", response_model=list[RoleResponse])
async def admin_list_roles(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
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


@router.post("/roles", response_model=RoleResponse, status_code=201)
async def admin_create_role(
    data: RoleCreate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    role = Role(name=data.name, description=data.description)
    db.add(role)
    await db.commit()
    await db.refresh(role)
    return RoleResponse(
        id=role.id, name=role.name, description=role.description,
        member_count=0, created_at=role.created_at,
    )


@router.patch("/roles/{role_id}", response_model=RoleResponse)
async def admin_update_role(
    role_id: int,
    data: RoleUpdate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    role = await db.get(Role, role_id)
    if not role:
        raise HTTPException(status_code=404, detail="用户组不存在")
    if data.name is not None:
        role.name = data.name
    if data.description is not None:
        role.description = data.description
    db.add(role)
    await db.commit()
    await db.refresh(role)
    count = (await db.execute(
        select(RoleMember.id).where(RoleMember.role_id == role_id)
    )).scalars().all()
    return RoleResponse(
        id=role.id, name=role.name, description=role.description,
        member_count=len(count), created_at=role.created_at,
    )


@router.delete("/roles/{role_id}")
async def admin_delete_role(
    role_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    role = await db.get(Role, role_id)
    if not role:
        raise HTTPException(status_code=404, detail="用户组不存在")
    await db.execute(sa_delete(RoleMember).where(RoleMember.role_id == role_id))
    await db.execute(sa_delete(RepoShare).where(
        (RepoShare.target_type == "role") & (RepoShare.target_id == role_id)
    ))
    await db.delete(role)
    await db.commit()
    logger.info(f"管理员删除用户组, role_id={role_id}, operator={admin.username}")
    return {"message": "删除成功"}


@router.get("/roles/{role_id}/members")
async def admin_get_role_members(
    role_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    role = await db.get(Role, role_id)
    if not role:
        raise HTTPException(status_code=404, detail="用户组不存在")
    user_ids = (await db.execute(
        select(RoleMember.user_id).where(RoleMember.role_id == role_id)
    )).scalars().all()
    return {"user_ids": user_ids}


@router.put("/roles/{role_id}/members")
async def admin_set_role_members(
    role_id: int,
    data: RoleMembersUpdate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    role = await db.get(Role, role_id)
    if not role:
        raise HTTPException(status_code=404, detail="用户组不存在")
    # 全量覆盖
    await db.execute(sa_delete(RoleMember).where(RoleMember.role_id == role_id))
    for uid in dict.fromkeys(data.user_ids):  # 去重
        user = await db.get(User, uid)
        if not user:
            raise HTTPException(status_code=400, detail=f"用户不存在, user_id={uid}")
        db.add(RoleMember(role_id=role_id, user_id=uid))
    await db.commit()
    logger.info(f"管理员更新用户组成员, role_id={role_id}, count={len(data.user_ids)}")
    return {"message": "成员已更新"}
