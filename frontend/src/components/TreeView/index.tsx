import { useState, useRef, useEffect } from 'react';
import {
  ChevronRight, Folder, FolderOpen, GitBranch, Plus, FolderPlus,
  Pencil, Trash2, MoreHorizontal, X, Check, Link2,
} from 'lucide-react';
import { useCategoryStore } from '../../store';
import type { CategoryNode, CategoryNodeCreate } from '../../types';

/** 树节点组件 */
function TreeNode({ node, depth = 0 }: { node: CategoryNode; depth?: number }) {
  const {
    selectedNodeId, expandedIds,
    selectNode, toggleExpand,
    createNode, updateNode, deleteNode,
  } = useCategoryStore();

  const isExpanded = expandedIds.has(node.id);
  const isSelected = selectedNodeId === node.id;
  const hasChildren = node.children && node.children.length > 0;

  const [showMenu, setShowMenu] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  const [editing, setEditing] = useState(false);
  const [editName, setEditName] = useState(node.name);

  const [creating, setCreating] = useState<'folder' | 'repo' | null>(null);
  const [newName, setNewName] = useState('');

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setShowMenu(false);
      }
    };
    if (showMenu) document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [showMenu]);

  const handleSelect = () => {
    selectNode(node.id);
    if (node.type === 'folder') toggleExpand(node.id);
  };

  const handleSaveEdit = async () => {
    if (editName.trim()) {
      await updateNode(node.id, { name: editName.trim() });
    }
    setEditing(false);
  };

  const handleCreate = async (type: 'folder' | 'repo') => {
    if (!newName.trim()) return;
    const data: CategoryNodeCreate = {
      name: newName.trim(),
      type,
      parent_id: node.id,
    };
    await createNode(data);
    setCreating(null);
    setNewName('');
    if (!isExpanded) toggleExpand(node.id);
  };

  return (
    <div>
      {/* 节点行 */}
      <div
        className={`group flex items-center gap-1 px-2 py-1.5 cursor-pointer rounded-lg transition-colors ${
          isSelected
            ? 'bg-cyber-primary/10 text-cyber-primary'
            : 'text-cyber-text hover:bg-cyber-surface'
        }`}
        style={{ paddingLeft: `${depth * 16 + 8}px` }}
        onClick={handleSelect}
      >
        {node.type === 'folder' ? (
          <ChevronRight
            className={`w-3.5 h-3.5 shrink-0 transition-transform ${isExpanded ? 'rotate-90' : ''}`}
          />
        ) : (
          <span className="w-3.5 shrink-0" />
        )}

        {node.type === 'folder' ? (
          isExpanded ? (
            <FolderOpen className="w-4 h-4 text-cyber-warning shrink-0" />
          ) : (
            <Folder className="w-4 h-4 text-cyber-warning shrink-0" />
          )
        ) : (
          <GitBranch className="w-4 h-4 text-cyber-primary shrink-0" />
        )}

        {editing ? (
          <div className="flex-1 flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
            <input
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              className="flex-1 min-w-0 bg-cyber-surface border border-cyber-border rounded px-2 py-0.5 text-xs text-cyber-text focus:outline-none focus:border-cyber-primary/50"
              autoFocus
              onKeyDown={(e) => { if (e.key === 'Enter') handleSaveEdit(); if (e.key === 'Escape') setEditing(false); }}
            />
            <button onClick={handleSaveEdit} className="p-0.5 text-cyber-success hover:bg-cyber-surface rounded">
              <Check className="w-3 h-3" />
            </button>
            <button onClick={() => setEditing(false)} className="p-0.5 text-cyber-danger hover:bg-cyber-surface rounded">
              <X className="w-3 h-3" />
            </button>
          </div>
        ) : (
          <span className="flex-1 min-w-0 truncate text-sm">{node.name}</span>
        )}

        {/* 仓库已配置标记 */}
        {!editing && node.type === 'repo' && node.git_url && (
          <span title="已配置仓库"><Link2 className="w-3 h-3 text-cyber-success shrink-0" /></span>
        )}

        {!editing && (
          <div className="relative shrink-0" ref={menuRef}>
            <button
              onClick={(e) => { e.stopPropagation(); setShowMenu(!showMenu); }}
              className="p-1 rounded hover:bg-cyber-surface text-cyber-dim hover:text-cyber-muted opacity-0 group-hover:opacity-100 transition-opacity"
            >
              <MoreHorizontal className="w-3.5 h-3.5" />
            </button>

            {showMenu && (
              <div
                className="absolute right-0 top-full mt-1 z-50 bg-cyber-card border border-cyber-border rounded-lg shadow-lg py-1 min-w-[140px]"
                onClick={(e) => e.stopPropagation()}
              >
                {node.type === 'folder' && node.level < 5 && (
                  <>
                    <button
                      onClick={() => { setCreating('folder'); setShowMenu(false); }}
                      className="w-full flex items-center gap-2 px-3 py-1.5 text-xs text-cyber-text hover:bg-cyber-surface"
                    >
                      <FolderPlus className="w-3.5 h-3.5" /> 新建文件夹
                    </button>
                    <button
                      onClick={() => { setCreating('repo'); setShowMenu(false); }}
                      className="w-full flex items-center gap-2 px-3 py-1.5 text-xs text-cyber-text hover:bg-cyber-surface"
                    >
                      <Plus className="w-3.5 h-3.5" /> 新建节点
                    </button>
                  </>
                )}
                <button
                  onClick={() => { setEditing(true); setEditName(node.name); setShowMenu(false); }}
                  className="w-full flex items-center gap-2 px-3 py-1.5 text-xs text-cyber-text hover:bg-cyber-surface"
                >
                  <Pencil className="w-3.5 h-3.5" /> 重命名
                </button>
                <button
                  onClick={async () => { setShowMenu(false); await deleteNode(node.id); }}
                  className="w-full flex items-center gap-2 px-3 py-1.5 text-xs text-cyber-danger hover:bg-cyber-danger/10"
                >
                  <Trash2 className="w-3.5 h-3.5" /> 删除
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      {/* 创建子节点 */}
      {creating && (
        <div className="mr-2 mb-1 p-2 bg-cyber-surface/50 rounded-lg" style={{ marginLeft: `${(depth + 1) * 16 + 8}px` }}>
          <div className="flex items-center gap-1 mb-1">
            {creating === 'folder' ? (
              <Folder className="w-3 h-3 text-cyber-warning" />
            ) : (
              <GitBranch className="w-3 h-3 text-cyber-primary" />
            )}
            <span className="text-[11px] text-cyber-muted">
              新建{creating === 'folder' ? '文件夹' : '节点'}
            </span>
          </div>
          <div className="flex gap-1">
            <input
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="名称"
              className="flex-1 min-w-0 bg-cyber-surface border border-cyber-border rounded px-2 py-1 text-xs text-cyber-text placeholder-cyber-dim focus:outline-none focus:border-cyber-primary/50"
              autoFocus
              onKeyDown={(e) => { if (e.key === 'Enter') handleCreate(creating); if (e.key === 'Escape') setCreating(null); }}
            />
            <button
              onClick={() => handleCreate(creating)}
              disabled={!newName.trim()}
              className="px-2 py-1 text-[11px] bg-cyber-primary text-white rounded hover:bg-cyber-primary/90 disabled:opacity-50"
            >
              创建
            </button>
            <button
              onClick={() => { setCreating(null); setNewName(''); }}
              className="px-2 py-1 text-[11px] bg-cyber-surface text-cyber-muted rounded hover:text-cyber-text"
            >
              取消
            </button>
          </div>
        </div>
      )}

      {/* 递归渲染子节点 */}
      {node.type === 'folder' && isExpanded && hasChildren && (
        <div>
          {node.children!.map((child) => (
            <TreeNode key={child.id} node={child} depth={depth + 1} />
          ))}
        </div>
      )}
    </div>
  );
}

/** 整体树视图 */
export default function TreeView() {
  const { tree, fetchNodes, createNode } = useCategoryStore();
  const [rootCreating, setRootCreating] = useState<'folder' | 'repo' | null>(null);
  const [newName, setNewName] = useState('');

  useEffect(() => {
    fetchNodes();
  }, [fetchNodes]);

  const handleRootCreate = async (type: 'folder' | 'repo') => {
    if (!newName.trim()) return;
    await createNode({ name: newName.trim(), type, parent_id: null });
    setRootCreating(null);
    setNewName('');
  };

  return (
    <div className="flex flex-col h-full">
      {/* 顶部新建按钮（右侧留出折叠按钮悬浮位） */}
      <div className="shrink-0 py-2 pl-2 pr-10 border-b border-cyber-border">
        {rootCreating ? (
          <div className="p-2 bg-cyber-surface/50 rounded-lg">
            <div className="flex items-center gap-1 mb-1">
              {rootCreating === 'folder' ? (
                <Folder className="w-3 h-3 text-cyber-warning" />
              ) : (
                <GitBranch className="w-3 h-3 text-cyber-primary" />
              )}
              <span className="text-[11px] text-cyber-muted">
                新建{rootCreating === 'folder' ? '文件夹' : '节点'}
              </span>
            </div>
            <div className="flex gap-1">
              <input
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="名称"
                className="flex-1 min-w-0 bg-cyber-surface border border-cyber-border rounded px-2 py-1 text-xs text-cyber-text placeholder-cyber-dim focus:outline-none focus:border-cyber-primary/50"
                autoFocus
                onKeyDown={(e) => { if (e.key === 'Enter') handleRootCreate(rootCreating); if (e.key === 'Escape') setRootCreating(null); }}
              />
              <button
                onClick={() => handleRootCreate(rootCreating)}
                disabled={!newName.trim()}
                className="px-2 py-1 text-[11px] bg-cyber-primary text-white rounded hover:bg-cyber-primary/90 disabled:opacity-50"
              >
                创建
              </button>
              <button
                onClick={() => { setRootCreating(null); setNewName(''); }}
                className="px-2 py-1 text-[11px] bg-cyber-surface text-cyber-muted rounded hover:text-cyber-text"
              >
                取消
              </button>
            </div>
          </div>
        ) : (
          <div className="flex gap-1">
            <button
              onClick={() => setRootCreating('folder')}
              className="flex-1 flex items-center justify-center gap-1.5 px-3 py-2 text-xs text-cyber-muted
                         bg-cyber-surface rounded-lg hover:text-cyber-text hover:bg-cyber-surface/80 transition-colors"
            >
              <FolderPlus className="w-3.5 h-3.5" />
              文件夹
            </button>
            <button
              onClick={() => setRootCreating('repo')}
              className="flex-1 flex items-center justify-center gap-1.5 px-3 py-2 text-xs text-cyber-muted
                         bg-cyber-surface rounded-lg hover:text-cyber-text hover:bg-cyber-surface/80 transition-colors"
            >
              <Plus className="w-3.5 h-3.5" />
              节点
            </button>
          </div>
        )}
      </div>

      {/* 树内容 */}
      <div className="flex-1 overflow-y-auto py-2">
        {tree.length === 0 ? (
          <div className="px-4 py-8 text-center text-xs text-cyber-dim">
            <Folder className="w-8 h-8 mx-auto mb-2 text-cyber-border" />
            <p>暂无分类</p>
            <p className="mt-1">点击上方按钮创建</p>
          </div>
        ) : (
          tree.map((node) => (
            <TreeNode key={node.id} node={node} />
          ))
        )}
      </div>
    </div>
  );
}
