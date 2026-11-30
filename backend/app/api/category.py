from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import get_db
from app.schemas import (
    CategoryNodeCreate, CategoryNodeUpdate,
    CategoryNodeFlatResponse,
)
from app.services.category_service import CategoryService
from app.core.logger import get_logger

router = APIRouter()
logger = get_logger("category")


@router.get("", response_model=list[CategoryNodeFlatResponse])
async def list_nodes(db: AsyncSession = Depends(get_db)):
    """获取所有分类节点（平铺列表）"""
    logger.info("获取所有分类节点")
    service = CategoryService(db)
    nodes = await service.list_tree()
    logger.info(f"获取分类节点完成, 共 {len(nodes)} 个")
    return nodes


@router.get("/branches", response_model=list[str])
async def list_remote_branches(url: str):
    """获取远程仓库的分支列表"""
    logger.info(f"获取远程分支列表, url={url}")
    import subprocess
    try:
        result = subprocess.run(
            ["git", "ls-remote", "--heads", url],
            capture_output=True, text=True, timeout=30,
        )
        if result.returncode != 0:
            logger.error(f"获取远程分支失败, url={url}, stderr={result.stderr.strip()}")
            raise HTTPException(status_code=400, detail=f"无法访问仓库: {result.stderr.strip()}")
        branches = []
        for line in result.stdout.strip().split("\n"):
            if line.strip():
                ref = line.split("\t")[-1]
                if ref.startswith("refs/heads/"):
                    branches.append(ref.replace("refs/heads/", ""))
        logger.info(f"获取远程分支完成, url={url}, 共 {len(branches)} 个分支")
        return branches
    except subprocess.TimeoutExpired:
        logger.error(f"获取远程分支超时, url={url}")
        raise HTTPException(status_code=408, detail="获取分支超时，请检查仓库地址")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取远程分支异常, url={url}, error={e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{node_id}", response_model=CategoryNodeFlatResponse)
async def get_node(node_id: int, db: AsyncSession = Depends(get_db)):
    logger.info(f"获取节点详情, node_id={node_id}")
    service = CategoryService(db)
    node = await service.get_node(node_id)
    if not node:
        logger.warning(f"节点不存在, node_id={node_id}")
        raise HTTPException(status_code=404, detail="节点不存在")
    return node


@router.post("", response_model=CategoryNodeFlatResponse, status_code=201)
async def create_node(data: CategoryNodeCreate, db: AsyncSession = Depends(get_db)):
    logger.info(f"创建节点, name={data.name}, type={data.type}, parent_id={data.parent_id}")
    service = CategoryService(db)
    try:
        node = await service.create_node(data)
        logger.info(f"创建节点成功, node_id={node.id}")
        return node
    except ValueError as e:
        logger.warning(f"创建节点失败, error={e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/{node_id}", response_model=CategoryNodeFlatResponse)
async def update_node(node_id: int, data: CategoryNodeUpdate, db: AsyncSession = Depends(get_db)):
    logger.info(f"更新节点, node_id={node_id}")
    service = CategoryService(db)
    node = await service.update_node(node_id, data)
    if not node:
        logger.warning(f"更新节点失败, 节点不存在, node_id={node_id}")
        raise HTTPException(status_code=404, detail="节点不存在")
    logger.info(f"更新节点成功, node_id={node_id}")
    return node


@router.delete("/{node_id}")
async def delete_node(node_id: int, db: AsyncSession = Depends(get_db)):
    logger.info(f"删除节点, node_id={node_id}")
    service = CategoryService(db)
    deleted = await service.delete_node(node_id)
    if not deleted:
        logger.warning(f"删除节点失败, 节点不存在, node_id={node_id}")
        raise HTTPException(status_code=404, detail="节点不存在")
    logger.info(f"删除节点成功, node_id={node_id}")
    return {"message": "删除成功"}


@router.put("/{node_id}/move", response_model=CategoryNodeFlatResponse)
async def move_node(node_id: int, new_parent_id: int | None = None, db: AsyncSession = Depends(get_db)):
    logger.info(f"移动节点, node_id={node_id}, new_parent_id={new_parent_id}")
    service = CategoryService(db)
    try:
        node = await service.move_node(node_id, new_parent_id)
        if not node:
            logger.warning(f"移动节点失败, 节点不存在, node_id={node_id}")
            raise HTTPException(status_code=404, detail="节点不存在")
        logger.info(f"移动节点成功, node_id={node_id}")
        return node
    except ValueError as e:
        logger.warning(f"移动节点失败, node_id={node_id}, error={e}")
        raise HTTPException(status_code=400, detail=str(e))
