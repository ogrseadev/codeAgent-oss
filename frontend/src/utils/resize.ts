/** 缩放交互公共类型与工具 */

/** 相对手势起点的累计位移（px） */
export interface ResizeDelta {
  dx: number;
  dy: number;
}

export const clamp = (v: number, min: number, max: number) =>
  Math.min(Math.max(v, min), Math.max(max, min));
