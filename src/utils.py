"""
utils.py - 通用工具函數
"""

import re
from html.parser import HTMLParser


class _HTMLTextExtractor(HTMLParser):
    """將 HTML 轉為純文字，保留基本換行。"""

    def __init__(self):
        super().__init__()
        self._parts: list[str] = []
        self._skip = False

    def handle_starttag(self, tag, attrs):
        if tag in ("br", "p", "div", "li", "tr"):
            self._parts.append("\n")
        if tag in ("script", "style"):
            self._skip = True

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = False
        if tag in ("p", "div", "table"):
            self._parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self._parts.append(data)

    def get_text(self) -> str:
        text = "".join(self._parts)
        # 移除連續空行
        lines = [line.rstrip() for line in text.splitlines()]
        cleaned: list[str] = []
        prev_blank = False
        for line in lines:
            if not line:
                if not prev_blank:
                    cleaned.append("")
                prev_blank = True
            else:
                cleaned.append(line)
                prev_blank = False
        return "\n".join(cleaned).strip()


def html_to_text(html_content: str) -> str:
    """將 HTML 內容轉為純文字。"""
    if not html_content:
        return ""
    extractor = _HTMLTextExtractor()
    extractor.feed(html_content)
    return extractor.get_text()


def slugify(text: str, max_length: int = 50) -> str:
    """將文字轉為 git branch 安全的 slug。"""
    text = text.lower().strip()
    text = re.sub(r'[\s_:]+', '-', text)
    text = re.sub(r'[^\w\u4e00-\u9fff-]', '', text)
    text = re.sub(r'-{2,}', '-', text)
    text = text.strip('-')
    if len(text) > max_length:
        text = text[:max_length].rstrip('-')
    return text
