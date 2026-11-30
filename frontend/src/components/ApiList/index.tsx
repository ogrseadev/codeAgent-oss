import { chainApi } from '../../api/chain';
import { hasPerm } from '../../utils/perm';
import { useRepoStore } from '../../store';
import { useState, useMemo } from 'react';
import { FileCode, ArrowRight, BookOpen, Search } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import CopyButton from '../CopyButton';
import { groupEndpointsByModule, endpointBrief, frameworkLabel } from '../../utils/endpoint';
import type { ApiEndpoint } from '../../types';

interface ApiListProps {
  endpoints: ApiEndpoint[];
  repoId: number;
  showSearch?: boolean;
}

const methodColors: Record<string, string> = {
  GET: 'bg-cyber-success/20 text-cyber-success',
  POST: 'bg-cyber-primary/20 text-cyber-primary',
  PUT: 'bg-cyber-warning/20 text-cyber-warning',
  DELETE: 'bg-cyber-danger/20 text-cyber-danger',
  PATCH: 'bg-cyber-purple/20 text-cyber-purple',
  RPC: 'bg-cyber-accent/20 text-cyber-accent',
};

export default function ApiList({ endpoints, repoId, showSearch = false }: ApiListProps) {
  const navigate = useNavigate();
  const { repos, fetchEndpoints } = useRepoStore();
  const canEdit = hasPerm(repos.find(r => r.id === repoId)?.my_perm ?? null, 'edit');
  const [error, setError] = useState('');
  async function editCore(ep: ApiEndpoint) {
    const module = window.prompt('核心入口所属业务模块（留空取消固定）', ep.core_module ?? '');
    if (module === null) return;
    try {
      await chainApi.setCore(repoId, ep.id, module);
      await fetchEndpoints(repoId);
      setError('');
    } catch { setError('保存核心入口失败'); }
  }
  const [searchText, setSearchText] = useState('');

  const filteredEndpoints = useMemo(() => {
    if (!searchText.trim()) return endpoints;
    const keyword = searchText.toLowerCase();
    return endpoints.filter(
      (ep) =>
        ep.core_module?.toLowerCase().includes(keyword) ||
        (ep.route_path && ep.route_path.toLowerCase().includes(keyword)) ||
        (ep.description && ep.description.toLowerCase().includes(keyword)) ||
        (ep.class_name && ep.class_name.toLowerCase().includes(keyword)) ||
        (ep.bean_name && ep.bean_name.toLowerCase().includes(keyword))
    );
  }, [endpoints, searchText]);

  if (endpoints.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center py-20 text-cyber-dim">
        <FileCode className="w-16 h-16 mb-4 opacity-30" />
        <p className="text-lg">暂无接口数据</p>
        <p className="text-sm mt-1">当前解析结果中没有识别到 API 接口</p>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      {error && <p role="alert">{error}</p>}
      {showSearch && endpoints.length > 0 && (
        <div className="relative">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-cyber-dim" />
          <input
            type="text"
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
            placeholder="模糊搜索接口名称、描述、类名..."
            className="w-full pl-10 pr-4 py-2.5 rounded-lg bg-cyber-surface border border-cyber-border
                       text-sm text-cyber-text placeholder-cyber-dim
                       focus:outline-none focus:border-cyber-primary/50 transition-colors"
          />
        </div>
      )}

      {filteredEndpoints.length === 0 && searchText && (
        <div className="text-center py-8 text-cyber-dim">
          <p className="text-sm">未找到匹配 "{searchText}" 的接口</p>
        </div>
      )}

      <div className="flex flex-col gap-6">
        {groupEndpointsByModule(filteredEndpoints).map((group) => (
          <div key={group.module}>
            {/* 功能模块分组标题 */}
            <div className="flex items-center gap-2 mb-3">
              <span className="text-sm font-semibold text-cyber-accent font-mono truncate">{group.module}</span>
              <span className="text-xs text-cyber-dim shrink-0">{group.endpoints.length} 个接口</span>
              <div className="flex-1 h-px bg-cyber-border" />
            </div>
            <div className="grid gap-3">
              {group.endpoints.map((endpoint) => {
                const method = endpoint.http_method || 'GET';
                const colorClass = methodColors[method] || methodColors.GET;
                const brief = endpointBrief(endpoint);
                const fwLabel = frameworkLabel(endpoint);

                return (
                  <div
                    key={endpoint.id}
                    className="group bg-cyber-card border border-cyber-border rounded-lg p-4
                               flex items-center justify-between transition-all duration-200
                               hover:border-cyber-primary/30 hover:bg-cyber-card/80"
                  >
                    <div className="flex items-center gap-4 flex-1 min-w-0">
                      <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-mono font-semibold ${colorClass} min-w-[60px] justify-center`}>
                        {method}
                      </span>
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="text-sm font-mono text-cyber-text truncate">
                            {endpoint.route_path || '/unknown'}
                          </span>
                          {fwLabel && (
                            <span className="text-[10px] px-1.5 py-0.5 rounded bg-cyber-accent/10 text-cyber-accent/80 shrink-0 hidden md:inline">
                              {fwLabel}
                            </span>
                          )}
                        </div>
                        {brief && (
                          <p className="text-xs text-cyber-dim truncate mt-0.5" title={brief}>
                            {brief}
                          </p>
                        )}
                      </div>
                    </div>

                    <div className="flex items-center gap-2 shrink-0">
                      {canEdit && <button className="text-xs" onClick={() => editCore(endpoint)}>{endpoint.core_module ? "编辑核心入口" : "固定入口"}</button>}
                      <CopyButton text={endpoint.route_path || ''} className="opacity-0 group-hover:opacity-100" />
                      <button
                        onClick={() => navigate(`/repo/${repoId}/chain?endpoint=${endpoint.id}`)}
                        className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium
                                   bg-cyber-primary/10 text-cyber-primary hover:bg-cyber-primary/20 transition-colors"
                      >
                        <ArrowRight className="w-3.5 h-3.5" />
                        链路图
                      </button>
                      <button
                        onClick={() => navigate(`/repo/${repoId}/wiki?endpoint=${endpoint.id}`)}
                        className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium
                                   bg-cyber-purple/10 text-cyber-purple hover:bg-cyber-purple/20 transition-colors"
                      >
                        <BookOpen className="w-3.5 h-3.5" />
                        文档
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
