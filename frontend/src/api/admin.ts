import client from './client';
import type { User, UserBrief, Organization, Department, RoleGroup } from '../types';

/** 管理后台接口（仅管理员） */
export const adminApi = {
  // 用户
  listUsers: () => client.get<User[]>('/admin/users').then((r) => r.data),
  createUser: (data: {
    username: string;
    password: string;
    display_name: string;
    email?: string | null;
    dept_id?: number | null;
    is_admin?: boolean;
  }) => client.post<User>('/admin/users', data).then((r) => r.data),
  updateUser: (
    id: number,
    data: Partial<{
      display_name: string;
      email: string | null;
      dept_id: number | null;
      is_admin: boolean;
      is_active: boolean;
      password: string;
    }>
  ) => client.patch<User>(`/admin/users/${id}`, data).then((r) => r.data),
  deleteUser: (id: number) => client.delete(`/admin/users/${id}`),

  // 组织
  listOrgs: () => client.get<Organization[]>('/admin/organizations').then((r) => r.data),
  createOrg: (data: { name: string; code?: string | null }) =>
    client.post<Organization>('/admin/organizations', data).then((r) => r.data),
  updateOrg: (id: number, data: { name?: string; code?: string | null }) =>
    client.patch<Organization>(`/admin/organizations/${id}`, data).then((r) => r.data),
  deleteOrg: (id: number) => client.delete(`/admin/organizations/${id}`),

  // 部门
  listDeptTree: (orgId: number) =>
    client.get<Department[]>(`/admin/organizations/${orgId}/departments`).then((r) => r.data),
  createDept: (data: { org_id: number; parent_id?: number | null; name: string }) =>
    client.post<Department>('/admin/departments', data).then((r) => r.data),
  updateDept: (id: number, data: { name?: string; parent_id?: number | null }) =>
    client.patch<Department>(`/admin/departments/${id}`, data).then((r) => r.data),
  deleteDept: (id: number) => client.delete(`/admin/departments/${id}`),

  // 用户组
  listRoles: () => client.get<RoleGroup[]>('/admin/roles').then((r) => r.data),
  createRole: (data: { name: string; description?: string | null }) =>
    client.post<RoleGroup>('/admin/roles', data).then((r) => r.data),
  updateRole: (id: number, data: { name?: string; description?: string | null }) =>
    client.patch<RoleGroup>(`/admin/roles/${id}`, data).then((r) => r.data),
  deleteRole: (id: number) => client.delete(`/admin/roles/${id}`),
  getRoleMembers: (id: number) =>
    client.get<{ user_ids: number[] }>(`/admin/roles/${id}/members`).then((r) => r.data),
  setRoleMembers: (id: number, userIds: number[]) =>
    client.put(`/admin/roles/${id}/members`, { user_ids: userIds }).then((r) => r.data),
};

/** 分享目标只读接口（登录即可） */
export const orgApi = {
  listOrgs: () => client.get<Organization[]>('/orgs').then((r) => r.data),
  listDepartments: () => client.get<Department[]>('/departments').then((r) => r.data),
  listRoles: () => client.get<RoleGroup[]>('/roles').then((r) => r.data),
  listUsers: () => client.get<UserBrief[]>('/users').then((r) => r.data),
};
