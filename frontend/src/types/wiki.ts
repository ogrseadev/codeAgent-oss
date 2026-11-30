export interface WikiDocument {
  id: number;
  repo_id: number;
  api_endpoint_id: number;
  content: string;
  version: number;
}

export interface WikiGenerateRequest {
  api_endpoint_id: number;
}
