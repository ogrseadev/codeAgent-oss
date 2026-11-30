import { matchTrace, readTrace, type TraceSpan } from '../../utils/trace';
import CallBrowser from '../CallBrowser';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Boxes,
  Crosshair,
  Expand,
  Maximize,
  MessageCircle,
  Minimize,
  Minus,
  MoveHorizontal,
  MoveVertical,
  Plus,
  Scissors,
  Spline,
  Waypoints,
} from 'lucide-react';
import {
  ReactFlow,
  Background,
  Controls,
  useStore,
  type Node,
  type Edge,
  type NodeTypes,
  type ReactFlowInstance,
  Position,
  MarkerType,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import type { ChainGraph as ChainGraphType, ChainNode } from '../../types';
import ChainNodeComponent from './ChainNode';
import FloatingBox from '../FloatingBox';

interface ChainGraphProps {
  repoId?: number;
  onExpand?: () => Promise<boolean>;
  expanding?: boolean;
  expandError?: string | null;
  graph: ChainGraphType;
  onNodeClick?: (nodeId: string | null) => void;
  /** 全屏时展示的知识问答面板（页面注入接口上下文，close 为关闭回调） */
  chatPanel?: (close: () => void) => React.ReactNode;
}

const nodeTypes: NodeTypes = {
  chainNode: ChainNodeComponent,
};

const typeColors: Record<string, string> = {
  api: '#10B981',
  service: '#0EA5E9',
  dao: '#8B5CF6',
  util: '#F59E0B',
  external: '#64748B',
  aggregate: '#14B8A6',
};

type LayoutDirection = 'horizontal' | 'vertical';

// 连线形状：curve=贝塞尔曲线，step=圆角折线
type EdgeShape = 'curve' | 'step';

/** 分片：把大图切成多片，一次只渲染一片，缓解节点过多导致的不可读 */
interface GraphSlice {
  id: string;
  label: string;
  count: number;
  nodeIds: Set<string>;
}

// 竖向布局下同层每行最多节点数：超出换行，避免同层节点过多时横向铺成超长一行
const VERTICAL_MAX_PER_ROW = 8;
// 分片阈值：节点数超过该值才提供分片下拉（小图分片只会增加操作成本）
const SLICE_THRESHOLD = 24;
// 分支不足时按层切分，每片包含的层数
const SLICE_LEVEL_SPAN = 6;
// 分片下拉里「全图」选项的取值（不能与任何分片 id 冲突）
const SLICE_ALL = '__all__';
// 默认渲染层数：链路过深时一次铺开不可读，默认只渲染前 3 层，其余由工具栏逐层展开
const DEFAULT_VISIBLE_LEVELS = 3;

/** 聚合节点下钻明细：字段 + 类型 + 描述（读/写徽标），解析失败降级为纯文本 */
function AggregateDetail({ snippet }: { snippet: string }) {
  let fields: Array<{
    field: string;
    type?: string | null;
    desc?: string | null;
    write?: boolean;
    read?: boolean;
  }> | null = null;
  try {
    const parsed = JSON.parse(snippet);
    if (Array.isArray(parsed)) fields = parsed;
  } catch {
    fields = null;
  }

  if (!fields) {
    return (
      <pre className="text-xs text-cyber-muted font-mono whitespace-pre-wrap leading-relaxed select-text">
        {snippet}
      </pre>
    );
  }

  return (
    <div className="space-y-1.5">
      {fields.map((f, i) => (
        <div key={i} className="flex items-start gap-2">
          <span className="flex shrink-0 gap-0.5">
            {f.write && (
              <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-teal-500/15 text-teal-400">
                写
              </span>
            )}
            {f.read && (
              <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-400">
                读
              </span>
            )}
          </span>
          <span className="min-w-0">
            <span className="text-xs font-mono text-cyber-text select-text break-all">
              {f.field}
              {f.type && (
                <span className="text-cyber-dim">: {f.type}</span>
              )}
            </span>
            {f.desc && (
              <span className="block text-[11px] text-cyber-muted leading-snug select-text">
                {f.desc}
              </span>
            )}
          </span>
        </div>
      ))}
    </div>
  );
}

/** 选中节点详情浮窗：作为 ReactFlow 子组件渲染（屏幕坐标系），锚定在节点正下方，
 *  随画布平移/缩放实时跟随；下方空间不足时翻转到节点上方；节点被隐藏时自动关闭 */
function NodeDetailPopup({
  selectedId,
  graph,
  onClose,
}: {
  selectedId: string | null;
  graph: ChainGraphType;
  onClose: () => void;
}) {
  // 内部节点（含绝对坐标/实测尺寸）；节点不在图中（如被折叠隐藏）时返回 undefined
  const internalNode = useStore((s) => (selectedId ? s.nodeLookup.get(selectedId) : undefined));
  // 订阅视口 transform，平移/缩放时重新计算浮窗位置
  const transform = useStore((s) => s.transform);
  const flowWidth = useStore((s) => s.width);
  const flowHeight = useStore((s) => s.height);

  const node: ChainNode | undefined = selectedId
    ? graph.nodes.find((n) => n.id === selectedId)
    : undefined;

  if (!selectedId || !internalNode || !node) return null;
  if (!node.unresolved_calls?.length && !node.code_snippet && (node.branch_conditions?.length || 0) === 0 && !node.description && !node.call_condition) {
    return null;
  }

  const [tx, ty, zoom] = transform;
  const nodeW = internalNode.measured?.width ?? 180;
  const nodeH = internalNode.measured?.height ?? 60;
  const absPos = internalNode.internals.positionAbsolute;
  // 流坐标 -> 屏幕坐标：node.position * zoom + translate
  const screenX = (absPos.x + nodeW / 2) * zoom + tx;
  const nodeBottomY = (absPos.y + nodeH) * zoom + ty;
  const nodeTopY = absPos.y * zoom + ty;

  const width = flowWidth ?? 800;
  const height = flowHeight ?? 600;
  // 浮窗宽 w-96(384px)，容器更窄时随 max-w 收缩并退化为容器内居中
  const halfW = Math.min(192, width / 2);
  const left = Math.min(Math.max(screenX, halfW), Math.max(width - halfW, halfW));
  // 下方放不下（浮窗 max-h-64 + 边距）且上方空间充足时，翻转到节点上方
  const flipUp = height - nodeBottomY < 276 && nodeTopY > 276;

  return (
    <div
      className="absolute z-20 w-96 max-w-[calc(100%-16px)] max-h-64 overflow-auto glass rounded-xl p-4 shadow-2xl
                 nodrag nowheel select-text"
      style={
        flipUp
          ? { left, bottom: height - nodeTopY + 8, transform: 'translateX(-50%)' }
          : { left, top: nodeBottomY + 8, transform: 'translateX(-50%)' }
      }
    >
      <div className="flex items-center justify-between mb-2">
        <span className="text-xs font-semibold text-cyber-primary truncate">{node.name}</span>
        <button
          onClick={onClose}
          className="text-cyber-dim hover:text-cyber-text text-xs shrink-0 ml-2"
        >
          关闭
        </button>
      </div>
      {node.call_condition && (
        <div className="mb-2 px-2 py-1.5 rounded-lg bg-amber-500/10 border border-amber-500/30">
          <div className="text-[10px] font-semibold text-amber-400 mb-0.5">执行条件</div>
          <p className="text-[11px] font-mono text-cyber-muted leading-snug select-text break-all">
            {node.call_condition}
          </p>
        </div>
      )}
      {node.description && (
        <p className="mb-2 text-xs text-cyber-text/90 leading-relaxed select-text border-l-2 border-cyber-primary/50 pl-2">
          {node.description}
        </p>
      )}
      {node.unresolved_calls?.map((call, idx) => (
        <details key={idx} className="text-xs text-cyber-muted">
          <summary>静态匹配有歧义 · {call.name} {call.line && `L${call.line}`}（{call.candidate_count ?? call.candidates.length} 个候选{(call.candidate_count ?? 0) > call.candidates.length && `，列出前 ${call.candidates.length} 个`}）</summary>
          {call.candidates.map((candidate, i) => <div key={i}>{candidate}</div>)}
        </details>
      ))}
      {(node.branch_conditions?.length || 0) > 0 && (
        <div className="mb-2 p-2 rounded-lg bg-amber-500/10 border border-amber-500/30">
          <div className="text-[10px] font-semibold text-amber-400 mb-1">
            控制流证据（{node.branch_conditions!.length} 处）
          </div>
          <ul className="space-y-0.5">
            {node.branch_conditions!.map((b, i) => (
              <li key={i} className="text-[11px] font-mono text-cyber-muted leading-snug">
                <span className="text-amber-400/80">{b.kind}</span>
                <span className="mx-1 text-cyber-dim">L{b.line}</span>
                {b.condition}
              </li>
            ))}
          </ul>
        </div>
      )}
      {node.type === 'aggregate' && node.code_snippet ? (
        <AggregateDetail snippet={node.code_snippet} />
      ) : node.code_snippet ? (
        <pre className="text-xs text-cyber-muted font-mono whitespace-pre-wrap leading-relaxed select-text">
          {node.code_snippet}
        </pre>
      ) : null}
    </div>
  );
}

export default function ChainGraphView({ graph, onNodeClick, chatPanel, onExpand, expanding, expandError, repoId }: ChainGraphProps) {
  const [flowInstance, setFlowInstance] = useState<ReactFlowInstance>();
  // 布局方向：默认竖向（从上到下），可切换横向（从左到右）
  const [direction, setDirection] = useState<LayoutDirection>('vertical');
  // 连线形状：默认曲线，可切换折线（竖向布局跨列时折线更整齐、少斜穿节点）
  const [edgeShape, setEdgeShape] = useState<EdgeShape>('curve');
  // 当前分片 id：null 表示整图渲染（节点过多时由下拉切成单分支/单层段）
  const [activeSlice, setActiveSlice] = useState<string | null>(null);
  // 渲染层数上限（level 从 0 计）：默认前 3 层，工具栏可 +/- 逐层展开
  const [depthLimit, setDepthLimit] = useState(DEFAULT_VISIBLE_LEVELS);
  // 已折叠的节点 id 集合：折叠后隐藏其所有后代节点
  const [collapsedNodes, setCollapsedNodes] = useState<Set<string>>(new Set());
  // 选中节点 id：详情浮窗锚定在该节点下方
  const [trace, setTrace] = useState<TraceSpan[]>([]);
  const [traceId, setTraceId] = useState('');
  const [traceService, setTraceService] = useState('');
  const [traceError, setTraceError] = useState('');
  const traceIds = useMemo(() => [...new Set(trace.map(t => t.span.traceId))], [trace]);
  const selectedTrace = useMemo(() => trace.filter(t => t.span.traceId === traceId), [trace, traceId]);
  const services = useMemo(() => [...new Set(selectedTrace.map(t => t.service))], [selectedTrace]);
  const selectedSpans = useMemo(() => selectedTrace.filter(t => t.service === traceService), [selectedTrace, traceService]);
  const traceMatch = useMemo(() => matchTrace(graph, selectedSpans), [graph, selectedSpans]);
  const [browseId, setBrowseId] = useState<number | null>(null);
  const [selectedSites, setSelectedSites] = useState<NonNullable<ChainGraphType['edges'][number]['sites']>>([]);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  // 聚焦节点 id：双击进入聚焦模式，仅渲染该节点出发的全部下游路径，其余节点隐藏
  const [focusNodeId, setFocusNodeId] = useState<string | null>(null);
  // 全屏容器与全屏状态
  const containerRef = useRef<HTMLDivElement>(null);
  const [isFullscreen, setIsFullscreen] = useState(false);
  // 全屏下的知识问答面板显隐
  const [showChat, setShowChat] = useState(false);

  const toggleFullscreen = useCallback(() => {
    if (document.fullscreenElement) {
      document.exitFullscreen();
    } else {
      containerRef.current?.requestFullscreen();
    }
  }, []);

  // 全屏状态跟踪 + 尺寸变化后重新适应视图；退出全屏时收起问答面板
  useEffect(() => {
    const onFsChange = () => {
      const fs = Boolean(document.fullscreenElement);
      setIsFullscreen(fs);
      if (!fs) setShowChat(false);
      setTimeout(() => flowInstance?.fitView({ padding: 0.2 }), 150);
    };
    document.addEventListener('fullscreenchange', onFsChange);
    return () => document.removeEventListener('fullscreenchange', onFsChange);
  }, [flowInstance]);

  const entryId = graph.nodes[0]?.id;
  // 切换接口后重置折叠/选中/聚焦状态
  useEffect(() => {
    setCollapsedNodes(new Set());
    setBrowseId(null);
    setSelectedSites([]);
    setSelectedNodeId(null);
    setFocusNodeId(null);
    setActiveSlice(null);
    setDepthLimit(DEFAULT_VISIBLE_LEVELS);
  }, [entryId]);

  // 全图层级：按层切分分片时使用（可见子图的层级会在下方重新计算）
  const fullLevels = useMemo(() => computeLevels(graph), [graph]);



  // 分片方案：节点过多时把图切成多片，一次只渲染一片
  //   1) 入口有多个一级分支 → 按分支切（每片 = 入口 + 该分支及其全部后代）
  //   2) 只有一条主链但很深 → 按层段切（每 SLICE_LEVEL_SPAN 层一片）
  const slices = useMemo<GraphSlice[]>(() => {
    if (graph.nodes.length < SLICE_THRESHOLD) return [];

    const adj = new Map<string, string[]>();
    graph.edges.forEach((e) => {
      const list = adj.get(e.source);
      if (list) list.push(e.target);
      else adj.set(e.source, [e.target]);
    });
    const nameOf = (id: string) => graph.nodes.find((n) => n.id === id)?.name ?? id;
    const roots = graph.nodes
      .map((n) => n.id)
      .filter((id) => !graph.edges.some((e) => e.target === id));

    // 从 start 出发的可达集（含自身）
    const reachableFrom = (start: string) => {
      const ids = new Set<string>([start]);
      const queue = [start];
      while (queue.length > 0) {
        const cur = queue.shift()!;
        (adj.get(cur) || []).forEach((next) => {
          if (!ids.has(next)) {
            ids.add(next);
            queue.push(next);
          }
        });
      }
      return ids;
    };

    // 策略 1：按入口的一级分支切分（最常见：接口里多个并行业务分支）
    const branches: string[] = [];
    roots.forEach((r) =>
      (adj.get(r) || []).forEach((child) => {
        if (!branches.includes(child)) branches.push(child);
      })
    );
    if (branches.length >= 2) {
      return branches
        .map((b) => {
          const ids = reachableFrom(b);
          // 补回指向该分支的入口，保证每片都从入口开始、链路完整
          roots.forEach((r) => {
            if ((adj.get(r) || []).includes(b)) ids.add(r);
          });
          return { id: `branch:${b}`, label: nameOf(b), count: ids.size, nodeIds: ids };
        })
        .filter((s) => s.count >= 2)
        .sort((a, b) => b.count - a.count);
    }

    // 策略 2：按层段切分（单条深链，分支不足以切开时）
    const maxLevel = Math.max(0, ...Array.from(fullLevels.values()));
    if (maxLevel + 1 <= SLICE_LEVEL_SPAN) return [];
    const result: GraphSlice[] = [];
    for (let start = 0; start <= maxLevel; start += SLICE_LEVEL_SPAN) {
      const end = Math.min(start + SLICE_LEVEL_SPAN - 1, maxLevel);
      const ids = new Set(
        graph.nodes
          .filter((n) => {
            const lv = fullLevels.get(n.id) ?? 0;
            return lv >= start && lv <= end;
          })
          .map((n) => n.id)
      );
      if (ids.size === 0) continue;
      result.push({
        id: `level:${start}`,
        label: `第 ${start + 1}-${end + 1} 层`,
        count: ids.size,
        nodeIds: ids,
      });
    }
    return result;
  }, [graph, fullLevels]);

  // 当前生效的图：选中分片时为子图，否则为全图。
  // 后续邻接表、层级、可见性、折叠徽标全部基于它计算，保证与实际渲染一致
  const effectiveGraph = useMemo(() => {
    const slice = slices.find((s) => s.id === activeSlice);
    if (!slice) return graph;
    return {
      nodes: graph.nodes.filter((n) => slice.nodeIds.has(n.id)),
      edges: graph.edges.filter(
        (e) => slice.nodeIds.has(e.source) && slice.nodeIds.has(e.target)
      ),
    };
  }, [graph, slices, activeSlice]);

  // 邻接表（source -> targets）
  const adjacency = useMemo(() => {
    const map = new Map<string, string[]>();
    effectiveGraph.edges.forEach((e) => {
      const list = map.get(e.source);
      if (list) list.push(e.target);
      else map.set(e.source, [e.target]);
    });
    return map;
  }, [effectiveGraph]);

  // 反向邻接表（target -> sources）：聚焦时回溯入口路径用
  const reverseAdjacency = useMemo(() => {
    const map = new Map<string, string[]>();
    effectiveGraph.edges.forEach((e) => {
      const list = map.get(e.target);
      if (list) list.push(e.source);
      else map.set(e.target, [e.source]);
    });
    return map;
  }, [effectiveGraph]);

  // 根节点（无入边，即接口入口）id 列表
  const rootIds = useMemo(
    () =>
      effectiveGraph.nodes
        .filter((n) => !effectiveGraph.edges.some((e) => e.target === n.id))
        .map((n) => n.id),
    [effectiveGraph]
  );

  // 聚合节点（属性读写）id 集合：其折叠语义为「隐藏自身」而非隐藏后代
  const aggregateIds = useMemo(
    () => new Set(effectiveGraph.nodes.filter((n) => n.type === 'aggregate').map((n) => n.id)),
    [effectiveGraph]
  );

  // 生效图深度（到入口的最短距离）：深度限制按此过滤，与折叠/聚焦互不干扰
  const baseDepths = useMemo(() => computeMinDepths(effectiveGraph), [effectiveGraph]);

  // 最大深度：作为「多展开一层」的上限（随分片变化）
  const maxDepth = useMemo(() => Math.max(0, ...Array.from(baseDepths.values())), [baseDepths]);

  // 只保留 depthLimit 层以内的节点（入口为第 1 层）：链路过深时默认渲染前
  // DEFAULT_VISIBLE_LEVELS 层，工具栏 +/- 逐层展开；聚焦模式下以聚焦节点为第 1 层
  const withinDepth = useCallback(
    (ids: Set<string>) => {
      const out = new Set<string>();
      ids.forEach((id) => {
        if ((baseDepths.get(id) ?? 0) < depthLimit) out.add(id);
      });
      return out;
    },
    [baseDepths, depthLimit]
  );

  // 可见节点：从根节点 BFS 可达，且路径不经过折叠节点（折叠节点的后代被隐藏）；
  // 聚合节点被折叠时直接隐藏自身（叶子节点无后代可藏）
  const visibleIds = useMemo(() => {
    // 聚焦模式：保留「入口 → 聚焦节点」的上游路径（首节点始终在）+ 聚焦节点往下的
    // depthLimit 层（聚焦节点算第 1 层，层数参数同样生效），其余分支隐藏；
    // 折叠状态保持不动（聚焦期间全展开，退出后恢复）
    if (focusNodeId) {
      const reach = new Set<string>([focusNodeId]);
      // BFS 最短距离（以聚焦节点为 0）：与全图一致按最短距离截断，
      // 避免被深层重复调用的方法因最长路径被拉深而消失
      const dist = new Map<string, number>([[focusNodeId, 0]]);
      const queue = [focusNodeId];
      while (queue.length > 0) {
        const id = queue.shift()!;
        const d = dist.get(id) ?? 0;
        if (d + 1 >= depthLimit) continue;
        (adjacency.get(id) || []).forEach((child) => {
          if (!dist.has(child)) {
            dist.set(child, d + 1);
            reach.add(child);
            queue.push(child);
          }
        });
      }

      // 反向 BFS 回溯到入口（首节点）：沿最短路径补回上游链
      const rootSet = new Set(rootIds);
      const prev = new Map<string, string | null>([[focusNodeId, null]]);
      const backQueue = [focusNodeId];
      let hit: string | null = null;
      while (backQueue.length > 0) {
        const id = backQueue.shift()!;
        if (id !== focusNodeId && rootSet.has(id)) {
          hit = id;
          break;
        }
        for (const parent of reverseAdjacency.get(id) || []) {
          if (!prev.has(parent)) {
            prev.set(parent, id);
            backQueue.push(parent);
          }
        }
      }
      let cur = hit;
      while (cur) {
        reach.add(cur);
        cur = prev.get(cur) ?? null;
      }
      return reach;
    }

    const hiddenAgg = new Set([...collapsedNodes].filter((id) => aggregateIds.has(id)));
    const collapsedNormal = new Set([...collapsedNodes].filter((id) => !aggregateIds.has(id)));

    if (hiddenAgg.size === 0 && collapsedNormal.size === 0) {
      return withinDepth(new Set(effectiveGraph.nodes.map((n) => n.id)));
    }

    // 聚合节点：仅按自身折叠状态过滤（不在 BFS 图遍历范围内，恒可达）
    const aggVisible = (id: string) => !hiddenAgg.has(id);
    if (collapsedNormal.size === 0) {
      return withinDepth(
        new Set(
          effectiveGraph.nodes
            .map((n) => n.id)
            .filter((id) => (aggregateIds.has(id) ? aggVisible(id) : true))
        )
      );
    }

    const roots = rootIds;

    // 无根节点（存在环等）时不做后代隐藏，避免误伤
    if (roots.length === 0) {
      return withinDepth(
        new Set(
          effectiveGraph.nodes
            .map((n) => n.id)
            .filter((id) => (aggregateIds.has(id) ? aggVisible(id) : true))
        )
      );
    }

    const traverse = (stopAt: Set<string>) => {
      const visited = new Set<string>();
      const queue = [...roots];
      while (queue.length > 0) {
        const id = queue.shift()!;
        if (visited.has(id)) continue;
        visited.add(id);
        if (stopAt.has(id)) continue;
        (adjacency.get(id) || []).forEach((child) => queue.push(child));
      }
      return visited;
    };

    // 基线 = 不折叠时可达的节点；隐藏 = 基线中经折叠后才不可达的节点
    const baseline = traverse(new Set());
    const reachable = traverse(collapsedNormal);
    return withinDepth(
      new Set(
        effectiveGraph.nodes
          .map((n) => n.id)
          .filter((id) => {
            if (aggregateIds.has(id)) return aggVisible(id);
            return baseline.has(id) === false || reachable.has(id);
          })
      )
    );
  }, [
    effectiveGraph,
    collapsedNodes,
    adjacency,
    reverseAdjacency,
    rootIds,
    aggregateIds,
    focusNodeId,
    depthLimit,
    withinDepth,
  ]);

  // 仅对可见节点生成布局子图
  const visibleGraph = useMemo(
    () => ({
      nodes: effectiveGraph.nodes.filter((n) => visibleIds.has(n.id)),
      edges: effectiveGraph.edges.filter(
        (e) => visibleIds.has(e.source) && visibleIds.has(e.target)
      ),
    }),
    [effectiveGraph, visibleIds]
  );

  const toggleCollapse = useCallback((nodeId: string) => {
    setCollapsedNodes((prev) => {
      const next = new Set(prev);
      if (next.has(nodeId)) next.delete(nodeId);
      else next.add(nodeId);
      return next;
    });
  }, []);

  // 切换布局方向 / 切换分片后重新适应视图
  useEffect(() => {
    if (!flowInstance) return;
    const timer = setTimeout(() => flowInstance.fitView({ padding: 0.2 }), 150);
    return () => clearTimeout(timer);
  }, [direction, activeSlice, depthLimit, flowInstance]);

  // 折叠/展开导致可见节点数变化时重新适应视图：
  // 折叠根节点后仅剩 1 个节点停留在原布局位置（大图 fitView 后常在视野外/角落），
  // 不重新适配的话用户会以为节点消失了
  const prevVisibleCount = useRef(visibleGraph.nodes.length);
  useEffect(() => {
    if (!flowInstance) return;
    if (prevVisibleCount.current === visibleGraph.nodes.length) return;
    prevVisibleCount.current = visibleGraph.nodes.length;
    const timer = setTimeout(() => flowInstance.fitView({ padding: 0.2 }), 50);
    return () => clearTimeout(timer);
  }, [visibleGraph.nodes.length, flowInstance]);

  const nodes: Node[] = useMemo(() => {
    // 自动布局：横向按层级从左到右；竖向按层级从上到下，同层节点水平居中
    const levels = computeLevels(visibleGraph);

    // 按层级分组，用于竖向布局的同层居中
    const nodesByLevel = new Map<number, typeof visibleGraph.nodes>();
    visibleGraph.nodes.forEach((node) => {
      const level = levels.get(node.id) || 0;
      const group = nodesByLevel.get(level);
      if (group) {
        group.push(node);
      } else {
        nodesByLevel.set(level, [node]);
      }
    });

    // 同层排序（重心法）：按父节点在上一层的平均序号排序，减少连线交叉。
    // 竖向布局同层横向跨度大，交叉会显著影响「从上到下」的可读性
    const levelKeys = [...nodesByLevel.keys()].sort((a, b) => a - b);
    const orderInLevel = new Map<string, number>();
    levelKeys.forEach((lv) => {
      const group = nodesByLevel.get(lv)!;
      if (lv === levelKeys[0]) {
        group.forEach((n, i) => orderInLevel.set(n.id, i));
        return;
      }
      const barycenter = new Map<string, number>();
      group.forEach((n) => {
        const parents = (reverseAdjacency.get(n.id) || []).filter((p) => orderInLevel.has(p));
        barycenter.set(
          n.id,
          parents.length > 0
            ? parents.reduce((sum, p) => sum + orderInLevel.get(p)!, 0) / parents.length
            : Number.MAX_SAFE_INTEGER
        );
      });
      group.sort((a, b) => (barycenter.get(a.id) ?? 0) - (barycenter.get(b.id) ?? 0));
      group.forEach((n, i) => orderInLevel.set(n.id, i));
    });

    // 竖向布局：同层节点每行最多 VERTICAL_MAX_PER_ROW 个，超出换行，
    // 层起始 y 按前序层占用的行数累加，避免同层多行与下一层重叠
    const levelY = new Map<number, number>();
    let cursorY = 50;
    // 全图最宽层的列数：各层以此为统一基准居中，避免层窄时出现大片横向空白
    let maxCols = 1;
    [...nodesByLevel.keys()]
      .sort((a, b) => a - b)
      .forEach((lv) => {
        const count = nodesByLevel.get(lv)?.length || 1;
        const rows = Math.ceil(count / VERTICAL_MAX_PER_ROW);
        maxCols = Math.max(maxCols, Math.min(count, VERTICAL_MAX_PER_ROW));
        levelY.set(lv, cursorY);
        cursorY += rows * 200;
      });

    return visibleGraph.nodes.map((node) => {
      const level = levels.get(node.id) || 0;
      const siblings = nodesByLevel.get(level) || [node];
      const indexInLevel = siblings.indexOf(node);

      // 标签消歧：非聚合节点附带类名（同名方法不再混淆）；
      // 类名与方法名分开传递，过长时仅截断类名、方法名始终完整展示
      const classFromFile =
        node.file_path.split('/').pop()?.replace(/\.\w+$/, '') || '';
      const nodeClassName =
        node.type !== 'aggregate' && classFromFile && classFromFile !== node.name
          ? classFromFile
          : '';

      // 横向：层级沿 X 轴展开，同层纵向排列；
      // 竖向：层级沿 Y 轴从上到下展开，同层按行铺开（每行最多 VERTICAL_MAX_PER_ROW 个并整体居中）
      const row = Math.floor(indexInLevel / VERTICAL_MAX_PER_ROW);
      const col = indexInLevel % VERTICAL_MAX_PER_ROW;
      const colsInRow = Math.min(VERTICAL_MAX_PER_ROW, siblings.length - row * VERTICAL_MAX_PER_ROW);
      const position =
        direction === 'horizontal'
          ? { x: level * 300 + 50, y: indexInLevel * 150 + 50 }
          : {
              x: col * 300 + 50 + ((maxCols - colsInRow) / 2) * 300,
              y: (levelY.get(level) ?? level * 200 + 50) + row * 200,
            };

      // 徽标计数：只统计当前可见（深度限制内）的直接下游，避免边界层出现
      // 点了也不变化的 +N；已折叠节点仍按全部直接下游计数（展开后可继续下钻）
      const children = adjacency.get(node.id) || [];
      const collapsedHere = collapsedNodes.has(node.id);
      const countable = collapsedHere ? children : children.filter((c) => visibleIds.has(c));

      return {
        id: node.id,
        type: 'chainNode',
        style: traceMatch.observed.has(node.id) ? { outline: '3px solid #34d399', borderRadius: 12 } : undefined,
        position,
        data: {
          label: node.name,
          className: nodeClassName,
          nodeType: node.type,
          filePath: node.file_path,
          startLine: node.start_line,
          endLine: node.end_line,
          codeSnippet: node.code_snippet,
          branchConditions: node.branch_conditions,
          // 方法功能说明（docstring/Javadoc）与该调用点的执行条件
          description: node.description,
          callCondition: node.call_condition,
          color: typeColors[node.type] || typeColors.service,
          direction,
          hasChildren: countable.length > 0,
          // 直接连接的下游节点数（去重）
          childCount: new Set(countable).size,
          collapsed: collapsedHere,
          onToggleCollapse: toggleCollapse,
          // 聚焦模式：全路径展开语义，隐藏折叠徽标（折叠状态保留，退出后恢复）
          focusMode: focusNodeId != null,
        },
        sourcePosition: direction === 'horizontal' ? Position.Right : Position.Bottom,
        targetPosition: direction === 'horizontal' ? Position.Left : Position.Top,
      };
    });
  }, [
    visibleGraph,
    traceMatch,
    direction,
    adjacency,
    reverseAdjacency,
    visibleIds,
    collapsedNodes,
    toggleCollapse,
    focusNodeId,
  ]);

  const edges: Edge[] = useMemo(
    () =>
      effectiveGraph.edges
        .map((edge, i) => {
          // implements 边（接口 -> 实现类）用虚线紫色区分；accessor 聚合边用青色虚线
          const isImplements = edge.call_type === 'implements';
          const isAccessor = edge.call_type === 'accessor';
          const stroke = traceMatch.connections.has(edge.source + ':' + edge.target) ? '#34d399' : isImplements
            ? '#8B5CF6'
            : isAccessor
              ? '#14B8A6'
              : edge.call_type === 'conditional'
                ? '#F59E0B'
                : '#00F0FF';
          return {
            id: `edge-${i}`,
            data: { sites: edge.sites },
            source: edge.source,
            target: edge.target,
            // curve=贝塞尔曲线（默认，跨列时柔和弯曲）；step=圆角折线（竖向布局更整齐、少斜穿节点）
            type: edgeShape === 'step' ? 'smoothstep' : 'default',
            pathOptions: edgeShape === 'step' ? { borderRadius: 12 } : { curvature: 0.4 },
            animated: edge.call_type === 'async',
            style: {
              stroke,
              strokeWidth: 1.5,
              strokeDasharray: isImplements ? '6 4' : isAccessor ? '4 3' : undefined,
            },
            markerEnd: {
              type: MarkerType.ArrowClosed,
              color: stroke,
            },
            label: isImplements
              ? edge.label || 'impl'
              : isAccessor
                ? edge.label || '属性'
                : edge.label ||  // 调用点条件描述（如 "L288 if db_ok and result.answer"）
                  (edge.call_type === 'async'
                    ? 'async'
                    : edge.call_type === 'conditional'
                      ? 'cond'
                      : ''),
            labelStyle: { fontSize: 10, fill: '#94A3B8' },
          };
        })
        .filter((e) => visibleIds.has(e.source) && visibleIds.has(e.target)),
    [effectiveGraph, visibleIds, edgeShape, traceMatch]
  );

  const handleNodeClick = useCallback(
    (_: React.MouseEvent, node: Node) => {
      // 再次点击同一节点关闭浮窗
      setSelectedNodeId((prev) => (prev === node.id ? null : node.id));
      onNodeClick?.(node.id);
    },
    [onNodeClick]
  );

  // 双击节点：聚焦模式——渲染该节点出发的全部下游路径，其余节点隐藏；
  // 再次双击同一节点退出，双击其他节点切换聚焦
  const handleNodeDoubleClick = useCallback(
    (_: React.MouseEvent, node: Node) => {
      setFocusNodeId((prev) => (prev === node.id ? null : node.id));
      setSelectedNodeId(null);
    },
    []
  );

  // 点击空白画布关闭详情浮窗
  const handlePaneClick = useCallback(() => {
    setSelectedNodeId(null);
    onNodeClick?.(null);
  }, [onNodeClick]);

  const closePopup = useCallback(() => {
    setSelectedNodeId(null);
    onNodeClick?.(null);
  }, [onNodeClick]);

  return (
    <div
      ref={containerRef}
      className="relative w-full h-full bg-cyber-bg rounded-lg overflow-hidden"
    >
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        onEdgeClick={(_, edge) => { setBrowseId(null); setSelectedSites(edge.data?.sites as typeof selectedSites || []); }}
        onNodeClick={handleNodeClick}
        onNodeDoubleClick={handleNodeDoubleClick}
        onPaneClick={handlePaneClick}
        onInit={setFlowInstance}
        fitView
        fitViewOptions={{ padding: 0.2 }}
        minZoom={0.3}
        maxZoom={2}
        proOptions={{ hideAttribution: true }}
      >
        <Background color="#1E293B" gap={20} size={1} />
        <Controls
          className="!bg-cyber-card !border-cyber-border !rounded-lg"
          position="bottom-left"
        />
        {/* 选中节点详情浮窗：锚定节点下方，平移/缩放跟随 */}
        <NodeDetailPopup
          selectedId={selectedNodeId}
          graph={graph}
          onClose={closePopup}
        />
      </ReactFlow>

      {repoId && selectedNodeId?.match(/^sym_\d+/) && (
        <button className="absolute left-3 top-3 bg-cyber-card rounded p-2 text-xs"
          onClick={() => { setSelectedSites([]); setBrowseId(Number(selectedNodeId.split('_')[1])); }}>
          浏览全部下游
        </button>
      )}
      {(selectedSites.length > 0 || (browseId && repoId)) && (
        <aside className="absolute z-20 bottom-3 right-3 w-96 max-w-full max-h-[65%] overflow-auto rounded border border-cyber-border bg-cyber-card p-3">
          <button className="float-right text-xs" onClick={() => {setBrowseId(null); setSelectedSites([]);}}>关闭</button>
          {selectedSites.length > 0 ? <><strong>调用点</strong>{selectedSites.map((site, i) =>
            <p key={i} className="my-1 break-all text-xs">{site.file}{site.line && `:${site.line}`} · {site.condition || site.type}</p>)}</>
            : browseId && repoId && <CallBrowser key={browseId} repoId={repoId} symbolId={browseId} analysisId={graph.analysis_id} />}
        </aside>
      )}
      <details className="absolute left-3 bottom-3 z-10 ml-10 rounded bg-cyber-card p-2 text-xs">
        <summary>运行轨迹</summary>
        <input aria-label="导入 OTLP JSON" type="file" accept=".json" onChange={async e => {
          const file = e.target.files?.[0];
          if (!file) return;
          try {
            if (file.size > 16 * 1024 * 1024) throw new Error('请选择 16 MB 以内的 trace 文件');
            const spans = readTrace(await file.text());
            setTrace(spans); setTraceId(spans[0].span.traceId); setTraceService(spans[0].service); setTraceError('');
          } catch (err) { setTrace([]); setTraceError(err instanceof Error ? err.message : '读取失败'); }
        }}/>
        {traceIds.length > 0 && <><select value={traceId} aria-label="选择 trace" onChange={e => {setTraceId(e.target.value); setTraceService(trace.find(t => t.span.traceId === e.target.value)?.service ?? '');}}>
          {traceIds.map(id => <option key={id}>{id}</option>)}</select>
          <select aria-label="当前仓库对应服务" value={traceService} onChange={e => setTraceService(e.target.value)}>
            {services.map(name => <option key={name}>{name}</option>)}</select>
          <p>匹配当前图 · {traceMatch.matched}/{selectedSpans.length} 个 span，绿色为匹配节点及父子关系</p>
          <details className="max-h-48 overflow-auto"><summary>跨服务运行记录</summary>
            {selectedTrace.map(({span, service}, i) => <div key={i} className="break-all">
              {service} · {span.name} · {span.spanId}
              {span.parentSpanId && <small> ← 父 span {span.parentSpanId}</small>}
              {span.links?.map((l, idx) => <small key={idx}> · 关联 {l.traceId}/{l.spanId}</small>)}
            </div>)}
          </details>
          <button onClick={() => setTrace([])}>清除轨迹</button></>}
        {traceError && <p role="alert">{traceError}</p>}
      </details>
      {/* 工具栏：渲染层数 + 分片 + 聚焦状态 + 展开全部 + 属性读写显隐 + 连线形状 + 布局方向切换 */}
      <div className="absolute top-3 right-3 z-10 flex items-center gap-2">
        {/* 渲染层数：默认前 3 层，+/- 逐层展开（聚焦模式下不受限制） */}
        <div
          className="flex items-center gap-1 px-1.5 py-1 rounded-lg
                     bg-cyber-card border border-cyber-border"
        >
          <button
            onClick={() => setDepthLimit((d) => Math.max(1, d - 1))}
            disabled={depthLimit <= 1}
            className="p-0.5 rounded text-cyber-muted hover:text-cyber-text
                       disabled:opacity-40 disabled:hover:text-cyber-muted transition-colors"
            title="少渲染一层"
          >
            <Minus className="w-3.5 h-3.5" />
          </button>
          <span
            className="text-xs text-cyber-text tabular-nums min-w-[38px] text-center"
            title={
              focusNodeId
                ? `当前渲染层数：聚焦模式下以聚焦节点为第 1 层（上游入口链路始终保留）`
                : '当前渲染层数：入口为第 1 层'
            }
          >
            {depthLimit} 层
          </span>
          <button
            onClick={async () => {
              if (depthLimit <= maxDepth || (onExpand && await onExpand())) {
                setDepthLimit((d) => d + 1);
              }
            }}
            disabled={expanding || (depthLimit > maxDepth && !(onExpand && graph.has_deeper))}
            className="p-0.5 rounded text-cyber-muted hover:text-cyber-text
                       disabled:opacity-40 disabled:hover:text-cyber-muted transition-colors"
            title="多展开一层"
          >
            <Plus className="w-3.5 h-3.5" />
          </button>
        </div>
        {(expandError || expanding || graph.node_limited || (graph.depth_limited && !graph.has_deeper)) && (
          <span role="status" className="rounded bg-cyber-card px-2 py-1 text-xs text-cyber-muted">
            {expandError || (expanding ? '加载下一层…' : graph.node_limited ? '已达节点上限，部分调用未展示' : '已达追踪深度上限')}
          </span>
        )}
        {/* 分片浏览：节点过多时把图切成多片，一次只渲染一片 */}
        {slices.length > 0 && (
          <div
            className="flex items-center gap-1.5 px-2 py-1.5 rounded-lg
                       bg-cyber-card border border-cyber-border"
          >
            <Scissors className="w-3.5 h-3.5 text-cyber-muted shrink-0" />
            <select
              value={activeSlice ?? SLICE_ALL}
              onChange={(e) =>
                setActiveSlice(e.target.value === SLICE_ALL ? null : e.target.value)
              }
              className="bg-transparent text-xs text-cyber-text max-w-[190px] truncate
                         outline-none cursor-pointer"
              title="节点过多时按分支 / 层级切分查看，一次只渲染一片"
            >
              <option value={SLICE_ALL}>全图（{graph.nodes.length} 节点）</option>
              {slices.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.label}（{s.count}）
                </option>
              ))}
            </select>
          </div>
        )}
        {focusNodeId && (
          <button
            onClick={() => setFocusNodeId(null)}
            className="flex items-center gap-1.5 px-2.5 py-2 rounded-lg glass text-cyber-primary transition-colors"
            title="退出聚焦，恢复全图（或再次双击聚焦节点）"
          >
            <Crosshair className="w-4 h-4 shrink-0" />
            <span className="text-xs font-medium max-w-[160px] truncate">
              {graph.nodes.find((n) => n.id === focusNodeId)?.name ?? '聚焦中'}
            </span>
            <span className="text-xs text-cyber-dim">✕</span>
          </button>
        )}
        {collapsedNodes.size > 0 && (
          <button
            onClick={() => setCollapsedNodes(new Set())}
            className="p-2 rounded-lg glass text-cyber-muted hover:text-cyber-text transition-colors"
            title="展开全部已折叠节点"
          >
            <Expand className="w-4 h-4" />
          </button>
        )}
        {aggregateIds.size > 0 && (
          <button
            onClick={() => {
              // 全局切换：有可见聚合则全部隐藏，否则全部显示
              const anyVisible = [...aggregateIds].some((id) => visibleIds.has(id));
              setCollapsedNodes((prev) => {
                const next = new Set([...prev].filter((id) => !aggregateIds.has(id)));
                if (anyVisible) aggregateIds.forEach((id) => next.add(id));
                return next;
              });
            }}
            className="p-2 rounded-lg glass text-cyber-muted hover:text-cyber-text transition-colors"
            title={
              [...aggregateIds].some((id) => visibleIds.has(id))
                ? '隐藏全部属性读写节点'
                : '显示全部属性读写节点'
            }
          >
            <Boxes className="w-4 h-4" />
          </button>
        )}
        <button
          onClick={() => setEdgeShape((s) => (s === 'curve' ? 'step' : 'curve'))}
          className="p-2 rounded-lg glass text-cyber-muted
                     hover:text-cyber-text transition-colors"
          title={
            edgeShape === 'curve'
              ? '当前连线：曲线，点击切换为折线（竖向布局更整齐）'
              : '当前连线：折线，点击切换为曲线'
          }
        >
          {edgeShape === 'curve' ? (
            <Spline className="w-4 h-4" />
          ) : (
            <Waypoints className="w-4 h-4" />
          )}
        </button>
        <button
          onClick={() => setDirection((d) => (d === 'horizontal' ? 'vertical' : 'horizontal'))}
          className="p-2 rounded-lg glass text-cyber-muted
                     hover:text-cyber-text transition-colors"
          title={direction === 'horizontal' ? '切换为竖向布局（从上到下）' : '切换为横向布局（从左到右）'}
        >
          {direction === 'horizontal' ? (
            <MoveHorizontal className="w-4 h-4" />
          ) : (
            <MoveVertical className="w-4 h-4" />
          )}
        </button>
        {isFullscreen && chatPanel && (
          <button
            onClick={() => setShowChat((v) => !v)}
            className={`p-2 rounded-lg glass transition-colors ${
              showChat ? 'text-cyber-primary' : 'text-cyber-muted hover:text-cyber-text'
            }`}
            title={showChat ? '收起知识问答' : '知识问答'}
          >
            <MessageCircle className="w-4 h-4" />
          </button>
        )}
        <button
          onClick={toggleFullscreen}
          className="p-2 rounded-lg glass text-cyber-muted hover:text-cyber-text transition-colors"
          title={isFullscreen ? '退出全屏' : '全屏展示'}
        >
          {isFullscreen ? <Minimize className="w-4 h-4" /> : <Maximize className="w-4 h-4" />}
        </button>
      </div>

      {/* 全屏下的知识问答浮动面板（可拖拽、可调整高度） */}
      {isFullscreen && showChat && chatPanel && (
        <FloatingBox zIndex={30}>
          {chatPanel(() => setShowChat(false))}
        </FloatingBox>
      )}
    </div>
  );
}

