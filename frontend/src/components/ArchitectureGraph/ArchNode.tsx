import { memo } from 'react';
import { Handle, Position, type NodeProps } from '@xyflow/react';
import {
  Globe, Zap, Database, Layers, Boxes, Server, MessageSquare, Network, HardDrive,
} from 'lucide-react';

const LAYER_LABELS: Record<string, string> = {
  controller: 'Controller',
  service: 'Service',
  data: 'Data',
  infra: 'Infra',
  other: 'Other',
};

const EXIT_CONFIG: Record<string, { label: string; color: string; icon: typeof Database }> = {
  db: { label: 'DB', color: '#F59E0B', icon: Database },
  redis: { label: 'Redis', color: '#DC2626', icon: HardDrive },
  mq: { label: 'MQ', color: '#D946EF', icon: MessageSquare },
  http: { label: 'HTTP', color: '#64748B', icon: Globe },
  cross_repo: { label: '跨仓库', color: '#06B6D4', icon: Network },
};

const TYPE_CONFIG: Record<string, { label: string; color: string; icon: typeof Boxes }> = {
  module: { label: '模块', color: '#8B5CF6', icon: Boxes },
  layer: { label: '分层', color: '#A78BFA', icon: Layers },
  entry: { label: '入口', color: '#10B981', icon: Globe },
  process: { label: '处理', color: '#0EA5E9', icon: Zap },
  exit: { label: '出口', color: '#F59E0B', icon: Server },
};

function ArchNodeCard({ data }: NodeProps) {
  const nodeType = (data.nodeType as string) || 'module';
  const config = TYPE_CONFIG[nodeType] || TYPE_CONFIG.module;
  const color = (data.color as string) || config.color;
  const vertical = data.direction === 'vertical';

  const exitKind = data.exitKind as string | undefined;
  const exit = exitKind ? EXIT_CONFIG[exitKind] : undefined;
  const badgeLabel = exit ? exit.label : config.label;
  const Icon = exit ? exit.icon : config.icon;

  const layers = (data.layers || {}) as Record<string, number>;
  const layerSymbols = (data.layerSymbols || {}) as Record<string, string[]>;
  const isModule = nodeType === 'module';
  const expanded = Boolean(data.expanded);
  const inCycle = Boolean(data.inCycle);
  const memberDirs = (data.memberDirs || []) as string[];

  return (
    <div
      className="relative px-4 py-3 rounded-xl border-2 min-w-[190px] max-w-[300px]
                 bg-cyber-card/95 backdrop-blur-sm transition-all duration-200
                 hover:shadow-lg group cursor-pointer"
      style={{ borderColor: inCycle ? '#EF4444AA' : `${color}66` }}
      title={inCycle ? '该模块处于循环依赖中' : undefined}
    >
      <Handle
        type="target"
        position={vertical ? Position.Top : Position.Left}
        className="!w-2 !h-2 !bg-cyber-dim"
      />

      <div className="flex items-center gap-2 mb-1.5">
        <div
          className="w-6 h-6 rounded-md flex items-center justify-center"
          style={{ backgroundColor: `${color}22` }}
        >
          <Icon className="w-3.5 h-3.5" style={{ color }} />
        </div>
        <span
          className="text-[10px] font-semibold px-1.5 py-0.5 rounded"
          style={{ backgroundColor: `${color}22`, color }}
        >
          {badgeLabel}
        </span>
        {isModule && (
          <span className="text-[10px] text-cyber-dim ml-auto">{data.symbolCount as number} 符号</span>
        )}
        {inCycle && (
          <span className="text-[9px] font-semibold px-1 py-0.5 rounded bg-red-500/15 text-red-400">
            循环
          </span>
        )}
      </div>

      <div
        className="text-sm text-cyber-text font-medium truncate"
        title={(data.label as string) + (data.repoName ? `（${data.repoName}）` : '')}
      >
        {data.label as string}
      </div>

      {data.dirName ? (
        <div
          className="text-[10px] text-cyber-dim font-mono mt-0.5 truncate"
          title={[data.dirName as string, ...memberDirs].join('\n')}
        >
          {data.repoName ? `${data.repoName}/` : ''}{data.dirName as string}
          {memberDirs.length > 0 && <span className="text-cyber-accent"> +{memberDirs.length}</span>}
        </div>
      ) : null}

      {data.description ? (
        <div className="text-[10px] text-cyber-muted mt-1 line-clamp-2">{data.description as string}</div>
      ) : null}

      {/* 模块：分层统计徽标 + 扇入/扇出度量 */}
      {isModule && !expanded && (
        <div className="flex flex-wrap gap-1 mt-2">
          {Object.entries(layers)
            .filter(([, cnt]) => cnt > 0)
            .map(([layer, cnt]) => (
              <span
                key={layer}
                className="text-[9px] px-1.5 py-0.5 rounded bg-cyber-surface text-cyber-muted font-mono"
              >
                {LAYER_LABELS[layer] || layer}×{cnt}
              </span>
            ))}
          {(data.fanIn as number) > 0 && (
            <span
              className="text-[9px] px-1.5 py-0.5 rounded bg-cyber-surface text-cyber-dim font-mono"
              title="扇入：被其他模块调用的权重之和"
            >
              入{data.fanIn as number}
            </span>
          )}
          {(data.fanOut as number) > 0 && (
            <span
              className="text-[9px] px-1.5 py-0.5 rounded bg-cyber-surface text-cyber-dim font-mono"
              title="扇出：调用其他模块的权重之和"
            >
              出{data.fanOut as number}
            </span>
          )}
        </div>
      )}

      {/* 分层子节点：符号清单 */}
      {nodeType === 'layer' && (
        <div className="mt-1.5 space-y-0.5 max-h-36 overflow-y-auto">
          {(layerSymbols.__names || []).slice(0, 10).map((name) => (
            <div key={name} className="text-[10px] font-mono text-cyber-muted truncate" title={name}>
              · {name}
            </div>
          ))}
        </div>
      )}

      <Handle
        type="source"
        position={vertical ? Position.Bottom : Position.Right}
        className="!w-2 !h-2 !bg-cyber-dim"
      />
    </div>
  );
}

export default memo(ArchNodeCard);
