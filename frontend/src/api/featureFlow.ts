import client from './client';
import type {
  FeatureFlowAnalyzeRequest, FeatureFlowListItem, FeatureFlowResult,
} from '../types/featureFlow';

export const featureFlowApi = {
  /** 发起功能流程切片分析（LLM 叙事，超时放宽到 5 分钟） */
  analyze: (data: FeatureFlowAnalyzeRequest) =>
    client.post<FeatureFlowResult>('/feature-flow/analyze', data, { timeout: 300000 })
      .then((r) => r.data),

  /** 某仓库组合下的历史流程列表 */
  list: (repoIds: number[]) =>
    client.get<FeatureFlowListItem[]>('/feature-flow/list', {
      params: { repo_ids: repoIds.join(',') },
    }).then((r) => r.data),

  /** 单个流程完整内容 */
  get: (flowId: number) =>
    client.get<FeatureFlowResult>(`/feature-flow/${flowId}`).then((r) => r.data),

  /** 删除一条流程记录 */
  remove: (flowId: number) =>
    client.delete(`/feature-flow/${flowId}`).then((r) => r.data),
};
