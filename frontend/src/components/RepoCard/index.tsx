import { useState } from 'react';
import { GitBranch, Trash2, Play, RefreshCw, Share2, Clock } from 'lucide-react';
import type { Repo } from '../../types';
import { useRepoStore } from '../../store';
import { hasPerm, PERM_LABEL } from '../../utils/perm';
import ShareDialog from '../ShareDialog';

interface RepoCardProps {
  repo: Repo;
  onClick: () => void;
}

const statusConfig: Record<string, { label: string; color: string; bgColor: string }> = {
  pending: { label: '等待中', color: 'text-cyber-muted', bgColor: 'bg-cyber-muted/20' },
  cloning: { label: '克隆中', color: 'text-cyber-warning', bgColor: 'bg-cyber-warning/20' },
  parsing: { label: '解析中', color: 'text-cyber-primary', bgColor: 'bg-cyber-primary/20' },
  completed: { label: '已完成', color: 'text-cyber-success', bgColor: 'bg-cyber-success/20' },
  failed: { label: '失败', color: 'text-cyber-danger', bgColor: 'bg-cyber-danger/20' },
};

/** 相对时间格式化：1 小时内显示分钟，1 天内显示小时，7 天内显示天，更早显示日期 */
function formatTime(iso: string): string {
  const diff = Date.now() - new Date(iso).getTime();
  const minutes = Math.floor(diff / 60000);
  if (minutes < 1) return '刚刚';
  if (minutes < 60) return `${minutes} 分钟前`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} 小时前`;
  const days = Math.floor(hours / 24);
  if (days < 7) return `${days} 天前`;
  return new Date(iso).toLocaleDateString();
}

export default function RepoCard({ repo, onClick }: RepoCardProps) {
  const { deleteRepo, triggerParse } = useRepoStore();
  const [showShare, setShowShare] = useState(false);
  const config = statusConfig[repo.status] || statusConfig.pending;

  const canEdit = hasPerm(repo.my_perm, 'edit');
  const canShare = hasPerm(repo.my_perm, 'share');
  const canDelete = hasPerm(repo.my_perm, 'delete');

  return (
    <div
      onClick={onClick}
      className="group relative bg-cyber-card border border-cyber-border rounded-xl p-5 cursor-pointer
                 transition-all duration-300 hover:border-cyber-primary/50 hover:-translate-y-1 hover:shadow-lg hover:shadow-cyber-primary/5"
    >
      {/* 顶部标签 */}
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium ${config.color} ${config.bgColor}`}>
            {config.label}
          </span>
          {repo.my_perm && (
            <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[10px] bg-cyber-surface text-cyber-dim">
              {PERM_LABEL[repo.my_perm]}
              {repo.created_by === null && ' · 无主'}
            </span>
          )}
        </div>
        {repo.language && (
          <span className="text-xs text-cyber-dim font-mono">{repo.language}</span>
        )}
      </div>

      {/* 仓库名称 */}
      <h3 className="text-lg font-semibold text-cyber-text mb-2 flex items-center gap-2">
        <GitBranch className="w-4 h-4 text-cyber-primary" />
        {repo.name}
      </h3>

      {/* Git URL */}
      <p className="text-sm text-cyber-dim font-mono truncate mb-3">{repo.git_url}</p>

      {/* 进度条 */}
      {(repo.status === 'cloning' || repo.status === 'parsing') && (
        <div className="mb-3">
          <div className="flex justify-between text-xs text-cyber-muted mb-1">
            <span>解析进度</span>
            <span>{repo.progress}%</span>
          </div>
          <div className="h-1.5 bg-cyber-surface rounded-full overflow-hidden">
            <div
              className="h-full bg-gradient-to-r from-cyber-primary to-cyber-accent rounded-full transition-all duration-500"
              style={{ width: `${repo.progress}%` }}
            />
          </div>
        </div>
      )}

      {/* 底部信息 */}
      <div className="flex items-center justify-between text-xs text-cyber-dim">
        <span>{repo.api_count} 个接口</span>
        <div className="flex items-center gap-3">
          {repo.created_at && (
            <span
              className="inline-flex items-center gap-1"
              title={`创建于 ${new Date(repo.created_at).toLocaleString()}`}
            >
              <Clock className="w-3 h-3" />
              {formatTime(repo.created_at)}
            </span>
          )}
          <span>分支: {repo.branch}</span>
        </div>
      </div>

      {/* 操作按钮 */}
      <div className="absolute top-3 right-3 flex gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
        {canShare && (
          <button
            onClick={(e) => {
              e.stopPropagation();
              setShowShare(true);
            }}
            className="p-1.5 rounded-lg bg-cyber-surface text-cyber-muted hover:text-cyber-primary transition-colors"
            title="分享项目"
          >
            <Share2 className="w-3.5 h-3.5" />
          </button>
        )}
        {canEdit && repo.status === 'completed' && (
          <button
            onClick={(e) => { e.stopPropagation(); triggerParse(repo.id); }}
            className="p-1.5 rounded-lg bg-cyber-surface text-cyber-muted hover:text-cyber-primary transition-colors"
            title="重新解析"
          >
            <RefreshCw className="w-3.5 h-3.5" />
          </button>
        )}
        {canEdit && repo.status === 'failed' && (
          <button
            onClick={(e) => { e.stopPropagation(); triggerParse(repo.id); }}
            className="p-1.5 rounded-lg bg-cyber-surface text-cyber-muted hover:text-cyber-warning transition-colors"
            title="重试解析"
          >
            <Play className="w-3.5 h-3.5" />
          </button>
        )}
        {canDelete && (
          <button
            onClick={(e) => { e.stopPropagation(); deleteRepo(repo.id); }}
            className="p-1.5 rounded-lg bg-cyber-surface text-cyber-muted hover:text-cyber-danger transition-colors"
            title="删除仓库"
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
        )}
      </div>

      {/* 分享弹窗 */}
      {showShare && (
        <ShareDialog
          repoId={repo.id}
          repoName={repo.name}
          onClose={() => setShowShare(false)}
        />
      )}
    </div>
  );
}
