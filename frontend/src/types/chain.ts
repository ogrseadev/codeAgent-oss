export interface BranchCondition {
  kind: string; // if | case
  condition: string;
  line: number;
}

export interface ChainNode {
  id: string;
  type: 'api' | 'service' | 'dao' | 'util' | 'external' | 'interface' | 'mapper' | 'feign' | 'aggregate';
  name: string;
  file_path: string;
  start_line: number;
  end_line: number;
  code_snippet: string | null;
  annotations?: string | null;
  framework_tags?: string | null;
  implements_list?: string | null;
  extends_name?: string | null;
  signature?: string | null;
  description?: string | null;
  call_condition?: string | null; // 该调用点的执行条件（多调用点实例节点）
  unresolved_calls?: { name: string; line: number | null; candidate_count?: number; candidates: string[] }[] | null;
  branch_conditions?: BranchCondition[] | null;
}

export interface ChainEdge {
  sites?: {file: string; line: number | null; condition: string | null; type: string}[];
  source: string;
  target: string;
  call_type: 'direct' | 'conditional' | 'async' | 'spring_di' | 'mybatis' | 'spring_feign' | 'strategy_impl' | 'implements' | 'dubbo_rpc' | 'accessor';
  label?: string | null;
}

export interface ChainGraph {
  analysis_id?: string | null;
  analysis_commit?: string | null;
  has_deeper?: boolean;
  depth_limited?: boolean;
  node_limited?: boolean;
  nodes: ChainNode[];
  edges: ChainEdge[];
}
