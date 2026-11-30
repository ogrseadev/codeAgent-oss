/** 架构分析相关类型 */

/** 领域架构图节点（模块） */
export interface ArchModuleNode {
  id: string;
  type: 'module';
  name: string;
  dirName: string;
  /** 图聚类合并的其他成员目录（仅合并模块有值） */
  memberDirs?: string[];
  repoId: number;
  repoName: string;
  layers: Record<'controller' | 'service' | 'data' | 'infra' | 'other', number>;
  layerSymbols: Record<string, string[]>;
  symbolCount: number;
  description: string;
  /** 架构度量：按调用权重计的扇入/扇出 */
  fanIn?: number;
  fanOut?: number;
  /** 是否处于循环依赖（强连通分量）中 */
  inCycle?: boolean;
}

/** 数据流向图节点（入口/处理/出口） */
export interface ArchFlowNode {
  id: string;
  type: 'entry' | 'process' | 'exit';
  name: string;
  repoId?: number;
  repoName?: string;
  dirName?: string;
  description?: string;
  /** 出口类型: db / redis / mq / http / cross_repo */
  exitKind?: 'db' | 'redis' | 'mq' | 'http' | 'cross_repo';
}

/** 模块展开后的分层子节点（前端生成，用于模块内部视图） */
export interface ArchLayerNode {
  id: string;
  type: 'layer';
  name: string;
  repoId?: number;
  repoName?: string;
  layerSymbols: Record<string, string[]>;
  symbolCount: number;
  description?: string;
}

export type ArchNode = ArchModuleNode | ArchFlowNode | ArchLayerNode;

export interface ArchEdge {
  source: string;
  target: string;
  weight: number;
  crossRepo: boolean;
  dashed: boolean;
  label?: string | null;
  /** 数据流向图: 流经的数据实体 */
  entities?: string[];
  /** 是否处于循环依赖中（两端同属一个强连通分量） */
  inCycle?: boolean;
}

/** 架构度量（领域架构图） */
export interface ArchMetrics {
  /** 循环依赖组（强连通分量 size>1，按规模降序，最多 5 组） */
  cycles: { modules: string[]; size: number }[];
  /** 扇出 Top 模块（依赖别人最多） */
  topFanOut: { name: string; weight: number }[];
  /** 扇入 Top 模块（被依赖最多） */
  topFanIn: { name: string; weight: number }[];
  /** 模块划分方式：graph=目录先验+图聚类，dir=仅目录 */
  clusterMode?: 'graph' | 'dir';
}

export interface ArchGraph {
  nodes: ArchNode[];
  edges: ArchEdge[];
  summary: string;
  crossRepoEdgeCount?: number;
  metrics?: ArchMetrics;
  version?: number;
}

/** 仓库解析进度（分析前轮询用） */
export interface RepoProgress {
  id: number;
  name: string;
  status: 'pending' | 'cloning' | 'parsing' | 'completed' | 'failed';
  progress: number;
  error_message: string | null;
}

/** POST /architecture/analyze 响应 */
export interface AnalyzeResponse {
  status: 'parsing' | 'done';
  pending_repos?: RepoProgress[];
  architecture?: ArchGraph;
  dataflow?: ArchGraph;
}

export interface ArchitectureAnalyzeRequest {
  repo_ids: number[];
}
