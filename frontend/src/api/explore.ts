import { getToken } from './client';

const WS_BASE = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
const WS_URL = `${WS_BASE}//${window.location.host}/api/explore/ws`;

export interface ExploreStep {
  tool: string;
  args: Record<string, unknown>;
  summary: string;
}

export interface ExploreWSMessage {
  type: 'step' | 'chunk' | 'done' | 'error';
  content?: string;
  /** type=step 时的工具调用信息 */
  tool?: string;
  args?: Record<string, unknown>;
  summary?: string;
}

export function createExploreConnection(
  onMessage: (msg: ExploreWSMessage) => void,
  onError?: (error: Event) => void,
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
    console.error('Explore WebSocket error:', event);
    onError?.(event);
  };

  return ws;
}

export function sendExploreMessage(
  ws: WebSocket,
  question: string,
  repoIds: number[],
) {
  ws.send(JSON.stringify({ question, repo_ids: repoIds }));
}
