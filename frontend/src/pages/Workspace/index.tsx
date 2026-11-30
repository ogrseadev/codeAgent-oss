import { Outlet, Link, useLocation } from 'react-router-dom';
import { Cpu, GitBranch, BarChart3, Layers, Network, Radar, Settings, Workflow } from 'lucide-react';
import UserMenu from '../../components/UserMenu';

/** 工作台壳页面：顶部导航 + 内容区（仓库列表 / 统计 / 架构 / 设置 / 仓库下钻页） */
export default function Workspace() {
  const location = useLocation();

  const isActive = (to: string) => {
    if (to === '/') {
      // 仓库列表与其下钻页（详情/链路图/文档）均高亮
      return location.pathname === '/' || location.pathname.startsWith('/repo/');
    }
    return location.pathname.startsWith(to);
  };

  const navItems = [
    { to: '/', label: '仓库列表', icon: GitBranch },
    { to: '/workbench', label: '分析工作台', icon: Workflow },
    { to: '/stats', label: '数据统计', icon: BarChart3 },
    { to: '/architecture', label: '架构分析', icon: Network },
    { to: '/feature-flow', label: '功能流程', icon: Layers },
    { to: '/explore', label: '实时分析', icon: Radar },
    { to: '/settings', label: '设置', icon: Settings },
  ];

  return (
    <div className="h-screen flex flex-col bg-cyber-bg">
      {/* 顶部导航栏 */}
      <header className="shrink-0 flex items-center gap-6 h-14 px-6 bg-cyber-card border-b border-cyber-border">
        <Link to="/" className="flex items-center gap-2 shrink-0">
          <Cpu className="w-6 h-6 text-cyber-primary" />
          <span className="text-sm font-semibold text-cyber-text">AI Code Reader</span>
        </Link>

        <nav className="flex items-center gap-1">
          {navItems.map(({ to, label, icon: Icon }) => (
            <Link
              key={to}
              to={to}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm transition-colors ${
                isActive(to)
                  ? 'bg-cyber-primary/10 text-cyber-primary'
                  : 'text-cyber-muted hover:text-cyber-text hover:bg-cyber-surface'
              }`}
            >
              <Icon className="w-4 h-4" />
              {label}
            </Link>
          ))}
        </nav>

        {/* 用户菜单 */}
        <div className="ml-auto w-44 shrink-0">
          <UserMenu placement="bottom" />
        </div>
      </header>

      {/* 内容区：子页面自行管理滚动 */}
      <div className="flex-1 min-h-0">
        <Outlet />
      </div>
    </div>
  );
}
