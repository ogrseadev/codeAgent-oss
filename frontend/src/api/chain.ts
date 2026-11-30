import client from './client';
import type { ChainGraph, ApiEndpoint } from '../types';

export interface CallPage {
  total: number;
  analysis_id: string | null;
  caller_file: string;
  boundaries: {transport: string; channel: string; line: number; evidence: string;
    targets: {id: number; repo_id: number; name: string; file_path: string; line: number;
      evidence: string; analysis_id: string | null; repo_name: string}[]}[];
  items: { id: number; symbol_id: number; name: string; parent_name: string | null;
    file_path: string; start_line: number; call_site_line: number | null; condition: string | null;
    code_snippet: string | null; call_type: string }[];
}

export const chainApi = {
  searchSymbols: (repoId: number, search: string, signal: AbortSignal) =>
    client.get<{id: number; display_name: string; file_path: string; start_line: number}[]>(
      `/chains/repos/${repoId}/symbols`, { params: { search, kind: 'function,method' }, signal },
    ).then(r => r.data),

  symbolGraph: (repoId: number, symbolId: number, depth: number) =>
    client.get<ChainGraph>(`/chains/repos/${repoId}/symbols/${symbolId}/graph`, {
      params: { max_depth: depth },
    }).then(r => r.data),

  listEndpoints: (repoId: number, search?: string) =>
    client.get<ApiEndpoint[]>(`/chains/repos/${repoId}/endpoints`, {
      params: search ? { search } : undefined,
    }).then((r) => r.data),

  directCalls: (repoId: number, symbolId: number, search: string, offset: number, analysisId?: string | null) =>
    client.get<CallPage>(`/chains/repos/${repoId}/symbols/${symbolId}/calls`, {
      params: { search, offset, analysis_id: analysisId },
    }).then(r => r.data),

  setCore: (repoId: number, endpointId: number, module: string) =>
    client.put(`/chains/repos/${repoId}/endpoints/${endpointId}/core`, { module }),

  getChainGraph: (endpointId: number, depth?: number) =>
    client.get<ChainGraph>(`/chains/endpoints/${endpointId}/graph`, { params: { depth } }).then((r) => r.data),
};
