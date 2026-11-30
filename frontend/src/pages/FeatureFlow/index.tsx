import CallBrowser from '../../components/CallBrowser';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertCircle, Boxes, ChevronDown, History, Layers, Loader2,
  Search, Trash2,
} from 'lucide-react';
import { featureFlowApi, repoApi } from '../../api';
import FeatureFlowGraph from '../../components/FeatureFlowGraph';
import type { FeatureFlowListItem, FeatureFlowResult, Repo } from '../../types';

const STATUS_LABELS: Record<string, string> = {
  pending: '待解析', cloning: '克隆中', parsing: '解析中', completed: '已完成', failed: '失败',
};

const ANCHOR_TYPE_LABELS: Record<string, string> = {
  api: 'API', consumer: '消息', scheduled: '定时', symbol: '符号',
};

export default function FeatureFlowPage() {
  const [inspectId, setInspectId] = useState(0);
  const [repos, setRepos] = useState<Repo[]>([]);
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [history, setHistory] = useState<FeatureFlowListItem[]>([]);

  const [query, setQuery] = useState('');
  const [analyzing, setAnalyzing] = useState(false);
  const [pendingRepos, setPendingRepos] = useState<FeatureFlowResult['pending_repos']>([]);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<FeatureFlowResult | null>(null);

  const pollTimer = useRef<ReturnType<typeof setTimeout>>();
  const selectedIdsRef = useRef<Set<number>>(new Set());
  const queryRef = useRef('');

  useEffect(() => {
    repoApi.list().then(setRepos).catch(() => setError('仓库列表加载失败'));
  }, []);

  useEffect(() => { selectedIdsRef.current = selectedIds; }, [selectedIds]);
  useEffect(() => { queryRef.current = query; }, [query]);
  useEffect(() => () => { if (pollTimer.current) clearTimeout(pollTimer.current); }, []);

  // 选中仓库变化时加载历史流程
  useEffect(() => {
    const ids = [...selectedIds].sort((a, b) => a - b);
    if (ids.length === 0) {
      setHistory([]);
      return;
    }
    featureFlowApi.list(ids).then(setHistory).catch(() => setHistory([]));
  }, [selectedIds]);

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
    const q = queryRef.current.trim();
    if (ids.length === 0) { setError('请至少选择一个仓库'); return; }
    if (!q) { setError('请输入功能描述'); return; }
    setAnalyzing(true);
    setError(null);
    // 解析中轮询期间保持 analyzing 状态，避免界面回到空态
    let keepPolling = false;
    try {
      const res = await featureFlowApi.analyze({ repo_ids: ids, query: q });
      if (res.status === 'done') {
        setResult(res);
        setPendingRepos([]);
        featureFlowApi.list(ids.sort((a, b) => a - b)).then(setHistory).catch(() => {});
        return;
      }
      // 有仓库在解析：展示解析进度并轮询，完成后自动重试
      setPendingRepos(res.pending_repos || []);
      keepPolling = true;
      pollTimer.current = setTimeout(() => runAnalyze(), 5000);
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      setError(detail || '分析失败，请重试');
      setPendingRepos([]);
    } finally {
      if (!keepPolling) setAnalyzing(false);
    }
  }, []);

  const loadFlow = useCallback(async (flowId: number) => {
    setHistoryOpen(false);
    setAnalyzing(true);
    setError(null);
    try {
      const res = await featureFlowApi.get(flowId);
      setResult(res);
      setQuery(res.query);
    } catch {
      setError('历史流程加载失败');
    } finally {
      setAnalyzing(false);
    }
  }, []);

  const removeFlow = useCallback(async (flowId: number, e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      await featureFlowApi.remove(flowId);
      setHistory((prev) => prev.filter((h) => h.id !== flowId));
      setResult((prev) => (prev?.flowId === flowId ? null : prev));
    } catch { /* 忽略删除失败 */ }
  }, []);

  const selectedRepos = repos.filter((r) => selectedIds.has(r.id));
  const narrative = result?.narrative;

  return (
    <div className="h-full flex flex-col bg-cyber-bg">
      {/* 顶栏 */}
      <header className="shrink-0 flex items-center gap-3 px-4 py-3 bg-cyber-card border-b border-cyber-border">
        <Layers className="w-5 h-5 text-cyber-primary" />
        <h1 className="text-sm font-semibold text-cyber-text">功能流程</h1>
        <span className="text-xs text-cyber-dim">功能内部架构 · 模块划分 · 数据流转 · 模块交互</span>

        <div className="ml-auto flex items-center gap-2">
          {/* 仓库多选 */}
          <div className="relative">
            <button
              onClick={() => setDropdownOpen((v) => !v)}
              className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-cyber-surface border border-cyber-border
                         text-xs text-cyber-text hover:border-cyber-primary/50 transition-colors min-w-[150px]"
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
                  {repos.map((repo) => (
                    <label
                      key={repo.id}
                      className="flex items-center gap-2.5 px-2.5 py-2 rounded-md hover:bg-cyber-surface cursor-pointer text-xs"
                    >
                      <input
                        type="checkbox"
                        checked={selectedIds.has(repo.id)}
                        onChange={() => toggleRepo(repo.id)}
                        className="accent-cyber-primary"
                      />
                      <span className="flex-1 truncate text-cyber-text">{repo.name}</span>
                      <span className={`text-[10px] shrink-0 ${
                        repo.status === 'completed' ? 'text-cyber-success'
                          : repo.status === 'failed' ? 'text-cyber-danger' : 'text-cyber-warning'
                      }`}>
                        {STATUS_LABELS[repo.status] || repo.status}
                      </span>
                    </label>
                  ))}
                </div>
              </>
            )}
          </div>

          {/* 功能描述输入 */}
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && !analyzing) runAnalyze(); }}
            placeholder="描述一个功能，如：用户下单支付流程"
            className="w-72 px-3 py-1.5 rounded-lg bg-cyber-surface border border-cyber-border text-xs
                       text-cyber-text placeholder:text-cyber-dim focus:outline-none focus:border-cyber-primary/50"
          />

          {/* 历史流程 */}
          <div className="relative">
            <button
              onClick={() => setHistoryOpen((v) => !v)}
              disabled={history.length === 0}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyber-surface border border-cyber-border
                         text-xs text-cyber-muted hover:border-cyber-primary/50 transition-colors
                         disabled:opacity-40 disabled:cursor-not-allowed"
            >
              <History className="w-3.5 h-3.5" />
              历史
            </button>
            {historyOpen && (
              <>
                <div className="fixed inset-0 z-20" onClick={() => setHistoryOpen(false)} />
                <div className="absolute right-0 top-full mt-1 z-30 w-80 max-h-80 overflow-y-auto
                                bg-cyber-card border border-cyber-border rounded-lg shadow-xl p-1.5">
                  {history.map((h) => (
                    <div
                      key={h.id}
                      onClick={() => loadFlow(h.id)}
                      className="flex items-center gap-2 px-2.5 py-2 rounded-md hover:bg-cyber-surface cursor-pointer"
                    >
                      <div className="flex-1 min-w-0">
                        <div className="text-xs text-cyber-text truncate">{h.title}</div>
                        <div className="text-[10px] text-cyber-dim truncate">
                          {h.query} · v{h.version}
                          {h.created_at ? ` · ${new Date(h.created_at).toLocaleString()}` : ''}
                        </div>
                      </div>
                      <button
                        onClick={(e) => removeFlow(h.id, e)}
                        className="p-1 rounded text-cyber-dim hover:text-cyber-danger hover:bg-cyber-danger/10"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  ))}
                </div>
              </>
            )}
          </div>

          <button
            onClick={runAnalyze}
            disabled={analyzing || selectedIds.size === 0 || !query.trim()}
            className="flex items-center gap-1.5 px-4 py-1.5 rounded-lg bg-cyber-primary/20 text-cyber-primary
                       border border-cyber-primary/30 text-xs font-medium hover:bg-cyber-primary/30 transition-colors
                       disabled:bg-cyber-surface disabled:text-cyber-dim disabled:border-cyber-border
                       disabled:cursor-not-allowed"
          >
            {analyzing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Search className="w-3.5 h-3.5" />}
            {analyzing ? '分析中...' : '开始分析'}
          </button>
        </div>
      </header>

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

      {/* 分析中 / 解析等待 */}
      {analyzing && (
        <div className="flex-1 flex flex-col items-center justify-center text-cyber-dim">
          <Loader2 className="w-10 h-10 text-cyber-primary animate-spin mb-4" />
          {pendingRepos && pendingRepos.length > 0 ? (
            <>
              <p className="text-cyber-muted text-sm">仓库解析中，完成后自动继续分析...</p>
              <div className="mt-3 space-y-2">
                {pendingRepos.map((p) => (
                  <div key={p.id} className="w-72">
                    <div className="flex justify-between text-[11px] text-cyber-dim mb-1">
                      <span>{p.name}</span>
                      <span>{p.status === 'failed' ? '失败' : `${p.progress}%`}</span>
                    </div>
                    <div className="h-1.5 bg-cyber-surface rounded-full overflow-hidden">
                      <div
                        className={`h-full rounded-full transition-all duration-500 ${
                          p.status === 'failed'
                            ? 'bg-cyber-danger'
                            : 'bg-gradient-to-r from-cyber-primary to-cyber-accent'
                        }`}
                        style={{ width: `${p.progress}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            </>
          ) : (
            <>
              <p className="text-cyber-muted text-sm">正在切片功能流程...</p>
              <p className="text-xs mt-2">锚点匹配 → 调用图前向切片 → 模块聚合 → LLM 叙事</p>
            </>
          )}
        </div>
      )}

      {/* 结果区 */}
      {!analyzing && result && (
        <div className="flex-1 min-h-0 flex">
          {/* 左：泳道流程图 */}
          <div className="flex-1 min-w-0 p-3">
            <FeatureFlowGraph slice={result.slice} />
          </div>

          {/* 右：叙事面板 */}
          <div className="w-[380px] shrink-0 border-l border-cyber-border bg-cyber-card/50 overflow-y-auto">
            <div className="p-4 space-y-4">
              <div>
                <h2 className="text-sm font-semibold text-cyber-text">{result.title}</h2>
                {narrative?.summary && (
                  <p className="text-xs text-cyber-muted leading-relaxed mt-1.5">{narrative.summary}</p>
                )}
              </div>

              {result.slice && <section>
                <select aria-label="查看流程节点全部下游" value={inspectId} onChange={e => setInspectId(Number(e.target.value))}
                  className="w-full bg-cyber-surface p-2 text-sm">
                  <option value={0}>浏览节点的全部直接调用</option>
                  {result.slice.nodes.map(n => <option key={n.id} value={n.id}>{n.parentName} {n.name}</option>)}
                </select>
                {result.slice.nodes.filter(n => n.id === inspectId).map(n =>
                  <CallBrowser key={n.id} repoId={n.repoId} symbolId={n.id} analysisId={result.slice.analysisIds?.[n.repoId]} />)}
              </section>}
              {/* 入口锚点 */}
              <div>
                <h3 className="text-xs font-medium text-cyber-dim mb-2">入口锚点</h3>
                <div className="space-y-1.5">
                  {result.anchors.map((a) => (
                    <div key={`${a.anchorType}-${a.symbolId}`} className="px-2.5 py-2 rounded-lg bg-cyber-surface border border-cyber-border">
                      <div className="text-xs text-cyber-text flex items-center gap-1.5">
                        <span className="text-[10px] px-1 py-0.5 rounded bg-cyber-primary/10 text-cyber-primary shrink-0">
                          {ANCHOR_TYPE_LABELS[a.anchorType || 'api'] || a.anchorType}
                        </span>
                        <span className="truncate">
                          {a.routePath
                            ? <><span className="text-cyber-primary font-medium">{a.httpMethod}</span>{' '}{a.routePath}</>
                            : a.name}
                        </span>
                      </div>
                      <div className="text-[10px] text-cyber-dim mt-0.5 truncate">
                        {a.className} · {a.repoName}
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {/* 阶段划分 */}
              {narrative?.phases && narrative.phases.length > 0 && (
                <div>
                  <h3 className="text-xs font-medium text-cyber-dim mb-2">流程阶段</h3>
                  <div className="space-y-2">
                    {narrative.phases.map((p, i) => (
                      <div key={i} className="flex gap-2.5">
                        <div className="shrink-0 w-5 h-5 rounded-full bg-cyber-primary/15 text-cyber-primary
                                        text-[10px] font-semibold flex items-center justify-center mt-0.5">
                          {i + 1}
                        </div>
                        <div className="min-w-0">
                          <div className="text-xs font-medium text-cyber-text">{p.name}</div>
                          <div className="text-[11px] text-cyber-muted leading-relaxed">{p.description}</div>
                          {p.modules && p.modules.length > 0 && (
                            <div className="flex flex-wrap gap-1 mt-1">
                              {p.modules.map((m) => (
                                <span key={m} className="text-[10px] px-1.5 py-0.5 rounded bg-cyber-primary/10 text-cyber-primary">
                                  {m}
                                </span>
                              ))}
                            </div>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* 数据流转 */}
              {narrative?.dataFlow && (
                <div>
                  <h3 className="text-xs font-medium text-cyber-dim mb-1.5">数据流转</h3>
                  <p className="text-[11px] text-cyber-muted leading-relaxed">{narrative.dataFlow}</p>
                </div>
              )}

              {/* 模块交互 */}
              {narrative?.moduleInteractions && (
                <div>
                  <h3 className="text-xs font-medium text-cyber-dim mb-1.5">模块交互</h3>
                  <p className="text-[11px] text-cyber-muted leading-relaxed">{narrative.moduleInteractions}</p>
                </div>
              )}

              {/* 模块交互边（事实数据） */}
              {result.slice.moduleEdges.length > 0 && (
                <div>
                  <h3 className="text-xs font-medium text-cyber-dim mb-2">模块调用关系</h3>
                  <div className="space-y-1">
                    {result.slice.moduleEdges.map((e, i) => {
                      const src = result.slice.modules.find((m) => m.key === e.source);
                      const dst = result.slice.modules.find((m) => m.key === e.target);
                      return (
                        <div key={i} className="text-[11px] text-cyber-muted px-2 py-1.5 rounded bg-cyber-surface">
                          {src?.name || e.source} → {dst?.name || e.target}
                          <span className="text-cyber-dim">（{e.count} 次调用）</span>
                          {e.entities.length > 0 && (
                            <span className="text-cyber-dim"> · {e.entities.join(', ')}</span>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* 空状态 */}
      {!analyzing && !result && !error && (
        <div className="flex-1 flex items-center justify-center text-cyber-dim">
          <div className="text-center">
            <Layers className="w-16 h-16 mx-auto mb-4 opacity-20" />
            <p className="text-lg mb-1">选择仓库，描述一个功能</p>
            <p className="text-sm">从功能入口还原内部流程：模块划分、数据流转、模块交互</p>
            <p className="text-xs mt-2 text-cyber-dim/70">静态切片保证事实可复现，LLM 负责语义归纳</p>
          </div>
        </div>
      )}
    </div>
  );
}
