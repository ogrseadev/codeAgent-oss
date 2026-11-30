export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  timestamp: number;
  feedback?: 'positive' | 'negative' | null;
  dbId?: number; // 后端数据库消息 ID，用于反馈
  /** 答案来源：history=命中历史问答直接复用，llm=模型生成 */
  source?: 'history' | 'llm';
}

export interface ChatRequest {
  question: string;
  api_endpoint_id: number;
  history: { role: string; content: string }[];
  conversation_id?: number | null;
}

export interface Conversation {
  id: number;
  title: string | null;
  api_endpoint_id: number | null;
  repo_id: number | null;
  is_active: boolean;
  summary: string | null;
  created_at: string | null;
  updated_at: string | null;
  /** 所属接口可读标识（如 "GET /api/foo"），用于区分不同接口下的会话 */
  api_endpoint_label?: string | null;
}

export interface ConversationCreate {
  api_endpoint_id?: number | null;
  repo_id?: number | null;
  title?: string | null;
}

export interface ChatMessageRecord {
  id: number;
  conversation_id: number;
  role: string;
  content: string;
  feedback: string | null;
  created_at: string | null;
}

export interface ConversationDetail extends Conversation {
  messages: ChatMessageRecord[];
}

export interface ChatMessageFeedback {
  message_id: number;
  feedback: 'positive' | 'negative';
}
