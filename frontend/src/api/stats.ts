import client from './client';
import type { StatsOverview, StatsTrends, OperationLogList } from '../types/stats';

export const statsApi = {
  getOverview: () => client.get<StatsOverview>('/stats/overview').then((r) => r.data),

  getTrends: (days: number = 7) =>
    client.get<StatsTrends>('/stats/trends', { params: { days } }).then((r) => r.data),

  getOperations: (page: number = 1, pageSize: number = 20, action?: string) =>
    client
      .get<OperationLogList>('/stats/operations', { params: { page, page_size: pageSize, action: action || undefined } })
      .then((r) => r.data),
};
