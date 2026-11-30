import type { ChainGraph } from '../types';

type Attribute = {key: string; value?: {stringValue?: string; intValue?: number | string}};
type Span = {name?: string; spanId: string; traceId: string; parentSpanId?: string; links?: {traceId: string; spanId: string}[]; attributes?: Attribute[]};
export type TraceSpan = {span: Span; commit?: string; service: string};

function value(attrs: Attribute[] | undefined, key: string) {
  const item = attrs?.find(a => a.key === key)?.value;
  return item?.stringValue ?? item?.intValue?.toString();
}

export function readTrace(json: string): TraceSpan[] {
  const input = JSON.parse(json);
  if (!Array.isArray(input?.resourceSpans)) throw new Error('请选择 OTLP JSON 格式的 trace');
  const spans: TraceSpan[] = [];
  for (const resource of input.resourceSpans) {
    const attrs = resource.resource?.attributes;
    const commit = value(attrs, 'vcs.ref.head.revision') ?? value(attrs, 'vcs.repository.ref.revision');
    for (const scope of resource.scopeSpans ?? []) {
      for (const span of scope.spans ?? []) {
        if (typeof span.traceId !== 'string' || typeof span.spanId !== 'string') continue;
        spans.push({span, commit, service:value(attrs, 'service.name') ?? '未知服务'});
      }
    }
  }
  if (!spans.length) throw new Error('文件中没有可读取的 span');
  return spans;
}

export function matchTrace(graph: ChainGraph, spans: TraceSpan[]) {
  const observed = new Set<string>();
  const connections = new Set<string>();
  const bySpan = new Map<string, string>();
  for (const {span, commit} of spans) {
    if (commit && graph.analysis_commit && commit !== graph.analysis_commit) continue;
    const file = (value(span.attributes, 'code.file.path') ?? value(span.attributes, 'code.filepath'))?.split('\\').join('/');
    const name = value(span.attributes, 'code.function.name') ?? value(span.attributes, 'code.function');
    const line = Number(value(span.attributes, 'code.line.number') ?? value(span.attributes, 'code.lineno'));
    if (!file || (!name && !line)) continue;
    const matches = graph.nodes.filter(n => /^sym_\d+$/.test(n.id) &&
      (file === n.file_path || file.endsWith('/' + n.file_path)) &&
      (!name || name === n.name || name.endsWith('.' + n.name)) &&
      (!line || (line >= n.start_line && line <= n.end_line)));
    if (matches.length === 1) {
      observed.add(matches[0].id);
      bySpan.set(span.traceId + ':' + span.spanId, matches[0].id);
    }
  }
  for (const {span} of spans) {
    const parent = bySpan.get(span.traceId + ':' + span.parentSpanId);
    const child = bySpan.get(span.traceId + ':' + span.spanId);
    if (parent && child) connections.add(parent + ':' + child);
  }
  return {observed, connections, matched: bySpan.size};
}
