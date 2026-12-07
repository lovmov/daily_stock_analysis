# -*- coding: utf-8 -*-
"""
Server酱3 发送提醒服务

职责：
1. 通过 Server酱3 API 发送 Server酱3 消息
"""
import logging
from typing import Optional
import requests
from datetime import datetime
import re

from src.config import Config
from src.formatters import strip_hidden_markdown_metadata


logger = logging.getLogger(__name__)


class Serverchan3Sender:
    
    def __init__(self, config: Config):
        """
        初始化 Server酱3 配置

        Args:
            config: 配置对象
        """
        self._serverchan3_sendkey = getattr(config, 'serverchan3_sendkey', None)
        
    # Server酱 desp 字段有长度上限（超出会返回 400 Data too long），
    # 长报告按字节切分为多条推送，避免整条被拒。
    _MAX_CHUNK_BYTES = 30000
    _MAX_CHUNKS = 4

    @classmethod
    def _split_by_bytes(cls, text: str) -> list:
        if not text:
            return [""]
        chunks = []
        buf = []
        buf_bytes = 0
        for line in text.split("\n"):
            line_bytes = (line + "\n").encode("utf-8")
            if buf and buf_bytes + len(line_bytes) > cls._MAX_CHUNK_BYTES:
                chunks.append("\n".join(buf))
                buf = [line]
                buf_bytes = len(line_bytes)
            else:
                buf.append(line)
                buf_bytes += len(line_bytes)
        if buf:
            chunks.append("\n".join(buf))
        return chunks or [""]

    def send_to_serverchan3(
        self,
        content: str,
        title: Optional[str] = None,
        *,
        timeout_seconds: Optional[float] = None,
    ) -> bool:
        """
        推送消息到 Server酱3

        Server酱3 API 格式：
        POST https://sctapi.ftqq.com/{sendkey}.send
        或
        POST https://{num}.push.ft07.com/send/{sendkey}.send
        {
            "title": "消息标题",
            "desp": "消息内容",
            "options": {}
        }

        Server酱3 特点：
        - 国内推送服务，支持多家国产系统推送通道，可无后台推送
        - 简单易用的 API 接口

        Args:
            content: 消息内容（Markdown 格式）
            title: 消息标题（可选）

        Returns:
            是否发送成功
        """
        if not self._serverchan3_sendkey:
            logger.warning("Server酱3 SendKey 未配置，跳过推送")
            return False

        # 处理消息标题
        if title is None:
            date_str = datetime.now().strftime('%Y-%m-%d')
            title = f"📈 股票分析报告 - {date_str}"
        sanitized_content = strip_hidden_markdown_metadata(content).strip()

        try:
            # 根据 sendkey 格式构造 URL
            sendkey = self._serverchan3_sendkey
            if sendkey.startswith('sctp'):
                match = re.match(r'sctp(\d+)t', sendkey)
                if match:
                    num = match.group(1)
                    url = f"https://{num}.push.ft07.com/send/{sendkey}.send"
                else:
                    logger.error("Invalid sendkey format for sctp")
                    return False
            else:
                url = f"https://sctapi.ftqq.com/{sendkey}.send"

            headers = {'Content-Type': 'application/json;charset=utf-8'}

            # 长内容分片，避免单条 desp 超过服务端字段上限
            chunks = self._split_by_bytes(sanitized_content)
            if len(chunks) > self._MAX_CHUNKS:
                kept = chunks[: self._MAX_CHUNKS]
                kept[-1] = kept[-1] + "\n\n> ⚠️ 内容过长已截断，完整报告见 GitHub Actions Artifacts。"
                chunks = kept
            total = len(chunks)
            all_ok = True
            for idx, chunk in enumerate(chunks, 1):
                chunk_title = title if total == 1 else f"{title}（{idx}/{total}）"
                params = {'title': chunk_title, 'desp': chunk, 'options': {}}
                response = requests.post(url, json=params, headers=headers, timeout=timeout_seconds or 10)
                if response.status_code == 200:
                    result = response.json()
                    logger.info(f"Server酱3 消息发送成功({idx}/{total}): {result}")
                else:
                    logger.error(f"Server酱3 请求失败({idx}/{total}): HTTP {response.status_code}")
                    logger.error(f"响应内容: {response.text}")
                    all_ok = False
            return all_ok

        except Exception as e:
            logger.error(f"发送 Server酱3 消息失败: {e}")
            import traceback
            logger.debug(traceback.format_exc())
            return False
