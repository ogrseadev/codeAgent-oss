import { useState } from 'react';
import { Copy, Check } from 'lucide-react';

interface CopyButtonProps {
  /** 要复制的文本 */
  text: string;
  /** 悬浮提示文案 */
  title?: string;
  className?: string;
}

/** 复制按钮：点击复制文本，1.5s 内显示成功状态；阻止事件冒泡避免触发所在行点击 */
export default function CopyButton({ text, title = '复制接口路径', className = '' }: CopyButtonProps) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async (e: React.MouseEvent) => {
    e.stopPropagation();
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      // clipboard API 不可用（非 https/localhost）时降级
      const textarea = document.createElement('textarea');
      textarea.value = text;
      textarea.style.position = 'fixed';
      textarea.style.opacity = '0';
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand('copy');
      document.body.removeChild(textarea);
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  return (
    <button
      onClick={handleCopy}
      title={copied ? '已复制' : title}
      className={`inline-flex items-center justify-center p-1.5 rounded-md transition-colors shrink-0 ${
        copied
          ? 'text-cyber-success'
          : 'text-cyber-dim hover:text-cyber-primary hover:bg-cyber-surface'
      } ${className}`}
    >
      {copied ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
    </button>
  );
}
