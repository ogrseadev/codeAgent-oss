export interface TokenSummary {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  calls: number;
}

export interface StatsOverview {
  repo_total: number;
  repo_completed: number;
  api_total: number;
  wiki_total: number;
  conversation_total: number;
  message_total: number;
  question_total: number;
  operation_total: number;
  token: TokenSummary;
}

export interface StatsTrendItem {
  date: string;
  operations: number;
  questions: number;
  tokens: number;
}

export interface TokenScene {
  scene: string;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  calls: number;
}

export interface StatsTrends {
  days: number;
  items: StatsTrendItem[];
  token_by_scene: TokenScene[];
}

export interface OperationLog {
  id: number;
  action: string;
  repo_id: number | null;
  api_endpoint_id: number | null;
  detail: string | null;
  created_at: string | null;
}

export interface OperationLogList {
  total: number;
  page: number;
  page_size: number;
  items: OperationLog[];
}
