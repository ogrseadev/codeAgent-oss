import { create } from 'zustand';
import type { ChainGraph } from '../types';
import { chainApi } from '../api';

interface ChainState {
  graph: ChainGraph | null;
  selectedNodeId: string | null;
  loading: boolean;
  error: string | null;

  expandGraph: () => Promise<boolean>;
  expanding: boolean;
  loadGraph: (entryId: number, symbolRepoId?: number) => Promise<void>;
  selectNode: (nodeId: string | null) => void;
  clearGraph: () => void;
}

let requestVersion = 0;
let fetchGraph: (depth: number) => Promise<ChainGraph>;
let loadedDepth = 2;

export const useChainStore = create<ChainState>((set, get) => ({
  graph: null,
  expanding: false,
  selectedNodeId: null,
  loading: false,
  error: null,

  loadGraph: async (entryId, symbolRepoId) => {
    const version = ++requestVersion;
    fetchGraph = symbolRepoId === undefined
      ? depth => chainApi.getChainGraph(entryId, depth)
      : depth => chainApi.symbolGraph(symbolRepoId, entryId, depth);
    loadedDepth = 2;
    set({ graph: null, expanding: false, loading: true, selectedNodeId: null, error: null });
    try {
      const graph = await fetchGraph(loadedDepth);
      if (version !== requestVersion) return;
      set({ graph, loading: false });
    } catch (err) {
      if (version !== requestVersion) return;
      // 请求失败时必须重置 loading，否则界面永远卡在加载态，后续选任何接口都不渲染
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      set({ graph: null, loading: false, error: detail || '链路图加载失败' });
    }
  },

  expandGraph: async () => {
    if (!get().graph?.has_deeper || get().expanding || loadedDepth >= 256) return false;
    const version = requestVersion;
    set({ expanding: true, error: null });
    try {
      const graph = await fetchGraph(loadedDepth + 1);
      if (version !== requestVersion) return false;
      loadedDepth++;
      set({ graph, expanding: false });
      return true;
    } catch {
      if (version === requestVersion) set({ expanding: false, error: '加载下一层失败，可重试' });
      return false;
    }
  },

  selectNode: (nodeId) => set({ selectedNodeId: nodeId }),

  clearGraph: () => {
    requestVersion++;
    set({ graph: null, expanding: false, selectedNodeId: null, loading: false, error: null });
  },
}));
