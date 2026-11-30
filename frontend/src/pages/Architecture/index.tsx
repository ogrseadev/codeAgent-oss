import { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  Boxes, Loader2, AlertCircle, Network, Database, ChevronDown, RefreshCw,
} from 'lucide-react';
import { architectureApi, repoApi } from '../../api';
import ArchitectureGraph from '../../components/ArchitectureGraph';
import type { ArchGraph, Repo, RepoProgress } from '../../types';

type TabKey = 'architecture' | 'dataflow';

const STATUS_LABELS: Record<string, string> = {
  pending: '待解析',
  cloning: '克隆中',
  parsing: '解析中',
  completed: '已完成',
  failed: '失败',
};

export default function ArchitecturePage() {
  const [searchParams] = useSearchParams();

  const [repos, setRepos] = useState<Repo[]>([]);
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
  const [dropdownOpen, setDropdownOpen] = useState(false);

  const [analyzing, setAnalyzing] = useState(false);
  const [progress, setProgress] = useState(0);
  const [pendingRepos, setPendingRepos] = useState<RepoProgress[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ architecture: ArchGraph; dataflow: ArchGraph } | null>(null);
  const [activeTab, setActiveTab] = useState<TabKey>('architecture');

  const pollTimer = useRef<ReturnType<typeof setTimeout>>();
  const selectedIdsRef = useRef<Set<number>>(new Set());

  // 加载仓库列表 + URL 预选
  useEffect(() => {
    repoApi.list().then((list) => {
      setRepos(list);
      const preselect = searchParams.get('repo_id');
      if (preselect && list.some((r) => r.id === Number(preselect))) {
        setSelectedIds(new Set([Number(preselect)]));
      }
    }).catch(() => setError('仓库列表加载失败'));
  }, [searchParams]);

  useEffect(() => {
    selectedIdsRef.current = selectedIds;
  }, [selectedIds]);

  // 分析中的模拟进度条：接近完成时减速，结果返回前停在 90% 左右
  useEffect(() => {
    if (!analyzing) return;
    setProgress(8);
    const timer = setInterval(() => {
      setProgress((p) => (p < 90 ? p + Math.max(1, (90 - p) * 0.06) : p));
    }, 800);
    return () => clearInterval(timer);
  }, [analyzing]);

  // 卸载时清理轮询
  useEffect(() => () => {
    if (pollTimer.current) clearTimeout(pollTimer.current);
  }, []);

  const toggleRepo = useCallback((id: number) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const runAnalyze = useCallback(async () => {
    const ids = [...selectedIdsRef.current];
    if (ids.length === 0) {
      setError('请至少选择一个仓库');
      return;
    }
    setAnalyzing(true);
    setError(null);
    setPendingRepos([]);
    try {
      const res = await architectureApi.analyze({ repo_ids: ids });
      if (res.status === 'done' && res.architecture && res.dataflow) {
        setResult({ architecture: res.architecture, dataflow: res.dataflow });
        setPendingRepos([]);
        return;
      }
      if (res.status === 'parsing' && res.pending_repos) {
        // 有仓库在解析，进入轮询
        setPendingRepos(res.pending_repos);
        schedulePoll();
      }
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      setError(detail || '分析失败，请重试');
    } finally {
      setAnalyzing(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 轮询仓库解析进度，全部完成后自动重新发起分析
  const schedulePoll = useCallback(() => {
    if (pollTimer.current) clearTimeout(pollTimer.current);
    pollTimer.current = setTimeout(async () => {
      const ids = [...selectedIdsRef.current];
      if (ids.length === 0) return;
      try {
        const progress = await architectureApi.getProgress(ids);
        const active = progress.filter((p) => p.status !== 'completed');
        setPendingRepos(progress);
        const failed = progress.find((p) => p.status === 'failed');
        if (failed) {
          setError(`仓库「${failed.name}」解析失败：${failed.error_message || '未知错误'}`);
          setPendingRepos([]);
          return;
        }
        if (active.length === 0) {
          // 全部解析完成，自动继续分析
          setPendingRepos([]);
          await runAnalyze();
        } else {
          schedulePoll();
        }
      } catch {
        // 轮询失败不中断，下个周期重试
        schedulePoll();
      }
    }, 3000);
  }, [runAnalyze]);

  const selectedRepos = repos.filter((r) => selectedIds.has(r.id));
  const currentGraph = result ? result[activeTab] : null;

  return (
    <div className="h-full flex flex-col bg-cyber-bg">
      {/* 顶栏 */}
      <header className="shrink-0 flex items-center gap-3 px-4 py-3 bg-cyber-card border-b border-cyber-border">
        <Network className="w-5 h-5 text-cyber-primary" />
        <h1 className="text-sm font-semibold text-cyber-text">架构分析</h1>
        <span className="text-xs text-cyber-dim">领域架构图 · 数据流向图 · 跨仓库分析</span>

        <div className="ml-auto flex items-center gap-2">
          {/* 仓库多选下拉 */}
          <div className="relative">
            <button
              onClick={() => setDropdownOpen((v) => !v)}
              className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-cyber-surface border border-cyber-border
                         text-xs text-cyber-text hover:border-cyber-primary/50 transition-colors min-w-[160px]"
            >
              <Boxes className="w-3.5 h-3.5 text-cyber-primary" />
              <span className="truncate flex-1 text-left">
                {selectedRepos.length === 0
                  ? '选择仓库'
                  : selectedRepos.length === 1
                    ? selectedRepos[0].name
                    : `已选 ${selectedRepos.length} 个仓库`}
              </span>
              <ChevronDown className="w-3.5 h-3.5 text-cyber-dim" />
            </button>
            {dropdownOpen && (
              <>
                <div className="fixed inset-0 z-20" onClick={() => setDropdownOpen(false)} />
                <div className="absolute right-0 top-full mt-1 z-30 w-72 max-h-80 overflow-y-auto
                                bg-cyber-card border border-cyber-border rounded-lg shadow-xl p-1.5">
                  {repos.length === 0 && (
                    <div className="px-3 py-2 text-xs text-cyber-dim">暂无仓库</div>
                  )}
                  {repos.map((repo) => (
                    <label
                      key={repo.id}
                      className="flex items-center gap-2.5 px-2.5 py-2 rounded-md hover:bg-cyber-surface
                                 cursor-pointer text-xs"
                    >
                      <input
                        type="checkbox"
                        checked={selectedIds.has(repo.id)}
                        onChange={() => toggleRepo(repo.id)}
                        className="accent-cyber-primary"
                      />
                      <span className="flex-1 truncate text-cyber-text">{repo.name}</span>
                      <span
                        className={`text-[10px] shrink-0 ${
                          repo.status === 'completed'
                            ? 'text-cyber-success'
                            : repo.status === 'failed'
                              ? 'text-cyber-danger'
                              : 'text-cyber-warning'
                        }`}
                      >
                        {STATUS_LABELS[repo.status] || repo.status}
                      </span>
                    </label>
                  ))}
                </div>
              </>
            )}
          </div>

          <button
            onClick={runAnalyze}
            disabled={analyzing || selectedIds.size === 0 || pendingRepos.length > 0}
            className="flex items-center gap-1.5 px-4 py-1.5 rounded-lg bg-cyber-primary/20 text-cyber-primary
                       border border-cyber-primary/30 text-xs font-medium hover:bg-cyber-primary/30 transition-colors
                       disabled:bg-cyber-surface disabled:text-cyber-dim disabled:border-cyber-border
                       disabled:cursor-not-allowed"
          >
            {analyzing ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <RefreshCw className="w-3.5 h-3.5" />
            )}
            {pendingRepos.length > 0 ? '解析中...' : analyzing ? '分析中...' : '开始分析'}
          </button>
        </div>
      </header>

      {/* 分析中顶部进度条 */}
      {analyzing && (
        <div className="shrink-0 h-1 bg-cyber-surface overflow-hidden">
          <div
            className="h-full bg-gradient-to-r from-cyber-primary to-cyber-accent transition-all duration-700 ease-out"
            style={{ width: `${progress}%` }}
          />
        </div>
      )}

      {/* 解析进度条 */}
      {pendingRepos.length > 0 && (
        <div className="shrink-0 px-4 py-3 bg-cyber-card/50 border-b border-cyber-border">
          <p className="text-xs text-cyber-muted mb-2 flex items-center gap-1.5">
            <Loader2 className="w-3.5 h-3.5 animate-spin text-cyber-primary" />
            未解析仓库正在自动拉取并解析，完成后将自动继续分析...
          </p>
          <div className="space-y-2">
            {pendingRepos.map((p) => (
              <div key={p.id} className="w-72">
                <div className="flex justify-between text-[11px] text-cyber-dim mb-1">
                  <span>{p.name}</span>
                  <span>
                    {p.status === 'failed'
                      ? '失败'
                      : p.status === 'completed'
                        ? '完成'
                        : `${p.progress}%`}
                  </span>
                </div>
                <div className="h-1.5 bg-cyber-surface rounded-full overflow-hidden">
                  <div
                    className={`h-full rounded-full transition-all duration-500 ${
                      p.status === 'failed'
                        ? 'bg-cyber-danger'
                        : 'bg-gradient-to-r from-cyber-primary to-cyber-accent'
                    }`}
                    style={{ width: `${p.status === 'completed' ? 100 : p.progress}%` }}
                  />
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 错误提示 */}
      {error && (
        <div className="shrink-0 px-4 pt-3">
          <div className="flex items-center gap-2 bg-cyber-danger/10 border border-cyber-danger/30 rounded-lg px-4 py-2.5 text-sm text-cyber-danger">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span className="flex-1">{error}</span>
            <button
              onClick={runAnalyze}
              className="text-xs px-2 py-1 rounded bg-cyber-danger/20 hover:bg-cyber-danger/30 transition-colors"
            >
              重试
            </button>
          </div>
        </div>
      )}

      {/* 分析中提示 */}
      {analyzing && (
        <div className="flex-1 flex flex-col items-center justify-center text-cyber-dim">
          <Loader2 className="w-10 h-10 text-cyber-primary animate-spin mb-4" />
          <p className="text-cyber-muted text-sm">AI 正在分析仓库架构... {Math.floor(progress)}%</p>
          <div className="w-64 h-1.5 mt-3 bg-cyber-surface rounded-full overflow-hidden">
            <div
              className="h-full bg-gradient-to-r from-cyber-primary to-cyber-accent rounded-full transition-all duration-700 ease-out"
              style={{ width: `${progress}%` }}
            />
          </div>
          <p className="text-xs mt-3">模块聚类 + 跨仓库匹配 + LLM 语义归纳，约需 1-3 分钟</p>
        </div>
      )}

      {/* 结果区 */}
      {!analyzing && result && currentGraph && (
        <div className="flex-1 min-h-0 flex flex-col">
          {/* Tab 栏 */}
          <div className="shrink-0 flex items-center border-b border-cyber-border bg-cyber-card/50">
            <button
              onClick={() => setActiveTab('architecture')}
              className={`flex items-center gap-1.5 px-5 py-3 text-sm font-medium border-b-2 transition-colors ${
                activeTab === 'architecture'
                  ? 'border-cyber-primary text-cyber-primary'
                  : 'border-transparent text-cyber-dim hover:text-cyber-text'
              }`}
            >
              <Boxes className="w-4 h-4" />
              领域架构图
            </button>
            <button
              onClick={() => setActiveTab('dataflow')}
              className={`flex items-center gap-1.5 px-5 py-3 text-sm font-medium border-b-2 transition-colors ${
                activeTab === 'dataflow'
                  ? 'border-cyber-primary text-cyber-primary'
                  : 'border-transparent text-cyber-dim hover:text-cyber-text'
              }`}
            >
              <Database className="w-4 h-4" />
              数据流向图
            </button>
          </div>

          {/* LLM 摘要 */}
          {currentGraph.summary && (
            <div className="shrink-0 px-4 py-2.5 bg-cyber-card/30 border-b border-cyber-border/50">
              <p className="text-xs text-cyber-muted leading-relaxed">{currentGraph.summary}</p>
            </div>
          )}

          {/* 跨仓库提示 */}
          {activeTab === 'architecture' && result.architecture.crossRepoEdgeCount === 0 && selectedIds.size > 1 && (
            <div className="shrink-0 px-4 py-2 border-b border-cyber-border/50">
              <span className="text-[11px] text-cyber-warning">
                未检测到跨仓库调用关系（可能需要重新解析以识别 Feign/HTTP 调用点）
              </span>
            </div>
          )}

          {/* 图 */}
          <div className="flex-1 min-h-0 p-3">
            <ArchitectureGraph graph={currentGraph} mode={activeTab} />
          </div>
        </div>
      )}

      {/* 空状态 */}
      {!analyzing && !result && !error && (
        <div className="flex-1 flex items-center justify-center text-cyber-dim">
          <div className="text-center">
            <Network className="w-16 h-16 mx-auto mb-4 opacity-20" />
            <p className="text-lg mb-1">选择仓库，开始架构分析</p>
            <p className="text-sm">支持多仓库合并分析，自动识别跨仓库调用关系</p>
            <p className="text-xs mt-2 text-cyber-dim/70">未解析的仓库将自动拉取最新代码并解析</p>
          </div>
        </div>
      )}
    </div>
  );
}
