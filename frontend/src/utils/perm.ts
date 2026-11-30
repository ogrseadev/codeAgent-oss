import type { PermLevel } from '../types';

const RANK: Record<string, number> = { viewer: 0, editor: 1, manager: 2 };

export type PermAction = 'view' | 'edit' | 'share' | 'delete';

const ACTION_MIN: Record<PermAction, number> = {
  view: 0,
  edit: 1,
  share: 2,
  delete: 2,
};

/** 判断权限级别是否满足操作要求 */
export function hasPerm(level: PermLevel | string | null | undefined, action: PermAction): boolean {
  if (!level) return false;
  return (RANK[level] ?? -1) >= ACTION_MIN[action];
}

export const PERM_LABEL: Record<string, string> = {
  viewer: '查看者',
  editor: '编辑者',
  manager: '管理者',
};
