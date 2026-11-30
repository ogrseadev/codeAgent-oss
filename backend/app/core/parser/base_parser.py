from abc import ABC, abstractmethod
from typing import Optional
from pathlib import Path


class BaseParser(ABC):
    """代码解析器基类"""

    language: str = "unknown"

    @abstractmethod
    def parse_file(self, file_path: str, rel_path: str, repo_id: int) -> list[dict]:
        """解析单个文件，返回符号列表"""
        pass

    def read_file(self, file_path: str) -> Optional[str]:
        """读取文件内容"""
        try:
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                return f.read()
        except Exception:
            return None

    def get_code_snippet(self, source: str, start_line: int, end_line: int, max_lines: int = 30) -> str:
        """提取代码片段"""
        lines = source.split("\n")
        start = max(0, start_line - 1)
        end = min(len(lines), end_line)
        snippet_lines = lines[start:end]
        if len(snippet_lines) > max_lines:
            snippet_lines = snippet_lines[:max_lines]
            snippet_lines.append(f"  ... ({end - start - max_lines} more lines)")
        return "\n".join(snippet_lines)
