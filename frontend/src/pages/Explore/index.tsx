import { useCallback, useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import {
  AlertCircle, Boxes, ChevronDown, Loader2, Radar, Send, Wrench,
} from 'lucide-react';
import { createExploreConnection, repoApi, sendExploreMessage } from '../../api';
import type { ExploreStep } from '../../api';
import type { Repo } from '../../types';

/** 实时分析（路线3）：LLM Agent 通过工具实时探索代码库，回答开放式问题 */

interface ChatMsg {
  role: 'user' | 'assistant';
  content: string;
  steps?: ExploreStep[];
  streaming?: boolean;
}

const TOOL_LABELS: Record<string, string> = {
  get_feature_flow: '功能流程切片',
  search_endpoints: '搜索 API 入口',
  search_symbols: '搜索代码符号',
  read_symbol: '读取符号源码',
  get_callees: '追踪下游调用',
  get_callers: '回溯上游调用',
  search_code: '全文搜索代码',
  read_file: '读取源文件',
};

const EXAMPLE_QUESTIONS = [
  '用户下单的完整流程是怎样的？',
  '支付回调是如何处理的，涉及哪些模块？',
  '库存数据在哪里被扣减和回滚？',
];

const STATUS_LABELS: Record<string, string> = {
  pending: '待解析', cloning: '克隆中', parsing: '解析中', completed: '已完成', failed: '失败',
};

export default function ExplorePage() {
  const [repos, setRepos] = useState<Repo[]>([]);
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
  const [dropdownOpen, setDropdownOpen] = useState(false);

  const [messages, setMessages] = useState<ChatMsg[]>([]);
  const [input, setInput] = useState('');
  const [streaming, setStreaming] = useState(false);

  const wsRef = useRef<WebSocket | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const selectedIdsRef = useRef<Set<number>>(new Set());

  useEffect(() => {
    repoApi.list().then(setRepos).catch(() => {});
  }, []);

  useEffect(() => { selectedIdsRef.current = selectedIds; }, [selectedIds]);

  // 消息更新时滚动到底部
  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight });
  }, [messages]);

  // WebSocket 生命周期
  useEffect(() => {
    const ws = createExploreConnection((msg) => {
      if (msg.type === 'step') {
        const step: ExploreStep = {
          tool: msg.tool || '', args: msg.args || {}, summary: msg.summary || '',
        };
        setMessages((prev) => {
          const next = [...prev];
          const last = next[next.length - 1];
          if (last?.role === 'assistant') {
            next[next.length - 1] = { ...last, steps: [...(last.steps || []), step] };
          }
          return next;
        });
      } else if (msg.type === 'chunk') {
        setStreaming(true);
        setMessages((prev) => {
          const next = [...prev];
          const last = next[next.length - 1];
          if (last?.role === 'assistant') {
            next[next.length - 1] = { ...last, content: last.content + (msg.content || ''), streaming: true };
          }
          return next;
        });
      } else if (msg.type === 'done') {
        setStreaming(false);
        setMessages((prev) => {
          const next = [...prev];
          const last = next[next.length - 1];
          if (last?.role === 'assistant') {
            next[next.length - 1] = { ...last, streaming: false };
          }
          return next;
        });
      } else if (msg.type === 'error') {
        setStreaming(false);
        setMessages((prev) => {
          const next = [...prev];
          const last = next[next.length - 1];
          if (last?.role === 'assistant') {
            next[next.length - 1] = { ...last, content: msg.content || '分析失败', streaming: false };
          } else {
            next.push({ role: 'assistant', content: msg.content || '分析失败' });
          }
          return next;
        });
      }
    }, () => { wsRef.current = null; });
    ws.onopen = () => { wsRef.current = ws; };
    ws.onclose = () => { wsRef.current = null; };
    return () => ws.close();
  }, []);

  const send = useCallback(() => {
    const question = input.trim();
    if (!question || streaming) return;
    if (selectedIdsRef.current.size === 0) {
      setMessages((prev) => [...prev, { role: 'assistant', content: '请先在右上角选择要分析的仓库' }]);
      return;
    }
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      setMessages((prev) => [...prev, { role: 'assistant', content: '连接已断开，请刷新页面重试' }]);
      return;
    }
    setMessages((prev) => [
      ...prev,
      { role: 'user', content: question },
      { role: 'assistant', content: '', steps: [], streaming: true },
    ]);
    setStreaming(true);
    setInput('');
    sendExploreMessage(ws, question, [...selectedIdsRef.current]);
  }, [input, streaming]);

  const toggleRepo = useCallback((id: number) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const selectedRepos = repos.filter((r) => selectedIds.has(r.id));

  return (
    <div className="h-full flex flex-col bg-cyber-bg">
      {/* 顶栏 */}
      <header className="shrink-0 flex items-center gap-3 px-4 py-3 bg-cyber-card border-b border-cyber-border">
        <Radar className="w-5 h-5 text-cyber-primary" />
        <h1 className="text-sm font-semibold text-cyber-text">实时分析</h1>
        <span className="text-xs text-cyber-dim">LLM Agent 实时探索代码库 · 开放式问答</span>

        <div className="ml-auto relative">
          <button
            onClick={() => setDropdownOpen((v) => !v)}
            className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-cyber-surface border border-cyber-border
                       text-xs text-cyber-text hover:border-cyber-primary/50 transition-colors min-w-[150px]"
          >
            <Boxes className="w-3.5 h-3.5 text-cyber-primary" />
            <span className="truncate flex-1 text-left">
              {selectedRepos.length === 0
                ? '选择仓库'
                : selectedRepos.length === 1
                  ? selectedRepos[0].name
                  : `已选 ${selectedRepos.length} 个仓库`}
            </span>
            <ChevronDown className="w-3.5 h-3.5 text-cyber-dim" />
          </button>
          {dropdownOpen && (
            <>
              <div className="fixed inset-0 z-20" onClick={() => setDropdownOpen(false)} />
              <div className="absolute right-0 top-full mt-1 z-30 w-72 max-h-80 overflow-y-auto
                              bg-cyber-card border border-cyber-border rounded-lg shadow-xl p-1.5">
                {repos.map((repo) => (
                  <label
                    key={repo.id}
                    className="flex items-center gap-2.5 px-2.5 py-2 rounded-md hover:bg-cyber-surface cursor-pointer text-xs"
                  >
                    <input
                      type="checkbox"
                      checked={selectedIds.has(repo.id)}
                      onChange={() => toggleRepo(repo.id)}
                      className="accent-cyber-primary"
                    />
                    <span className="flex-1 truncate text-cyber-text">{repo.name}</span>
                    <span className={`text-[10px] shrink-0 ${
                      repo.status === 'completed' ? 'text-cyber-success'
                        : repo.status === 'failed' ? 'text-cyber-danger' : 'text-cyber-warning'
                    }`}>
                      {STATUS_LABELS[repo.status] || repo.status}
                    </span>
                  </label>
                ))}
              </div>
            </>
          )}
        </div>
      </header>

      {/* 消息区 */}
      <div ref={scrollRef} className="flex-1 min-h-0 overflow-y-auto px-4 py-4">
        {messages.length === 0 ? (
          <div className="h-full flex items-center justify-center text-cyber-dim">
            <div className="text-center max-w-md">
              <Radar className="w-16 h-16 mx-auto mb-4 opacity-20" />
              <p className="text-lg mb-1">选择仓库，自由提问</p>
              <p className="text-sm mb-4">Agent 将实时搜索符号、追踪调用链、阅读源码后作答</p>
              <div className="space-y-2">
                {EXAMPLE_QUESTIONS.map((q) => (
                  <button
                    key={q}
                    onClick={() => setInput(q)}
                    className="block w-full px-4 py-2 rounded-lg bg-cyber-surface border border-cyber-border
                               text-xs text-cyber-muted hover:border-cyber-primary/50 hover:text-cyber-text transition-colors"
                  >
                    {q}
                  </button>
                ))}
              </div>
            </div>
          </div>
        ) : (
          <div className="max-w-3xl mx-auto space-y-4">
            {messages.map((msg, i) => (
              <div key={i} className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                <div className={`max-w-[85%] rounded-xl px-4 py-3 ${
                  msg.role === 'user'
                    ? 'bg-cyber-primary/15 text-cyber-text'
                    : 'bg-cyber-card border border-cyber-border'
                }`}>
                  {msg.role === 'user' ? (
                    <p className="text-sm whitespace-pre-wrap">{msg.content}</p>
                  ) : (
                    <div>
                      {/* 工具调用步骤时间线 */}
                      {msg.steps && msg.steps.length > 0 && (
                        <div className="mb-3 space-y-1">
                          {msg.steps.map((s, j) => (
                            <div key={j} className="flex items-start gap-2 text-[11px] text-cyber-dim">
                              <Wrench className="w-3 h-3 mt-0.5 shrink-0 text-cyber-primary/70" />
                              <span className="shrink-0 text-cyber-primary/90">
                                {TOOL_LABELS[s.tool] || s.tool}
                              </span>
                              <span className="truncate" title={JSON.stringify(s.args)}>
                                {Object.values(s.args).join(' ')}
                              </span>
                            </div>
                          ))}
                        </div>
                      )}
                      {/* 回答内容 */}
                      {msg.content ? (
                        <div className="prose prose-sm max-w-none text-cyber-text
                                        [&_h2]:text-sm [&_h2]:font-semibold [&_h2]:text-cyber-text [&_h2]:mt-3 [&_h2]:mb-1.5
                                        [&_p]:text-xs [&_p]:text-cyber-muted [&_p]:leading-relaxed
                                        [&_li]:text-xs [&_li]:text-cyber-muted
                                        [&_code]:text-cyber-primary [&_code]:text-[11px]">
                          <ReactMarkdown>{msg.content}</ReactMarkdown>
                        </div>
                      ) : (
                        msg.streaming && (
                          <div className="flex items-center gap-2 text-xs text-cyber-dim">
                            <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            Agent 探索中...
                          </div>
                        )
                      )}
                      {msg.streaming && msg.content && (
                        <span className="inline-block w-2 h-3.5 bg-cyber-primary animate-pulse ml-0.5" />
                      )}
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 输入区 */}
      <div className="shrink-0 border-t border-cyber-border bg-cyber-card px-4 py-3">
        <div className="max-w-3xl mx-auto flex items-end gap-2">
          {selectedIds.size === 0 && (
            <div className="absolute -top-8 left-1/2 -translate-x-1/2 flex items-center gap-1.5 text-[11px] text-cyber-warning">
              <AlertCircle className="w-3 h-3" />
              请先选择仓库
            </div>
          )}
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                send();
              }
            }}
            placeholder="提问功能的实现流程、数据流转、模块交互...（Enter 发送，Shift+Enter 换行）"
            rows={2}
            disabled={streaming}
            className="flex-1 px-3 py-2 rounded-lg bg-cyber-surface border border-cyber-border text-sm
                       text-cyber-text placeholder:text-cyber-dim resize-none
                       focus:outline-none focus:border-cyber-primary/50 disabled:opacity-50"
          />
          <button
            onClick={send}
            disabled={streaming || !input.trim()}
            className="shrink-0 p-2.5 rounded-lg bg-cyber-primary/20 text-cyber-primary border border-cyber-primary/30
                       hover:bg-cyber-primary/30 transition-colors
                       disabled:bg-cyber-surface disabled:text-cyber-dim disabled:border-cyber-border disabled:cursor-not-allowed"
          >
            {streaming ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
          </button>
        </div>
      </div>
    </div>
  );
}
