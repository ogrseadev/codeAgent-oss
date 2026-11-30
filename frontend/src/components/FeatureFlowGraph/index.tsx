import { useMemo } from 'react';
import {
  ReactFlow, Background, Controls, MarkerType, Position,
  type Edge, type Node, type NodeTypes, type NodeProps,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { LogIn } from 'lucide-react';
import type { FeatureFlowSlice } from '../../types';

/** 功能流程泳道图：列 = 目录模块（泳道），节点按执行顺序在泳道内纵向排列 */

const LANE_WIDTH = 340;
const NODE_HEIGHT = 120;
const LANE_HEADER_OFFSET = 90;

const LAYER_STYLES: Record<string, { label: string; cls: string }> = {
  controller: { label: '入口层', cls: 'bg-blue-500/15 text-blue-600 border-blue-500/30' },
  service: { label: '服务层', cls: 'bg-violet-500/15 text-violet-600 border-violet-500/30' },
  data: { label: '数据层', cls: 'bg-emerald-500/15 text-emerald-600 border-emerald-500/30' },
  infra: { label: '基础设施', cls: 'bg-amber-500/15 text-amber-600 border-amber-500/30' },
  other: { label: '其他', cls: 'bg-slate-500/15 text-slate-500 border-slate-500/30' },
};

const EDGE_STYLES: Record<string, { color: string; dashed?: boolean; animated?: boolean }> = {
  direct: { color: '#64748b' },
  conditional: { color: '#f59e0b' },
  async: { color: '#06b6d4', animated: true },
  spring_di: { color: '#94a3b8', dashed: true },
  mybatis: { color: '#10b981' },
  feign: { color: '#a855f7', dashed: true },
};

interface FlowNodeData extends Record<string, unknown> {
  name: string;
  parentName: string | null;
  layer: string;
  entities: string[];
  filePath: string;
  startLine: number;
  isAnchor: boolean;
  order: number;
}

function FlowNodeComponent({ data }: NodeProps<Node<FlowNodeData>>) {
  const layer = LAYER_STYLES[data.layer] || LAYER_STYLES.other;
  return (
    <div
      className={`w-64 rounded-lg border bg-cyber-card shadow-sm px-3 py-2.5 ${
        data.isAnchor
          ? 'border-cyber-primary ring-2 ring-cyber-primary/30'
          : 'border-cyber-border'
      }`}
    >
      <div className="flex items-center gap-1.5 mb-1">
        <span className={`text-[10px] px-1.5 py-0.5 rounded border ${layer.cls}`}>
          {layer.label}
        </span>
        <span className="text-[10px] text-cyber-dim">#{data.order + 1}</span>
        {data.isAnchor && (
          <span className="ml-auto flex items-center gap-0.5 text-[10px] text-cyber-primary">
            <LogIn className="w-3 h-3" />
            入口
          </span>
        )}
      </div>
      <div className="text-xs font-medium text-cyber-text truncate" title={`${data.parentName || ''}#${data.name}`}>
        {data.parentName ? `${data.parentName}#` : ''}{data.name}
      </div>
      <div className="text-[10px] text-cyber-dim truncate mt-0.5" title={data.filePath}>
        {data.filePath}:{data.startLine}
      </div>
      {data.entities.length > 0 && (
        <div className="flex flex-wrap gap-1 mt-1.5">
          {data.entities.slice(0, 3).map((e) => (
            <span key={e} className="text-[10px] px-1 py-0.5 rounded bg-cyber-surface text-cyber-muted border border-cyber-border">
              {e}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function LaneHeaderComponent({ data }: NodeProps<Node<{ label: string; count: number }>>) {
  return (
    <div className="w-72 text-center pointer-events-none">
      <div className="inline-block px-4 py-1.5 rounded-lg bg-cyber-primary/10 border border-cyber-primary/30">
        <span className="text-xs font-semibold text-cyber-primary">{data.label}</span>
        <span className="text-[10px] text-cyber-dim ml-1.5">{data.count} 个节点</span>
      </div>
    </div>
  );
}

const nodeTypes: NodeTypes = {
  flowNode: FlowNodeComponent,
  laneHeader: LaneHeaderComponent,
};

export default function FeatureFlowGraph({ slice }: { slice: FeatureFlowSlice }) {
  const { nodes, edges } = useMemo(() => {
    // 泳道布局：模块按首个节点执行顺序排列成列，列内节点按执行顺序纵排
    const moduleIndex = new Map<string, number>();
    slice.modules.forEach((m, i) => moduleIndex.set(m.key, i));

    const laneNodes: Node[] = slice.modules.map((m, i) => ({
      id: `lane_${m.key}`,
      type: 'laneHeader',
      position: { x: i * LANE_WIDTH - 20, y: -LANE_HEADER_OFFSET },
      data: { label: `${m.repoName}/${m.name}`, count: m.symbolCount },
      draggable: false,
      selectable: false,
    }));

    const perModuleCount = new Map<string, number>();
    const flowNodes: Node[] = slice.nodes.map((n) => {
      const col = moduleIndex.get(n.moduleKey) ?? 0;
      const row = perModuleCount.get(n.moduleKey) ?? 0;
      perModuleCount.set(n.moduleKey, row + 1);
      return {
        id: String(n.id),
        type: 'flowNode',
        position: { x: col * LANE_WIDTH, y: row * NODE_HEIGHT },
        data: {
          name: n.name,
          parentName: n.parentName,
          layer: n.layer,
          entities: n.entities,
          filePath: n.filePath,
          startLine: n.startLine,
          isAnchor: n.isAnchor,
          order: n.order,
        },
        sourcePosition: Position.Right,
        targetPosition: Position.Left,
      };
    });

    const flowEdges: Edge[] = slice.edges.map((e, i) => {
      const style = EDGE_STYLES[e.callType] || EDGE_STYLES.direct;
      return {
        id: `e${i}`,
        source: String(e.source),
        target: String(e.target),
        label: e.entities.length > 0 ? e.entities.join(', ') : undefined,
        labelStyle: { fontSize: 10, fill: '#64748b' },
        labelBgStyle: { fill: 'transparent' },
        animated: style.animated,
        style: {
          stroke: style.color,
          strokeWidth: 1.5,
          strokeDasharray: style.dashed ? '6 4' : undefined,
        },
        markerEnd: { type: MarkerType.ArrowClosed, color: style.color },
      };
    });

    return { nodes: [...laneNodes, ...flowNodes], edges: flowEdges };
  }, [slice]);

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      fitView
      fitViewOptions={{ padding: 0.15 }}
      minZoom={0.2}
      proOptions={{ hideAttribution: true }}
      nodesConnectable={false}
    >
      <Background gap={20} />
      <Controls showInteractive={false} />
    </ReactFlow>
  );
}
