import type { ApiEndpoint } from '../types';

export interface ModuleGroup {
  module: string;
  endpoints: ApiEndpoint[];
}

/** 接口所属功能模块：优先类名（控制器/类），否则取路由首个有语义的非参数段（跳过 api/版本号） */
export function endpointModule(ep: ApiEndpoint): string {
  if (ep.core_module) return ep.core_module;
  if (ep.class_name) return ep.class_name;
  const segments = (ep.route_path || '').split('/').filter(Boolean);
  for (const seg of segments) {
    if (seg.startsWith('{')) continue;
    if (seg.toLowerCase() === 'api' || /^v\d+$/i.test(seg)) continue;
    return seg;
  }
  return '其他';
}

/** 按功能模块分组（保持入参顺序，后端已按模块排序） */
export function groupEndpointsByModule(endpoints: ApiEndpoint[]): ModuleGroup[] {
  const map = new Map<string, ModuleGroup>();
  const groups: ModuleGroup[] = [];
  for (const ep of endpoints) {
    const module = endpointModule(ep);
    let group = map.get(module);
    if (!group) {
      group = { module, endpoints: [] };
      map.set(module, group);
      groups.push(group);
    }
    group.endpoints.push(ep);
  }
  return groups;
}

const FRAMEWORK_LABELS: Record<string, string> = {
  spring_mvc: 'Spring MVC',
  spring_bean: 'Bean',
  spring_lifecycle: '生命周期',
  spring_event: '事件',
  spring_scheduled: '定时任务',
  extension_point: '扩展点',
  spring_feign: 'Feign',
  dubbo_rpc: 'Dubbo RPC',
};

/** 框架类型标签（用于接口行上的小徽章） */
export function frameworkLabel(ep: ApiEndpoint): string | null {
  if (!ep.framework) return null;
  return FRAMEWORK_LABELS[ep.framework] || ep.framework;
}

/**
 * 接口简要说明：优先方法注释描述（Javadoc/docstring），否则回退 类.方法 或 方法名
 * 历史数据的 description 为 "METHOD /path" 占位格式（与路径重复），过滤掉不作为说明
 */
export function endpointBrief(ep: ApiEndpoint): string {
  if (ep.description && !/^[A-Z]+\s+\//.test(ep.description)) return ep.description;
  const segments = (ep.route_path || '').split('/').filter(Boolean);
  const method = segments.length > 0 ? segments[segments.length - 1] : '';
  if (ep.class_name && method) return `${ep.class_name}.${method}`;
  if (ep.class_name) return ep.class_name;
  if (method && !method.startsWith('{')) return method;
  return '';
}
