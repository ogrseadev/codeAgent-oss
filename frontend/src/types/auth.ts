export interface User {
  id: number;
  username: string;
  display_name: string;
  email: string | null;
  dept_id: number | null;
  is_admin: boolean;
  is_active: boolean;
  created_at: string | null;
}

export interface UserBrief {
  id: number;
  username: string;
  display_name: string;
  dept_id: number | null;
}

export interface Organization {
  id: number;
  name: string;
  code: string | null;
  created_at: string | null;
}

export interface Department {
  id: number;
  org_id: number;
  parent_id: number | null;
  name: string;
  children?: Department[];
}

export interface RoleGroup {
  id: number;
  name: string;
  description: string | null;
  member_count: number;
  created_at: string | null;
}

export type ShareTargetType = 'org' | 'dept' | 'role' | 'user';

export type PermLevel = 'viewer' | 'editor' | 'manager';

export interface ShareItem {
  target_type: ShareTargetType;
  target_id: number;
  perm_level: PermLevel;
}

export interface ShareRecord extends ShareItem {
  target_name: string | null;
}
