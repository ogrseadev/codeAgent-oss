import { useParams, useSearchParams, useNavigate } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import WikiViewer from '../../components/WikiViewer';

export default function WikiDocPage() {
  const { repoId } = useParams<{ repoId: string }>();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const endpointId = Number(searchParams.get('endpoint') || 0);

  return (
    <div className="h-full flex flex-col">
      {/* 顶栏 */}
      <header className="shrink-0 px-6 py-3 border-b border-cyber-border">
        <div className="flex items-center gap-3">
          <button
            onClick={() => navigate(`/repo/${repoId}`)}
            className="p-1.5 rounded-lg hover:bg-cyber-surface text-cyber-muted hover:text-cyber-text transition-colors"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <h1 className="text-base font-semibold text-cyber-text">接口 Wiki 文档</h1>
        </div>
      </header>

      {/* 文档内容 */}
      <div className="flex-1 overflow-hidden">
        {endpointId ? (
          <WikiViewer endpointId={endpointId} />
        ) : (
          <div className="flex items-center justify-center h-full text-cyber-dim">
            <p>请先选择一个接口</p>
          </div>
        )}
      </div>
    </div>
  );
}
