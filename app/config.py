"""Cấu hình Kira Studio. Mọi secret chỉ sống trong tiến trình chính (parent).

Bảo vệ API key:
- config.json nằm trong DATA_DIR quyền 0700, file 0600 (chỉ user app đọc được).
- Sandbox Python chạy bằng user 65534 (nobody) khi app chạy root, env rỗng,
  nên code người dùng không đọc được config hay env.
- Web chỉ trả bản mask, không bao giờ trả full key.
"""
import json
import os
import threading

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.environ.get("DATA_DIR", os.path.join(BASE_DIR, "data"))
CONFIG_PATH = os.environ.get("CONFIG_PATH", os.path.join(DATA_DIR, "config.json"))
WORKSPACE_ROOT = os.path.join(DATA_DIR, "workspaces")

KIRA_BASE_URL = os.environ.get("KIRA_BASE_URL", "https://kiraai.vn/api/v1").rstrip("/")
KIRA_MODEL_DEFAULT = "deepseek-v4-pro"

DEFAULTS = {
    "bot_token": "",
    "kira_api_key": "",
    "kira_model": KIRA_MODEL_DEFAULT,
    "system_prompt": "",
    "admin_id": "",
    "language": "vi",
    "max_history": 12,
    "temperature": 0.7,
    # quota
    "daily_limit": 60,
    "py_daily_limit": 40,
    "py_timeout": 10,
    # sandbox Python cho mọi user (mặc định bật), vẫn có thể tắt
    "sandbox_enabled": True,
    "tools_enabled": True,
    "max_code_chars": 8000,
}

_lock = threading.RLock()
_cache = None


def _ensure_dir():
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(WORKSPACE_ROOT, exist_ok=True)
    try:
        os.chmod(DATA_DIR, 0o700)
    except Exception:
        pass


def _read_file():
    cfg = dict(DEFAULTS)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f) or {})
        except Exception:
            pass
    for legacy in ("provider", "base_url", "api_key", "model", "ashana_api_key",
                   "ashana_base_url", "ashana_model", "ashna_api_key"):
        cfg.pop(legacy, None)
    return cfg


def load():
    global _cache
    with _lock:
        if _cache is not None:
            return dict(_cache)
        cfg = _read_file()
        env = os.environ
        if env.get("BOT_TOKEN"):
            cfg["bot_token"] = env["BOT_TOKEN"].strip()
        if env.get("KIRA_API_KEY"):
            cfg["kira_api_key"] = env["KIRA_API_KEY"].strip()
        if env.get("KIRA_MODEL"):
            cfg["kira_model"] = env["KIRA_MODEL"].strip()
        if env.get("ADMIN_ID"):
            cfg["admin_id"] = env["ADMIN_ID"].strip()
        if env.get("SANDBOX_ENABLED"):
            cfg["sandbox_enabled"] = env["SANDBOX_ENABLED"].strip() == "1"
        for key, cast in (("DAILY_LIMIT", "daily_limit"), ("PY_DAILY_LIMIT", "py_daily_limit"),
                          ("PY_TIMEOUT", "py_timeout")):
            if env.get(key):
                try:
                    cfg[cast] = max(0, int(env[key]))
                except Exception:
                    pass
        _cache = cfg
        return dict(cfg)


def save(updates):
    global _cache
    with _lock:
        cfg = _read_file()
        for k, v in updates.items():
            if k in DEFAULTS:
                cfg[k] = v
        cfg["bot_token"] = str(cfg.get("bot_token") or "").strip()
        cfg["kira_api_key"] = str(cfg.get("kira_api_key") or "").strip()
        cfg["kira_model"] = str(cfg.get("kira_model") or KIRA_MODEL_DEFAULT).strip()
        cfg["system_prompt"] = str(cfg.get("system_prompt") or "").strip()
        cfg["sandbox_enabled"] = bool(cfg.get("sandbox_enabled"))
        cfg["tools_enabled"] = bool(cfg.get("tools_enabled"))
        for k, default in (("daily_limit", 60), ("py_daily_limit", 40), ("py_timeout", 10),
                           ("max_history", 12), ("max_code_chars", 8000)):
            try:
                cfg[k] = max(0, int(cfg.get(k) if cfg.get(k) is not None else default))
            except Exception:
                cfg[k] = default
        try:
            cfg["temperature"] = max(0.0, min(1.5, float(cfg.get("temperature") or 0.7)))
        except Exception:
            cfg["temperature"] = 0.7
        _ensure_dir()
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.chmod(tmp, 0o600)
        os.replace(tmp, CONFIG_PATH)
        try:
            os.chmod(CONFIG_PATH, 0o600)
        except Exception:
            pass
        _cache = cfg
        return dict(cfg)


def active(cfg=None):
    cfg = cfg or load()
    return (
        KIRA_BASE_URL,
        str(cfg.get("kira_api_key") or ""),
        str(cfg.get("kira_model") or KIRA_MODEL_DEFAULT),
    )


def is_ready(cfg=None):
    cfg = cfg or load()
    _, key, _ = active(cfg)
    return bool(cfg.get("bot_token")) and bool(key)


def mask(value):
    value = str(value or "")
    if not value:
        return ""
    if len(value) <= 8:
        return "*" * len(value)
    return value[:4] + "*" * 8 + value[-4:]


def workspace(uid):
    """Thư mục workspace riêng của từng user (uid = chat_id / 'web')."""
    safe = "".join(c for c in str(uid) if c.isalnum() or c in "-_") or "web"
    path = os.path.join(WORKSPACE_ROOT, safe)
    os.makedirs(path, exist_ok=True)
    return path
