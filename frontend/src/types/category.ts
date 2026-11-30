export interface CategoryNode {
  id: number;
  name: string;
  description: string | null;
  type: 'folder' | 'repo';
  parent_id: number | null;
  level: number;
  sort_order: number;
  git_url: string | null;
  branch: string | null;
  repo_id: number | null;
  api_endpoint_id: number | null;
  created_at: string | null;
  updated_at: string | null;
  children?: CategoryNode[];
}

export interface CategoryNodeCreate {
  name: string;
  description?: string | null;
  type?: 'folder' | 'repo';
  parent_id?: number | null;
  git_url?: string | null;
  branch?: string | null;
  repo_id?: number | null;
  api_endpoint_id?: number | null;
  sort_order?: number;
}

export interface CategoryNodeUpdate {
  name?: string;
  description?: string | null;
  git_url?: string | null;
  branch?: string | null;
  repo_id?: number | null;
  api_endpoint_id?: number | null;
  sort_order?: number;
}
