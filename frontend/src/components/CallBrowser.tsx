import { useEffect, useState } from 'react';
import { errorDetail } from '../api/client';
import { chainApi, type CallPage } from '../api/chain';

export default function CallBrowser({ repoId, symbolId, analysisId }: { repoId: number; symbolId: number; analysisId?: string | null }) {
  const [path, setPath] = useState<{ id: number; name: string; repo: number; version?: string | null }[]>([]);
  const [search, setSearch] = useState('');
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<CallPage | null>(null);
  const [error, setError] = useState('');
  const current = path[path.length - 1]?.id ?? symbolId;
  const currentRepo = path[path.length - 1]?.repo ?? repoId;
  const version = path.length ? path[path.length - 1].version : analysisId;
  useEffect(() => {
    let active = true;
    setPage(null);
    setError('');
    const timer = setTimeout(() => {
      chainApi.directCalls(currentRepo, current, search, offset, version)
        .then(result => { if (active) setPage(result); })
        .catch(err => { if (active) setError(errorDetail(err, '查询失败，请重新打开')); });
    }, 150);
    return () => { active = false; clearTimeout(timer); };
  }, [currentRepo, current, search, offset, version]);
  function navigate(next: typeof path) {
    setPath(next);
    setSearch('');
    setOffset(0);
  }
  return <section className="space-y-2 text-xs">
    <div className="flex items-center justify-between">
      <strong>全部直接调用 {page && `（${page.total}）`}</strong>
      {path.length > 0 && <button onClick={() => navigate(path.slice(0, -1))}>返回上一级</button>}
    </div>
    {path.length > 0 && <div>{path.map(p => p.name).join(' › ')}</div>}
    <input aria-label="搜索规则或调用条件" placeholder="搜索方法、类、文件或条件" value={search}
      onChange={e => { setSearch(e.target.value); setOffset(0); }}
      className="w-full rounded bg-cyber-bg p-2 border border-cyber-border" />
    {error ? error : !page ? '查询中…' : page.items.length === 0 ? '没有匹配的调用' :
      page.items.map(c => <details key={c.id} className="border-b border-cyber-border py-1">
        <summary className="cursor-pointer break-all">{[c.parent_name, c.name].filter(Boolean).join('.')} {c.condition}</summary>
        <p>调用处 {page.caller_file}{c.call_site_line && `:${c.call_site_line}`}</p>
        <p>定义 {c.file_path}:{c.start_line}</p>
        {c.code_snippet && <pre className="max-h-36 overflow-auto">{c.code_snippet}</pre>}
        <button onClick={() => navigate([...path, {id: c.symbol_id, name: c.name, repo: currentRepo, version: page.analysis_id}])}>查看下游</button>
      </details>)}
    {page?.boundaries.map((b, idx) => <div key={idx} className="border-t border-cyber-border py-2">
      <strong>{b.transport} · {b.channel}</strong><p>{b.evidence} · L{b.line}</p>
      {b.targets.length === 0 ? '尚无可见接收方' : b.targets.map((t, i) =>
        <button className="block text-left" key={i} title={t.evidence}
          onClick={() => navigate([...path, {id:t.id, repo:t.repo_id, name:t.name, version:t.analysis_id}])}>
          候选接收方 {t.repo_name} · {t.name} · {t.file_path}:{t.line}
        </button>)}
    </div>)}
    {page && page.total > 20 && <div className="flex justify-between">
      <button disabled={offset === 0} onClick={() => setOffset(offset - 20)}>上一页</button>
      <span>{offset + 1}–{Math.min(offset + 20, page.total)}</span>
      <button disabled={offset + 20 >= page.total} onClick={() => setOffset(offset + 20)}>下一页</button>
    </div>}
  </section>;
}
