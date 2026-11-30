import { useState } from 'react';
import { ArrowLeft, Users, Building2, UserCog } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import UsersTab from './UsersTab';
import OrgsTab from './OrgsTab';
import RolesTab from './RolesTab';

type Tab = 'users' | 'orgs' | 'roles';

const tabs: { key: Tab; label: string; icon: typeof Users; desc: string }[] = [
  { key: 'users', label: '用户管理', icon: Users, desc: '创建账号、分配部门、启用禁用、重置密码' },
  { key: 'orgs', label: '组织架构', icon: Building2, desc: '维护组织与多级部门树' },
  { key: 'roles', label: '用户组管理', icon: UserCog, desc: '自定义用户组及成员（项目分享目标之一）' },
];

export default function AdminPage() {
  const navigate = useNavigate();
  const [tab, setTab] = useState<Tab>('users');

  return (
    <div className="h-full flex flex-col">
      {/* 顶栏 */}
      <header className="shrink-0 px-8 py-5 border-b border-cyber-border">
        <div className="flex items-center gap-4">
          <button
            onClick={() => navigate('/')}
            className="p-2 rounded-lg hover:bg-cyber-surface text-cyber-muted hover:text-cyber-text transition-colors"
          >
            <ArrowLeft className="w-5 h-5" />
          </button>
          <div>
            <h1 className="text-xl font-bold text-cyber-text">后台管理</h1>
            <p className="text-sm text-cyber-dim mt-0.5">
              {tabs.find((t) => t.key === tab)?.desc}
            </p>
          </div>
        </div>

        {/* 页签 */}
        <div className="flex gap-2 mt-4">
          {tabs.map(({ key, label, icon: Icon }) => (
            <button
              key={key}
              onClick={() => setTab(key)}
              className={`flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm transition-colors ${
                tab === key
                  ? 'bg-cyber-primary/10 text-cyber-primary'
                  : 'text-cyber-muted hover:text-cyber-text hover:bg-cyber-surface'
              }`}
            >
              <Icon className="w-4 h-4" />
              {label}
            </button>
          ))}
        </div>
      </header>

      {/* 内容 */}
      <div className="flex-1 overflow-y-auto p-8">
        {tab === 'users' && <UsersTab />}
        {tab === 'orgs' && <OrgsTab />}
        {tab === 'roles' && <RolesTab />}
      </div>
    </div>
  );
}
