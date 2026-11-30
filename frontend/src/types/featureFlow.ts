/** 功能流程切片（路线4）类型定义 */

/** 入口锚点：功能描述匹配到的入口（API / 消息消费 / 定时任务 / 符号） */
export interface FeatureFlowAnchor {
  /** 锚点类型: api=REST接口 consumer=消息消费 scheduled=定时任务 symbol=符号兜底 */
  anchorType?: string;
  endpointId: number | null;
  symbolId: number;
  /** 符号名（非 API 锚点的主要展示名） */
  name?: string | null;
  httpMethod: string | null;
  routePath: string | null;
  className: string | null;
  description: string | null;
  repoName: string;
  /** 匹配得分（二元组覆盖率 + 词级加成） */
  score: number;
}

/** 切片节点：一个类/方法符号 */
export interface FeatureFlowNode {
  id: number;
  name: string;
  parentName: string | null;
  kind: string;
  /** 技术分层: controller/service/data/infra/other */
  layer: string;
  moduleKey: string;
  repoId: number;
  repoName: string;
  filePath: string;
  startLine: number;
  /** 从签名提取的流转数据实体 */
  entities: string[];
  description: string | null;
  /** 是否为入口锚点 */
  isAnchor: boolean;
  /** BFS 执行顺序 */
  order: number;
}

/** 切片边：一次调用 */
export interface FeatureFlowEdge {
  source: number;
  target: number;
  /** 调用类型: direct/conditional/async/spring_di/mybatis/feign */
  callType: string;
  entities: string[];
}

/** 切片内聚合出的目录模块 */
export interface FeatureFlowModule {
  key: string;
  name: string;
  dir: string;
  repoId: number;
  repoName: string;
  symbolCount: number;
}

/** 模块级交互边 */
export interface FeatureFlowModuleEdge {
  source: string;
  target: string;
  count: number;
  entities: string[];
}

/** 切片子图 */
export interface FeatureFlowSlice {
  analysisIds?: Record<number, string | null>;
  nodes: FeatureFlowNode[];
  edges: FeatureFlowEdge[];
  modules: FeatureFlowModule[];
  moduleEdges: FeatureFlowModuleEdge[];
}

/** LLM 叙事：阶段划分 */
export interface FeatureFlowPhase {
  name: string;
  description: string;
  modules: string[];
}

/** LLM 结构化叙事 */
export interface FeatureFlowNarrative {
  title?: string;
  summary?: string;
  phases?: FeatureFlowPhase[];
  dataFlow?: string;
  moduleInteractions?: string;
}

/** 分析结果 / 详情 */
export interface FeatureFlowResult {
  status: 'done' | 'parsing';
  flowId: number;
  query: string;
  title: string;
  version?: number;
  anchors: FeatureFlowAnchor[];
  slice: FeatureFlowSlice;
  narrative: FeatureFlowNarrative;
  pending_repos?: { id: number; name: string; status: string; progress: number; error_message: string | null }[];
}

/** 历史流程列表项 */
export interface FeatureFlowListItem {
  id: number;
  query: string;
  title: string;
  version: number;
  created_at: string | null;
}

export interface FeatureFlowAnalyzeRequest {
  repo_ids: number[];
  query: string;
  anchor_limit?: number;
}
