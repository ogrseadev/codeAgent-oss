import { isAxiosError } from 'axios';
import { useState, useEffect, useCallback } from 'react';
import ReactMarkdown from 'react-markdown';
import { Download, Sparkles, Loader2, X } from 'lucide-react';
import { wikiApi } from '../../api';

interface WikiViewerProps {
  endpointId: number;
  initialContent?: string;
  /** 关闭按钮回调（嵌入面板时使用） */
  onClose?: () => void;
}

export default function WikiViewer({ endpointId, initialContent, onClose }: WikiViewerProps) {
  const [content, setContent] = useState(initialContent || '');
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleGenerate = async () => {
    setLoading(true);
    setGenerating(true);
    setError(null);
    try {
      const wiki = await wikiApi.generate({ api_endpoint_id: endpointId });
      setContent(wiki.content);
    } catch (err) {
      if ((isAxiosError(err) && err.code === 'ECONNABORTED') || (err instanceof Error && /timeout/i.test(err.message))) {
        setError('文档生成超时（LLM 处理时间过长），请稍后点击「加载已有」查看，或重试');
      } else {
        setError('文档生成失败，请检查 LLM 配置');
      }
      console.error(err);
    } finally {
      setLoading(false);
      setGenerating(false);
    }
  };

  const handleLoad = useCallback(async (): Promise<boolean> => {
    try {
      const wiki = await wikiApi.get(endpointId);
      setContent(wiki.content);
      return true;
    } catch {
      return false;
    } finally {
      setLoading(false);
    }
  }, [endpointId]);

  // 首次进入：检测是否已生成文档，有则加载，无则展示默认提示
  useEffect(() => {
    let cancelled = false;
    setContent(initialContent || '');
    setLoading(true);
    (async () => {
      const loaded = await handleLoad();
      if (!cancelled && !loaded) setContent('');
    })();
    return () => {
      cancelled = true;
    };
  }, [endpointId, initialContent, handleLoad]);

  const handleExport = () => {
    const blob = new Blob([content], { type: 'text/markdown' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `api-doc-${endpointId}.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="flex flex-col h-full">
      {/* 操作栏 */}
      <div className="flex items-center justify-between px-6 py-3 border-b border-cyber-border">
        <h2 className="text-sm font-semibold text-cyber-text">接口 Wiki 文档</h2>
        <div className="flex gap-2">
          <button
            onClick={handleGenerate}
            disabled={loading}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium
                       bg-cyber-primary/10 text-cyber-primary hover:bg-cyber-primary/20 transition-colors
                       disabled:opacity-50"
          >
            {loading ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <Sparkles className="w-3.5 h-3.5" />
            )}
            {content ? '重新生成' : '一键生成'}
          </button>
          {content && (
            <button
              onClick={handleExport}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium
                         bg-cyber-surface text-cyber-muted hover:text-cyber-text transition-colors"
            >
              <Download className="w-3.5 h-3.5" />
              导出
            </button>
          )}
          {onClose && (
            <button
              onClick={onClose}
              className="p-1.5 rounded-lg text-cyber-dim hover:text-cyber-text hover:bg-cyber-surface transition-colors"
              title="关闭文档面板"
            >
              <X className="w-4 h-4" />
            </button>
          )}
        </div>
      </div>

      {/* 文档内容 */}
      <div className="flex-1 overflow-y-auto p-6">
        {loading && (
          <div className="flex flex-col items-center justify-center py-20">
            <Loader2 className="w-10 h-10 text-cyber-primary animate-spin mb-4" />
            {generating ? (
              <>
                <p className="text-cyber-muted text-sm">AI 正在基于链路图生成文档...</p>
                <p className="text-cyber-dim text-xs mt-2">链路分析 + 文档生成通常需要 1~3 分钟，请耐心等待</p>
              </>
            ) : (
              <p className="text-cyber-muted text-sm">正在加载文档...</p>
            )}
          </div>
        )}

        {error && (
          <div className="bg-cyber-danger/10 border border-cyber-danger/30 rounded-lg p-4 text-cyber-danger text-sm">
            {error}
          </div>
        )}

        {!loading && !content && !error && (
          <div className="flex flex-col items-center justify-center py-20 text-cyber-dim">
            <p className="text-lg mb-2">暂无文档</p>
            <p className="text-sm">该接口尚未生成文档，点击「一键生成」基于链路图生成（含出入参与内部执行逻辑）</p>
          </div>
        )}

        {content && !loading && (
          <div className="markdown-body max-w-none">
            <ReactMarkdown>{content}</ReactMarkdown>
          </div>
        )}
      </div>
    </div>
  );
}
