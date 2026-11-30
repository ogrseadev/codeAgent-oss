import client from './client';
import type { CategoryNode, CategoryNodeCreate, CategoryNodeUpdate } from '../types';

export const categoryApi = {
  list: () => client.get<CategoryNode[]>('/categories').then((r) => r.data),

  get: (id: number) => client.get<CategoryNode>(`/categories/${id}`).then((r) => r.data),

  create: (data: CategoryNodeCreate) => client.post<CategoryNode>('/categories', data).then((r) => r.data),

  update: (id: number, data: CategoryNodeUpdate) => client.put<CategoryNode>(`/categories/${id}`, data).then((r) => r.data),

  delete: (id: number) => client.delete(`/categories/${id}`),

  move: (id: number, newParentId: number | null) =>
    client.put<CategoryNode>(`/categories/${id}/move`, null, { params: { new_parent_id: newParentId } }).then((r) => r.data),

  listBranches: (url: string) =>
    client.get<string[]>('/categories/branches', { params: { url } }).then((r) => r.data),
};
