import client from './client';
import type { Repo, RepoCreate, ShareItem, ShareRecord, PermLevel } from '../types';

export const repoApi = {
  list: () => client.get<Repo[]>('/repos').then((r) => r.data),

  get: (id: number) => client.get<Repo>(`/repos/${id}`).then((r) => r.data),

  create: (data: RepoCreate) => client.post<Repo>('/repos', data).then((r) => r.data),

  delete: (id: number) => client.delete(`/repos/${id}`),

  triggerParse: (id: number) => client.post(`/repos/${id}/parse`).then((r) => r.data),

  getStatus: (id: number) => client.get<Repo>(`/repos/${id}/status`).then((r) => r.data),

  claim: (id: number) => client.patch<Repo>(`/repos/${id}/claim`).then((r) => r.data),

  myPerm: (id: number) =>
    client.get<{ perm_level: PermLevel | null }>(`/repos/${id}/my-perm`).then((r) => r.data),

  getShares: (id: number) =>
    client.get<ShareRecord[]>(`/repos/${id}/shares`).then((r) => r.data),

  putShares: (id: number, items: ShareItem[]) =>
    client.put(`/repos/${id}/shares`, items).then((r) => r.data),
};
