import { useState, useEffect, useCallback, useRef } from 'react';
import { GitBranch, FileCode, BookOpen, Loader2, Search, AlertCircle, MessageCircle, X } from 'lucide-react';
import { useCategoryStore, useChainStore, useRepoStore } from '../../store';
import { chainApi } from '../../api';
import ChainGraphComponent from '../ChainGraph';
import WikiViewer from '../WikiViewer';
import ChatPanel from '../ChatPanel';
import FloatingBox from '../FloatingBox';
import CopyButton from '../CopyButton';
import { groupEndpointsByModule, endpointBrief, frameworkLabel } from '../../utils/endpoint';
import type { ApiEndpoint } from '../../types';

const methodColors: Record<string, string> = {
  GET: 'bg-cyber-success/20 text-cyber-success',
  POST: 'bg-cyber-primary/20 text-cyber-primary',
  PUT: 'bg-cyber-warning/20 text-cyber-warning',
  DELETE: 'bg-cyber-danger/20 text-cyber-danger',
  PATCH: 'bg-cyber-purple/20 text-cyber-purple',
  RPC: 'bg-cyber-accent/20 text-cyber-accent',
};

export default function RightPanel() {
  const { selectedNodeId, nodes } = useCategoryStore();
  const { expandGraph, expanding, graph, loadGraph, clearGraph, loading: chainLoading, error: chainError } = useChainStore();
  const { repos } = useRepoStore();
  const [activeTab, setActiveTab] = useState<'chain' | 'wiki'>('chain');
  const [endpoints, setEndpoints] = useState<ApiEndpoint[]>([]);
  const [wikiEndpointId, setWikiEndpointId] = useState<number | null>(null);
  const [loadingEndpoints, setLoadingEndpoints] = useState(false);
  const [searchText, setSearchText] = useState('');
  const [showChat, setShowChat] = useState(false);
  const searchTimer = useRef<ReturnType<typeof setTimeout>>();

  const selectedNode = selectedNodeId ? nodes.find((n) => n.id === selectedNodeId) : null;
  const repo = selectedNode?.repo_id ? repos.find((r) => r.id === selectedNode.repo_id) : null;

  const searchVersion = useRef(0);

  const invalidateSearch = useCallback(() => { searchVersion.current++; }, []);

  // 当选中节点变化时，加载内容
  useEffect(() => {
    searchVersion.current++;
    clearTimeout(searchTimer.current);
    setLoadingEndpoints(false);
    if (!selectedNode?.repo_id) {
      setEndpoints([]);
      setSearchText('');
      setWikiEndpointId(null);
      clearGraph();
      return;
    }

    // 如果仓库正在解析中，不加载接口（等待解析完成），并清空上一节点残留的链路图
    if (repo && (repo.status === 'cloning' || repo.status === 'parsing')) {
      setEndpoints([]);
      setWikiEndpointId(null);
      clearGraph();
      return;
    }

    let active = true;
    const load = async () => {
      setEndpoints([]);
      setLoadingEndpoints(true);
      // 先清空上一节点遗留的链路图/Wiki，避免串显其他节点的数据
      setWikiEndpointId(null);
      clearGraph();
      try {
        const eps = await chainApi.listEndpoints(selectedNode.repo_id!);
        if (!active) return;
        setEndpoints(eps);

        // 优先加载节点指定的接口链路图
        if (selectedNode.api_endpoint_id) {
          setWikiEndpointId(selectedNode.api_endpoint_id);
          await loadGraph(selectedNode.api_endpoint_id);
        } else if (eps.length > 0) {
          // 没有指定接口，加载第一个接口的链路图
          setWikiEndpointId(eps[0].id);
          await loadGraph(eps[0].id);
        }
      } catch {
        if (active) setEndpoints([]);
      } finally {
        if (active) setLoadingEndpoints(false);
      }
    };
    load();
    return () => {
      active = false;
      invalidateSearch();
      clearTimeout(searchTimer.current);
      clearGraph();
    };
  }, [selectedNode?.id, selectedNode?.repo_id, selectedNode?.api_endpoint_id, repo?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  // 搜索防抖
  const handleSearchChange = useCallback((value: string) => {
    const version = ++searchVersion.current;
    setSearchText(value);
    if (searchTimer.current) clearTimeout(searchTimer.current);
    if (!selectedNode?.repo_id) return;

    searchTimer.current = setTimeout(async () => {
      setLoadingEndpoints(true);
      try {
        const eps = await chainApi.listEndpoints(selectedNode.repo_id!, value || undefined);
        if (version === searchVersion.current) setEndpoints(eps);
      } catch {
        // ignore
      } finally {
        if (version === searchVersion.current) setLoadingEndpoints(false);
      }
    }, 300);
  }, [selectedNode?.repo_id]);

  const handleEndpointClick = async (ep: ApiEndpoint) => {
    setWikiEndpointId(ep.id);
    void loadGraph(ep.id);
    setActiveTab('chain');
  };

  // 没有选中节点
  if (!selectedNode) {
    return (
      <div className="flex-1 flex items-center justify-center text-cyber-dim">
        <div className="text-center">
          <GitBranch className="w-16 h-16 mx-auto mb-4 opacity-20" />
          <p className="text-lg mb-1">选择左侧节点</p>
          <p className="text-sm">查看接口链路图和 Wiki 文档</p>
        </div>
      </div>
    );
  }

  // 选中了文件夹但没有配置仓库
  if (!selectedNode.repo_id) {
    return (
      <div className="flex-1 flex items-center justify-center text-cyber-dim">
        <div className="text-center">
          <FileCode className="w-16 h-16 mx-auto mb-4 opacity-20" />
          <p className="text-lg mb-1">尚未配置仓库</p>
          <p className="text-sm">在上方配置 Git 地址并解析仓库</p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex-1 flex flex-col min-h-0">
      {/* Tab 栏 */}
      <div className="shrink-0 flex items-center border-b border-cyber-border bg-cyber-card/50">
        <button
          onClick={() => setActiveTab('chain')}
          className={`flex items-center gap-1.5 px-5 py-3 text-sm font-medium border-b-2 transition-colors ${
            activeTab === 'chain'
              ? 'border-cyber-primary text-cyber-primary'
              : 'border-transparent text-cyber-dim hover:text-cyber-text'
          }`}
        >
          <GitBranch className="w-4 h-4" />
          链路图
        </button>
        <button
          onClick={() => setActiveTab('wiki')}
          className={`flex items-center gap-1.5 px-5 py-3 text-sm font-medium border-b-2 transition-colors ${
            activeTab === 'wiki'
              ? 'border-cyber-primary text-cyber-primary'
              : 'border-transparent text-cyber-dim hover:text-cyber-text'
          }`}
        >
          <BookOpen className="w-4 h-4" />
          Wiki 文档
        </button>

        <div className="ml-auto flex items-center gap-2 px-4">
          {/* 知识问答小助手开关，弹框展示在右侧 */}
          <button
            onClick={() => setShowChat((v) => !v)}
            className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs font-medium transition-colors ${
              showChat
                ? 'bg-cyber-primary/20 text-cyber-primary'
                : 'text-cyber-dim hover:text-cyber-text hover:bg-cyber-surface'
            }`}
            title="基于接口文档与链路图进行问答"
          >
            <MessageCircle className="w-3.5 h-3.5" />
            知识问答
          </button>
          {repo && (
            <span className="text-[11px] text-cyber-dim">
              {repo.name} · {endpoints.length} 个接口
            </span>
          )}
        </div>
      </div>

      {/* 内容区 */}
      <div className="flex-1 min-h-0 overflow-auto relative">
        {activeTab === 'chain' && (
          <>
            {/* 加载中 */}
            {(chainLoading || loadingEndpoints) && (
              <div className="flex items-center justify-center py-20">
                <Loader2 className="w-8 h-8 text-cyber-primary animate-spin" />
              </div>
            )}

            {/* 链路图加载失败提示（下方接口列表仍可点击重试） */}
            {!chainLoading && !loadingEndpoints && !graph && chainError && (
              <div className="px-6 pt-6">
                <div className="flex items-center gap-2 bg-cyber-danger/10 border border-cyber-danger/30 rounded-lg px-4 py-3
                             text-sm text-cyber-danger">
                  <AlertCircle className="w-4 h-4 shrink-0" />
                  <span>链路图加载失败：{chainError}，请重新选择接口重试</span>
                </div>
              </div>
            )}

            {/* 链路图 */}
            {!chainLoading && !loadingEndpoints && graph && graph.nodes.length > 0 && (
              <div className="h-full">
                <ChainGraphComponent
                  repoId={repo?.id}
                  onExpand={expandGraph}
                  expanding={expanding}
                  expandError={chainError}
                  graph={graph}
                  chatPanel={
                    wikiEndpointId
                      ? (close) => (
                          <ChatPanel
                            apiEndpointId={wikiEndpointId}
                            repoId={selectedNode?.repo_id ?? undefined}
                            title="知识问答小助手"
                            onClose={close}
                          />
                        )
                      : undefined
                  }
                />
              </div>
            )}

            {/* 解析中，显示进度 */}
            {!chainLoading && !loadingEndpoints && repo && (repo.status === 'cloning' || repo.status === 'parsing') && (
              <div className="flex flex-col items-center justify-center py-20">
                <Loader2 className="w-10 h-10 text-cyber-primary animate-spin mb-4" />
                <p className="text-cyber-muted text-sm mb-3">
                  {repo.status === 'cloning' ? '正在克隆仓库...' : '正在解析代码...'}
                </p>
                <div className="w-64">
                  <div className="flex justify-between text-[11px] text-cyber-dim mb-1">
                    <span>{repo.name}</span>
                    <span>{repo.progress}%</span>
                  </div>
                  <div className="h-2 bg-cyber-surface rounded-full overflow-hidden">
                    <div
                      className="h-full bg-gradient-to-r from-cyber-primary to-cyber-accent rounded-full transition-all duration-500"
                      style={{ width: `${repo.progress}%` }}
                    />
                  </div>
                </div>
              </div>
            )}

            {/* 没有链路图，展示接口列表 */}
            {!chainLoading && !loadingEndpoints && (!graph || graph.nodes.length === 0) && endpoints.length > 0 && (
              <div className="p-6">
                <div className="flex items-center justify-between mb-4">
                  <h3 className="text-sm font-semibold text-cyber-text">项目接口列表</h3>
                  <div className="relative w-56">
                    <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-cyber-dim" />
                    <input
                      type="text"
                      value={searchText}
                      onChange={(e) => handleSearchChange(e.target.value)}
                      placeholder="模糊搜索接口名称/描述..."
                      className="w-full pl-8 pr-3 py-1.5 rounded-md bg-cyber-surface border border-cyber-border
                                 text-xs text-cyber-text placeholder-cyber-dim
                                 focus:outline-none focus:border-cyber-primary/50 transition-colors"
                    />
                  </div>
                </div>
                <div className="space-y-5">
                  {groupEndpointsByModule(endpoints).map((group) => (
                    <div key={group.module}>
                      {/* 功能模块分组标题 */}
                      <div className="flex items-center gap-2 mb-2">
                        <span className="text-xs font-semibold text-cyber-accent font-mono truncate">{group.module}</span>
                        <span className="text-[10px] text-cyber-dim shrink-0">{group.endpoints.length} 个接口</span>
                        <div className="flex-1 h-px bg-cyber-border" />
                      </div>
                      <div className="grid gap-2">
                        {group.endpoints.map((ep) => {
                          const method = ep.http_method || 'GET';
                          const colorClass = methodColors[method] || methodColors.GET;
                          const brief = endpointBrief(ep);
                          const fwLabel = frameworkLabel(ep);
                          return (
                            <div
                              key={ep.id}
                              onClick={() => handleEndpointClick(ep)}
                              className="group flex items-center gap-3 bg-cyber-card border border-cyber-border rounded-lg px-4 py-3
                                         cursor-pointer hover:border-cyber-primary/30 hover:bg-cyber-card/80 transition-all"
                            >
                              <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-mono font-semibold ${colorClass} min-w-[52px] justify-center shrink-0`}>
                                {method}
                              </span>
                              <div className="flex-1 min-w-0">
                                <div className="flex items-center gap-2">
                                  <span className="text-sm font-mono text-cyber-text truncate">{ep.route_path || '/unknown'}</span>
                                  {fwLabel && (
                                    <span className="text-[10px] px-1.5 py-0.5 rounded bg-cyber-accent/10 text-cyber-accent/80 shrink-0">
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
                              <CopyButton text={ep.route_path || ''} className="opacity-0 group-hover:opacity-100" />
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* 无数据（非解析中状态才显示） */}
            {!chainLoading && !loadingEndpoints && endpoints.length === 0 && !(repo && (repo.status === 'cloning' || repo.status === 'parsing')) && (
              <div className="flex flex-col items-center justify-center py-20 text-cyber-dim">
                <FileCode className="w-12 h-12 mb-3 opacity-30" />
                <p>暂无接口数据</p>
                <p className="text-sm mt-1">请先解析代码仓库</p>
              </div>
            )}
          </>
        )}

        {activeTab === 'wiki' && (
          <>
            {wikiEndpointId ? (
              <WikiViewer endpointId={wikiEndpointId} />
            ) : (
              <div className="flex flex-col items-center justify-center py-20 text-cyber-dim">
                <BookOpen className="w-12 h-12 mb-3 opacity-30" />
                <p>暂无 Wiki 文档</p>
                <p className="text-sm mt-1">选择一个接口查看文档</p>
              </div>
            )}
          </>
        )}

        {/* 知识问答小助手弹框（浮动可拖拽、可调整高度） */}
        {showChat && (
          wikiEndpointId ? (
            <FloatingBox zIndex={20}>
              <ChatPanel
                apiEndpointId={wikiEndpointId}
                repoId={selectedNode?.repo_id}
                title="知识问答小助手"
                onClose={() => setShowChat(false)}
              />
            </FloatingBox>
          ) : (
            <div className="absolute inset-y-2 right-2 z-20 w-[400px] max-w-[90%] shadow-2xl">
              <div
                className="relative h-full flex flex-col items-center justify-center
                             border border-cyber-border rounded-xl bg-cyber-bg/95 backdrop-blur
                             text-cyber-dim text-sm px-6 text-center"
              >
                <button
                  onClick={() => setShowChat(false)}
                  className="absolute top-2 right-2 p-1 rounded-md text-cyber-muted hover:text-cyber-text hover:bg-cyber-surface transition-colors"
                  title="关闭"
                >
                  <X className="w-4 h-4" />
                </button>
                <MessageCircle className="w-10 h-10 mb-3 opacity-30" />
                <p>请先选择一个接口</p>
                <p className="text-xs mt-1">即可基于接口文档与链路图进行问答</p>
              </div>
            </div>
          )
        )}
      </div>
    </div>
  );
}
