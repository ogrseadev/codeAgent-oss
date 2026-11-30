import { create } from 'zustand';
import type { ChatMessage, Conversation } from '../types';
import { createChatConnection, sendChatMessage } from '../api/chat';
import { conversationApi } from '../api/conversation';

/** 会话列表查询条件：不传表示全量；repo_id 用于「同仓库全部接口」的会话 */
export interface ConversationQuery {
  api_endpoint_id?: number;
  repo_id?: number;
}

interface ChatState {
  messages: ChatMessage[];
  ws: WebSocket | null;
  streaming: boolean;
  currentStreamContent: string;
  conversationId: number | null;
  conversations: Conversation[];
  /** 当前会话列表的查询条件，供新增/删除后按同一范围刷新 */
  conversationQuery: ConversationQuery | null;
  /** 当前这一轮答案的来源：history=命中历史问答复用，null=LLM 生成 */
  currentSource: 'history' | 'llm' | null;

  connect: () => void;
  disconnect: () => void;
  sendMessage: (question: string, apiEndpointId: number) => void;
  clearMessages: () => void;
  setConversationId: (id: number | null) => void;
  loadConversations: (query?: ConversationQuery) => Promise<void>;
  refreshConversations: () => Promise<void>;
  createConversation: (apiEndpointId?: number, repoId?: number) => Promise<void>;
  loadConversationHistory: (id: number) => Promise<void>;
  deleteConversation: (id: number) => Promise<void>;
  feedbackMessage: (messageId: number, feedback: 'positive' | 'negative') => Promise<void>;
}

let messageCounter = 0;

export const useChatStore = create<ChatState>((set, get) => ({
  messages: [],
  ws: null,
  streaming: false,
  currentStreamContent: '',
  conversationId: null,
  conversations: [],
  conversationQuery: null,
  currentSource: null,

  connect: () => {
    const existingWs = get().ws;
    if (existingWs && existingWs.readyState === WebSocket.OPEN) return;

    const ws = createChatConnection(
      (msg) => {
        if (msg.type === 'chunk' && msg.content) {
          set((state) => ({
            currentStreamContent: state.currentStreamContent + msg.content,
            streaming: true,
          }));
        } else if (msg.type === 'source') {
          // 后端在流式输出前告知本轮答案来源（历史复用 / LLM 生成）
          set({ currentSource: msg.source ?? null });
        } else if (msg.type === 'done') {
          const content = get().currentStreamContent;
          const source = msg.source ?? get().currentSource ?? undefined;
          const assistantMsg: ChatMessage = {
            id: `msg-${++messageCounter}`,
            role: 'assistant',
            content,
            timestamp: Date.now(),
            source,
          };
          set((state) => ({
            messages: [...state.messages, assistantMsg],
            currentStreamContent: '',
            streaming: false,
            currentSource: null,
          }));

          // 如果后端返回了 conversation_id（首次创建），更新本地状态
          if (msg.conversation_id && !get().conversationId) {
            set({ conversationId: msg.conversation_id });
            get().refreshConversations();
          }
        } else if (msg.type === 'error') {
          set({ streaming: false, currentStreamContent: '', currentSource: null });
        }
      },
      () => {
        set({ ws: null });
      }
    );

    ws.onopen = () => {
      set({ ws });
    };

    ws.onclose = () => {
      set({ ws: null });
    };
  },

  disconnect: () => {
    const ws = get().ws;
    if (ws) {
      ws.close();
      set({ ws: null });
    }
  },

  sendMessage: (question, apiEndpointId) => {
    const ws = get().ws;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      get().connect();
      setTimeout(() => get().sendMessage(question, apiEndpointId), 500);
      return;
    }

    const userMsg: ChatMessage = {
      id: `msg-${++messageCounter}`,
      role: 'user',
      content: question,
      timestamp: Date.now(),
    };

    // 不再手动发 history — LangChain 在服务端管理历史记忆
    set((state) => ({
      messages: [...state.messages, userMsg],
      currentStreamContent: '',
      streaming: true,
      currentSource: null,
    }));

    sendChatMessage(ws, question, apiEndpointId, [], get().conversationId);
  },

  clearMessages: () => set({ messages: [], currentStreamContent: '', streaming: false, conversationId: null }),

  setConversationId: (id) => set({ conversationId: id }),

  loadConversations: async (query?: ConversationQuery) => {
    try {
      const conversations = await conversationApi.list(query);
      set({ conversations, conversationQuery: query ?? null });
    } catch {
      // 静默处理
    }
  },

  refreshConversations: async () => {
    await get().loadConversations(get().conversationQuery ?? undefined);
  },

  createConversation: async (apiEndpointId?: number, repoId?: number) => {
    const conv = await conversationApi.create({
      api_endpoint_id: apiEndpointId,
      repo_id: repoId,
    });
    set({ conversationId: conv.id, messages: [], currentStreamContent: '', streaming: false });
    await get().refreshConversations();
  },

  loadConversationHistory: async (id: number) => {
    const detail = await conversationApi.get(id);
    const loadedMessages: ChatMessage[] = detail.messages.map((m, idx) => ({
      id: `msg-load-${id}-${idx}`,
      role: m.role as 'user' | 'assistant',
      content: m.content,
      timestamp: new Date(m.created_at || Date.now()).getTime(),
      feedback: m.feedback as 'positive' | 'negative' | null | undefined,
      dbId: m.id,
    }));
    set({ conversationId: id, messages: loadedMessages, currentStreamContent: '', streaming: false });
  },

  deleteConversation: async (id: number) => {
    await conversationApi.delete(id);
    if (get().conversationId === id) {
      set({ conversationId: null, messages: [], currentStreamContent: '', streaming: false });
    }
    await get().refreshConversations();
  },

  feedbackMessage: async (messageId: number, feedback: 'positive' | 'negative') => {
    await conversationApi.feedback({ message_id: messageId, feedback });
    set((state) => ({
      messages: state.messages.map((m) =>
        m.dbId === messageId ? { ...m, feedback } : m
      ),
    }));
  },
}));
