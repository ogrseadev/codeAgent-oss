import { errorDetail } from '../../api/client';
import { useEffect, useMemo, useState } from 'react';
import { Plus, ShieldCheck, ShieldOff, Trash2, KeyRound, Loader2, Search } from 'lucide-react';
import { adminApi } from '../../api';
import { useAuthStore } from '../../store';
import type { User, Organization, Department } from '../../types';

interface DeptOption {
  id: number;
  label: string;
}

export default function UsersTab() {
  const me = useAuthStore((s) => s.user);
  const [users, setUsers] = useState<User[]>([]);
  const [orgs, setOrgs] = useState<Organization[]>([]);
  const [depts, setDepts] = useState<Department[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [showModal, setShowModal] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    try {
      const [us, os] = await Promise.all([adminApi.listUsers(), adminApi.listOrgs()]);
      setUsers(us);
      setOrgs(os);
      // 部门树拍平成选项
      const flat: Department[] = [];
      const walk = (nodes: Department[]) => {
        for (const n of nodes) {
          flat.push(n);
          if (n.children) walk(n.children);
        }
      };
      for (const org of os) {
        const tree = await adminApi.listDeptTree(org.id);
        walk(tree);
      }
      setDepts(flat);
    } catch (e) {
      setError(errorDetail(e, '加载失败'));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const deptOptions: DeptOption[] = useMemo(() => {
    const nameById = new Map<number, string>();
    const orgById = new Map(orgs.map((o) => [o.id, o.name]));
    const depthById = new Map<number, number>();
    for (const d of depts) {
      const depth = d.parent_id ? (depthById.get(d.parent_id) ?? 0) + 1 : 0;
      depthById.set(d.id, depth);
      nameById.set(d.id, `${'　'.repeat(depth)}${d.name}`);
    }
    return depts.map((d) => ({
      id: d.id,
      label: `${orgById.get(d.org_id) || ''} / ${nameById.get(d.id) || d.name}`,
    }));
  }, [depts, orgs]);

  const deptName = (id: number | null) =>
    id ? deptOptions.find((d) => d.id === id)?.label || `#${id}` : '-';

  const filtered = users.filter(
    (u) =>
      u.username.toLowerCase().includes(search.toLowerCase()) ||
      u.display_name.toLowerCase().includes(search.toLowerCase())
  );

  const handleToggleActive = async (u: User) => {
    try {
      await adminApi.updateUser(u.id, { is_active: !u.is_active });
      await load();
    } catch (e) {
      setError(errorDetail(e, '操作失败'));
    }
  };

  const handleToggleAdmin = async (u: User) => {
    try {
      await adminApi.updateUser(u.id, { is_admin: !u.is_admin });
      await load();
    } catch (e) {
      setError(errorDetail(e, '操作失败'));
    }
  };

  const handleResetPwd = async (u: User) => {
    const pwd = prompt(`为「${u.display_name}」设置新密码（至少 6 位）：`);
    if (!pwd) return;
    try {
      await adminApi.updateUser(u.id, { password: pwd });
      alert('密码已重置');
    } catch (e) {
      alert(errorDetail(e, '重置失败'));
    }
  };

  const handleDelete = async (u: User) => {
    if (!confirm(`确认删除用户「${u.display_name}(@${u.username})」？其关联分享将一并移除。`)) return;
    try {
      await adminApi.deleteUser(u.id);
      await load();
    } catch (e) {
      setError(errorDetail(e, '删除失败'));
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="w-8 h-8 text-cyber-primary animate-spin" />
      </div>
    );
  }

  return (
    <div>
      <div className="flex items-center justify-between mb-4">
        <div className="relative w-64">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-cyber-dim" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="搜索用户..."
            className="w-full bg-cyber-surface border border-cyber-border rounded-lg pl-10 pr-4 py-2
                       text-sm text-cyber-text placeholder-cyber-dim
                       focus:outline-none focus:border-cyber-primary/50"
          />
        </div>
        <button
          onClick={() => setShowModal(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-lg bg-cyber-primary text-cyber-bg
                     text-sm font-medium hover:bg-cyber-primary/90 transition-colors"
        >
          <Plus className="w-4 h-4" />
          创建用户
        </button>
      </div>

      {error && (
        <div className="mb-4 bg-cyber-danger/10 border border-cyber-danger/30 rounded-lg px-4 py-2 text-sm text-cyber-danger">
          {error}
        </div>
      )}

      <div className="bg-cyber-card border border-cyber-border rounded-xl overflow-hidden">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-cyber-dim border-b border-cyber-border">
              <th className="px-4 py-3 font-medium">用户</th>
              <th className="px-4 py-3 font-medium">部门</th>
              <th className="px-4 py-3 font-medium">角色</th>
              <th className="px-4 py-3 font-medium">状态</th>
              <th className="px-4 py-3 font-medium text-right">操作</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((u) => (
              <tr key={u.id} className="border-b border-cyber-border/50 last:border-0">
                <td className="px-4 py-3">
                  <div className="flex flex-col">
                    <span className="text-cyber-text">{u.display_name}</span>
                    <span className="text-xs text-cyber-dim font-mono">@{u.username}</span>
                  </div>
                </td>
                <td className="px-4 py-3 text-cyber-muted">{deptName(u.dept_id)}</td>
                <td className="px-4 py-3">
                  {u.is_admin ? (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs bg-cyber-accent/20 text-cyber-accent">
                      <ShieldCheck className="w-3 h-3" /> 管理员
                    </span>
                  ) : (
                    <span className="text-xs text-cyber-dim">普通用户</span>
                  )}
                </td>
                <td className="px-4 py-3">
                  <span
                    className={`inline-block px-2 py-0.5 rounded-full text-xs ${
                      u.is_active
                        ? 'bg-cyber-success/20 text-cyber-success'
                        : 'bg-cyber-danger/20 text-cyber-danger'
                    }`}
                  >
                    {u.is_active ? '启用' : '禁用'}
                  </span>
                </td>
                <td className="px-4 py-3">
                  <div className="flex items-center justify-end gap-1">
                    <button
                      onClick={() => handleResetPwd(u)}
                      className="p-1.5 rounded-lg text-cyber-dim hover:text-cyber-primary hover:bg-cyber-surface transition-colors"
                      title="重置密码"
                    >
                      <KeyRound className="w-3.5 h-3.5" />
                    </button>
                    <button
                      onClick={() => handleToggleAdmin(u)}
                      disabled={u.id === me?.id}
                      className="p-1.5 rounded-lg text-cyber-dim hover:text-cyber-accent hover:bg-cyber-surface transition-colors disabled:opacity-30 disabled:cursor-not-allowed"
                      title={u.is_admin ? '取消管理员' : '设为管理员'}
                    >
                      {u.is_admin ? <ShieldOff className="w-3.5 h-3.5" /> : <ShieldCheck className="w-3.5 h-3.5" />}
                    </button>
                    <button
                      onClick={() => handleToggleActive(u)}
                      disabled={u.id === me?.id}
                      className="px-2 py-1 rounded-lg text-xs text-cyber-dim hover:text-cyber-warning hover:bg-cyber-surface transition-colors disabled:opacity-30 disabled:cursor-not-allowed"
                    >
                      {u.is_active ? '禁用' : '启用'}
                    </button>
                    <button
                      onClick={() => handleDelete(u)}
                      disabled={u.id === me?.id}
                      className="p-1.5 rounded-lg text-cyber-dim hover:text-cyber-danger hover:bg-cyber-surface transition-colors disabled:opacity-30 disabled:cursor-not-allowed"
                      title="删除用户"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </td>
              </tr>
            ))}
            {filtered.length === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-10 text-center text-cyber-dim">
                  暂无用户
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {showModal && (
        <CreateUserModal
          deptOptions={deptOptions}
          onClose={() => setShowModal(false)}
          onCreated={() => {
            setShowModal(false);
            load();
          }}
        />
      )}
    </div>
  );
}

function CreateUserModal({
  deptOptions,
  onClose,
  onCreated,
}: {
  deptOptions: DeptOption[];
  onClose: () => void;
  onCreated: () => void;
}) {
  const [username, setUsername] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [password, setPassword] = useState('');
  const [email, setEmail] = useState('');
  const [deptId, setDeptId] = useState<number | ''>('');
  const [isAdmin, setIsAdmin] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (password.length < 6) {
      setError('初始密码长度不能少于 6 位');
      return;
    }
    setLoading(true);
    setError(null);
    try {
      await adminApi.createUser({
        username: username.trim(),
        password,
        display_name: displayName.trim() || username.trim(),
        email: email || null,
        dept_id: deptId === '' ? null : Number(deptId),
        is_admin: isAdmin,
      });
      onCreated();
    } catch (err) {
      setError(errorDetail(err, '创建失败'));
    } finally {
      setLoading(false);
    }
  };

  const inputCls =
    'w-full bg-cyber-surface border border-cyber-border rounded-lg px-4 py-2.5 text-sm text-cyber-text placeholder-cyber-dim focus:outline-none focus:border-cyber-primary/50';

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="w-full max-w-md bg-cyber-card border border-cyber-border rounded-2xl p-6 max-h-[90vh] overflow-y-auto">
        <h2 className="text-lg font-semibold text-cyber-text mb-4">创建用户</h2>
        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-sm text-cyber-muted mb-1.5">用户名 *</label>
            <input value={username} onChange={(e) => setUsername(e.target.value)} autoFocus className={inputCls} placeholder="登录名，唯一" />
          </div>
          <div>
            <label className="block text-sm text-cyber-muted mb-1.5">显示名</label>
            <input value={displayName} onChange={(e) => setDisplayName(e.target.value)} className={inputCls} placeholder="默认同用户名" />
          </div>
          <div>
            <label className="block text-sm text-cyber-muted mb-1.5">初始密码 *</label>
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} className={inputCls} placeholder="至少 6 位" />
          </div>
          <div>
            <label className="block text-sm text-cyber-muted mb-1.5">邮箱</label>
            <input value={email} onChange={(e) => setEmail(e.target.value)} className={inputCls} placeholder="选填" />
          </div>
          <div>
            <label className="block text-sm text-cyber-muted mb-1.5">所属部门</label>
            <select
              value={deptId}
              onChange={(e) => setDeptId(e.target.value === '' ? '' : Number(e.target.value))}
              className={inputCls}
            >
              <option value="">未分配</option>
              {deptOptions.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.label}
                </option>
              ))}
            </select>
          </div>
          <label className="flex items-center gap-2 text-sm text-cyber-muted cursor-pointer">
            <input type="checkbox" checked={isAdmin} onChange={(e) => setIsAdmin(e.target.checked)} className="accent-cyber-primary" />
            设为系统管理员（可管理用户/组织/用户组）
          </label>
          {error && (
            <div className="bg-cyber-danger/10 border border-cyber-danger/30 rounded-lg px-3 py-2 text-sm text-cyber-danger">
              {error}
            </div>
          )}
          <div className="flex gap-3 pt-2">
            <button type="button" onClick={onClose} className="flex-1 px-4 py-2.5 rounded-lg bg-cyber-surface text-cyber-muted text-sm hover:text-cyber-text transition-colors">
              取消
            </button>
            <button
              type="submit"
              disabled={loading || !username.trim() || !password}
              className="flex-1 px-4 py-2.5 rounded-lg bg-cyber-primary text-cyber-bg text-sm font-medium hover:bg-cyber-primary/90 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {loading ? '创建中...' : '确认创建'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
