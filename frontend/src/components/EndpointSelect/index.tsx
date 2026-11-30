import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import { Search, Star, ChevronDown, Check } from 'lucide-react';
import { endpointBrief } from '../../utils/endpoint';
import { getFavoriteSnapshot, subscribeFavorites, toggleFavoriteEndpoint } from '../../utils/favorites';
import type { ApiEndpoint } from '../../types';

const methodColors: Record<string, string> = {
  GET: 'bg-cyber-success/20 text-cyber-success',
  POST: 'bg-cyber-primary/20 text-cyber-primary',
  PUT: 'bg-cyber-warning/20 text-cyber-warning',
  DELETE: 'bg-cyber-danger/20 text-cyber-danger',
  PATCH: 'bg-cyber-purple/20 text-cyber-purple',
  RPC: 'bg-cyber-accent/20 text-cyber-accent',
};

interface EndpointSelectProps {
  endpoints: ApiEndpoint[];
  value: number | null;
  onChange: (id: number | null) => void;
}

/**
 * 接口选择下拉：
 * - 列表展示接口路径 + 简洁描述
 * - 支持按路径/描述/类名/HTTP 方法模糊搜索
 * - 支收藏（星标，localStorage 持久化）与「只看收藏」过滤
 */
export default function EndpointSelect({ endpoints, value, onChange }: EndpointSelectProps) {
  const [open, setOpen] = useState(false);
  const [searchText, setSearchText] = useState('');
  const [onlyFavorites, setOnlyFavorites] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const favorites = useSyncExternalStore(subscribeFavorites, getFavoriteSnapshot);

  // 打开时聚焦搜索框
  useEffect(() => {
    if (open) {
      setSearchText('');
      requestAnimationFrame(() => searchInputRef.current?.focus());
    }
  }, [open]);

  // 点击组件外部关闭下拉
  useEffect(() => {
    if (!open) return;
    const handleClick = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClick);
    return () => document.removeEventListener('mousedown', handleClick);
  }, [open]);

  const selected = endpoints.find((ep) => ep.id === value) || null;

  const filtered = useMemo(() => {
    const keyword = searchText.trim().toLowerCase();
    return endpoints.filter((ep) => {
      if (onlyFavorites && !favorites.has(ep.id)) return false;
      if (!keyword) return true;
      return (
        (ep.route_path || '').toLowerCase().includes(keyword) ||
        (ep.description || '').toLowerCase().includes(keyword) ||
        (ep.class_name || '').toLowerCase().includes(keyword) ||
        (ep.bean_name || '').toLowerCase().includes(keyword) ||
        (ep.http_method || '').toLowerCase().includes(keyword)
      );
    });
  }, [endpoints, searchText, onlyFavorites, favorites]);

  // 鼠标划选文本复制时（存在选区）不触发选中，避免下拉立即关闭导致无法复制
  const handleSelect = (ep: ApiEndpoint) => {
    const selection = window.getSelection();
    if (selection && selection.toString().length > 0) return;
    onChange(ep.id);
    setOpen(false);
  };

  const handleToggleFavorite = (e: React.MouseEvent, id: number) => {
    e.stopPropagation();
    toggleFavoriteEndpoint(id);
  };

  const selectedMethod = selected?.http_method || 'GET';
  const selectedColor = methodColors[selectedMethod] || methodColors.GET;

  // 点击触发按钮：划选文本复制时不切换下拉，避免选区被清空
  const handleTriggerClick = () => {
    const selection = window.getSelection();
    if (selection && selection.toString().length > 0) return;
    setOpen((v) => !v);
  };

  return (
    <div ref={rootRef} className="relative flex-1 min-w-0">
      {/* 触发按钮：展示当前选中接口 */}
      <button
        type="button"
        onClick={handleTriggerClick}
        className="w-full flex items-center gap-2 bg-cyber-surface border border-cyber-border rounded-lg px-3 py-1.5 text-xs
                   text-cyber-text focus:outline-none focus:border-cyber-primary/50 transition-colors"
      >
        {selected ? (
          <>
            <span className={`shrink-0 px-1.5 py-0.5 rounded text-[10px] font-mono font-semibold ${selectedColor}`}>
              {selectedMethod}
            </span>
            <span className="flex-1 min-w-0 truncate text-left font-mono select-text">{selected.route_path || '/unknown'}</span>
          </>
        ) : (
          <span className="flex-1 text-left text-cyber-dim">选择接口...</span>
        )}
        <ChevronDown className={`w-3.5 h-3.5 text-cyber-dim shrink-0 transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>

      {/* 下拉面板 */}
      {open && (
        <div className="absolute left-0 right-0 top-full mt-1 z-50 rounded-lg border border-cyber-border bg-cyber-card shadow-xl overflow-hidden">
          {/* 搜索 + 收藏过滤 */}
          <div className="flex items-center gap-1.5 p-2 border-b border-cyber-border">
            <div className="relative flex-1 min-w-0">
              <Search className="absolute left-2 top-1/2 -translate-y-1/2 w-3 h-3 text-cyber-dim pointer-events-none" />
              <input
                ref={searchInputRef}
                type="text"
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
                placeholder="模糊搜索接口/描述..."
                className="w-full pl-7 pr-2 py-1 rounded-md bg-cyber-surface border border-cyber-border
                           text-xs text-cyber-text placeholder-cyber-dim
                           focus:outline-none focus:border-cyber-primary/50"
              />
            </div>
            <button
              type="button"
              onClick={() => setOnlyFavorites((v) => !v)}
              title={onlyFavorites ? '显示全部接口' : '只看收藏接口'}
              className={`shrink-0 flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-medium transition-colors ${
                onlyFavorites
                  ? 'bg-cyber-warning/15 text-cyber-warning'
                  : 'text-cyber-dim hover:text-cyber-text hover:bg-cyber-surface'
              }`}
            >
              <Star className={`w-3 h-3 ${onlyFavorites ? 'fill-current' : ''}`} />
              收藏
            </button>
          </div>

          {/* 接口列表 */}
          <div className="max-h-64 overflow-y-auto">
            {filtered.length === 0 ? (
              <div className="py-6 text-center text-xs text-cyber-dim">
                {onlyFavorites ? '暂无收藏接口' : '未找到匹配接口'}
              </div>
            ) : (
              filtered.map((ep) => {
                const method = ep.http_method || 'GET';
                const colorClass = methodColors[method] || methodColors.GET;
                const brief = endpointBrief(ep);
                const favored = favorites.has(ep.id);
                const isSelected = ep.id === value;
                return (
                  <div
                    key={ep.id}
                    onClick={() => handleSelect(ep)}
                    className={`group flex items-center gap-2 px-2.5 py-2 cursor-pointer border-b border-cyber-border/50 last:border-b-0 transition-colors ${
                      isSelected ? 'bg-cyber-primary/10' : 'hover:bg-cyber-surface/60'
                    }`}
                  >
                    <span className={`shrink-0 px-1.5 py-0.5 rounded text-[10px] font-mono font-semibold ${colorClass}`}>
                      {method}
                    </span>
                    <div className="flex-1 min-w-0">
                      <div className="text-xs font-mono text-cyber-text truncate select-text">{ep.route_path || '/unknown'}</div>
                      {brief && (
                        <div className="text-[10px] text-cyber-dim truncate mt-0.5 select-text" title={brief}>
                          {brief}
                        </div>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={(e) => handleToggleFavorite(e, ep.id)}
                      title={favored ? '取消收藏' : '收藏'}
                      className={`shrink-0 p-1 rounded-md transition-colors ${
                        favored
                          ? 'text-cyber-warning'
                          : 'text-cyber-dim/50 hover:text-cyber-warning hover:bg-cyber-surface'
                      }`}
                    >
                      <Star className={`w-3.5 h-3.5 ${favored ? 'fill-current' : ''}`} />
                    </button>
                    {isSelected && <Check className="w-3.5 h-3.5 text-cyber-primary shrink-0" />}
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}
