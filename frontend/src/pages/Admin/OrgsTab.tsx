import { errorDetail } from '../../api/client';
import { useEffect, useState } from 'react';
import { Plus, Building2, Trash2, Pencil, ChevronRight, ChevronDown, Loader2, FolderPlus } from 'lucide-react';
import { adminApi } from '../../api';
import type { Organization, Department } from '../../types';

export default function OrgsTab() {
  const [orgs, setOrgs] = useState<Organization[]>([]);
  const [trees, setTrees] = useState<Record<number, Department[]>>({});
  const [expanded, setExpanded] = useState<Record<number, boolean>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    try {
      const os = await adminApi.listOrgs();
      setOrgs(os);
      const nextTrees: Record<number, Department[]> = {};
      for (const o of os) {
        nextTrees[o.id] = await adminApi.listDeptTree(o.id);
      }
      setTrees(nextTrees);
    } catch (e) {
      setError(errorDetail(e, '加载失败'));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleAddOrg = async () => {
    const name = prompt('组织名称：');
    if (!name?.trim()) return;
    try {
      await adminApi.createOrg({ name: name.trim() });
      await load();
    } catch (e) {
      setError(errorDetail(e, '创建失败'));
    }
  };

  const handleRenameOrg = async (org: Organization) => {
    const name = prompt('修改组织名称：', org.name);
    if (!name?.trim() || name === org.name) return;
    try {
      await adminApi.updateOrg(org.id, { name: name.trim() });
      await load();
    } catch (e) {
      setError(errorDetail(e, '修改失败'));
    }
  };

  const handleDeleteOrg = async (org: Organization) => {
    if (!confirm(`确认删除组织「${org.name}」？其下所有部门及关联分享将一并删除。`)) return;
    try {
      await adminApi.deleteOrg(org.id);
      await load();
    } catch (e) {
      setError(errorDetail(e, '删除失败'));
    }
  };

  const handleAddDept = async (orgId: number, parentId: number | null) => {
    const name = prompt('部门名称：');
    if (!name?.trim()) return;
    try {
      await adminApi.createDept({ org_id: orgId, parent_id: parentId, name: name.trim() });
      await load();
    } catch (e) {
      setError(errorDetail(e, '创建失败'));
    }
  };

  const handleRenameDept = async (dept: Department) => {
    const name = prompt('修改部门名称：', dept.name);
    if (!name?.trim() || name === dept.name) return;
    try {
      await adminApi.updateDept(dept.id, { name: name.trim() });
      await load();
    } catch (e) {
      setError(errorDetail(e, '修改失败'));
    }
  };

  const handleDeleteDept = async (dept: Department) => {
    if (!confirm(`确认删除部门「${dept.name}」？其子部门将上提一级，关联分享一并移除。`)) return;
    try {
      await adminApi.deleteDept(dept.id);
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

  const renderDept = (dept: Department, depth: number) => (
    <div key={dept.id}>
      <div
        className="group flex items-center gap-1 py-1.5 hover:bg-cyber-surface rounded-lg px-2"
        style={{ paddingLeft: `${depth * 20 + 8}px` }}
      >
        {dept.children && dept.children.length > 0 ? (
          <button
            onClick={() => setExpanded((s) => ({ ...s, [dept.id]: !s[dept.id] }))}
            className="text-cyber-dim hover:text-cyber-text"
          >
            {expanded[dept.id] ? (
              <ChevronDown className="w-3.5 h-3.5" />
            ) : (
              <ChevronRight className="w-3.5 h-3.5" />
            )}
          </button>
        ) : (
          <span className="w-3.5" />
        )}
        <span className="text-sm text-cyber-text flex-1 truncate">{dept.name}</span>
        <div className="hidden group-hover:flex items-center gap-0.5">
          <button
            onClick={() => handleAddDept(dept.org_id, dept.id)}
            className="p-1 rounded text-cyber-dim hover:text-cyber-primary"
            title="添加子部门"
          >
            <FolderPlus className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={() => handleRenameDept(dept)}
            className="p-1 rounded text-cyber-dim hover:text-cyber-warning"
            title="重命名"
          >
            <Pencil className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={() => handleDeleteDept(dept)}
            className="p-1 rounded text-cyber-dim hover:text-cyber-danger"
            title="删除"
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>
      {expanded[dept.id] && dept.children?.map((c) => renderDept(c, depth + 1))}
    </div>
  );

  return (
    <div>
      <div className="flex items-center justify-between mb-4">
        <p className="text-sm text-cyber-dim">组织 → 多级部门 → 用户（用户在「用户管理」中分配部门）</p>
        <button
          onClick={handleAddOrg}
          className="flex items-center gap-2 px-4 py-2 rounded-lg bg-cyber-primary text-cyber-bg
                     text-sm font-medium hover:bg-cyber-primary/90 transition-colors"
        >
          <Plus className="w-4 h-4" />
          创建组织
        </button>
      </div>

      {error && (
        <div className="mb-4 bg-cyber-danger/10 border border-cyber-danger/30 rounded-lg px-4 py-2 text-sm text-cyber-danger">
          {error}
        </div>
      )}

      {orgs.length === 0 ? (
        <div className="bg-cyber-card border border-cyber-border rounded-xl p-16 text-center text-cyber-dim">
          暂无组织，点击「创建组织」开始
        </div>
      ) : (
        <div className="space-y-4">
          {orgs.map((org) => (
            <div key={org.id} className="bg-cyber-card border border-cyber-border rounded-xl p-4">
              <div className="flex items-center gap-2 pb-2 border-b border-cyber-border">
                <Building2 className="w-4 h-4 text-cyber-primary" />
                <span className="font-medium text-cyber-text">{org.name}</span>
                {org.code && <span className="text-xs text-cyber-dim font-mono">{org.code}</span>}
                <div className="flex-1" />
                <button
                  onClick={() => handleAddDept(org.id, null)}
                  className="p-1.5 rounded-lg text-cyber-dim hover:text-cyber-primary hover:bg-cyber-surface"
                  title="添加顶级部门"
                >
                  <FolderPlus className="w-4 h-4" />
                </button>
                <button
                  onClick={() => handleRenameOrg(org)}
                  className="p-1.5 rounded-lg text-cyber-dim hover:text-cyber-warning hover:bg-cyber-surface"
                  title="重命名组织"
                >
                  <Pencil className="w-4 h-4" />
                </button>
                <button
                  onClick={() => handleDeleteOrg(org)}
                  className="p-1.5 rounded-lg text-cyber-dim hover:text-cyber-danger hover:bg-cyber-surface"
                  title="删除组织"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>
              <div className="pt-2">
                {trees[org.id]?.length ? (
                  trees[org.id].map((d) => renderDept(d, 0))
                ) : (
                  <p className="text-xs text-cyber-dim px-2 py-3">暂无部门</p>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
