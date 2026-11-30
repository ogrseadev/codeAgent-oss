import { create } from 'zustand';
import type { User } from '../types';
import { authApi } from '../api';
import { clearToken, getToken, setToken } from '../api/client';

interface AuthState {
  user: User | null;
  initialized: boolean; // 是否已完成首次 /me 校验
  login: (username: string, password: string) => Promise<void>;
  logout: () => void;
  init: () => Promise<void>;
  setUser: (user: User | null) => void;
}

export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  initialized: false,

  login: async (username, password) => {
    const { access_token, user } = await authApi.login(username, password);
    setToken(access_token);
    set({ user, initialized: true });
  },

  logout: () => {
    clearToken();
    set({ user: null, initialized: true });
  },

  init: async () => {
    if (!getToken()) {
      set({ user: null, initialized: true });
      return;
    }
    try {
      const user = await authApi.me();
      set({ user, initialized: true });
    } catch {
      // 401 已由拦截器处理 token 清理
      set({ user: null, initialized: true });
    }
  },

  setUser: (user) => set({ user }),
}));
