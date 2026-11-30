from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models import CategoryNode
from app.schemas import CategoryNodeCreate, CategoryNodeUpdate

MAX_DEPTH = 5


class CategoryService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_tree(self) -> list[CategoryNode]:
        """获取所有节点（平铺），前端自行构建树"""
        result = await self.db.execute(
            select(CategoryNode).order_by(CategoryNode.level, CategoryNode.sort_order, CategoryNode.id)
        )
        return list(result.scalars().all())

    async def get_node(self, node_id: int) -> CategoryNode | None:
        return await self.db.get(CategoryNode, node_id)

    async def create_node(self, data: CategoryNodeCreate) -> CategoryNode:
        """创建分类节点，校验层级深度"""
        level = 1
        if data.parent_id:
            parent = await self.db.get(CategoryNode, data.parent_id)
            if not parent:
                raise ValueError("父节点不存在")
            level = parent.level + 1
            if level > MAX_DEPTH:
                raise ValueError(f"最多支持 {MAX_DEPTH} 级分类")

        node = CategoryNode(
            name=data.name,
            description=data.description,
            type=data.type,
            parent_id=data.parent_id,
            level=level,
            sort_order=data.sort_order,
            git_url=data.git_url,
            branch=data.branch,
            repo_id=data.repo_id,
            api_endpoint_id=data.api_endpoint_id,
        )
        self.db.add(node)
        await self.db.commit()
        await self.db.refresh(node)
        return node

    async def update_node(self, node_id: int, data: CategoryNodeUpdate) -> CategoryNode | None:
        """更新节点名称、描述、Git 配置等"""
        node = await self.db.get(CategoryNode, node_id)
        if not node:
            return None
        if data.name is not None:
            node.name = data.name
        if data.description is not None:
            node.description = data.description
        if data.git_url is not None:
            node.git_url = data.git_url
        if data.branch is not None:
            node.branch = data.branch
        if data.repo_id is not None:
            node.repo_id = data.repo_id
        # 显式传 null 时清空绑定（选择"全部接口"），未传该字段则保持不变
        if "api_endpoint_id" in data.model_fields_set:
            node.api_endpoint_id = data.api_endpoint_id
        if data.sort_order is not None:
            node.sort_order = data.sort_order
        await self.db.commit()
        await self.db.refresh(node)
        return node

    async def delete_node(self, node_id: int) -> bool:
        """递归删除节点及其所有子节点"""
        node = await self.db.get(CategoryNode, node_id)
        if not node:
            return False
        # 递归查找所有子孙节点
        await self._delete_descendants(node_id)
        await self.db.delete(node)
        await self.db.commit()
        return True

    async def _delete_descendants(self, parent_id: int):
        """递归删除所有子孙节点"""
        result = await self.db.execute(
            select(CategoryNode).where(CategoryNode.parent_id == parent_id)
        )
        children = list(result.scalars().all())
        for child in children:
            await self._delete_descendants(child.id)
            await self.db.delete(child)

    async def move_node(self, node_id: int, new_parent_id: int | None) -> CategoryNode | None:
        """移动节点到新的父级，校验深度和循环引用"""
        node = await self.db.get(CategoryNode, node_id)
        if not node:
            return None

        # 不能移动到自己下面
        if node_id == new_parent_id:
            raise ValueError("不能将节点移动到自身下")

        if new_parent_id is None:
            node.parent_id = None
            node.level = 1
        else:
            # 检测循环引用
            if await self._is_descendant(node_id, new_parent_id):
                raise ValueError("不能将节点移动到其子节点下")

            new_parent = await self.db.get(CategoryNode, new_parent_id)
            if not new_parent:
                raise ValueError("目标父节点不存在")

            new_level = new_parent.level + 1
            # 计算子树最大深度
            max_child_depth = await self._get_max_descendant_depth(node_id)
            if new_level + max_child_depth > MAX_DEPTH:
                raise ValueError(f"移动后超过最大层级 {MAX_DEPTH}")

            node.parent_id = new_parent_id
            node.level = new_level

        # 递归更新子孙层级
        await self._update_children_levels(node)
        await self.db.commit()
        await self.db.refresh(node)
        return node

    async def _is_descendant(self, ancestor_id: int, candidate_id: int) -> bool:
        """检查 candidate_id 是否是 ancestor_id 的后代"""
        result = await self.db.execute(
            select(CategoryNode).where(CategoryNode.parent_id == ancestor_id)
        )
        for child in result.scalars().all():
            if child.id == candidate_id:
                return True
            if await self._is_descendant(child.id, candidate_id):
                return True
        return False

    async def _get_max_descendant_depth(self, node_id: int) -> int:
        """获取子树的最大深度（相对于当前节点的层级差）"""
        result = await self.db.execute(
            select(CategoryNode).where(CategoryNode.parent_id == node_id)
        )
        max_depth = 0
        for child in result.scalars().all():
            child_depth = 1 + await self._get_max_descendant_depth(child.id)
            max_depth = max(max_depth, child_depth)
        return max_depth

    async def _update_children_levels(self, parent: CategoryNode):
        """递归更新子节点的层级"""
        result = await self.db.execute(
            select(CategoryNode).where(CategoryNode.parent_id == parent.id)
        )
        for child in result.scalars().all():
            child.level = parent.level + 1
            await self._update_children_levels(child)
