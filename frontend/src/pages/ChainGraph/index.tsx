import { useEffect, useRef, useState } from 'react';
import { useParams, useSearchParams, useNavigate } from 'react-router-dom';
import { ArrowLeft, BookOpen, Loader2 } from 'lucide-react';
import { useChainStore } from '../../store';
import ChainGraphView from '../../components/ChainGraph';
import ChatPanel from '../../components/ChatPanel';
import WikiViewer from '../../components/WikiViewer';
import ResizeHandle from '../../components/ResizeHandle';
import { clamp } from '../../utils/resize';

/** 对话面板宽度范围（px）：默认 384，拖左边框在两者之间调整 */
const CHAT_DEFAULT_WIDTH = 384;
const CHAT_MIN_WIDTH = 280;
const CHAT_MAX_WIDTH = 720;

export default function ChainGraphPage() {
  const { repoId } = useParams<{ repoId: string }>();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const endpointId = Number(searchParams.get('endpoint') || 0);

  const symbolId = Number(searchParams.get('symbol') || 0);

  const { expandGraph, expanding, error, graph, loading, loadGraph, clearGraph, selectNode, selectedNodeId } = useChainStore();
  const [showChat, setShowChat] = useState(true);
  // Wiki 文档默认不加载，需手动点击「一键生成文档」
  const [showWiki, setShowWiki] = useState(false);
  // 对话面板宽度（左边框可拖动）。拖动中基于手势起点换算，避免累积误差
  const [chatWidth, setChatWidth] = useState(CHAT_DEFAULT_WIDTH);
  const chatWidthStart = useRef(CHAT_DEFAULT_WIDTH);

  useEffect(() => {
    if (endpointId) {
      loadGraph(endpointId);
    } else if (symbolId && repoId) {
      loadGraph(symbolId, Number(repoId));
    }
    return clearGraph;
  }, [endpointId, symbolId, repoId, loadGraph, clearGraph]);

  const selectedNode = graph?.nodes.find((n) => n.id === selectedNodeId);

  return (
    <div className="h-full flex flex-col">
      {/* 顶栏 */}
      <header className="shrink-0 px-6 py-3 border-b border-cyber-border flex items-center justify-between">
        <div className="flex items-center gap-3">
          <button
            onClick={() => navigate(`/repo/${repoId}`)}
            className="p-1.5 rounded-lg hover:bg-cyber-surface text-cyber-muted hover:text-cyber-text transition-colors"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <div>
            <h1 className="text-base font-semibold text-cyber-text">
              {selectedNode ? selectedNode.name : '调用链路图'}
            </h1>
            {selectedNode && (
              <p className="text-xs text-cyber-dim font-mono select-text">
                {selectedNode.file_path}:{selectedNode.start_line}-{selectedNode.end_line}
              </p>
            )}
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            disabled={!endpointId}
            onClick={() => setShowChat(!showChat)}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${
              showChat
                ? 'bg-cyber-primary/20 text-cyber-primary'
                : 'bg-cyber-surface text-cyber-muted hover:text-cyber-text'
            }`}
          >
            对话面板
          </button>
          <button
            onClick={() => setShowWiki(!showWiki)}
            disabled={!endpointId}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors
                        disabled:opacity-50 ${
                          showWiki
                            ? 'bg-cyber-purple/20 text-cyber-purple'
                            : 'bg-cyber-purple/10 text-cyber-purple hover:bg-cyber-purple/20'
                        }`}
          >
            <BookOpen className="w-3.5 h-3.5" />
            一键生成文档
          </button>
        </div>
      </header>

      {/* 主区域 */}
      <div className="flex-1 flex overflow-hidden">
        {/* 链路图 */}
        <div className="flex-1 relative">
          {loading ? (
            <div className="flex items-center justify-center h-full">
              <Loader2 className="w-10 h-10 text-cyber-primary animate-spin" />
            </div>
          ) : graph ? (
            <ChainGraphView
                  repoId={Number(repoId)}
                onExpand={expandGraph}
                expanding={expanding}
                expandError={error}
              graph={graph}
              onNodeClick={selectNode}
              chatPanel={
                endpointId
                  ? (close) => (
                      <ChatPanel
                        apiEndpointId={endpointId}
                        repoId={Number(repoId)}
                        title="知识问答小助手"
                        onClose={close}
                      />
                    )
                  : undefined
              }
            />
          ) : (
            <div className="flex items-center justify-center h-full text-cyber-dim">
              <p>{error || '请选择入口以查看链路图'}</p>
            </div>
          )}
        </div>

        {/* 对话面板（左边框可拖动调整宽度） */}
        {showChat && endpointId > 0 && (
          <div
            className="relative shrink-0 flex border-l border-cyber-border p-3"
            style={{ width: chatWidth }}
          >
            <ResizeHandle
              orientation="horizontal"
              onStart={() => { chatWidthStart.current = chatWidth; }}
              onResize={({ dx }) =>
                setChatWidth(clamp(chatWidthStart.current - dx, CHAT_MIN_WIDTH, CHAT_MAX_WIDTH))
              }
              title="拖动调整宽度"
              className="absolute -left-1 top-0 bottom-0 w-2 flex items-center justify-center"
            >
              <div className="w-1 h-10 rounded-full bg-cyber-border
                              group-hover:bg-cyber-primary/80 transition-colors" />
            </ResizeHandle>
            <div className="flex-1 min-w-0">
              <ChatPanel apiEndpointId={endpointId} repoId={Number(repoId)} />
            </div>
          </div>
        )}

        {/* Wiki 文档面板：打开后自动加载已有文档，无文档时展示默认提示 */}
        {showWiki && endpointId > 0 && (
          <div className="w-[32rem] shrink-0 border-l border-cyber-border flex flex-col">
            <WikiViewer endpointId={endpointId} onClose={() => setShowWiki(false)} />
          </div>
        )}
      </div>
    </div>
  );
}