/** 计算节点的层级（BFS 最长路径，环容错）

 * 原实现用拓扑排序（inDegree 归零才入队）：图中有环时（LangGraph ReAct 循环、
 * 相互调用回边）环内节点永不入队，层级缺失后统一回落到 0，与入口堆在同一行导致排版错乱。
 * 改为从入口 BFS 推进层级：每个节点只入队一次（避免环内反复推进死循环），
 * 回边不再拉平层级；未覆盖节点（孤立/纯环）放到最后一层。
 */
function computeLevels(graph: ChainGraphType): Map<string, number> {
  const levels = new Map<string, number>();
  const adjacency = new Map<string, string[]>();
  const inDegree = new Map<string, number>();

  graph.nodes.forEach((n) => {
    inDegree.set(n.id, 0);
  });
  graph.edges.forEach((e) => {
    inDegree.set(e.target, (inDegree.get(e.target) || 0) + 1);
    const list = adjacency.get(e.source);
    if (list) list.push(e.target);
    else adjacency.set(e.source, [e.target]);
  });

  const roots = graph.nodes.map((n) => n.id).filter((id) => (inDegree.get(id) || 0) === 0);
  // 无入边节点（整图成环时取首个节点兜底），保证每个节点都能被推进层级
  const start = roots.length > 0 ? roots : graph.nodes.slice(0, 1).map((n) => n.id);

  const queue: string[] = [...start];
  const queued = new Set<string>(start);
  start.forEach((id) => levels.set(id, 0));

  while (queue.length > 0) {
    const current = queue.shift()!;
    const currentLevel = levels.get(current) ?? 0;

    (adjacency.get(current) || []).forEach((target) => {
      const nextLevel = currentLevel + 1;
      if (nextLevel > (levels.get(target) ?? -1)) {
        levels.set(target, nextLevel);
        if (!queued.has(target)) {
          queued.add(target);
          queue.push(target);
        }
      }
    });
  }

  // 兜底：仍无层级的节点（孤立节点等）放到最后一层，避免与入口同行
  const maxLevel = Math.max(0, ...Array.from(levels.values()));
  graph.nodes.forEach((n) => {
    if (!levels.has(n.id)) levels.set(n.id, maxLevel + 1);
  });

  return levels;
}

