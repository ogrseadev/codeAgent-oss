import { useEffect } from 'react';
import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom';
import Layout from './components/Layout';
import Workspace from './pages/Workspace';
import RepoListPage from './pages/RepoList';
import RepoDetailPage from './pages/RepoDetail';
import ChainGraphPage from './pages/ChainGraph';
import WikiDocPage from './pages/WikiDoc';
import SettingsPage from './pages/Settings';
import StatsPage from './pages/Stats';
import ArchitecturePage from './pages/Architecture';
import FeatureFlowPage from './pages/FeatureFlow';
import ExplorePage from './pages/Explore';
import LoginPage from './pages/Login';
import AdminPage from './pages/Admin';
import { useAuthStore } from './store';
import type { User } from './types';
import { Loader2 } from 'lucide-react';

/** 路由守卫：未登录跳登录页；需要管理员时校验 is_admin */
function RequireAuth({ children, adminOnly = false }: { children: React.ReactNode; adminOnly?: boolean }) {
  const { user, initialized, init } = useAuthStore();
  const location = useLocation();

  useEffect(() => {
    init();
  }, [init]);

  if (!initialized) {
    return (
      <div className="h-screen flex items-center justify-center bg-cyber-bg">
        <Loader2 className="w-8 h-8 text-cyber-primary animate-spin" />
      </div>
    );
  }

  if (!user) {
    return <Navigate to={`/login?redirect=${encodeURIComponent(location.pathname + location.search)}`} replace />;
  }

  if (adminOnly && !user.is_admin) {
    return <Navigate to="/" replace />;
  }

  return <>{children}</>;
}

/** Layout 注入当前用户上下文 */
function AppLayout() {
  const user = useAuthStore((s): { user: User | null } => s).user;
  return <Layout key={user?.id} />;
}

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<LoginPage />} />

        {/* 工作台壳（顶部导航）：仓库列表 / 统计 / 架构 / 设置 / 仓库下钻页 / 管理后台 / 分析工作台 */}
        <Route
          element={
            <RequireAuth>
              <Workspace />
            </RequireAuth>
          }
        >
          <Route path="/" element={<RepoListPage />} />
          <Route path="/repo/:repoId" element={<RepoDetailPage />} />
          <Route path="/repo/:repoId/chain" element={<ChainGraphPage />} />
          <Route path="/repo/:repoId/wiki" element={<WikiDocPage />} />
          <Route path="/stats" element={<StatsPage />} />
          <Route path="/architecture" element={<ArchitecturePage />} />
          <Route path="/feature-flow" element={<FeatureFlowPage />} />
          <Route path="/explore" element={<ExplorePage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route
            path="/admin"
            element={
              <RequireAuth adminOnly>
                <AdminPage />
              </RequireAuth>
            }
          />
          {/* 分析工作台（分类树 + 接口链路图 + Wiki），保留顶部导航条 */}
          <Route
            path="/workbench"
            element={
              <RequireAuth>
                <AppLayout />
              </RequireAuth>
            }
          />
        </Route>

        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
