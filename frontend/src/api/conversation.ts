import client from './client';
import type { Conversation, ConversationCreate, ConversationDetail, ChatMessageFeedback, ChatMessageRecord } from '../types';

export const conversationApi = {
  list: async (params?: { api_endpoint_id?: number; repo_id?: number }): Promise<Conversation[]> => {
    const res = await client.get('/conversations', { params });
    return res.data;
  },

  create: async (data: ConversationCreate): Promise<Conversation> => {
    const res = await client.post('/conversations', data);
    return res.data;
  },

  get: async (id: number): Promise<ConversationDetail> => {
    const res = await client.get(`/conversations/${id}`);
    return res.data;
  },

  delete: async (id: number): Promise<void> => {
    await client.delete(`/conversations/${id}`);
  },

  feedback: async (data: ChatMessageFeedback): Promise<ChatMessageRecord> => {
    const res = await client.post('/conversations/feedback', data);
    return res.data;
  },
};
