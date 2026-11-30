import { useCallback, useRef, useState } from 'react';
import ResizeHandle from '../ResizeHandle';
import { clamp, type ResizeDelta } from '../../utils/resize';

interface FloatingBoxProps {
  children: React.ReactNode;
  /** 初始宽度 px，默认 400（左右边可拖动调整） */
  defaultWidth?: number;
  /** 初始高度 px，默认 540（底边可拖动调整） */
  defaultHeight?: number;
  /** 最小宽度 px，默认 320 */
  minWidth?: number;
  /** 最小高度 px，默认 360 */
  minHeight?: number;
  /** 初始定位：距视口右/下边缘 px */
  right?: number;
  bottom?: number;
  /** 层级，默认 50 */
  zIndex?: number;
}

/** 可缩放的边：bottom=调高，left/right=调宽 */
type ResizeEdge = 'bottom' | 'left' | 'right';

/** 视口边距：缩放时不让面板完全贴边/出界 */
const VIEWPORT_MARGIN = 8;

/**
 * 通用浮动容器：初始锚定视口右下，可拖拽移动、底边调高、左右边调宽。
 *
 * 拖拽区域：面板任意位置（贴近桌面窗口体验），以下区域排除——
 * - 交互元素（button/input/textarea/select/a）
 * - 标记 [data-no-drag] 的功能区（消息列表/输入区等，保留滚动与文本划选）
 *
 * 定位实现说明：拖拽不写 left/top（当祖先元素带 backdrop-filter/transform
 * 或处于全屏层时，fixed 的定位基准不再是视口，写入视口坐标会错位跳变），
 * 而是保留初始 right/bottom 锚定、叠加 transform: translate 位移——
 * translate 相对元素自身，任何定位基准下都精确跟手。
 *
 * 横向缩放说明：容器是 right 锚定，改宽度时右边界默认不动——
 * 拖左边改宽度天然跟手（左边界左移）；拖右边则须同步补偿 translate 位移
 * （offset.x += 宽度增量），才能让左边界钉住、右边界跟手。
 */
