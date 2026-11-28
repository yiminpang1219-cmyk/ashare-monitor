"""HTTP 请求封装：超时、重试、退避、SSL 兼容与结果留痕。

注意：本文件不修改任何行情数字，只负责把源站原始响应取回来。
"""

import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from config import USER_AGENT


class FetchError(Exception):
    """数据源不可用或响应无法解析。"""

    def __init__(self, message, source="", attempts=0):
        super().__init__(message)
        self.source = source
        self.attempts = attempts


class HttpClient:
    def __init__(self, timeout=45, retries=3, pause=1.0):
        self.timeout = timeout
        self.retries = retries
        self.pause = pause
        self._ctx_strict = ssl.create_default_context()
        self._ctx_compat = ssl.create_default_context()
        self._ctx_compat.check_hostname = False
        self._ctx_compat.verify_mode = ssl.CERT_NONE
        self.ssl_compat_used = False

    def get_text(self, url, source="", headers=None):
        """返回响应文本；失败时抛出异常，绝不返回空字符串冒充成功。"""
        hdrs = {"User-Agent": USER_AGENT, "Accept": "*/*"}
        if headers:
            hdrs.update(headers)
        last_err = None
        for attempt in range(1, self.retries + 1):
            for ctx_name, ctx in (("strict", self._ctx_strict), ("compat", self._ctx_compat)):
                try:
                    req = urllib.request.Request(url, headers=hdrs)
                    with urllib.request.urlopen(req, timeout=self.timeout, context=ctx) as resp:
                        text = resp.read().decode("utf-8", errors="replace")
                    if not text.strip():
                        raise FetchError("空响应", source, attempt)
                    if ctx_name == "compat":
                        self.ssl_compat_used = True
                    return text
                except urllib.error.HTTPError as exc:
                    last_err = f"HTTP {exc.code}"
                    # 4xx/5xx 重试意义有限，但仍给一次机会
                    if exc.code in (400, 403, 404):
                        break
                except Exception as exc:  # noqa: BLE001 - 网络异常类型众多，统一记录
                    last_err = f"{type(exc).__name__}: {exc}"
            if attempt < self.retries:
                time.sleep(self.pause * attempt)
        raise FetchError(f"请求失败（{last_err}）url={url[:120]}", source, self.retries)

    def get_json(self, url, source="", headers=None):
        text = self.get_text(url, source=source, headers=headers)
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise FetchError(f"JSON 解析失败: {exc}", source) from exc


def build_url(base, params):
    """用 urllib 编码参数，避免手工拼接造成过滤或转义错误。"""
    return base + "?" + urllib.parse.urlencode(params)
