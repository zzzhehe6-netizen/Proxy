"""Client Kira AI (OpenAI-compatible: /chat/completions, /models).

Model mặc định: deepseek-v4-pro (đổi bằng env KIRA_MODEL hoặc trên trang cấu hình).
Hỗ trợ function calling theo chuẩn OpenAI tools.
"""
import json
import urllib.error
import urllib.request

from . import config
from .config import KIRA_BASE_URL

USER_AGENT = "kira-lab/1.0"


class LLMError(Exception):
    pass


def _post(url, key, payload, timeout):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "replace")[:500]
        except Exception:
            pass
        if e.code == 401:
            raise LLMError("HTTP 401: API key Kira sai hoặc đã bị thu hồi.")
        if e.code == 402:
            raise LLMError("HTTP 402: tài khoản Kira hết số dư/hạn mức. %s" % (body or ""))
        if e.code == 403:
            raise LLMError("HTTP 403: key không có quyền với model này. %s" % (body or ""))
        if e.code == 429:
            raise LLMError("HTTP 429: bị giới hạn tốc độ. Thử lại sau ít phút. %s" % (body or ""))
        raise LLMError("HTTP %s: %s" % (e.code, body or e.reason))
    except urllib.error.URLError as e:
        raise LLMError("Không kết nối được Kira AI: %s" % e.reason)
    except Exception as e:
        raise LLMError("Lỗi gọi Kira AI: %s" % e)


def complete(cfg, messages, tools=None, timeout=120):
    """Trả về message dict của assistant: {"role","content","tool_calls"?}."""
    base, key, model = config.active(cfg)
    if not base or not key or not model:
        raise LLMError("Thiếu API key / model của Kira AI")
    payload = {
        "model": model,
        "messages": messages,
        "temperature": float(cfg.get("temperature") or 0.7),
        "stream": False,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    try:
        data = _post(base + "/chat/completions", key, payload, timeout)
    except LLMError:
        if tools:
            # Model không hỗ trợ tools -> thử lại ở chế độ chat thường
            payload.pop("tools", None)
            payload.pop("tool_choice", None)
            data = _post(base + "/chat/completions", key, payload, timeout)
        else:
            raise
    try:
        msg = data["choices"][0]["message"]
    except Exception:
        raise LLMError("Phản hồi API không đúng định dạng: %s" % json.dumps(data)[:300])
    if not isinstance(msg, dict):
        raise LLMError("Phản hồi API không hợp lệ")
    content = msg.get("content")
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    msg["content"] = (content or "").strip()
    return msg


def chat(cfg, messages, timeout=120):
    msg = complete(cfg, messages, tools=None, timeout=timeout)
    text = msg.get("content") or ""
    if not text:
        raise LLMError("API trả về nội dung rỗng")
    return text


def ping(cfg, timeout=30):
    chat(cfg, [{"role": "user", "content": "ping"}], timeout=timeout)
    return True


def fetch_models(key, base=None, timeout=10):
    key = (key or "").strip()
    if not key:
        return []
    base = (base or KIRA_BASE_URL).rstrip("/")
    req = urllib.request.Request(
        base + "/models",
        headers={"Authorization": "Bearer " + key, "User-Agent": USER_AGENT},
    )
    out = []
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        items = data.get("data") if isinstance(data, dict) else data
        if isinstance(data, dict) and items is None:
            items = data.get("models")
        for it in items or []:
            mid = it if isinstance(it, str) else str(it.get("id") or it.get("model") or "")
            mid = mid.strip()
            if mid and not any(w in mid.lower() for w in (
                    "embed", "whisper", "tts", "image", "dall", "audio", "video", "speech", "rerank")):
                if mid not in out:
                    out.append(mid)
    except Exception:
        out = []
    return out
