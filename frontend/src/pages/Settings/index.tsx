import { useState } from 'react';
import { Settings as SettingsIcon, Key, Server, Save, Check } from 'lucide-react';

export default function SettingsPage() {
  const [apiBase, setApiBase] = useState('https://api.deepseek.com/v1');
  const [apiKey, setApiKey] = useState('');
  const [model, setModel] = useState('deepseek-chat');
  const [saved, setSaved] = useState(false);

  const handleSave = () => {
    // 保存到 localStorage（实际应通过后端 API 保存）
    localStorage.setItem(
      'llm_config',
      JSON.stringify({ apiBase, apiKey, model })
    );
    setSaved(true);
    setTimeout(() => setSaved(false), 2000);
  };

  return (
    <div className="h-full overflow-y-auto">
      <header className="px-8 py-6 border-b border-cyber-border">
        <h1 className="text-2xl font-bold text-cyber-text flex items-center gap-3">
          <SettingsIcon className="w-6 h-6 text-cyber-primary" />
          系统设置
        </h1>
        <p className="text-sm text-cyber-dim mt-1">配置大模型接入和代码解析参数</p>
      </header>

      <div className="max-w-2xl mx-auto p-8 space-y-8">
        {/* LLM 配置 */}
        <section className="bg-cyber-card border border-cyber-border rounded-xl p-6">
          <h2 className="text-lg font-semibold text-cyber-text mb-4 flex items-center gap-2">
            <Key className="w-5 h-5 text-cyber-primary" />
            大模型配置
          </h2>

          <div className="space-y-4">
            <div>
              <label className="block text-sm text-cyber-muted mb-1.5">API 地址</label>
              <input
                value={apiBase}
                onChange={(e) => setApiBase(e.target.value)}
                placeholder="https://api.deepseek.com/v1"
                className="w-full bg-cyber-surface border border-cyber-border rounded-lg px-4 py-2.5
                           text-sm text-cyber-text placeholder-cyber-dim font-mono
                           focus:outline-none focus:border-cyber-primary/50"
              />
              <p className="text-xs text-cyber-dim mt-1">
                支持 OpenAI 兼容格式的 API 地址（DeepSeek、通义千问等）
              </p>
            </div>

            <div>
              <label className="block text-sm text-cyber-muted mb-1.5">API Key</label>
              <input
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                type="password"
                placeholder="sk-xxxxxxxx"
                className="w-full bg-cyber-surface border border-cyber-border rounded-lg px-4 py-2.5
                           text-sm text-cyber-text placeholder-cyber-dim font-mono
                           focus:outline-none focus:border-cyber-primary/50"
              />
            </div>

            <div>
              <label className="block text-sm text-cyber-muted mb-1.5">模型名称</label>
              <input
                value={model}
                onChange={(e) => setModel(e.target.value)}
                placeholder="deepseek-chat"
                className="w-full bg-cyber-surface border border-cyber-border rounded-lg px-4 py-2.5
                           text-sm text-cyber-text placeholder-cyber-dim font-mono
                           focus:outline-none focus:border-cyber-primary/50"
              />
              <p className="text-xs text-cyber-dim mt-1">
                常用模型：deepseek-chat, qwen-plus, glm-4 等
              </p>
            </div>
          </div>
        </section>

        {/* 解析配置 */}
        <section className="bg-cyber-card border border-cyber-border rounded-xl p-6">
          <h2 className="text-lg font-semibold text-cyber-text mb-4 flex items-center gap-2">
            <Server className="w-5 h-5 text-cyber-accent" />
            解析配置
          </h2>

          <div className="space-y-3">
            {['Python', 'Java', 'Go', 'JavaScript', 'TypeScript'].map((lang) => (
              <label key={lang} className="flex items-center gap-3 cursor-pointer">
                <input
                  type="checkbox"
                  defaultChecked
                  className="w-4 h-4 rounded border-cyber-border bg-cyber-surface
                             text-cyber-primary focus:ring-cyber-primary/50"
                />
                <span className="text-sm text-cyber-text">{lang}</span>
              </label>
            ))}
          </div>
        </section>

        {/* 保存按钮 */}
        <button
          onClick={handleSave}
          className="w-full flex items-center justify-center gap-2 px-4 py-3 rounded-xl
                     bg-cyber-primary text-cyber-bg font-medium text-sm
                     hover:bg-cyber-primary/90 transition-colors glow-primary"
        >
          {saved ? (
            <>
              <Check className="w-4 h-4" />
              已保存
            </>
          ) : (
            <>
              <Save className="w-4 h-4" />
              保存配置
            </>
          )}
        </button>
      </div>
    </div>
  );
}
