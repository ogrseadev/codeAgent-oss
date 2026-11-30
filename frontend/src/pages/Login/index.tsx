import { errorDetail } from '../../api/client';
import { useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { Cpu, Loader2, Lock, User as UserIcon } from 'lucide-react';
import { useAuthStore } from '../../store';

export default function LoginPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const login = useAuthStore((s) => s.login);

  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!username.trim() || !password) return;
    setLoading(true);
    setError(null);
    try {
      await login(username.trim(), password);
      const redirect = searchParams.get('redirect');
      navigate(redirect && redirect.startsWith('/') ? redirect : '/', { replace: true });
    } catch (err) {
      setError(errorDetail(err, '登录失败，请检查用户名和密码'));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-cyber-bg px-4">
      <div className="w-full max-w-sm">
        {/* Logo */}
        <div className="flex flex-col items-center mb-8">
          <div className="w-14 h-14 rounded-2xl bg-cyber-primary/10 flex items-center justify-center mb-4">
            <Cpu className="w-7 h-7 text-cyber-primary" />
          </div>
          <h1 className="text-xl font-bold text-cyber-text">AI Code Reader</h1>
          <p className="text-sm text-cyber-dim mt-1">AI 代码解析与链路图生成平台</p>
        </div>

        {/* 登录表单 */}
        <form
          onSubmit={handleSubmit}
          className="bg-cyber-card border border-cyber-border rounded-2xl p-6 space-y-4"
        >
          <div>
            <label className="block text-sm text-cyber-muted mb-1.5">用户名</label>
            <div className="relative">
              <UserIcon className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-cyber-dim" />
              <input
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                autoFocus
                autoComplete="username"
                placeholder="请输入用户名"
                className="w-full bg-cyber-surface border border-cyber-border rounded-lg pl-10 pr-4 py-2.5
                           text-sm text-cyber-text placeholder-cyber-dim
                           focus:outline-none focus:border-cyber-primary/50"
              />
            </div>
          </div>

          <div>
            <label className="block text-sm text-cyber-muted mb-1.5">密码</label>
            <div className="relative">
              <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-cyber-dim" />
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password"
                placeholder="请输入密码"
                className="w-full bg-cyber-surface border border-cyber-border rounded-lg pl-10 pr-4 py-2.5
                           text-sm text-cyber-text placeholder-cyber-dim
                           focus:outline-none focus:border-cyber-primary/50"
              />
            </div>
          </div>

          {error && (
            <div className="bg-cyber-danger/10 border border-cyber-danger/30 rounded-lg px-3 py-2 text-sm text-cyber-danger">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={loading || !username.trim() || !password}
            className="w-full flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg
                       bg-cyber-primary text-cyber-bg text-sm font-medium
                       hover:bg-cyber-primary/90 transition-colors glow-primary
                       disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {loading && <Loader2 className="w-4 h-4 animate-spin" />}
            登 录
          </button>

          <p className="text-xs text-cyber-dim text-center">
            账号由系统管理员分配，如需开通请联系管理员
          </p>
        </form>
      </div>
    </div>
  );
}
