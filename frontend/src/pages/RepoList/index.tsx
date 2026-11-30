import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { Plus, Search, Loader2 } from 'lucide-react';
import { useRepoStore } from '../../store';
import RepoCard from '../../components/RepoCard';

export default function RepoListPage() {
  const navigate = useNavigate();
  const { repos, loading, fetchRepos, createRepo, triggerParse } = useRepoStore();
  const [showModal, setShowModal] = useState(false);
  const [gitUrl, setGitUrl] = useState('');
  const [branch, setBranch] = useState('main');
  const [authType, setAuthType] = useState<'none' | 'token'>('none');
  const [authUsername, setAuthUsername] = useState('');
  const [authToken, setAuthToken] = useState('');
  const [searchQuery, setSearchQuery] = useState('');
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    fetchRepos();
  }, [fetchRepos]);

  const filteredRepos = repos.filter(
    (r) =>
      r.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
      r.git_url.toLowerCase().includes(searchQuery.toLowerCase())
  );

  const handleCreate = async () => {
    if (!gitUrl.trim()) return;
    if (authType === 'token' && !authToken.trim()) return;
    setCreating(true);
    const repo = await createRepo(gitUrl.trim(), branch, {
      auth_type: authType,
      auth_username: authUsername.trim() || undefined,
      auth_token: authToken.trim() || undefined,
    });
    setShowModal(false);
    setGitUrl('');
    setBranch('main');
    setAuthType('none');
    setAuthUsername('');
    setAuthToken('');
    setCreating(false);
    // 自动触发解析
    await triggerParse(repo.id);
  };

  return (
    <div className="h-full flex flex-col">
      {/* 顶栏 */}
      <header className="shrink-0 px-8 py-6 border-b border-cyber-border">
        <div className="flex items-center justify-between mb-6">
          <div>
            <h1 className="text-2xl font-bold text-cyber-text">代码仓库</h1>
            <p className="text-sm text-cyber-dim mt-1">选择代码仓库，AI 自动解析生成链路图</p>
          </div>
          <button
            onClick={() => setShowModal(true)}
            className="flex items-center gap-2 px-4 py-2.5 rounded-xl
                       bg-cyber-primary text-cyber-bg font-medium text-sm
                       hover:bg-cyber-primary/90 transition-colors glow-primary"
          >
            <Plus className="w-4 h-4" />
            添加仓库
          </button>
        </div>

        {/* 搜索框 */}
        <div className="relative max-w-md">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-cyber-dim" />
          <input
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="搜索仓库..."
            className="w-full bg-cyber-surface border border-cyber-border rounded-lg pl-10 pr-4 py-2.5
                       text-sm text-cyber-text placeholder-cyber-dim
                       focus:outline-none focus:border-cyber-primary/50"
          />
        </div>
      </header>

      {/* 仓库列表 */}
      <div className="flex-1 overflow-y-auto p-8">
        {loading && repos.length === 0 ? (
          <div className="flex items-center justify-center py-20">
            <Loader2 className="w-8 h-8 text-cyber-primary animate-spin" />
          </div>
        ) : filteredRepos.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-20 text-cyber-dim">
            <p className="text-lg mb-2">暂无仓库</p>
            <p className="text-sm">点击"添加仓库"按钮开始</p>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {filteredRepos.map((repo) => (
              <RepoCard
                key={repo.id}
                repo={repo}
                onClick={() => navigate(`/repo/${repo.id}`)}
              />
            ))}
          </div>
        )}
      </div>

      {/* 添加仓库弹窗 */}
      {showModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
          <div className="w-full max-w-md bg-cyber-card border border-cyber-border rounded-2xl p-6 animate-fade-in">
            <h2 className="text-lg font-semibold text-cyber-text mb-4">添加代码仓库</h2>

            <div className="space-y-4">
              <div>
                <label className="block text-sm text-cyber-muted mb-1.5">Git 仓库 URL</label>
                <input
                  value={gitUrl}
                  onChange={(e) => setGitUrl(e.target.value)}
                  placeholder="https://github.com/user/repo.git"
                  className="w-full bg-cyber-surface border border-cyber-border rounded-lg px-4 py-2.5
                             text-sm text-cyber-text placeholder-cyber-dim font-mono
                             focus:outline-none focus:border-cyber-primary/50"
                />
              </div>

              <div>
                <label className="block text-sm text-cyber-muted mb-1.5">分支</label>
                <input
                  value={branch}
                  onChange={(e) => setBranch(e.target.value)}
                  placeholder="main"
                  className="w-full bg-cyber-surface border border-cyber-border rounded-lg px-4 py-2.5
                             text-sm text-cyber-text placeholder-cyber-dim
                             focus:outline-none focus:border-cyber-primary/50"
                />
              </div>

              <div>
                <label className="block text-sm text-cyber-muted mb-1.5">仓库类型</label>
                <div className="flex gap-3">
                  <button
                    type="button"
                    onClick={() => setAuthType('none')}
                    className={`flex-1 px-4 py-2.5 rounded-lg text-sm border transition-colors
                      ${authType === 'none'
                        ? 'border-cyber-primary/60 bg-cyber-primary/10 text-cyber-text'
                        : 'border-cyber-border bg-cyber-surface text-cyber-dim hover:text-cyber-text'}`}
                  >
                    公开仓库
                  </button>
                  <button
                    type="button"
                    onClick={() => setAuthType('token')}
                    className={`flex-1 px-4 py-2.5 rounded-lg text-sm border transition-colors
                      ${authType === 'token'
                        ? 'border-cyber-primary/60 bg-cyber-primary/10 text-cyber-text'
                        : 'border-cyber-border bg-cyber-surface text-cyber-dim hover:text-cyber-text'}`}
                  >
                    私有仓库（Token）
                  </button>
                </div>
                <p className="text-xs text-cyber-dim mt-1.5">
                  SSH 地址（git@xxx）走服务器本机密钥，无需填写 Token
                </p>
              </div>

              {authType === 'token' && (
                <>
                  <div>
                    <label className="block text-sm text-cyber-muted mb-1.5">用户名（可选）</label>
                    <input
                      value={authUsername}
                      onChange={(e) => setAuthUsername(e.target.value)}
                      placeholder="GitHub 填 git 或留空"
                      className="w-full bg-cyber-surface border border-cyber-border rounded-lg px-4 py-2.5
                                 text-sm text-cyber-text placeholder-cyber-dim font-mono
                                 focus:outline-none focus:border-cyber-primary/50"
                    />
                  </div>
                  <div>
                    <label className="block text-sm text-cyber-muted mb-1.5">访问令牌（Access Token）</label>
                    <input
                      type="password"
                      value={authToken}
                      onChange={(e) => setAuthToken(e.target.value)}
                      placeholder="ghp_xxxx / gitee 私人令牌"
                      className="w-full bg-cyber-surface border border-cyber-border rounded-lg px-4 py-2.5
                                 text-sm text-cyber-text placeholder-cyber-dim font-mono
                                 focus:outline-none focus:border-cyber-primary/50"
                    />
                  </div>
                </>
              )}
            </div>

            <div className="flex gap-3 mt-6">
              <button
                onClick={() => setShowModal(false)}
                className="flex-1 px-4 py-2.5 rounded-lg bg-cyber-surface text-cyber-muted text-sm
                           hover:text-cyber-text transition-colors"
              >
                取消
              </button>
              <button
                onClick={handleCreate}
                disabled={!gitUrl.trim() || creating || (authType === 'token' && !authToken.trim())}
                className="flex-1 px-4 py-2.5 rounded-lg bg-cyber-primary text-cyber-bg text-sm font-medium
                           hover:bg-cyber-primary/90 transition-colors
                           disabled:opacity-50 disabled:cursor-not-allowed
                           flex items-center justify-center gap-2"
              >
                {creating && <Loader2 className="w-4 h-4 animate-spin" />}
                确认添加
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
