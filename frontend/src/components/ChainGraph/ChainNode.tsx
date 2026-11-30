import { memo } from 'react';
import { Handle, Position, type NodeProps } from '@xyflow/react';
import { FileCode, Database, Wrench, Globe, Zap, Boxes } from 'lucide-react';

const typeIcons: Record<string, typeof FileCode> = {
  api: Globe,
  service: Zap,
  dao: Database,
  util: Wrench,
  external: FileCode,
  aggregate: Boxes,
};

const typeLabels: Record<string, string> = {
  api: 'API',
  service: 'Service',
  dao: 'DAO',
  util: 'Util',
  external: 'Ext',
  aggregate: '聚合',
};

function ChainNodeComponent({ id, data }: NodeProps) {
  const nodeType = data.nodeType as string || 'service';
  const color = data.color as string || '#0EA5E9';
  const Icon = typeIcons[nodeType] || FileCode;
  const vertical = data.direction === 'vertical';

  // 分支条件（Spoon 提取的 if/case 规则逻辑）
  const branchConditions = (data.branchConditions as Array<{ kind: string; condition: string; line: number }> | undefined) || null;
  const ruleCount = branchConditions?.length || 0;

  // 折叠/展开相关（childCount = 直接连接的下游节点数）
  const hasChildren = Boolean(data.hasChildren);
  const collapsed = Boolean(data.collapsed);
  const childCount = (data.childCount as number) || 0;
  const onToggleCollapse = data.onToggleCollapse as ((nodeId: string) => void) | undefined;

  return (
    <div
      className="relative px-4 py-3 rounded-xl border-2 min-w-[180px] max-w-[260px]
                 bg-cyber-card/95 backdrop-blur-sm transition-all duration-200
                 hover:shadow-lg group cursor-pointer"
      style={{ borderColor: `${color}66` }}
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
          {typeLabels[nodeType] || 'Unknown'}
        </span>
        {ruleCount > 0 && (
          <span
            className="text-[10px] font-semibold px-1.5 py-0.5 rounded"
            title={`${ruleCount} 处控制流证据`}
            style={{ backgroundColor: 'rgba(245,158,11,0.15)', color: '#F59E0B' }}
          >
            控制流 {ruleCount}
          </span>
        )}
      </div>

      {/* nodrag：在文本上按下时不触发节点拖拽，配合 user-select 实现鼠标划选复制 */}
      {/* 类名小字置顶（次要信息），方法名突出显示（核心信息）；超长自动换行不截断 */}
      {data.className ? (
        <div
          className="nodrag text-[11px] text-cyber-dim font-mono break-words leading-snug"
          title={data.className as string}
          style={{ userSelect: 'text', WebkitUserSelect: 'text' }}
        >
          {data.className as string}
        </div>
      ) : null}
      <div
        className="nodrag font-mono text-sm text-cyber-text font-medium break-words leading-snug"
        title={data.label as string}
        style={{ userSelect: 'text', WebkitUserSelect: 'text' }}
      >
        {data.label as string}
      </div>

      {/* 该调用点的执行条件（多调用点实例节点），琥珀色与条件边同色系 */}
      {data.callCondition ? (
        <div
          className="nodrag text-[10px] text-amber-400/90 font-mono mt-1 truncate"
          title={`执行条件: ${data.callCondition as string}`}
          style={{ userSelect: 'text', WebkitUserSelect: 'text' }}
        >
          {'⟡ '}
          {data.callCondition as string}
        </div>
      ) : null}

      {/* 方法功能说明（docstring/Javadoc 首行） */}
      {data.description ? (
        <div
          className="nodrag text-[10px] text-cyber-muted mt-1 truncate"
          title={data.description as string}
          style={{ userSelect: 'text', WebkitUserSelect: 'text' }}
        >
          {data.description as string}
        </div>
      ) : null}

      <div
        className="nodrag text-[10px] text-cyber-dim font-mono mt-1 truncate"
        title={data.filePath as string}
        style={{ userSelect: 'text', WebkitUserSelect: 'text' }}
      >
        {(data.startLine as number) > 0
          ? `${data.filePath as string}:${data.startLine as number}`
          : (data.filePath as string)}
      </div>

      {/* 聚合节点（属性读写）：右上角 × 按钮，点击隐藏自身；隐藏后经工具栏恢复（聚焦模式下隐藏） */}
      {nodeType === 'aggregate' && onToggleCollapse && !data.focusMode && (
        <button
          onClick={(e) => {
            e.stopPropagation();
            onToggleCollapse(id);
          }}
          className="nodrag absolute -top-2 -right-2 w-5 h-5 rounded-full z-10
                     flex items-center justify-center text-[11px] font-bold leading-none
                     text-cyber-dim hover:text-white shadow-md transition-colors
                     opacity-0 group-hover:opacity-100"
          style={{ backgroundColor: '#1E293B', border: `1.5px solid ${color}66` }}
          title="隐藏此属性读写节点（工具栏可恢复）"
        >
          ×
        </button>
      )}

      {/* 折叠/展开控制：挂在 source 连接点上，−N 折叠 / +N 展开（聚焦模式下隐藏） */}
      {hasChildren && onToggleCollapse && !data.focusMode ? (
        <>
          {/* 隐藏原连接点圆点，连线仍锚定此处，视觉由徽标替代 */}
          <Handle
            type="source"
            position={vertical ? Position.Bottom : Position.Right}
            className="!w-0 !h-0 !border-0 !bg-transparent"
          />
          <button
            onClick={(e) => {
              e.stopPropagation();
              onToggleCollapse(id);
            }}
            className={
              vertical
                ? 'absolute bottom-0 left-1/2 -translate-x-1/2 translate-y-1/2 z-10'
                : 'absolute right-0 top-1/2 -translate-y-1/2 translate-x-1/2 z-10'
            }
            title={collapsed ? `展开 ${childCount} 个直接下游节点` : `折叠 ${childCount} 个直接下游节点`}
          >
            <span
              className={
                collapsed
                  ? 'flex items-center justify-center min-w-[22px] h-[22px] px-1.5 rounded-full ' +
                    'text-[11px] font-bold text-white leading-none shadow-md'
                  : 'flex items-center justify-center min-w-[18px] h-[18px] px-1 rounded-full ' +
                    'text-[10px] font-semibold leading-none shadow-sm'
              }
              style={
                collapsed
                  ? { backgroundColor: color, border: '2px solid #fff' }
                  : { backgroundColor: '#fff', color, border: `1.5px solid ${color}66` }
              }
            >
              {collapsed ? `+${childCount}` : childCount}
            </span>
          </button>
        </>
      ) : (
        <Handle
          type="source"
          position={vertical ? Position.Bottom : Position.Right}
          className="!w-2 !h-2 !bg-cyber-dim"
        />
      )}
    </div>
  );
}

export default memo(ChainNodeComponent);