/** 计算节点到入口的最短距离（BFS 最短路径，入口为 0，环容错）

 * 与 computeLevels（布局用最长路径）区分：深度限制按最短距离过滤，
 * 否则一个方法只要被深层节点再次调用，最长路径就会被拉深而被隐藏，
 * 导致「入口的直接调用」凭空消失。
 */
function computeMinDepths(graph: ChainGraphType): Map<string, number> {
  const adjacency = new Map<string, string[]>();
  const inDegree = new Map<string, number>();

  graph.nodes.forEach((n) => {
    inDegree.set(n.id, 0);
  });
  graph.edges.forEach((e) => {
    inDegree.set(e.target, (inDegree.get(e.target) || 0) + 1);
    const list = adjacency.get(e.source);
    if (list) list.push(e.target);
    else adjacency.set(e.source, [e.target]);
  });

  const roots = graph.nodes.map((n) => n.id).filter((id) => (inDegree.get(id) || 0) === 0);
  const start = roots.length > 0 ? roots : graph.nodes.slice(0, 1).map((n) => n.id);

  const depths = new Map<string, number>();
  const queue: string[] = [...start];
  start.forEach((id) => depths.set(id, 0));

  while (queue.length > 0) {
    const current = queue.shift()!;
    const currentDepth = depths.get(current) ?? 0;
    (adjacency.get(current) || []).forEach((target) => {
      if (!depths.has(target)) {
        depths.set(target, currentDepth + 1);
        queue.push(target);
      }
    });
  }

  // 兜底：入口不可达的节点（纯环）放到最深，避免被误判为第 1 层
  const maxDepth = Math.max(0, ...Array.from(depths.values()));
  graph.nodes.forEach((n) => {
    if (!depths.has(n.id)) depths.set(n.id, maxDepth + 1);
  });

  return depths;
}
