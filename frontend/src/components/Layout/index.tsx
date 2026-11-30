import { useState } from 'react';
import { Link } from 'react-router-dom';
import { PanelLeftClose, PanelLeft, GitBranch } from 'lucide-react';
import TreeView from '../TreeView';
import NodeConfig from '../NodeConfig';
import RightPanel from '../RightPanel';
import { useCategoryStore, useRepoStore } from '../../store';

export default function Layout() {
  const [collapsed, setCollapsed] = useState(false);
  const { selectedNodeId, nodes } = useCategoryStore();
  const { repos } = useRepoStore();

  const selectedNode = selectedNodeId ? nodes.find((n) => n.id === selectedNodeId) : null;
  const selectedRepo = selectedNode?.repo_id ? repos.find((r) => r.id === selectedNode.repo_id) : null;

  return (
    <div className="flex h-full bg-cyber-bg">
      {/* 左侧边栏 */}
      <aside
        className={`relative shrink-0 flex flex-col bg-cyber-card border-r border-cyber-border transition-all duration-300 ${
          collapsed ? 'w-12' : 'w-64'
        }`}
      >
        {/* 折叠按钮：悬浮于侧边栏右上角，不独占一行；收起时居中显示 */}
        <button
          onClick={() => setCollapsed(!collapsed)}
          className={`absolute top-2 z-10 p-1.5 rounded-lg bg-cyber-card text-cyber-dim hover:text-cyber-muted hover:bg-cyber-surface transition-colors ${
            collapsed ? 'left-1/2 -translate-x-1/2' : 'right-2'
          }`}
          title={collapsed ? '展开侧边栏' : '收起侧边栏'}
        >
          {collapsed ? <PanelLeft className="w-4 h-4" /> : <PanelLeftClose className="w-4 h-4" />}
        </button>

        {/* 分类树 */}
        {!collapsed && (
          <div className="flex-1 overflow-hidden">
            <TreeView />
          </div>
        )}

        {/* 选中节点快捷跳转 */}
        {!collapsed && selectedRepo && (
          <div className="shrink-0 px-3 py-2 border-t border-cyber-border">
            <Link
              to={`/repo/${selectedRepo.id}`}
              className="w-full flex items-center gap-2 px-2 py-1.5 rounded-lg bg-cyber-primary/10 text-cyber-primary text-xs hover:bg-cyber-primary/20 transition-colors"
            >
              <GitBranch className="w-3.5 h-3.5" />
              <span className="truncate">{selectedRepo.name}</span>
            </Link>
          </div>
        )}

      </aside>

      {/* 右侧内容区 */}
      <div className="flex-1 flex flex-col min-h-0 overflow-hidden">
        {/* 节点配置区 */}
        <NodeConfig />

        {/* 主内容区：链路图 + Wiki */}
        <RightPanel />
      </div>
    </div>
  );
}
