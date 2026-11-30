import { useCallback } from 'react';
import type { ResizeDelta } from '../../utils/resize';

interface ResizeHandleProps {
  /** horizontal=左右拖动改宽度；vertical=上下拖动改高度 */
  orientation?: 'horizontal' | 'vertical';
  /** 手势开始：父组件在此快照起始尺寸 / 位置 */
  onStart?: () => void;
  /** 拖动中：回调相对手势起点的累计位移，由父组件换算成新尺寸 */
  onResize: (delta: ResizeDelta) => void;
  title?: string;
  /** 定位与尺寸类名（absolute 定位到父容器的某条边） */
  className?: string;
  children?: React.ReactNode;
}

/**
 * 缩放手柄原语：只负责「按住 -> 持续上报位移」，不关心尺寸怎么算。
 *
 * - 阻止冒泡，避免同时触发 FloatingBox 的整体拖拽
 * - setPointerCapture：指针快速移出手柄范围仍持续跟踪
 * - touch-none：触摸设备拖动时不触发页面滚动
 * - 自带 group 类，子元素可用 group-hover 做高亮
 */
export default function ResizeHandle({
  orientation = 'vertical',
  onStart,
  onResize,
  title,
  className,
  children,
}: ResizeHandleProps) {
  const onPointerDown = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      e.preventDefault();
      e.stopPropagation();
      const el = e.currentTarget as HTMLDivElement;
      const startX = e.clientX;
      const startY = e.clientY;
      el.setPointerCapture(e.pointerId);
      onStart?.();

      const onMove = (ev: PointerEvent) => {
        onResize({ dx: ev.clientX - startX, dy: ev.clientY - startY });
      };
      const onUp = () => {
        el.removeEventListener('pointermove', onMove);
        el.removeEventListener('pointerup', onUp);
        el.removeEventListener('pointercancel', onUp);
      };
      el.addEventListener('pointermove', onMove);
      el.addEventListener('pointerup', onUp);
      el.addEventListener('pointercancel', onUp);
    },
    [onStart, onResize],
  );

  return (
    <div
      onPointerDown={onPointerDown}
      title={title}
      className={`group z-10 touch-none ${
        orientation === 'horizontal' ? 'cursor-ew-resize' : 'cursor-ns-resize'
      } ${className ?? ''}`}
    >
      {children}
    </div>
  );
}
