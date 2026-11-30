"""项目权限计算服务

权限级别偏序：manager(2) > editor(1) > viewer(0)。
用户对项目的权限 = max(创建者、命中的所有分享记录)；系统管理员对无主项目视为 manager。
"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Repo, User, Department, RoleMember, RepoShare, PermLevel

LEVEL_ORDER = {"viewer": 0, "editor": 1, "manager": 2}
ORDER_LEVEL = {0: "viewer", 1: "editor", 2: "manager"}

# 各权限点要求的最低级别
PERM_REQUIRE = {
    "repo:view": "viewer",
    "repo:edit": "editor",
    "repo:share": "manager",
    "repo:delete": "manager",
}


def level_rank(level: str | PermLevel) -> int:
    return LEVEL_ORDER[level.value if isinstance(level, PermLevel) else level]


async def _get_dept_ancestor_ids(db: AsyncSession, dept_id: int | None) -> set[int]:
    """收集用户部门的全部祖先（含自身），用于判断「部门或其子树」命中"""
    ids: set[int] = set()
    cur = dept_id
    while cur:
        if cur in ids:
            break  # 防御环
        ids.add(cur)
        dept = await db.get(Department, cur)
        cur = dept.parent_id if dept else None
    return ids


async def get_user_repo_perm(db: AsyncSession, user: User, repo_id: int) -> str | None:
    """返回用户对项目的权限级别（viewer/editor/manager），无权限返回 None"""
    repo = await db.get(Repo, repo_id)
    if not repo:
        return None

    if repo.created_by == user.id:
        return "manager"
    if repo.created_by is None and user.is_admin:
        # 无主项目仅系统管理员可见可管理（可认领）
        return "manager"

    shares = (await db.execute(
        select(RepoShare).where(RepoShare.repo_id == repo_id)
    )).scalars().all()
    if not shares:
        return None

    best = -1
    need_roles = any(s.target_type == "role" for s in shares)
    need_depts = any(s.target_type == "dept" for s in shares)
    need_orgs = any(s.target_type == "org" for s in shares)

    user_role_ids: set[int] = set()
    if need_roles:
        rows = (await db.execute(
            select(RoleMember.user_id, RoleMember.role_id).where(RoleMember.user_id == user.id)
        )).all()
        user_role_ids = {r.role_id for r in rows}

    dept_ancestors: set[int] = set()
    if need_depts or need_orgs:
        dept_ancestors = await _get_dept_ancestor_ids(db, user.dept_id)
    user_org_ids: set[int] = set()
    if need_orgs and user.dept_id:
        for did in dept_ancestors:
            dept = await db.get(Department, did)
            if dept:
                user_org_ids.add(dept.org_id)

    for s in shares:
        hit = False
        if s.target_type == "user":
            hit = s.target_id == user.id
        elif s.target_type == "role":
            hit = s.target_id in user_role_ids
        elif s.target_type == "dept":
            hit = user.dept_id is not None and s.target_id in dept_ancestors
        elif s.target_type == "org":
            hit = s.target_id in user_org_ids
        if hit:
            best = max(best, level_rank(s.perm_level))

    return ORDER_LEVEL[best] if best >= 0 else None


async def user_has_perm(db: AsyncSession, user: User, repo_id: int, perm: str) -> bool:
    """判断用户对项目是否具备指定权限点"""
    level = await get_user_repo_perm(db, user, repo_id)
    if level is None:
        return False
    return level_rank(level) >= level_rank(PERM_REQUIRE[perm])


async def get_visible_repo_ids(db: AsyncSession, user: User) -> set[int] | None:
    """返回用户可见的项目 ID 集合；None 表示不过滤（保留扩展）"""
    repos = (await db.execute(select(Repo.id, Repo.created_by))).all()
    if not repos:
        return set()

    # 有分享的项目需要逐个判断（数量级小，直接复用 get_user_repo_perm 的命中逻辑太重，
    # 这里一次性取所有分享与用户上下文做内存过滤）
    all_shares = (await db.execute(select(RepoShare))).scalars().all()
    shares_by_repo: dict[int, list[RepoShare]] = {}
    for s in all_shares:
        shares_by_repo.setdefault(s.repo_id, []).append(s)

    user_role_ids: set[int] = set()
    if any(s.target_type == "role" for s in all_shares):
        rows = (await db.execute(
            select(RoleMember.user_id, RoleMember.role_id).where(RoleMember.user_id == user.id)
        )).all()
        user_role_ids = {r.role_id for r in rows}

    dept_ancestors = await _get_dept_ancestor_ids(db, user.dept_id)
    user_org_ids: set[int] = set()
    for did in dept_ancestors:
        dept = await db.get(Department, did)
        if dept:
            user_org_ids.add(dept.org_id)

    def _hit(s: RepoShare) -> bool:
        if s.target_type == "user":
            return s.target_id == user.id
        if s.target_type == "role":
            return s.target_id in user_role_ids
        if s.target_type == "dept":
            return user.dept_id is not None and s.target_id in dept_ancestors
        if s.target_type == "org":
            return s.target_id in user_org_ids
        return False

    visible: set[int] = set()
    for rid, created_by in repos:
        if created_by == user.id:
            visible.add(rid)
        elif created_by is None and user.is_admin:
            visible.add(rid)
        else:
            best = max(
                (level_rank(s.perm_level) for s in shares_by_repo.get(rid, []) if _hit(s)),
                default=-1,
            )
            if best >= 0:
                visible.add(rid)
    return visible


async def get_endpoint_repo_perm(db: AsyncSession, user: User, endpoint_repo_id: int) -> str | None:
    """通过接口 ID 所属仓库计算权限的便捷入口（由调用方先查出 repo_id）"""
    return await get_user_repo_perm(db, user, endpoint_repo_id)
