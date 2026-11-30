import { create } from 'zustand';
import type { Repo, ApiEndpoint } from '../types';
import { repoApi, chainApi } from '../api';

interface RepoState {
  repos: Repo[];
  currentRepo: Repo | null;
  endpoints: ApiEndpoint[];
  loading: boolean;
  error: string | null;

  fetchRepos: () => Promise<void>;
  selectRepo: (repo: Repo) => void;
  createRepo: (gitUrl: string, branch?: string, auth?: {
    auth_type?: 'none' | 'token';
    auth_username?: string;
    auth_token?: string;
  }) => Promise<Repo>;
  deleteRepo: (id: number) => Promise<void>;
  triggerParse: (id: number) => Promise<void>;
  pollStatus: (id: number) => Promise<void>;
  fetchEndpoints: (repoId: number) => Promise<void>;
}

export const useRepoStore = create<RepoState>((set, get) => ({
  repos: [],
  currentRepo: null,
  endpoints: [],
  loading: false,
  error: null,

  fetchRepos: async () => {
    set({ loading: true });
    const repos = await repoApi.list();
    set({ repos, loading: false });
  },

  selectRepo: (repo) => set({ currentRepo: repo }),

  createRepo: async (gitUrl, branch = 'main', auth) => {
    set({ loading: true, error: null });
    const repo = await repoApi.create({ git_url: gitUrl, branch, ...auth });
    set((state) => ({ repos: [repo, ...state.repos], loading: false }));
    return repo;
  },

  deleteRepo: async (id) => {
    await repoApi.delete(id);
    set((state) => ({
      repos: state.repos.filter((r) => r.id !== id),
      currentRepo: state.currentRepo?.id === id ? null : state.currentRepo,
    }));
  },

  triggerParse: async (id) => {
    await repoApi.triggerParse(id);
    // 等待轮询直到解析完成（completed/failed）
    await get().pollStatus(id);
  },

  pollStatus: async (id) => {
    return new Promise<void>((resolve) => {
      const poll = async () => {
        try {
          const repo = await repoApi.getStatus(id);
          set((state) => ({
            repos: state.repos.map((r) => (r.id === id ? repo : r)),
            currentRepo: state.currentRepo?.id === id ? repo : state.currentRepo,
          }));

          if (repo.status === 'parsing' || repo.status === 'cloning') {
            setTimeout(poll, 2000);
          } else {
            // 解析完成（completed/failed/pending 等），结束轮询
            resolve();
          }
        } catch {
          // 轮询出错也结束
          resolve();
        }
      };
      poll();
    });
  },

  fetchEndpoints: async (repoId) => {
    const endpoints = await chainApi.listEndpoints(repoId);
    set({ endpoints });
  },
}));
