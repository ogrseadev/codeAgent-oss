import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { MoveHorizontal, MoveVertical, Maximize2, Minimize2 } from 'lucide-react';
import {
  ReactFlow,
  Background,
  Controls,
  type Node,
  type Edge,
  type NodeTypes,
  type ReactFlowInstance,
  Position,
  MarkerType,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import type { ArchGraph, ArchNode, ArchModuleNode, ArchFlowNode } from '../../types';
import ArchNodeCard from './ArchNode';

interface ArchitectureGraphProps {
  graph: ArchGraph;
  /** architecture: 领域架构图（模块卡 + 点击展开分层）; dataflow: 数据流向图（入口→处理→出口） */
  mode: 'architecture' | 'dataflow';
}

const nodeTypes: NodeTypes = { archNode: ArchNodeCard };

const NODE_COLORS: Record<string, string> = {
  module: '#8B5CF6',
  layer: '#A78BFA',
  entry: '#10B981',
  process: '#0EA5E9',
  exit: '#F59E0B',
};

const EXIT_COLORS: Record<string, string> = {
  db: '#F59E0B',
  redis: '#DC2626',
  mq: '#D946EF',
  http: '#64748B',
  cross_repo: '#06B6D4',
};

type LayoutDirection = 'horizontal' | 'vertical';

/** 计算节点层级（BFS，同链路图布局逻辑） */
function computeLevels(nodes: ArchNode[], edges: { source: string; target: string }[]): Map<string, number> {
  const levels = new Map<string, number>();
  const inDegree = new Map<string, number>();
  nodes.forEach((n) => inDegree.set(n.id, 0));
  edges.forEach((e) => inDegree.set(e.target, (inDegree.get(e.target) || 0) + 1));

  const queue: string[] = [];
  nodes.forEach((n) => {
    if ((inDegree.get(n.id) || 0) === 0) {
      queue.push(n.id);
      levels.set(n.id, 0);
    }
  });

  while (queue.length > 0) {
    const current = queue.shift()!;
    const currentLevel = levels.get(current) || 0;
    edges
      .filter((e) => e.source === current)
      .forEach((e) => {
        const newDegree = (inDegree.get(e.target) || 1) - 1;
        inDegree.set(e.target, newDegree);
        levels.set(e.target, Math.max(levels.get(e.target) || 0, currentLevel + 1));
        if (newDegree === 0) queue.push(e.target);
      });
  }
  return levels;
}

export default function ArchitectureGraph({ graph, mode }: ArchitectureGraphProps) {
  const [flowInstance, setFlowInstance] = useState<ReactFlowInstance>();
  const [direction, setDirection] = useState<LayoutDirection>('horizontal');
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [expandedModules, setExpandedModules] = useState<Set<string>>(new Set());
  const containerRef = useRef<HTMLDivElement>(null);

  // 切换图后重置展开状态
  useEffect(() => {
    setExpandedModules(new Set());
  }, [graph]);

  const toggleModuleExpand = useCallback((nodeId: string) => {
    setExpandedModules((prev) => {
      const next = new Set(prev);
      if (next.has(nodeId)) next.delete(nodeId);
      else next.add(nodeId);
      return next;
    });
  }, []);

  // 全屏切换（Safari 兼容）
  const toggleFullscreen = useCallback(async () => {
    const el = containerRef.current;
    if (!el) return;
    try {
      if (!document.fullscreenElement && !(document as unknown as { webkitFullscreenElement?: Element }).webkitFullscreenElement) {
        await (el.requestFullscreen?.() ?? (el as unknown as { webkitRequestFullscreen?: () => void }).webkitRequestFullscreen?.());
      } else {
        await (document.exitFullscreen?.() ?? (document as unknown as { webkitExitFullscreen?: () => void }).webkitExitFullscreen?.());
      }
    } catch {
      // 全屏失败忽略
    }
  }, []);

  useEffect(() => {
    const onFullscreenChange = () => {
      const active = Boolean(document.fullscreenElement || (document as unknown as { webkitFullscreenElement?: Element }).webkitFullscreenElement);
      setIsFullscreen(active);
    };
    document.addEventListener('fullscreenchange', onFullscreenChange);
    document.addEventListener('webkitfullscreenchange', onFullscreenChange);
    return () => {
      document.removeEventListener('fullscreenchange', onFullscreenChange);
      document.removeEventListener('webkitfullscreenchange', onFullscreenChange);
    };
  }, []);

  // 布局/全屏切换后重新适应视图
  useEffect(() => {
    if (!flowInstance) return;
    const timer = setTimeout(() => flowInstance.fitView({ padding: 0.2 }), 150);
    return () => clearTimeout(timer);
  }, [direction, flowInstance, expandedModules]);

  // 展开模块 -> 生成内部分层子节点
  const layerChildren = useMemo(() => {
    if (mode !== 'architecture') return { nodes: [] as ArchNode[], edges: [] as { source: string; target: string }[] };
    const childNodes: ArchNode[] = [];
    const childEdges: { source: string; target: string }[] = [];
    graph.nodes.forEach((n) => {
      if (n.type !== 'module' || !expandedModules.has(n.id)) return;
      const layerSymbols = n.layerSymbols || {};
      Object.entries(n.layers || {})
        .filter(([, cnt]) => cnt > 0)
        .forEach(([layer, cnt]) => {
          const childId = `${n.id}__${layer}`;
          childNodes.push({
            id: childId,
            type: 'layer',
            name: `${layer} ×${cnt}`,
            repoId: n.repoId,
            repoName: n.repoName,
            layerSymbols: { __names: layerSymbols[layer] || [] },
            symbolCount: cnt,
          });
          childEdges.push({ source: n.id, target: childId });
        });
    });
    return { nodes: childNodes, edges: childEdges };
  }, [graph, expandedModules, mode]);

  const nodes: Node[] = useMemo(() => {
    const allNodes = [...graph.nodes, ...layerChildren.nodes];
    const allEdges = [...graph.edges, ...layerChildren.edges];
    const levels = computeLevels(allNodes, allEdges);

    // 按层级分组
    const nodesByLevel = new Map<number, ArchNode[]>();
    allNodes.forEach((node) => {
      const level = levels.get(node.id) || 0;
      const group = nodesByLevel.get(level);
      if (group) group.push(node);
      else nodesByLevel.set(level, [node]);
    });
    const maxLevelWidth = Math.max(...[...nodesByLevel.values()].map((g) => g.length), 1);

    return allNodes.map((node) => {
      const level = levels.get(node.id) || 0;
      const siblings = nodesByLevel.get(level) || [node];
      const indexInLevel = siblings.indexOf(node);

      const position =
        direction === 'horizontal'
          ? { x: level * 340 + 50, y: indexInLevel * 150 + 50 }
          : {
              x: indexInLevel * 320 + 50 + ((maxLevelWidth - siblings.length) / 2) * 320,
              y: level * 200 + 50,
            };

      const color =
        node.type === 'exit' && node.exitKind
          ? EXIT_COLORS[node.exitKind] || NODE_COLORS.exit
          : NODE_COLORS[node.type] || NODE_COLORS.module;

      // 联合类型字段放宽访问（模块/流向/分层节点字段各异）
      const n = node as unknown as Partial<ArchModuleNode> & Partial<ArchFlowNode>;

      return {
        id: node.id,
        type: 'archNode',
        position,
        data: {
          label: node.name,
          nodeType: node.type,
          color,
          direction,
          repoName: n.repoName,
          dirName: n.dirName,
          memberDirs: n.memberDirs,
          description: n.description,
          layers: n.layers,
          layerSymbols: n.layerSymbols,
          symbolCount: n.symbolCount,
          exitKind: n.exitKind,
          fanIn: n.fanIn,
          fanOut: n.fanOut,
          inCycle: n.inCycle,
          expanded: expandedModules.has(node.id),
          onToggleExpand: mode === 'architecture' ? toggleModuleExpand : undefined,
        },
        sourcePosition: direction === 'horizontal' ? Position.Right : Position.Bottom,
        targetPosition: direction === 'horizontal' ? Position.Left : Position.Top,
      };
    });
  }, [graph, layerChildren, direction, expandedModules, toggleModuleExpand, mode]);

  const edges: Edge[] = useMemo(
    () =>
      graph.edges.map((edge, i) => {
        // 循环依赖边优先标红（架构异味需要最醒目）
        const color = edge.inCycle ? '#EF4444' : edge.crossRepo ? '#06B6D4' : '#00F0FF';
        return {
          id: `arch-edge-${i}`,
          source: edge.source,
          target: edge.target,
          style: {
            stroke: color,
            strokeWidth: 1.5 + Math.min(edge.weight, 20) / 8,
            strokeDasharray: edge.dashed ? '6 4' : undefined,
          },
          markerEnd: {
            type: MarkerType.ArrowClosed,
            color,
          },
          label: edge.entities?.length
            ? edge.entities.join('/')
            : edge.crossRepo && edge.label
              ? edge.label
              : edge.weight > 1
                ? `×${edge.weight}`
                : '',
          labelStyle: { fontSize: 10, fill: edge.inCycle ? '#EF4444' : '#94A3B8' },
          labelBgStyle: { fill: '#0F172A' },
        };
      }),
    [graph]
  );

  // 分层子节点连线（浅色细线）
  const layerEdges: Edge[] = useMemo(
    () =>
      layerChildren.edges.map((e, i) => ({
        id: `layer-edge-${i}`,
        source: e.source,
        target: e.target,
        style: { stroke: '#A78BFA66', strokeWidth: 1 },
        markerEnd: { type: MarkerType.ArrowClosed, color: '#A78BFA66' },
      })),
    [layerChildren]
  );

  const handleNodeClick = useCallback(
    (_: React.MouseEvent, node: Node) => {
      if (mode === 'architecture' && (node.data.nodeType as string) === 'module') {
        (node.data.onToggleExpand as ((id: string) => void) | undefined)?.(node.id);
      }
    },
    [mode]
  );

  return (
    <div
      ref={containerRef}
      className="relative w-full h-full bg-cyber-bg rounded-lg overflow-hidden"
    >
      <ReactFlow
        nodes={nodes}
        edges={[...edges, ...layerEdges]}
        nodeTypes={nodeTypes}
        onNodeClick={handleNodeClick}
        onInit={setFlowInstance}
        fitView
        fitViewOptions={{ padding: 0.2 }}
        minZoom={0.2}
        maxZoom={2}
        proOptions={{ hideAttribution: true }}
      >
        <Background color="#1E293B" gap={20} size={1} />
        <Controls
          className="!bg-cyber-card !border-cyber-border !rounded-lg"
          position="bottom-left"
        />
      </ReactFlow>

      {/* 工具栏：布局方向切换 + 全屏 */}
      <div className="absolute top-3 right-3 z-10 flex items-center gap-2">
        <button
          onClick={() => setDirection((d) => (d === 'horizontal' ? 'vertical' : 'horizontal'))}
          className="p-2 rounded-lg glass text-cyber-muted hover:text-cyber-text transition-colors"
          title={direction === 'horizontal' ? '切换为竖向布局（从上到下）' : '切换为横向布局（从左到右）'}
        >
          {direction === 'horizontal' ? (
            <MoveHorizontal className="w-4 h-4" />
          ) : (
            <MoveVertical className="w-4 h-4" />
          )}
        </button>
        <button
          onClick={toggleFullscreen}
          className="p-2 rounded-lg glass text-cyber-muted hover:text-cyber-text transition-colors"
          title={isFullscreen ? '退出全屏' : '全屏显示'}
        >
          {isFullscreen ? <Minimize2 className="w-4 h-4" /> : <Maximize2 className="w-4 h-4" />}
        </button>
      </div>

      {/* 模式提示 + 架构度量摘要 */}
      <div className="absolute top-3 left-3 z-10 flex flex-col gap-1.5">
        <div className="text-[11px] text-cyber-dim glass px-2.5 py-1.5 rounded-lg">
          {mode === 'architecture' ? '点击模块可展开内部分层' : '入口 → 处理 → 存储/中间件'}
        </div>
        {mode === 'architecture' && graph.metrics && (
          <div className="text-[11px] glass px-2.5 py-1.5 rounded-lg space-y-1 max-w-[320px]">
            <div className="text-cyber-dim">
              模块划分: {graph.metrics.clusterMode === 'graph' ? '图聚类（按调用关系）' : '目录'}
              {graph.metrics.cycles.length > 0 && (
                <span className="text-red-400 ml-2">循环依赖 {graph.metrics.cycles.length} 组</span>
              )}
            </div>
            {graph.metrics.cycles.slice(0, 2).map((c, i) => (
              <div key={i} className="text-red-400/90 truncate" title={c.modules.join(' ↔ ')}>
                ↻ {c.modules.join(' ↔ ')}
              </div>
            ))}
            {graph.metrics.topFanOut[0] && (
              <div className="text-cyber-dim truncate" title={`扇出最高: ${graph.metrics.topFanOut.map(t => `${t.name}(${t.weight})`).join(', ')}`}>
                扇出最高: {graph.metrics.topFanOut[0].name} ×{graph.metrics.topFanOut[0].weight}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
