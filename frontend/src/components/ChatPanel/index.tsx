import { useState, useRef, useEffect } from 'react';
import { Send, Bot, User, Loader2, ThumbsUp, ThumbsDown, Plus, Trash2, History, X } from 'lucide-react';
import { useChatStore } from '../../store';

interface ChatPanelProps {
  apiEndpointId: number;
  repoId?: number;
  /** 面板标题，默认"链路分析助手" */
  title?: string;
  /** 关闭按钮回调，传入时在标题栏显示关闭按钮 */
  onClose?: () => void;
}

/** 去除 LLM 输出中的 Markdown 加粗标记：成对 **text** 取内容，流式未闭合的 ** 一并清理 */
const stripBold = (text: string) =>
  text.replace(/\*\*([^*]+)\*\*/g, '$1').replace(/\*\*/g, '');

export default function ChatPanel({ apiEndpointId, repoId, title, onClose }: ChatPanelProps) {
  const {
    messages, streaming, currentStreamContent, currentSource,
    sendMessage, connect, clearMessages,
    conversationId, conversations,
    loadConversations, createConversation,
    loadConversationHistory, deleteConversation,
    feedbackMessage,
  } = useChatStore();

  const [input, setInput] = useState('');
  const [showHistory, setShowHistory] = useState(false);
  // 历史会话范围：默认按仓库（可看到同仓库其他接口的对话），可切到当前接口
  const [historyScope, setHistoryScope] = useState<'repo' | 'endpoint'>('repo');
  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    connect();
  }, [connect]);

  useEffect(() => {
    // 有 repoId 且选择仓库范围时按仓库查询，否则退化为按当前接口查询
    const query = historyScope === 'repo' && repoId
      ? { repo_id: repoId }
      : { api_endpoint_id: apiEndpointId };
    loadConversations(query);
  }, [historyScope, repoId, apiEndpointId, loadConversations]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, currentStreamContent]);

  const handleSend = () => {
    if (!input.trim() || streaming) return;
    sendMessage(input.trim(), apiEndpointId);
    setInput('');
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleNewConversation = async () => {
    await createConversation(apiEndpointId, repoId);
  };

  const handleFeedback = async (dbId: number | undefined, feedback: 'positive' | 'negative') => {
    if (!dbId) return;
    await feedbackMessage(dbId, feedback);
  };

  // 当前载入的会话可能属于其他接口，提示本轮问答实际使用的链路上下文
  const activeConversation = conversations.find((c) => c.id === conversationId);
  const crossEndpointConversation =
    activeConversation?.api_endpoint_id && activeConversation.api_endpoint_id !== apiEndpointId
      ? activeConversation
      : null;

  return (
    <div className="flex flex-col h-full glass rounded-xl overflow-hidden">
      {/* 标题栏（FloatingBox 内按住此处可拖拽移动面板） */}
      <div data-drag-handle className="px-4 py-3 border-b border-cyber-border flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Bot className="w-4 h-4 text-cyber-primary" />
          <span className="text-sm font-medium text-cyber-text">{title || '链路分析助手'}</span>
          {conversationId && (
            <span className="text-xs text-cyber-dim bg-cyber-surface px-2 py-0.5 rounded">
              #{conversationId}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1">
          <button
            onClick={() => setShowHistory(!showHistory)}
            className={`p-1.5 rounded-lg transition-colors ${
              showHistory
                ? 'bg-cyber-primary/20 text-cyber-primary'
                : 'text-cyber-muted hover:text-cyber-text hover:bg-cyber-surface'
            }`}
            title="历史会话"
          >
            <History className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={handleNewConversation}
            className="p-1.5 rounded-lg text-cyber-muted hover:text-cyber-text hover:bg-cyber-surface transition-colors"
            title="新建会话"
          >
            <Plus className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={clearMessages}
            className="p-1.5 rounded-lg text-cyber-muted hover:text-red-400 hover:bg-cyber-surface transition-colors"
            title="清空对话"
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
          {onClose && (
            <button
              onClick={onClose}
              className="p-1.5 rounded-lg text-cyber-muted hover:text-cyber-text hover:bg-cyber-surface transition-colors"
              title="关闭"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>

      <div className="flex-1 flex overflow-hidden">
        {/* 历史会话侧栏（空白可拖动面板，条目本身保留点击） */}
        {showHistory && (
          <div className="w-56 shrink-0 border-r border-cyber-border flex flex-col overflow-hidden">
            {/* 范围切换：本仓库=同仓库全部接口的历史会话；本接口=仅当前接口 */}
            <div className="shrink-0 flex gap-1 p-2 pb-1">
              <button
                data-no-drag
                onClick={() => setHistoryScope('repo')}
                disabled={!repoId}
                title={repoId ? '同仓库全部接口的历史会话' : '未获取到仓库信息，仅可按接口查看'}
                className={`flex-1 px-2 py-1 rounded-lg text-[11px] transition-colors
                            disabled:opacity-40 disabled:cursor-not-allowed ${
                  historyScope === 'repo'
                    ? 'bg-cyber-primary/20 text-cyber-primary'
                    : 'text-cyber-muted hover:bg-cyber-surface hover:text-cyber-text'
                }`}
              >
                本仓库
              </button>
              <button
                data-no-drag
                onClick={() => setHistoryScope('endpoint')}
                title="仅当前接口的历史会话"
                className={`flex-1 px-2 py-1 rounded-lg text-[11px] transition-colors ${
                  historyScope === 'endpoint'
                    ? 'bg-cyber-primary/20 text-cyber-primary'
                    : 'text-cyber-muted hover:bg-cyber-surface hover:text-cyber-text'
                }`}
              >
                本接口
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-2 pt-1 space-y-1">
              {conversations.length === 0 && (
                <p className="text-xs text-cyber-dim p-2">暂无历史会话</p>
              )}
              {conversations.map((conv) => (
                <div
                  key={conv.id}
                  data-no-drag
                  className={`group flex items-center justify-between px-2 py-1.5 rounded-lg text-xs cursor-pointer transition-colors ${
                    conv.id === conversationId
                      ? 'bg-cyber-primary/20 text-cyber-primary'
                      : 'text-cyber-muted hover:bg-cyber-surface hover:text-cyber-text'
                  }`}
                  onClick={() => loadConversationHistory(conv.id)}
                >
                  <div className="min-w-0 flex-1">
                    <div className="truncate" title={conv.title || `会话 #${conv.id}`}>
                      {conv.title || `会话 #${conv.id}`}
                    </div>
                    {conv.api_endpoint_label && (
                      <div
                        className={`truncate text-[10px] ${
                          conv.api_endpoint_id === apiEndpointId
                            ? 'text-cyber-dim'
                            : 'text-cyber-accent/80'
                        }`}
                        title={conv.api_endpoint_label}
                      >
                        {conv.api_endpoint_id === apiEndpointId
                          ? `本接口 · ${conv.api_endpoint_label}`
                          : conv.api_endpoint_label}
                      </div>
                    )}
                  </div>
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      deleteConversation(conv.id);
                    }}
                    className="opacity-0 group-hover:opacity-100 hover:text-red-400 ml-1 shrink-0"
                    title="删除会话"
                  >
                    <Trash2 className="w-3 h-3" />
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* 消息列表（空白可拖动面板，气泡正文保留划选复制） */}
        <div className="flex-1 overflow-y-auto p-4 space-y-4">
          {crossEndpointConversation && (
            <div className="px-3 py-2 rounded-lg bg-cyber-surface border border-cyber-border
                            text-[11px] text-cyber-muted leading-relaxed">
              当前会话来自 {crossEndpointConversation.api_endpoint_label
                || `接口 #${crossEndpointConversation.api_endpoint_id}`}
              ，继续提问将基于当前链路图的接口作答并追加到该会话。
            </div>
          )}

          {messages.length === 0 && !streaming && (
            <div className="flex flex-col items-center justify-center h-full text-cyber-dim text-sm">
              <Bot className="w-12 h-12 mb-3 opacity-30" />
              <p>基于当前链路图进行代码问答</p>
              <p className="mt-1 text-xs">选择链路图节点后提问效果更佳</p>
              <p className="mt-2 text-xs text-cyber-muted">对话历史会被自动记忆，可随时切换历史会话</p>
            </div>
          )}

          {messages.map((msg) => (
            <div
              key={msg.id}
              className={`flex gap-3 ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}
            >
              {msg.role === 'assistant' && (
                <div className="w-7 h-7 rounded-lg bg-cyber-primary/20 flex items-center justify-center shrink-0">
                  <Bot className="w-4 h-4 text-cyber-primary" />
                </div>
              )}
              {/* data-no-drag：气泡正文保留文本划选复制，列表空白处可拖动面板 */}
              <div data-no-drag className="max-w-[80%]">
                <div
                  className={`rounded-xl px-4 py-2.5 text-sm leading-relaxed ${
                    msg.role === 'user'
                      ? 'bg-cyber-primary/20 text-cyber-text'
                      : 'bg-cyber-surface text-cyber-text'
                  }`}
                >
                  <div className="whitespace-pre-wrap font-mono text-xs">
                    {msg.role === 'assistant' ? stripBold(msg.content) : msg.content}
                  </div>
                </div>
                {/* 命中历史问答时标注来源（未调用 LLM） */}
                {msg.role === 'assistant' && msg.source === 'history' && (
                  <div className="mt-1 ml-1 flex items-center gap-1 text-[11px] text-cyber-dim">
                    <History className="w-3 h-3" />
                    <span>历史问答命中 · 未调用模型</span>
                  </div>
                )}
                {/* 反馈按钮 (仅 assistant 消息显示) */}
                {msg.role === 'assistant' && msg.dbId && (
                  <div className="flex items-center gap-1 mt-1 ml-1">
                    <button
                      onClick={() => handleFeedback(msg.dbId, 'positive')}
                      className={`p-1 rounded transition-colors ${
                        msg.feedback === 'positive'
                          ? 'text-green-400'
                          : 'text-cyber-dim hover:text-green-400'
                      }`}
                      title="有帮助"
                    >
                      <ThumbsUp className="w-3 h-3" />
                    </button>
                    <button
                      onClick={() => handleFeedback(msg.dbId, 'negative')}
                      className={`p-1 rounded transition-colors ${
                        msg.feedback === 'negative'
                          ? 'text-red-400'
                          : 'text-cyber-dim hover:text-red-400'
                      }`}
                      title="需改进"
                    >
                      <ThumbsDown className="w-3 h-3" />
                    </button>
                  </div>
                )}
              </div>
              {msg.role === 'user' && (
                <div className="w-7 h-7 rounded-lg bg-cyber-accent/20 flex items-center justify-center shrink-0">
                  <User className="w-4 h-4 text-cyber-accent" />
                </div>
              )}
            </div>
          ))}

          {/* 流式输出 */}
          {streaming && currentStreamContent && (
            <div className="flex gap-3">
              <div className="w-7 h-7 rounded-lg bg-cyber-primary/20 flex items-center justify-center shrink-0">
                <Bot className="w-4 h-4 text-cyber-primary" />
              </div>
              <div data-no-drag className="max-w-[80%]">
                <div className="rounded-xl px-4 py-2.5 bg-cyber-surface text-cyber-text text-sm leading-relaxed">
                  <div className="whitespace-pre-wrap font-mono text-xs">{stripBold(currentStreamContent)}</div>
                  <span className="inline-block w-1.5 h-4 bg-cyber-primary animate-pulse ml-0.5" />
                </div>
                {currentSource === 'history' && (
                  <div className="mt-1 ml-1 flex items-center gap-1 text-[11px] text-cyber-dim">
                    <History className="w-3 h-3" />
                    <span>历史问答命中 · 未调用模型</span>
                  </div>
                )}
              </div>
            </div>
          )}

          {streaming && !currentStreamContent && (
            <div className="flex gap-3">
              <div className="w-7 h-7 rounded-lg bg-cyber-primary/20 flex items-center justify-center shrink-0">
                <Bot className="w-4 h-4 text-cyber-primary" />
              </div>
              <div className="flex items-center gap-1 text-cyber-muted text-sm">
                <Loader2 className="w-3 h-3 animate-spin" />
                思考中...
              </div>
            </div>
          )}

          <div ref={messagesEndRef} />
        </div>
      </div>

      {/* 输入区（空白可拖动面板，输入框与按钮本身不参与） */}
      <div className="p-3 border-t border-cyber-border">
        <div className="flex gap-2">
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="询问关于链路图的任何问题..."
            disabled={streaming}
            className="flex-1 bg-cyber-surface border border-cyber-border rounded-lg px-4 py-2.5
                       text-sm text-cyber-text placeholder-cyber-dim
                       focus:outline-none focus:border-cyber-primary/50 focus:ring-1 focus:ring-cyber-primary/20
                       disabled:opacity-50 disabled:cursor-not-allowed"
          />
          <button
            onClick={handleSend}
            disabled={streaming || !input.trim()}
            className="px-4 py-2.5 rounded-lg bg-cyber-primary text-cyber-bg font-medium text-sm
                       hover:bg-cyber-primary/90 transition-colors
                       disabled:opacity-50 disabled:cursor-not-allowed
                       flex items-center gap-1.5"
          >
            <Send className="w-4 h-4" />
          </button>
        </div>
      </div>
    </div>
  );
}
