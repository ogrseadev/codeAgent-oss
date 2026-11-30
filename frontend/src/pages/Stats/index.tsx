import { useCallback, useEffect, useState } from 'react';
import {
  BarChart3, GitBranch, CheckCircle2, Braces, FileText, MessageSquare,
  MessageCircleQuestion, MousePointerClick, Coins, ChevronLeft, ChevronRight,
} from 'lucide-react';
import {
  ResponsiveContainer, LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, Legend,
} from 'recharts';
import { statsApi } from '../../api';
import type { StatsOverview, StatsTrends, OperationLogList } from '../../types/stats';

const ACTION_LABELS: Record<string, string> = {
  repo_create: '创建仓库',
  repo_delete: '删除仓库',
  parse_trigger: '触发解析',
  wiki_generate: '生成文档',
  chat_message: '智能问答',
  endpoint_view: '查看链路图',
};

const SCENE_LABELS: Record<string, string> = {
  chat: '智能问答',
  wiki_generate: '文档生成',
  chain_analyze: '链路分析',
  summary: '会话摘要',
};

function formatNumber(n: number | undefined): string {
  if (n === undefined || n === null) return '-';
  return n.toLocaleString('zh-CN');
}

export default function StatsPage() {
  const [overview, setOverview] = useState<StatsOverview | null>(null);
  const [trends, setTrends] = useState<StatsTrends | null>(null);
  const [days, setDays] = useState(7);
  const [operations, setOperations] = useState<OperationLogList | null>(null);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const loadOperations = useCallback(async (p: number) => {
    try {
      const data = await statsApi.getOperations(p, 15);
      setOperations(data);
    } catch {
      setError('操作记录加载失败');
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      setError('');
      try {
        const [ov, tr] = await Promise.all([
          statsApi.getOverview(),
          statsApi.getTrends(days),
        ]);
        if (cancelled) return;
        setOverview(ov);
        setTrends(tr);
      } catch {
        if (!cancelled) setError('统计数据加载失败，请确认后端服务已启动');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [days]);

  useEffect(() => {
    loadOperations(page);
  }, [page, loadOperations]);

  const cards = overview ? [
    { label: '代码库', value: overview.repo_total, sub: `已完成 ${overview.repo_completed}`, icon: GitBranch },
    { label: '接口总数', value: overview.api_total, sub: '解析识别的 API 端点', icon: Braces },
    { label: 'Wiki 文档', value: overview.wiki_total, sub: '累计生成文档数', icon: FileText },
    { label: '会话总数', value: overview.conversation_total, sub: `消息 ${overview.message_total} 条`, icon: MessageSquare },
    { label: '问答次数', value: overview.question_total, sub: '用户提问总数', icon: MessageCircleQuestion },
    { label: '操作总数', value: overview.operation_total, sub: '用户操作记录', icon: MousePointerClick },
    {
      label: 'Token 消耗',
      value: overview.token.total_tokens,
      sub: `输入 ${formatNumber(overview.token.prompt_tokens)} / 输出 ${formatNumber(overview.token.completion_tokens)}`,
      icon: Coins,
      format: true,
    },
    {
      label: 'LLM 调用',
      value: overview.token.calls,
      sub: <span className="inline-flex items-center gap-1"><CheckCircle2 className="w-3 h-3" /> 含问答/文档/摘要</span>,
      icon: CheckCircle2,
    },
  ] : [];

  const totalPages = operations ? Math.max(1, Math.ceil(operations.total / operations.page_size)) : 1;

  return (
    <div className="h-full overflow-y-auto">
      <header className="px-8 py-6 border-b border-cyber-border sticky top-0 bg-cyber-bg z-10">
        <h1 className="text-2xl font-bold text-cyber-text flex items-center gap-3">
          <BarChart3 className="w-6 h-6 text-cyber-primary" />
          数据统计
        </h1>
        <p className="text-sm text-cyber-dim mt-1">代码库大盘、用户操作记录与 Token 消耗统计</p>
      </header>

      {error && (
        <div className="mx-8 mt-4 p-3 rounded-lg bg-red-500/10 border border-red-500/30 text-red-400 text-sm">
          {error}
        </div>
      )}

      <div className="max-w-7xl mx-auto p-8 space-y-6">
        {/* 大盘卡片 */}
        <section className="grid grid-cols-2 md:grid-cols-4 gap-4">
          {loading && !overview
            ? Array.from({ length: 8 }).map((_, i) => (
                <div key={i} className="h-28 rounded-xl bg-cyber-card border border-cyber-border animate-pulse" />
              ))
            : cards.map((c) => (
                <div key={c.label} className="bg-cyber-card border border-cyber-border rounded-xl p-4">
                  <div className="flex items-center justify-between">
                    <span className="text-xs text-cyber-dim">{c.label}</span>
                    <c.icon className="w-4 h-4 text-cyber-primary" />
                  </div>
                  <div className="mt-2 text-2xl font-bold text-cyber-text font-mono">
                    {c.format ? formatNumber(c.value) : c.value}
                  </div>
                  <div className="mt-1 text-xs text-cyber-dim truncate">{c.sub}</div>
                </div>
              ))}
        </section>

        {/* 趋势图 */}
        <section className="bg-cyber-card border border-cyber-border rounded-xl p-6">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-lg font-semibold text-cyber-text">趋势统计</h2>
            <div className="flex gap-1 bg-cyber-surface rounded-lg p-1">
              {[7, 30].map((d) => (
                <button
                  key={d}
                  onClick={() => setDays(d)}
                  className={`px-3 py-1 rounded-md text-xs transition-colors ${
                    days === d
                      ? 'bg-cyber-primary/20 text-cyber-primary'
                      : 'text-cyber-dim hover:text-cyber-text'
                  }`}
                >
                  近 {d} 天
                </button>
              ))}
            </div>
          </div>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div>
              <p className="text-xs text-cyber-dim mb-2">操作与问答次数</p>
              <ResponsiveContainer width="100%" height={260}>
                <LineChart data={trends?.items ?? []}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" />
                  <XAxis dataKey="date" tick={{ fill: '#8899aa', fontSize: 11 }} tickFormatter={(v: string) => v.slice(5)} />
                  <YAxis tick={{ fill: '#8899aa', fontSize: 11 }} allowDecimals={false} />
                  <Tooltip
                    contentStyle={{ background: '#161b26', border: '1px solid rgba(255,255,255,0.1)', borderRadius: 8 }}
                    labelStyle={{ color: '#e2e8f0' }}
                  />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  <Line type="monotone" dataKey="operations" name="操作次数" stroke="#38bdf8" strokeWidth={2} dot={false} />
                  <Line type="monotone" dataKey="questions" name="问答次数" stroke="#34d399" strokeWidth={2} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
            <div>
              <p className="text-xs text-cyber-dim mb-2">Token 消耗</p>
              <ResponsiveContainer width="100%" height={260}>
                <LineChart data={trends?.items ?? []}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" />
                  <XAxis dataKey="date" tick={{ fill: '#8899aa', fontSize: 11 }} tickFormatter={(v: string) => v.slice(5)} />
                  <YAxis tick={{ fill: '#8899aa', fontSize: 11 }} width={70} />
                  <Tooltip
                    contentStyle={{ background: '#161b26', border: '1px solid rgba(255,255,255,0.1)', borderRadius: 8 }}
                    labelStyle={{ color: '#e2e8f0' }}
                    formatter={(v) => formatNumber(Number(v ?? 0))}
                  />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  <Line type="monotone" dataKey="tokens" name="Token 消耗" stroke="#f472b6" strokeWidth={2} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>
        </section>

        {/* Token 场景分布 + 操作记录 */}
        <section className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="bg-cyber-card border border-cyber-border rounded-xl p-6">
            <h2 className="text-lg font-semibold text-cyber-text mb-4">Token 场景分布</h2>
            {trends?.token_by_scene?.length ? (
              <div className="space-y-4">
                {trends.token_by_scene.map((s) => {
                  const max = Math.max(...trends.token_by_scene.map((x) => x.total_tokens), 1);
                  const pct = Math.max(2, Math.round((s.total_tokens / max) * 100));
                  return (
                    <div key={s.scene}>
                      <div className="flex items-center justify-between text-xs mb-1.5">
                        <span className="text-cyber-muted">
                          {SCENE_LABELS[s.scene] ?? s.scene}
                          <span className="text-cyber-dim ml-2">{s.calls} 次</span>
                        </span>
                        <span className="text-cyber-text font-mono">{formatNumber(s.total_tokens)}</span>
                      </div>
                      <div className="h-2 rounded-full bg-cyber-surface overflow-hidden">
                        <div
                          className="h-full rounded-full bg-gradient-to-r from-cyber-primary/60 to-cyber-primary"
                          style={{ width: `${pct}%` }}
                        />
                      </div>
                      <div className="mt-1 text-[11px] text-cyber-dim">
                        输入 {formatNumber(s.prompt_tokens)} · 输出 {formatNumber(s.completion_tokens)}
                      </div>
                    </div>
                  );
                })}
                <p className="text-[11px] text-cyber-dim pt-2 border-t border-cyber-border">
                  * Token 统计自埋点上线后开始记录，历史调用不回溯
                </p>
              </div>
            ) : (
              <p className="text-sm text-cyber-dim py-8 text-center">暂无 Token 消耗记录</p>
            )}
          </div>

          <div className="lg:col-span-2 bg-cyber-card border border-cyber-border rounded-xl p-6">
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-lg font-semibold text-cyber-text">操作记录</h2>
              <span className="text-xs text-cyber-dim">共 {formatNumber(operations?.total ?? 0)} 条</span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs text-cyber-dim border-b border-cyber-border">
                    <th className="py-2 pr-4 font-medium">时间</th>
                    <th className="py-2 pr-4 font-medium">操作</th>
                    <th className="py-2 pr-4 font-medium">描述</th>
                    <th className="py-2 font-medium">关联</th>
                  </tr>
                </thead>
                <tbody>
                  {operations?.items?.length ? (
                    operations.items.map((op) => (
                      <tr key={op.id} className="border-b border-cyber-border/50 text-cyber-muted">
                        <td className="py-2.5 pr-4 text-xs whitespace-nowrap font-mono">
                          {op.created_at ? new Date(op.created_at).toLocaleString('zh-CN', { hour12: false }) : '-'}
                        </td>
                        <td className="py-2.5 pr-4 whitespace-nowrap">
                          <span className="inline-block px-2 py-0.5 rounded-md bg-cyber-primary/10 text-cyber-primary text-xs">
                            {ACTION_LABELS[op.action] ?? op.action}
                          </span>
                        </td>
                        <td className="py-2.5 pr-4 max-w-[280px] truncate" title={op.detail ?? ''}>
                          {op.detail ?? '-'}
                        </td>
                        <td className="py-2.5 text-xs whitespace-nowrap">
                          {op.repo_id != null && <span className="text-cyber-dim">repo#{op.repo_id} </span>}
                          {op.api_endpoint_id != null && <span className="text-cyber-dim">api#{op.api_endpoint_id}</span>}
                          {op.repo_id == null && op.api_endpoint_id == null && <span className="text-cyber-dim">-</span>}
                        </td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td colSpan={4} className="py-10 text-center text-cyber-dim text-sm">
                        暂无操作记录
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>

            {/* 分页 */}
            {totalPages > 1 && (
              <div className="flex items-center justify-end gap-3 mt-4">
                <button
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  disabled={page <= 1}
                  className="p-1.5 rounded-lg border border-cyber-border text-cyber-dim hover:text-cyber-text disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
                >
                  <ChevronLeft className="w-4 h-4" />
                </button>
                <span className="text-xs text-cyber-dim font-mono">
                  {page} / {totalPages}
                </span>
                <button
                  onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                  disabled={page >= totalPages}
                  className="p-1.5 rounded-lg border border-cyber-border text-cyber-dim hover:text-cyber-text disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
                >
                  <ChevronRight className="w-4 h-4" />
                </button>
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
