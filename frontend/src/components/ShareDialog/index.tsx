import { errorDetail } from '../../api/client';
import { useEffect, useMemo, useState } from 'react';
import {
  Building2, Users, User, FolderTree, ChevronRight, ChevronDown,
  X, Loader2, Share2, Check,
} from 'lucide-react';
import { orgApi, repoApi } from '../../api';
import type {
  Organization, Department, RoleGroup, UserBrief,
  ShareTargetType, ShareItem, ShareRecord, PermLevel,
} from '../../types';
import { PERM_LABEL } from '../../utils/perm';

interface ShareDialogProps {
  repoId: number;
  repoName: string;
  onClose: () => void;
}

type Tab = ShareTargetType;

const tabs: { key: Tab; label: string; icon: typeof Building2 }[] = [
  { key: 'org', label: '组织', icon: Building2 },
  { key: 'dept', label: '部门', icon: FolderTree },
  { key: 'role', label: '用户组', icon: Users },
  { key: 'user', label: '个人', icon: User },
];

const PERM_LEVELS: PermLevel[] = ['viewer', 'editor', 'manager'];

interface SelectedTarget extends ShareItem {
  name: string;
}

export default function ShareDialog({ repoId, repoName, onClose }: ShareDialogProps) {
  const [tab, setTab] = useState<Tab>('org');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [orgs, setOrgs] = useState<Organization[]>([]);
  const [depts, setDepts] = useState<Department[]>([]);
  const [roles, setRoles] = useState<RoleGroup[]>([]);
  const [users, setUsers] = useState<UserBrief[]>([]);
  const [selected, setSelected] = useState<SelectedTarget[]>([]);
  const [expandedDept, setExpandedDept] = useState<Set<number>>(new Set());

  useEffect(() => {
    (async () => {
      try {
        const [os, ds, rs, us, shares] = await Promise.all([
          orgApi.listOrgs(),
          orgApi.listDepartments(),
          orgApi.listRoles(),
          orgApi.listUsers(),
          repoApi.getShares(repoId),
        ]);
        setOrgs(os);
        setDepts(ds);
        setRoles(rs);
        setUsers(us);
        setSelected(shares.map((s: ShareRecord) => ({
          target_type: s.target_type,
          target_id: s.target_id,
          perm_level: s.perm_level,
          name: s.target_name || `#${s.target_id}`,
        })));
      } catch (e) {
        setError(errorDetail(e, '加载失败'));
      } finally {
        setLoading(false);
      }
    })();
  }, [repoId]);

  // 部门按组织分组成树
  const deptTrees = useMemo(() => {
    const byOrg: Record<number, Department[]> = {};
    for (const d of depts) {
      (byOrg[d.org_id] = byOrg[d.org_id] || []).push(d);
    }
    // 每个组织内构建树
    const trees: Record<number, Department[]> = {};
    for (const [orgId, list] of Object.entries(byOrg)) {
      const nodeMap = new Map<number, Department>();
      for (const d of list) nodeMap.set(d.id, { ...d, children: [] });
      const roots: Department[] = [];
      for (const d of list) {
        const node = nodeMap.get(d.id)!;
        if (d.parent_id && nodeMap.has(d.parent_id)) {
          nodeMap.get(d.parent_id)!.children!.push(node);
        } else {
          roots.push(node);
        }
      }
      trees[Number(orgId)] = roots;
    }
    return trees;
  }, [depts]);

  const isSelected = (type: ShareTargetType, id: number) =>
    selected.some((s) => s.target_type === type && s.target_id === id);

  const toggleTarget = (type: ShareTargetType, id: number, name: string) => {
    setSelected((prev) => {
      const idx = prev.findIndex((s) => s.target_type === type && s.target_id === id);
      if (idx >= 0) {
        return prev.filter((_, i) => i !== idx);
      }
      return [...prev, { target_type: type, target_id: id, perm_level: 'viewer', name }];
    });
  };

  const setPerm = (index: number, perm: PermLevel) => {
    setSelected((prev) => prev.map((s, i) => (i === index ? { ...s, perm_level: perm } : s)));
  };

  const handleSave = async () => {
    setSaving(true);
    setError(null);
    try {
      const items: ShareItem[] = selected.map(({ target_type, target_id, perm_level }) => ({
        target_type,
        target_id,
        perm_level,
      }));
      await repoApi.putShares(repoId, items);
      onClose();
    } catch (e) {
      setError(errorDetail(e, '保存失败'));
      setSaving(false);
    }
  };

  const renderDeptNode = (dept: Department, orgName: string, depth: number): React.ReactNode => {
    const hasChildren = (dept.children?.length || 0) > 0;
    const expanded = expandedDept.has(dept.id);
    return (
      <div key={dept.id}>
        <div
          className="flex items-center gap-1.5 py-1.5 px-2 rounded-lg hover:bg-cyber-surface cursor-pointer"
          style={{ paddingLeft: `${depth * 16 + 8}px` }}
          onClick={() => toggleTarget('dept', dept.id, `${orgName} / ${dept.name}`)}
        >
          {hasChildren ? (
            <button
              onClick={(e) => {
                e.stopPropagation();
                setExpandedDept((s) => {
                  const next = new Set(s);
                  if (next.has(dept.id)) next.delete(dept.id);
                  else next.add(dept.id);
                  return next;
                });
              }}
              className="text-cyber-dim hover:text-cyber-text"
            >
              {expanded ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
            </button>
          ) : (
            <span className="w-3.5" />
          )}
          <span className="text-sm text-cyber-text flex-1 truncate">{dept.name}</span>
          {isSelected('dept', dept.id) && <Check className="w-3.5 h-3.5 text-cyber-primary" />}
        </div>
        {expanded && dept.children?.map((c) => renderDeptNode(c, orgName, depth + 1))}
      </div>
    );
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="w-full max-w-3xl bg-cyber-card border border-cyber-border rounded-2xl overflow-hidden
                      max-h-[88vh] flex flex-col animate-fade-in">
        {/* 头部 */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-cyber-border">
          <div className="flex items-center gap-2">
            <Share2 className="w-4 h-4 text-cyber-primary" />
            <h2 className="text-base font-semibold text-cyber-text">分享项目 · {repoName}</h2>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-cyber-dim hover:text-cyber-text hover:bg-cyber-surface transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {loading ? (
          <div className="flex items-center justify-center py-24">
            <Loader2 className="w-8 h-8 text-cyber-primary animate-spin" />
          </div>
        ) : (
          <div className="flex flex-1 min-h-0">
            {/* 左侧：目标选择 */}
            <div className="w-1/2 flex flex-col border-r border-cyber-border">
              <div className="flex border-b border-cyber-border">
                {tabs.map(({ key, label, icon: Icon }) => (
                  <button
                    key={key}
                    onClick={() => setTab(key)}
                    className={`flex-1 flex items-center justify-center gap-1 py-2.5 text-xs transition-colors ${
                      tab === key
                        ? 'text-cyber-primary border-b-2 border-cyber-primary bg-cyber-primary/5'
                        : 'text-cyber-muted hover:text-cyber-text'
                    }`}
                  >
                    <Icon className="w-3.5 h-3.5" />
                    {label}
                  </button>
                ))}
              </div>
              <div className="flex-1 overflow-y-auto p-3">
                {tab === 'org' &&
                  (orgs.length === 0 ? (
                    <Empty text="暂无组织（管理员可在后台创建）" />
                  ) : (
                    orgs.map((o) => (
                      <div
                        key={o.id}
                        className="flex items-center gap-2 py-2 px-2 rounded-lg hover:bg-cyber-surface cursor-pointer"
                        onClick={() => toggleTarget('org', o.id, o.name)}
                      >
                        <Building2 className="w-4 h-4 text-cyber-primary shrink-0" />
                        <span className="text-sm text-cyber-text flex-1 truncate">{o.name}</span>
                        {isSelected('org', o.id) && <Check className="w-4 h-4 text-cyber-primary" />}
                      </div>
                    ))
                  ))}

                {tab === 'dept' &&
                  (depts.length === 0 ? (
                    <Empty text="暂无部门（管理员可在后台维护组织架构）" />
                  ) : (
                    orgs.map((org) => (
                      <div key={org.id} className="mb-2">
                        <p className="text-xs text-cyber-dim px-2 py-1 font-medium">{org.name}</p>
                        {(deptTrees[org.id] || []).map((d) => renderDeptNode(d, org.name, 0))}
                      </div>
                    ))
                  ))}

                {tab === 'role' &&
                  (roles.length === 0 ? (
                    <Empty text="暂无用户组（管理员可在后台创建）" />
                  ) : (
                    roles.map((r) => (
                      <div
                        key={r.id}
                        className="flex items-center gap-2 py-2 px-2 rounded-lg hover:bg-cyber-surface cursor-pointer"
                        onClick={() => toggleTarget('role', r.id, r.name)}
                      >
                        <Users className="w-4 h-4 text-cyber-primary shrink-0" />
                        <div className="flex-1 min-w-0">
                          <p className="text-sm text-cyber-text truncate">{r.name}</p>
                          <p className="text-xs text-cyber-dim">{r.member_count} 名成员</p>
                        </div>
                        {isSelected('role', r.id) && <Check className="w-4 h-4 text-cyber-primary" />}
                      </div>
                    ))
                  ))}

                {tab === 'user' &&
                  (users.length === 0 ? (
                    <Empty text="暂无用户" />
                  ) : (
                    users.map((u) => (
                      <div
                        key={u.id}
                        className="flex items-center gap-2 py-2 px-2 rounded-lg hover:bg-cyber-surface cursor-pointer"
                        onClick={() => toggleTarget('user', u.id, u.display_name)}
                      >
                        <div className="w-6 h-6 rounded-full bg-cyber-primary/10 flex items-center justify-center text-[10px] text-cyber-primary shrink-0">
                          {u.display_name.slice(0, 1)}
                        </div>
                        <div className="flex-1 min-w-0">
                          <p className="text-sm text-cyber-text truncate">{u.display_name}</p>
                          <p className="text-xs text-cyber-dim font-mono truncate">@{u.username}</p>
                        </div>
                        {isSelected('user', u.id) && <Check className="w-4 h-4 text-cyber-primary" />}
                      </div>
                    ))
                  ))}
              </div>
            </div>

            {/* 右侧：已选列表 */}
            <div className="w-1/2 flex flex-col">
              <div className="px-4 py-3 border-b border-cyber-border">
                <p className="text-sm font-medium text-cyber-text">
                  已选目标 <span className="text-cyber-dim text-xs">（{selected.length}）</span>
                </p>
                <p className="text-xs text-cyber-dim mt-0.5">为每个目标设置权限级别，保存后立即生效</p>
              </div>
              <div className="flex-1 overflow-y-auto p-3 space-y-2">
                {selected.length === 0 ? (
                  <div className="flex flex-col items-center justify-center py-16 text-cyber-dim">
                    <p className="text-sm">左侧选择分享目标</p>
                    <p className="text-xs mt-1">支持组织 / 部门 / 用户组 / 个人，可多选</p>
                  </div>
                ) : (
                  selected.map((s, i) => (
                    <div
                      key={`${s.target_type}-${s.target_id}`}
                      className="flex items-center gap-2 bg-cyber-surface border border-cyber-border rounded-lg px-3 py-2"
                    >
                      <span className="px-1.5 py-0.5 rounded text-[10px] shrink-0 bg-cyber-primary/10 text-cyber-primary">
                        {tabs.find((t) => t.key === s.target_type)?.label}
                      </span>
                      <span className="text-sm text-cyber-text flex-1 truncate">{s.name}</span>
                      <select
                        value={s.perm_level}
                        onChange={(e) => setPerm(i, e.target.value as PermLevel)}
                        className="bg-cyber-card border border-cyber-border rounded-md px-2 py-1 text-xs text-cyber-text
                                   focus:outline-none focus:border-cyber-primary/50"
                      >
                        {PERM_LEVELS.map((p) => (
                          <option key={p} value={p}>
                            {PERM_LABEL[p]}
                          </option>
                        ))}
                      </select>
                      <button
                        onClick={() => toggleTarget(s.target_type, s.target_id, s.name)}
                        className="p-1 rounded text-cyber-dim hover:text-cyber-danger transition-colors"
                        title="移除"
                      >
                        <X className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        )}

        {/* 底部操作 */}
        <div className="px-6 py-4 border-t border-cyber-border">
          {error && (
            <div className="mb-3 bg-cyber-danger/10 border border-cyber-danger/30 rounded-lg px-3 py-2 text-sm text-cyber-danger">
              {error}
            </div>
          )}
          <div className="flex items-center justify-between">
            <p className="text-xs text-cyber-dim">
              查看者：仅查看 / 编辑者：可解析与生成文档 / 管理者：可分享与删除
            </p>
            <div className="flex gap-3">
              <button
                onClick={onClose}
                className="px-5 py-2.5 rounded-lg bg-cyber-surface text-cyber-muted text-sm hover:text-cyber-text transition-colors"
              >
                取消
              </button>
              <button
                onClick={handleSave}
                disabled={saving || loading}
                className="flex items-center gap-2 px-5 py-2.5 rounded-lg bg-cyber-primary text-cyber-bg text-sm font-medium
                           hover:bg-cyber-primary/90 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {saving && <Loader2 className="w-4 h-4 animate-spin" />}
                保存分享
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function Empty({ text }: { text: string }) {
  return (
    <div className="flex flex-col items-center justify-center py-16 text-cyber-dim">
      <p className="text-sm">{text}</p>
    </div>
  );
}
