import { useEffect } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { ArrowLeft, GitBranch, Loader2, AlertCircle } from 'lucide-react';
import { useRepoStore } from '../../store';
import SymbolSearch from './SymbolSearch';
import ApiList from '../../components/ApiList';

export default function RepoDetailPage() {
  const { repoId } = useParams<{ repoId: string }>();
  const navigate = useNavigate();
  const { repos, endpoints, fetchEndpoints, fetchRepos, triggerParse, selectRepo } = useRepoStore();

  const repo = repos.find((r) => r.id === Number(repoId));

  useEffect(() => { void fetchRepos(); }, [fetchRepos]);

  useEffect(() => {
    if (repo) {
      selectRepo(repo);
      fetchEndpoints(repo.id);
    }
  }, [repo, selectRepo, fetchEndpoints]);

  if (!repo) {
    return (
      <div className="flex items-center justify-center h-full text-cyber-dim">
        <p>仓库未找到</p>
      </div>
    );
  }

  return (
    <div className="h-full flex flex-col">
      {/* 顶栏 */}
      <header className="shrink-0 px-8 py-5 border-b border-cyber-border">
        <div className="flex items-center gap-4">
          <button
            onClick={() => navigate('/')}
            className="p-2 rounded-lg hover:bg-cyber-surface text-cyber-muted hover:text-cyber-text transition-colors"
          >
            <ArrowLeft className="w-5 h-5" />
          </button>
          <div className="flex-1">
            <h1 className="text-xl font-bold text-cyber-text flex items-center gap-2">
              <GitBranch className="w-5 h-5 text-cyber-primary" />
              {repo.name}
            </h1>
            <p className="text-sm text-cyber-dim font-mono mt-0.5">{repo.git_url}</p>
          </div>

          {repo.status === 'failed' && (
            <button
              onClick={() => triggerParse(repo.id)}
              className="flex items-center gap-1.5 px-3 py-2 rounded-lg text-sm font-medium
                         bg-cyber-warning/10 text-cyber-warning hover:bg-cyber-warning/20 transition-colors"
            >
              <AlertCircle className="w-4 h-4" />
              重新解析
            </button>
          )}
        </div>

        {/* 统计栏 */}
        <div className="flex gap-6 mt-4">
          <StatItem label="接口总数" value={repo.api_count} color="text-cyber-primary" />
          <StatItem label="语言" value={repo.language || '-'} color="text-cyber-success" />
          <StatItem label="分支" value={repo.branch} color="text-cyber-accent" />
          <StatItem
            label="状态"
            value={statusLabel(repo.status)}
            color={statusColor(repo.status)}
          />
        </div>
        {repo.analysis_id && (
          <p className="mt-2 text-xs text-cyber-muted" title={repo.analysis_id}>
            最近成功解析 · {repo.analysis_commit?.slice(0, 12)} · {repo.analysis_engines || '无受支持的源文件'}
          </p>
        )}
      </header>

      {/* 接口列表 */}
      <div className="flex-1 overflow-y-auto p-8">
        {(repo.status === 'cloning' || repo.status === 'parsing') && (
          <div className="flex flex-col items-center py-16">
            <Loader2 className="w-12 h-12 text-cyber-primary animate-spin mb-4" />
            <p className="text-cyber-muted text-lg">
              {repo.status === 'cloning' ? '正在克隆仓库...' : '正在解析代码...'}
            </p>
            <div className="w-64 mt-4">
              <div className="h-2 bg-cyber-surface rounded-full overflow-hidden">
                <div
                  className="h-full bg-gradient-to-r from-cyber-primary to-cyber-accent rounded-full transition-all duration-500"
                  style={{ width: `${repo.progress}%` }}
                />
              </div>
              <p className="text-center text-xs text-cyber-dim mt-2">{repo.progress}%</p>
            </div>
          </div>
        )}

        {repo.status === 'failed' && (
          <div className="bg-cyber-danger/10 border border-cyber-danger/30 rounded-xl p-6 text-center">
            <AlertCircle className="w-10 h-10 text-cyber-danger mx-auto mb-3" />
            <p className="text-cyber-danger font-medium mb-1">解析失败</p>
            <p className="text-cyber-dim text-sm">{repo.error_message || '未知错误'}</p>
          </div>
        )}

        {(repo.status === 'completed' || repo.analysis_id || repo.api_count > 0) && (
          <>
            <SymbolSearch key={repo.id} repoId={repo.id} />
            <ApiList endpoints={endpoints} repoId={repo.id} showSearch />
          </>
        )}
      </div>
    </div>
  );
}

function StatItem({ label, value, color }: { label: string; value: string | number; color: string }) {
  return (
    <div className="flex flex-col">
      <span className="text-xs text-cyber-dim">{label}</span>
      <span className={`text-lg font-semibold ${color}`}>{value}</span>
    </div>
  );
}

function statusLabel(status: string): string {
  const map: Record<string, string> = {
    pending: '等待中',
    cloning: '克隆中',
    parsing: '解析中',
    completed: '已完成',
    failed: '失败',
  };
  return map[status] || status;
}

function statusColor(status: string): string {
  const map: Record<string, string> = {
    pending: 'text-cyber-dim',
    cloning: 'text-cyber-warning',
    parsing: 'text-cyber-primary',
    completed: 'text-cyber-success',
    failed: 'text-cyber-danger',
  };
  return map[status] || 'text-cyber-dim';
}
