import client from './client';
import type { User } from '../types';

export const authApi = {
  login: (username: string, password: string) =>
    client
      .post<{ access_token: string; user: User }>('/auth/login', { username, password })
      .then((r) => r.data),

  me: () => client.get<User>('/auth/me').then((r) => r.data),

  changePassword: (old_password: string, new_password: string) =>
    client.post('/auth/change-password', { old_password, new_password }).then((r) => r.data),
};
