import client from './client';
import type { WikiDocument, WikiGenerateRequest } from '../types';

export const wikiApi = {
  // LLM 生成文档耗时可能超过 2 分钟，单独放宽超时
  generate: (data: WikiGenerateRequest) =>
    client.post<WikiDocument>('/wiki/generate', data, { timeout: 300000 }).then((r) => r.data),

  get: (endpointId: number) =>
    client.get<WikiDocument>(`/wiki/endpoints/${endpointId}`).then((r) => r.data),
};
