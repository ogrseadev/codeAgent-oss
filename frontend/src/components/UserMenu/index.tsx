import { errorDetail } from '../../api/client';
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ChevronUp, KeyRound, LogOut, ShieldCheck, UserCircle2 } from 'lucide-react';
import { useAuthStore } from '../../store';
import { authApi } from '../../api';

/** 用户菜单：用户信息 / 后台管理（管理员） / 修改密码 / 退出登录。
 * placement: 'top' 菜单向上弹（侧边栏底部），'bottom' 向下弹（顶部导航栏） */
export default function UserMenu({ placement = 'top' }: { placement?: 'top' | 'bottom' }) {
  const navigate = useNavigate();
  const { user, logout } = useAuthStore();
  const [open, setOpen] = useState(false);
  const [showPwdModal, setShowPwdModal] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, []);

  if (!user) return null;

  const handleLogout = () => {
    logout();
    navigate('/login', { replace: true });
  };

  return (
    <>
      <div ref={menuRef} className="relative">
        <button
          onClick={() => setOpen(!open)}
          className="w-full flex items-center gap-2 px-2 py-2 rounded-lg text-xs
                     text-cyber-muted hover:text-cyber-text hover:bg-cyber-surface transition-colors"
        >
          <UserCircle2 className="w-4 h-4 text-cyber-primary shrink-0" />
          <span className="truncate flex-1 text-left">{user.display_name}</span>
          {user.is_admin && <ShieldCheck className="w-3.5 h-3.5 text-cyber-accent shrink-0" />}
          <ChevronUp
            className={`w-3.5 h-3.5 text-cyber-dim shrink-0 transition-transform ${
              placement === 'bottom' ? (open ? 'rotate-180' : '') : open ? '' : 'rotate-180'
            }`}
          />
        </button>

        {open && (
          <div
            className={`absolute left-0 right-0 bg-cyber-card border border-cyber-border rounded-lg shadow-lg py-1 z-50 ${
              placement === 'bottom' ? 'top-full mt-1' : 'bottom-full mb-1'
            }`}
          >
            <div className="px-3 py-1.5 border-b border-cyber-border">
              <p className="text-xs font-medium text-cyber-text truncate">{user.display_name}</p>
              <p className="text-[10px] text-cyber-dim truncate">@{user.username}</p>
            </div>
            {user.is_admin && (
              <button
                onClick={() => {
                  setOpen(false);
                  navigate('/admin');
                }}
                className="w-full flex items-center gap-2 px-3 py-2 text-xs text-cyber-muted
                           hover:text-cyber-text hover:bg-cyber-surface transition-colors"
              >
                <ShieldCheck className="w-3.5 h-3.5" />
                后台管理
              </button>
            )}
            <button
              onClick={() => {
                setOpen(false);
                setShowPwdModal(true);
              }}
              className="w-full flex items-center gap-2 px-3 py-2 text-xs text-cyber-muted
                         hover:text-cyber-text hover:bg-cyber-surface transition-colors"
            >
              <KeyRound className="w-3.5 h-3.5" />
              修改密码
            </button>
            <button
              onClick={handleLogout}
              className="w-full flex items-center gap-2 px-3 py-2 text-xs text-cyber-muted
                         hover:text-cyber-danger hover:bg-cyber-surface transition-colors"
            >
              <LogOut className="w-3.5 h-3.5" />
              退出登录
            </button>
          </div>
        )}
      </div>

      {showPwdModal && (
        <ChangePasswordModal onClose={() => setShowPwdModal(false)} />
      )}
    </>
  );
}

function ChangePasswordModal({ onClose }: { onClose: () => void }) {
  const [oldPassword, setOldPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (newPassword.length < 6) {
      setError('新密码长度不能少于 6 位');
      return;
    }
    if (newPassword !== confirm) {
      setError('两次输入的新密码不一致');
      return;
    }
    setLoading(true);
    setError(null);
    try {
      await authApi.changePassword(oldPassword, newPassword);
      onClose();
    } catch (err) {
      setError(errorDetail(err, '修改失败，请重试'));
    } finally {
      setLoading(false);
    }
  };

  const inputCls =
    'w-full bg-cyber-surface border border-cyber-border rounded-lg px-4 py-2.5 text-sm text-cyber-text placeholder-cyber-dim focus:outline-none focus:border-cyber-primary/50';

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="w-full max-w-md bg-cyber-card border border-cyber-border rounded-2xl p-6">
        <h2 className="text-lg font-semibold text-cyber-text mb-4">修改密码</h2>
        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-sm text-cyber-muted mb-1.5">原密码</label>
            <input
              type="password"
              value={oldPassword}
              onChange={(e) => setOldPassword(e.target.value)}
              autoFocus
              className={inputCls}
            />
          </div>
          <div>
            <label className="block text-sm text-cyber-muted mb-1.5">新密码</label>
            <input
              type="password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder="至少 6 位"
              className={inputCls}
            />
          </div>
          <div>
            <label className="block text-sm text-cyber-muted mb-1.5">确认新密码</label>
            <input
              type="password"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              className={inputCls}
            />
          </div>
          {error && (
            <div className="bg-cyber-danger/10 border border-cyber-danger/30 rounded-lg px-3 py-2 text-sm text-cyber-danger">
              {error}
            </div>
          )}
          <div className="flex gap-3 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="flex-1 px-4 py-2.5 rounded-lg bg-cyber-surface text-cyber-muted text-sm hover:text-cyber-text transition-colors"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={loading || !oldPassword || !newPassword}
              className="flex-1 px-4 py-2.5 rounded-lg bg-cyber-primary text-cyber-bg text-sm font-medium
                         hover:bg-cyber-primary/90 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {loading ? '提交中...' : '确认修改'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
