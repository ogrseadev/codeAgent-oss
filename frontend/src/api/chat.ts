import { getToken } from './client';

const WS_BASE = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
const WS_URL = `${WS_BASE}//${window.location.host}/api/chat/ws`;

export interface WSMessage {
  type: 'chunk' | 'done' | 'error' | 'source';
  content?: string;
  conversation_id?: number;
  /** 答案来源：history=复用历史问答（未调用 LLM）；llm=模型生成 */
  source?: 'history' | 'llm';
  /** history 命中时的相似度（0~1） */
  score?: number;
}

export function createChatConnection(
  onMessage: (msg: WSMessage) => void,
  onError?: (error: Event) => void
): WebSocket {
  // WebSocket 无法自定义 Header，通过 query 参数传递 token
  const token = getToken();
  const url = token ? `${WS_URL}?token=${encodeURIComponent(token)}` : WS_URL;
  const ws = new WebSocket(url);

  ws.onmessage = (event) => {
    const data = JSON.parse(event.data);
    onMessage(data);
  };

  ws.onerror = (event) => {
    console.error('WebSocket error:', event);
    onError?.(event);
  };

  return ws;
}

export function sendChatMessage(
  ws: WebSocket,
  question: string,
  apiEndpointId: number,
  history: { role: string; content: string }[] = [],
  conversationId?: number | null,
) {
  ws.send(
    JSON.stringify({
      question,
      api_endpoint_id: apiEndpointId,
      history,
      conversation_id: conversationId ?? null,
    })
  );
}