export default function FloatingBox({
  children,
  defaultWidth = 400,
  defaultHeight = 540,
  minWidth = 320,
  minHeight = 360,
  right = 24,
  bottom = 24,
  zIndex = 50,
}: FloatingBoxProps) {
  const rootRef = useRef<HTMLDivElement>(null);
  // 相对初始锚定位置的累计位移（px）
  const [offset, setOffset] = useState<{ x: number; y: number } | null>(null);
  const [size, setSize] = useState({ w: defaultWidth, h: defaultHeight });
  // 手势开始时的尺寸/位置快照：拖动过程中始终基于起点换算，避免累积误差
  const startRef = useRef<{
    w: number; h: number; ox: number; oy: number; left: number; right: number;
  } | null>(null);

  const onPointerDown = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      const target = e.target as HTMLElement;
      // 交互元素与标记 [data-no-drag] 的功能区不触发拖拽
      if (target.closest('button, input, textarea, select, a')) return;
      if (target.closest('[data-no-drag]')) return;
      const root = rootRef.current;
      if (!root) return;
      e.preventDefault();

      // 拖拽开始时的实际视口位置（已含历史位移）
      const baseRect = root.getBoundingClientRect();
      const startOffset = offset ?? { x: 0, y: 0 };
      const startX = e.clientX;
      const startY = e.clientY;
      // 捕获指针：快速拖出面板范围仍持续跟踪
      root.setPointerCapture(e.pointerId);

      const onMove = (ev: PointerEvent) => {
        let dx = startOffset.x + (ev.clientX - startX);
        let dy = startOffset.y + (ev.clientY - startY);
        // 钳制在视口内：预测应用新位移后的位置（baseRect 已含 startOffset）
        const predX = baseRect.left + (dx - startOffset.x);
        const predY = baseRect.top + (dy - startOffset.y);
        if (predX < 0) dx -= predX;
        if (predX > window.innerWidth - 60) dx -= predX - (window.innerWidth - 60);
        if (predY < 0) dy -= predY;
        if (predY > window.innerHeight - 48) dy -= predY - (window.innerHeight - 48);
        setOffset({ x: dx, y: dy });
      };
      const onUp = () => {
        root.removeEventListener('pointermove', onMove);
        root.removeEventListener('pointerup', onUp);
        root.removeEventListener('pointercancel', onUp);
      };
      root.addEventListener('pointermove', onMove);
      root.addEventListener('pointerup', onUp);
      root.addEventListener('pointercancel', onUp);
    },
    [offset],
  );

  /** 手势开始：快照当前尺寸与视口位置 */
  const onResizeStart = useCallback(() => {
    const rect = rootRef.current?.getBoundingClientRect();
    startRef.current = {
      w: size.w,
      h: size.h,
      ox: offset?.x ?? 0,
      oy: offset?.y ?? 0,
      left: rect?.left ?? 0,
      right: rect?.right ?? 0,
    };
  }, [size.w, size.h, offset]);

  /** 拖动中：基于快照换算新尺寸 */
  const onResize = useCallback(
    (edge: ResizeEdge) =>
      ({ dx, dy }: ResizeDelta) => {
        const s = startRef.current;
        if (!s) return;

        if (edge === 'bottom') {
          setSize((prev) => ({
            ...prev,
            h: clamp(s.h + dy, minHeight, window.innerHeight - 48),
          }));
          return;
        }

        // 宽度上限：受视口限制，且不能吃掉另一侧的空间——
        // 拖左边时右边界不动（上限=右边界到视口左侧），拖右边时左边界不动（上限=左边界到视口右侧）
        const maxW = Math.min(
          edge === 'left' ? s.right - VIEWPORT_MARGIN : window.innerWidth - s.left - VIEWPORT_MARGIN,
          window.innerWidth - 48,
        );
        const nextW = clamp(edge === 'left' ? s.w - dx : s.w + dx, minWidth, maxW);
        setSize((prev) => ({ ...prev, w: nextW }));

        // 右锚定：拖右边改宽度时必须补偿位移，否则右边界不动、左边界乱跑
        if (edge === 'right') {
          setOffset({ x: s.ox + (nextW - s.w), y: s.oy });
        }
      },
    [minHeight, minWidth],
  );

  return (
    <div
      ref={rootRef}
      onPointerDown={onPointerDown}
      onDragStart={(e) => e.preventDefault()}
      className="fixed flex flex-col rounded-xl overflow-hidden shadow-2xl
                 cursor-grab active:cursor-grabbing touch-none
                 [&_[data-no-drag]]:cursor-auto [&_[data-no-drag]]:touch-auto"
      style={{
        width: size.w,
        height: size.h,
        zIndex,
        right,
        bottom,
        transform: offset ? `translate(${offset.x}px, ${offset.y}px)` : undefined,
      }}
    >
      {children}

      {/* 左边缩放手柄：竖向 grip，按住左右拖动调整宽度 */}
      <ResizeHandle
        orientation="horizontal"
        onStart={onResizeStart}
        onResize={onResize('left')}
        title="拖动调整宽度"
        className="absolute left-0 top-0 bottom-3 w-2 flex items-center justify-center"
      >
        <div className="w-1 h-10 rounded-full bg-cyber-border
                        group-hover:bg-cyber-primary/80 transition-colors" />
      </ResizeHandle>

      {/* 右边缩放手柄 */}
      <ResizeHandle
        orientation="horizontal"
        onStart={onResizeStart}
        onResize={onResize('right')}
        title="拖动调整宽度"
        className="absolute right-0 top-0 bottom-3 w-2 flex items-center justify-center"
      >
        <div className="w-1 h-10 rounded-full bg-cyber-border
                        group-hover:bg-cyber-primary/80 transition-colors" />
      </ResizeHandle>

      {/* 底边缩放手柄：居中 grip 指示条，按住上下拖动调整高度。
          渲染在左右手柄之后，四角重叠区归底边（优先调整高度） */}
      <ResizeHandle
        onStart={onResizeStart}
        onResize={onResize('bottom')}
        title="拖动调整高度"
        className="absolute inset-x-0 bottom-0 h-3 flex items-center justify-center"
      >
        <div className="w-10 h-1 rounded-full bg-cyber-border
                        group-hover:bg-cyber-primary/80 transition-colors" />
      </ResizeHandle>
    </div>
  );
}
