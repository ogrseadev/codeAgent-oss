export interface Repo {
  id: number;
  name: string;
  git_url: string;
  branch: string;
  local_path: string | null;
  language: string | null;
  status: 'pending' | 'cloning' | 'parsing' | 'completed' | 'failed';
  progress: number;
  api_count: number;
  analysis_commit?: string | null;
  analysis_engines?: string | null;
  analysis_id?: string | null;
  error_message: string | null;
  /** 认证方式: none 公开仓库 / token 私有仓库（SSH 地址走本机密钥，无需配置） */
  auth_type?: 'none' | 'token';
  created_by: number | null;
  /** 当前用户对该项目的权限级别 viewer/editor/manager，null 为无 */
  my_perm: 'viewer' | 'editor' | 'manager' | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface RepoCreate {
  git_url: string;
  branch?: string;
  name?: string;
  auth_type?: 'none' | 'token';
  auth_username?: string;
  auth_token?: string;
}

export interface ApiEndpoint {
  core_module?: string | null;
  id: number;
  repo_id: number;
  symbol_id: number;
  http_method: string | null;
  route_path: string | null;
  description: string | null;
  framework?: string | null;
  bean_name?: string | null;
  class_name?: string | null;
}
