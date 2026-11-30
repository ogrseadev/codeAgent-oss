import { create } from 'zustand';
import type { CategoryNode, CategoryNodeCreate, CategoryNodeUpdate } from '../types';
import { categoryApi } from '../api';

/** 将平铺列表构建为树结构 */
function buildTree(nodes: CategoryNode[]): CategoryNode[] {
  const map = new Map<number, CategoryNode>();
  const roots: CategoryNode[] = [];

  // 先为所有节点建立映射，并初始化 children
  for (const node of nodes) {
    map.set(node.id, { ...node, children: [] });
  }

  // 构建树
  for (const node of nodes) {
    const item = map.get(node.id)!;
    if (node.parent_id && map.has(node.parent_id)) {
      map.get(node.parent_id)!.children!.push(item);
    } else {
      roots.push(item);
    }
  }

  return roots;
}

interface CategoryState {
  nodes: CategoryNode[];           // 平铺原始列表
  tree: CategoryNode[];            // 树结构
  selectedNodeId: number | null;
  expandedIds: Set<number>;
  loading: boolean;

  fetchNodes: () => Promise<void>;
  selectNode: (id: number | null) => void;
  toggleExpand: (id: number) => void;
  createNode: (data: CategoryNodeCreate) => Promise<CategoryNode>;
  updateNode: (id: number, data: CategoryNodeUpdate) => Promise<void>;
  deleteNode: (id: number) => Promise<void>;
  moveNode: (id: number, newParentId: number | null) => Promise<void>;
}

export const useCategoryStore = create<CategoryState>((set, get) => ({
  nodes: [],
  tree: [],
  selectedNodeId: null,
  expandedIds: new Set<number>(),
  loading: false,

  fetchNodes: async () => {
    set({ loading: true });
    try {
      const nodes = await categoryApi.list();
      const tree = buildTree(nodes);
      set({ nodes, tree, loading: false });
    } catch {
      set({ loading: false });
    }
  },

  selectNode: (id) => set({ selectedNodeId: id }),

  toggleExpand: (id) => {
    const expanded = new Set(get().expandedIds);
    if (expanded.has(id)) {
      expanded.delete(id);
    } else {
      expanded.add(id);
    }
    set({ expandedIds: expanded });
  },

  createNode: async (data) => {
    const node = await categoryApi.create(data);
    await get().fetchNodes();
    // 创建后展开父节点
    if (node.parent_id) {
      const expanded = new Set(get().expandedIds);
      expanded.add(node.parent_id);
      set({ expandedIds: expanded });
    }
    return node;
  },

  updateNode: async (id, data) => {
    await categoryApi.update(id, data);
    await get().fetchNodes();
  },

  deleteNode: async (id) => {
    await categoryApi.delete(id);
    if (get().selectedNodeId === id) {
      set({ selectedNodeId: null });
    }
    await get().fetchNodes();
  },

  moveNode: async (id, newParentId) => {
    await categoryApi.move(id, newParentId);
    await get().fetchNodes();
  },
}));
