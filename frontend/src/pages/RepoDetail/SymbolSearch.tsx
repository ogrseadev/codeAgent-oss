import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { chainApi } from '../../api/chain';

export default function SymbolSearch({ repoId }: { repoId: number }) {
  const [query, setQuery] = useState('');
  const [items, setItems] = useState<Awaited<ReturnType<typeof chainApi.searchSymbols>>>([]);
  const [status, setStatus] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      if (!query.trim()) return;
      try {
        const results = await chainApi.searchSymbols(repoId, query.trim(), controller.signal);
        if (controller.signal.aborted) return;
        setItems(results);
        setStatus(results.length ? '' : '没有匹配的方法或函数');
      } catch {
        if (!controller.signal.aborted) setStatus('搜索失败，请重新输入');
      }
    }, 250);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [query, repoId]);
  return (
    <section className="mb-5">
      <input aria-label="搜索方法或函数" placeholder="搜索方法或函数，例如 Scheduler.ScheduleOne"
        className="w-full px-4 py-2 rounded-lg bg-cyber-surface border border-cyber-border text-sm"
        value={query} onChange={event => {
          setQuery(event.target.value);
          setItems([]);
          setStatus(event.target.value.trim() ? '搜索中…' : '');
        }} />
      <p role="status" className="text-xs text-cyber-muted">{status}</p>
      <ul className="max-h-64 overflow-y-auto">
        {items.map(item => <li key={item.id}>
          <Link className="block p-2 text-sm hover:bg-cyber-surface" to={`/repo/${repoId}/chain?symbol=${item.id}`}>
            {item.display_name} <span className="text-cyber-muted">{item.file_path}:{item.start_line}</span>
          </Link>
        </li>)}
      </ul>
    </section>
  );
}
