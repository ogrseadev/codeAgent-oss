const STORAGE_KEY = 'favorite_endpoint_ids';

let cached: Set<number> | null = null;
const listeners = new Set<() => void>();

function readFromStorage(): Set<number> {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    const arr = raw ? JSON.parse(raw) : [];
    return new Set(Array.isArray(arr) ? arr.filter((v) => typeof v === 'number') : []);
  } catch {
    return new Set();
  }
}

function persist(ids: Set<number>) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify([...ids]));
  } catch {
    // 忽略存储异常（隐私模式等）
  }
}

/** 订阅收藏变化（供 useSyncExternalStore 使用） */
export function subscribeFavorites(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** 获取收藏接口 ID 集合（快照引用稳定，变更时返回新集合） */
export function getFavoriteSnapshot(): Set<number> {
  if (cached === null) {
    cached = readFromStorage();
  }
  return cached;
}

/** 切换接口收藏状态，返回切换后是否已收藏 */
export function toggleFavoriteEndpoint(id: number): boolean {
  const ids = new Set(getFavoriteSnapshot());
  const favored = !ids.has(id);
  if (favored) {
    ids.add(id);
  } else {
    ids.delete(id);
  }
  cached = ids;
  persist(ids);
  listeners.forEach((l) => l());
  return favored;
}
