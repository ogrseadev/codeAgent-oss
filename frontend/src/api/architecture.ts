import client from './client';
import type {
  AnalyzeResponse,
  ArchGraph,
  ArchitectureAnalyzeRequest,
  RepoProgress,
} from '../types';

export const architectureApi = {
  /** 发起架构分析：未解析仓库会返回 202 + pending_repos（已自动触发解析）；
   *  LLM 摘要与全量聚合耗时较长，单独放宽超时（对齐 wiki.ts 先例） */
  analyze: (data: ArchitectureAnalyzeRequest) =>
    client
      .post<AnalyzeResponse>('/architecture/analyze', data, { timeout: 300000 })
      .then((r) => r.data),

  /** 查询已生成的最新分析结果 */
  get: (repoIds: number[]) =>
    client
      .get<{ architecture: ArchGraph; dataflow: ArchGraph }>('/architecture', {
        params: { repo_ids: repoIds.join(',') },
      })
      .then((r) => r.data),

  /** 查询各仓库解析状态与进度（供轮询） */
  getProgress: (repoIds: number[]) =>
    client
      .get<RepoProgress[]>('/architecture/progress', {
        params: { repo_ids: repoIds.join(',') },
      })
      .then((r) => r.data),
};
