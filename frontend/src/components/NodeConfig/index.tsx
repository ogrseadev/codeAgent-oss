import { useState, useEffect } from 'react';
import { GitBranch, RefreshCw, Loader2, ChevronDown, ChevronUp, Unplug } from 'lucide-react';
import { useCategoryStore, useRepoStore } from '../../store';
import { categoryApi, chainApi, repoApi } from '../../api';
import EndpointSelect from '../EndpointSelect';
import type { ApiEndpoint } from '../../types';

export default function NodeConfig() {
  const { selectedNodeId, nodes, updateNode } = useCategoryStore();
  const { repos, fetchRepos, triggerParse } = useRepoStore();
  const selectedNode = selectedNodeId ? nodes.find((n) => n.id === selectedNodeId) : null;

  // 当前节点关联的仓库（用于显示进度）
  const currentRepo = selectedNode?.repo_id
    ? repos.find((r) => r.id === selectedNode.repo_id)
    : null;
  const isParsing = currentRepo?.status === 'cloning' || currentRepo?.status === 'parsing';

  const [collapsed, setCollapsed] = useState(false);
  const [gitUrl, setGitUrl] = useState('');
  const [branch, setBranch] = useState('');
  const [branches, setBranches] = useState<string[]>([]);
  const [loadingBranches, setLoadingBranches] = useState(false);
  const [endpointId, setEndpointId] = useState<number | null>(null);
  const [endpoints, setEndpoints] = useState<ApiEndpoint[]>([]);
  const [parsing, setParsing] = useState(false);

  // 同步节点数据到表单
  useEffect(() => {
    if (selectedNode) {
      setGitUrl(selectedNode.git_url || '');
      setBranch(selectedNode.branch || '');
      setEndpointId(selectedNode.api_endpoint_id || null);
      // 如果有 repo_id，加载接口列表
      if (selectedNode.repo_id) {
        loadEndpoints(selectedNode.repo_id, selectedNode.api_endpoint_id || null);
      } else {
        setEndpoints([]);
      }
    }
  }, [selectedNode?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const loadEndpoints = async (repoId: number, preferredId: number | null) => {
    try {
      const eps = await chainApi.listEndpoints(repoId);
      setEndpoints(eps);
      // 无「全部」选项：未选中或选中项不在列表中时，默认选中第一个并保存
      if (eps.length > 0 && !(preferredId != null && eps.some((ep) => ep.id === preferredId))) {
        setEndpointId(eps[0].id);
        if (selectedNode) {
          try {
            await updateNode(selectedNode.id, { api_endpoint_id: eps[0].id });
          } catch {
            // 保存失败时保留本地选中值，可点保存按钮重试
          }
        }
      }
    } catch {
      setEndpoints([]);
    }
  };

  const handleFetchBranches = async () => {
    if (!gitUrl.trim()) return;
    setLoadingBranches(true);
    try {
      const result = await categoryApi.listBranches(gitUrl.trim());
      setBranches(result);
      if (result.length > 0 && !branch) {
        setBranch(result.includes('main') ? 'main' : result[0]);
      }
    } catch {
      setBranches([]);
    } finally {
      setLoadingBranches(false);
    }
  };

  const handleParse = async () => {
    if (!selectedNode || !gitUrl.trim()) return;
    setParsing(true);
    try {
      // 先更新 git_url 和 branch
      await updateNode(selectedNode.id, {
        git_url: gitUrl.trim(),
        branch: branch || 'main',
      });
      // 查找是否已有同名仓库
      await fetchRepos();
      let repo = repos.find((r) => r.git_url === gitUrl.trim() && r.branch === (branch || 'main'));
      if (!repo) {
        // 创建仓库
        repo = await repoApi.create({ git_url: gitUrl.trim(), branch: branch || 'main' });
        await fetchRepos();
      }
      // 绑定 repo_id
      await updateNode(selectedNode.id, { repo_id: repo.id });
      // 触发解析（后台异步执行，不等待完成）
      triggerParse(repo.id);
    } catch (err) {
      console.error('Parse failed:', err);
    } finally {
      setParsing(false);
    }
  };

  const handleSaveEndpoint = async () => {
    if (!selectedNode) return;
    await updateNode(selectedNode.id, { api_endpoint_id: endpointId });
  };

  // 选中接口立即保存，触发右侧链路图加载（无需再点保存）
  const handleEndpointChange = async (val: number | null) => {
    setEndpointId(val);
    if (!selectedNode) return;
    try {
      await updateNode(selectedNode.id, { api_endpoint_id: val });
    } catch {
      // 保存失败时保留本地选中值，可点保存按钮重试
    }
  };

  if (!selectedNode) {
    return (
      <div className="px-6 py-8 text-center text-sm text-cyber-dim">
        <Unplug className="w-8 h-8 mx-auto mb-2 text-cyber-border" />
        <p>选择左侧节点以配置</p>
      </div>
    );
  }

  return (
    <div className="border-b border-cyber-border">
      {/* 标题栏 */}
      <div
        className="flex items-center justify-between px-4 py-2.5 cursor-pointer hover:bg-cyber-surface/50"
        onClick={() => setCollapsed(!collapsed)}
      >
        <div className="flex items-center gap-2">
          <GitBranch className="w-4 h-4 text-cyber-primary" />
          <span className="text-sm font-medium text-cyber-text">{selectedNode.name}</span>
          <span className="text-[10px] text-cyber-dim bg-cyber-surface px-1.5 py-0.5 rounded">
            {selectedNode.type === 'folder' ? '文件夹' : '节点'}
          </span>
        </div>
        {collapsed ? <ChevronDown className="w-4 h-4 text-cyber-dim" /> : <ChevronUp className="w-4 h-4 text-cyber-dim" />}
      </div>

      {/* 配置表单 */}
      {!collapsed && (
        <div className="px-4 pb-3 space-y-3">
          {/* 仓库地址 + 分支 + 解析按钮 同一行 */}
          <div className="flex items-end gap-1.5">
            {/* Git URL */}
            <div className="flex-1 min-w-0">
              <label className="block text-[11px] text-cyber-dim mb-1">Git 仓库地址</label>
              <input
                value={gitUrl}
                onChange={(e) => setGitUrl(e.target.value)}
                placeholder="https://github.com/user/repo.git"
                className="w-full bg-cyber-surface border border-cyber-border rounded-lg px-3 py-1.5 text-xs text-cyber-text font-mono
                           placeholder-cyber-dim focus:outline-none focus:border-cyber-primary/50"
              />
            </div>

            {/* 获取分支按钮 */}
            <button
              onClick={handleFetchBranches}
              disabled={!gitUrl.trim() || loadingBranches}
              className="shrink-0 px-2.5 py-1.5 text-xs bg-cyber-surface border border-cyber-border rounded-lg text-cyber-muted
                         hover:text-cyber-text hover:border-cyber-primary/30 disabled:opacity-50 transition-colors"
              title="获取分支"
            >
              {loadingBranches ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
            </button>

            {/* 分支选择 */}
            <div className="w-28 shrink-0">
              <label className="block text-[11px] text-cyber-dim mb-1">分支</label>
              {branches.length > 0 ? (
                <select
                  value={branch}
                  onChange={(e) => setBranch(e.target.value)}
                  className="w-full bg-cyber-surface border border-cyber-border rounded-lg px-2 py-1.5 text-xs text-cyber-text focus:outline-none"
                >
                  {branches.map((b) => (
                    <option key={b} value={b}>{b}</option>
                  ))}
                </select>
              ) : (
                <input
                  value={branch}
                  onChange={(e) => setBranch(e.target.value)}
                  placeholder="main"
                  className="w-full bg-cyber-surface border border-cyber-border rounded-lg px-2 py-1.5 text-xs text-cyber-text
                             placeholder-cyber-dim focus:outline-none focus:border-cyber-primary/50"
                />
              )}
            </div>

            {/* 解析按钮 */}
            <button
              onClick={handleParse}
              disabled={!gitUrl.trim() || parsing || isParsing}
              className="shrink-0 flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium
                         bg-cyber-primary text-white hover:bg-cyber-primary/90 disabled:opacity-50 transition-colors"
            >
              {parsing || isParsing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <GitBranch className="w-3.5 h-3.5" />}
              {parsing || isParsing ? '解析中' : '解析'}
            </button>
          </div>

          {/* 解析进度条 */}
          {isParsing && currentRepo && (
            <div>
              <div className="flex justify-between text-[11px] text-cyber-muted mb-1">
                <span>{currentRepo.status === 'cloning' ? '正在克隆仓库...' : '正在解析代码...'}</span>
                <span>{currentRepo.progress}%</span>
              </div>
              <div className="h-1.5 bg-cyber-surface rounded-full overflow-hidden">
                <div
                  className="h-full bg-gradient-to-r from-cyber-primary to-cyber-accent rounded-full transition-all duration-500"
                  style={{ width: `${currentRepo.progress}%` }}
                />
              </div>
            </div>
          )}

          {/* 接口选择：搜索 + 收藏 + 描述，默认选中第一个 */}
          {endpoints.length > 0 && (
            <div>
              <label className="block text-[11px] text-cyber-dim mb-1">接口名称</label>
              <div className="flex gap-1.5">
                <EndpointSelect
                  endpoints={endpoints}
                  value={endpointId}
                  onChange={handleEndpointChange}
                />
                <button
                  onClick={handleSaveEndpoint}
                  className="shrink-0 px-2.5 py-1.5 text-xs bg-cyber-primary/10 text-cyber-primary rounded-lg hover:bg-cyber-primary/20 transition-colors"
                >
                  保存
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
