import { errorDetail } from '../../api/client';
import { useEffect, useState } from 'react';
import { Plus, Trash2, Pencil, Loader2, Users } from 'lucide-react';
import { adminApi } from '../../api';
import type { RoleGroup, User } from '../../types';

export default function RolesTab() {
  const [roles, setRoles] = useState<RoleGroup[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<RoleGroup | null>(null);

  const load = async () => {
    setLoading(true);
    try {
      setRoles(await adminApi.listRoles());
    } catch (e) {
      setError(errorDetail(e, '加载失败'));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleAdd = async () => {
    const name = prompt('用户组名称（如：架构师组）：');
    if (!name?.trim()) return;
    try {
      await adminApi.createRole({ name: name.trim() });
      await load();
    } catch (e) {
      setError(errorDetail(e, '创建失败'));
    }
  };

  const handleRename = async (role: RoleGroup) => {
    const name = prompt('修改用户组名称：', role.name);
    if (!name?.trim() || name === role.name) return;
    try {
      await adminApi.updateRole(role.id, { name: name.trim() });
      await load();
    } catch (e) {
      setError(errorDetail(e, '修改失败'));
    }
  };

  const handleDelete = async (role: RoleGroup) => {
    if (!confirm(`确认删除用户组「${role.name}」？基于该组的分享将一并移除。`)) return;
    try {
      await adminApi.deleteRole(role.id);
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
        <p className="text-sm text-cyber-dim">用户组是自定义成员集合，可作为项目分享的目标</p>
        <button
          onClick={handleAdd}
          className="flex items-center gap-2 px-4 py-2 rounded-lg bg-cyber-primary text-cyber-bg
                     text-sm font-medium hover:bg-cyber-primary/90 transition-colors"
        >
          <Plus className="w-4 h-4" />
          创建用户组
        </button>
      </div>

      {error && (
        <div className="mb-4 bg-cyber-danger/10 border border-cyber-danger/30 rounded-lg px-4 py-2 text-sm text-cyber-danger">
          {error}
        </div>
      )}

      {roles.length === 0 ? (
        <div className="bg-cyber-card border border-cyber-border rounded-xl p-16 text-center text-cyber-dim">
          暂无用户组
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {roles.map((role) => (
            <div
              key={role.id}
              className="group bg-cyber-card border border-cyber-border rounded-xl p-4 hover:border-cyber-primary/40 transition-colors"
            >
              <div className="flex items-start justify-between">
                <div className="flex items-center gap-2">
                  <div className="w-8 h-8 rounded-lg bg-cyber-primary/10 flex items-center justify-center">
                    <Users className="w-4 h-4 text-cyber-primary" />
                  </div>
                  <div>
                    <p className="font-medium text-cyber-text">{role.name}</p>
                    <p className="text-xs text-cyber-dim">{role.member_count} 名成员</p>
                  </div>
                </div>
                <div className="flex items-center gap-0.5 opacity-0 group-hover:opacity-100 transition-opacity">
                  <button
                    onClick={() => handleRename(role)}
                    className="p-1.5 rounded-lg text-cyber-dim hover:text-cyber-warning hover:bg-cyber-surface"
                    title="重命名"
                  >
                    <Pencil className="w-3.5 h-3.5" />
                  </button>
                  <button
                    onClick={() => handleDelete(role)}
                    className="p-1.5 rounded-lg text-cyber-dim hover:text-cyber-danger hover:bg-cyber-surface"
                    title="删除"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
              {role.description && (
                <p className="text-xs text-cyber-dim mt-3 line-clamp-2">{role.description}</p>
              )}
              <button
                onClick={() => setEditing(role)}
                className="mt-3 w-full py-1.5 rounded-lg text-xs text-cyber-primary bg-cyber-primary/10
                           hover:bg-cyber-primary/20 transition-colors"
              >
                管理成员
              </button>
            </div>
          ))}
        </div>
      )}

      {editing && (
        <MembersModal
          role={editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            load();
          }}
        />
      )}
    </div>
  );
}

function MembersModal({
  role,
  onClose,
  onSaved,
}: {
  role: RoleGroup;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [users, setUsers] = useState<User[]>([]);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');

  useEffect(() => {
    (async () => {
      try {
        const [us, { user_ids }] = await Promise.all([
          adminApi.listUsers(),
          adminApi.getRoleMembers(role.id),
        ]);
        setUsers(us);
        setSelected(new Set(user_ids));
      } catch (e) {
        setError(errorDetail(e, '加载失败'));
      } finally {
        setLoading(false);
      }
    })();
  }, [role.id]);

  const toggle = (id: number) => {
    setSelected((s) => {
      const next = new Set(s);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      await adminApi.setRoleMembers(role.id, Array.from(selected));
      onSaved();
    } catch (e) {
      setError(errorDetail(e, '保存失败'));
      setSaving(false);
    }
  };

  const filtered = users.filter(
    (u) =>
      u.username.toLowerCase().includes(search.toLowerCase()) ||
      u.display_name.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="w-full max-w-lg bg-cyber-card border border-cyber-border rounded-2xl p-6 max-h-[85vh] flex flex-col">
        <h2 className="text-lg font-semibold text-cyber-text mb-1">管理成员 · {role.name}</h2>
        <p className="text-xs text-cyber-dim mb-4">已选 {selected.size} 人</p>

        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="搜索用户..."
          className="w-full bg-cyber-surface border border-cyber-border rounded-lg px-4 py-2 mb-3
                     text-sm text-cyber-text placeholder-cyber-dim
                     focus:outline-none focus:border-cyber-primary/50"
        />

        <div className="flex-1 overflow-y-auto border border-cyber-border rounded-lg divide-y divide-cyber-border/50">
          {loading ? (
            <div className="flex items-center justify-center py-10">
              <Loader2 className="w-6 h-6 text-cyber-primary animate-spin" />
            </div>
          ) : (
            filtered.map((u) => (
              <label
                key={u.id}
                className="flex items-center gap-3 px-4 py-2.5 cursor-pointer hover:bg-cyber-surface transition-colors"
              >
                <input
                  type="checkbox"
                  checked={selected.has(u.id)}
                  onChange={() => toggle(u.id)}
                  className="accent-cyber-primary"
                />
                <div className="flex-1 min-w-0">
                  <p className="text-sm text-cyber-text truncate">
                    {u.display_name}
                    {!u.is_active && <span className="text-xs text-cyber-dim ml-1">（已禁用）</span>}
                  </p>
                  <p className="text-xs text-cyber-dim font-mono truncate">@{u.username}</p>
                </div>
              </label>
            ))
          )}
        </div>

        {error && (
          <div className="mt-3 bg-cyber-danger/10 border border-cyber-danger/30 rounded-lg px-3 py-2 text-sm text-cyber-danger">
            {error}
          </div>
        )}

        <div className="flex gap-3 mt-4">
          <button
            onClick={onClose}
            className="flex-1 px-4 py-2.5 rounded-lg bg-cyber-surface text-cyber-muted text-sm hover:text-cyber-text transition-colors"
          >
            取消
          </button>
          <button
            onClick={handleSave}
            disabled={saving}
            className="flex-1 px-4 py-2.5 rounded-lg bg-cyber-primary text-cyber-bg text-sm font-medium
                       hover:bg-cyber-primary/90 transition-colors disabled:opacity-50"
          >
            {saving ? '保存中...' : '保存成员'}
          </button>
        </div>
      </div>
    </div>
  );
}
