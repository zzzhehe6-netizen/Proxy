import hashlib
import html
import json
import os
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import agent, config, llm, prompts, sandbox, store, tools
from .bot import manager

TEMPLATE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "").strip()
PORT = int(os.environ.get("PORT") or 8080)
HOST = os.environ.get("HOST") or "0.0.0.0"
COOKIE = "kira_auth"
STATIC = {
    "/static/studio.css": ("studio.css", "text/css; charset=utf-8"),
    "/static/studio.js": ("studio.js", "text/javascript; charset=utf-8"),
}


def _token_hash():
    return hashlib.sha256(("kira-studio:" + ADMIN_PASSWORD).encode()).hexdigest()


def _read(name):
    try:
        with open(os.path.join(TEMPLATE_DIR, name), "r", encoding="utf-8") as f:
            return f.read()
    except Exception:
        return ""


class Handler(BaseHTTPRequestHandler):
    server_version = "KiraStudio"

    def log_message(self, fmt, *args):
        pass

    # ---------- helpers ----------
    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        raw = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        for k, v in (extra or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _json(self, code, obj):
        return self._send(code, json.dumps(obj, ensure_ascii=False))

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 8 * 1024 * 1024:
            return {}
        raw = self.rfile.read(n).decode("utf-8", "replace") if n else "{}"
        try:
            return json.loads(raw or "{}")
        except Exception:
            return {}

    def _authed(self):
        if not ADMIN_PASSWORD:
            return True
        for part in (self.headers.get("Cookie") or "").split(";"):
            if "=" in part:
                k, v = part.strip().split("=", 1)
                if k == COOKIE and v == _token_hash():
                    return True
        return False

    def _uid(self):
        return (self.headers.get("X-Client-Id") or "web")[:64]

    # ---------- GET ----------
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        q = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items()}

        if path == "/healthz":
            return self._json(200, {"ok": True, "service": "kira-studio"})
        if path == "/ready":
            return self._json(200, self._ready())
        if path in STATIC:
            name, ctype = STATIC[path]
            if not self._authed():
                return self._send(403, "forbidden", "text/plain; charset=utf-8")
            return self._send(200, _read(name), ctype)
        if path.startswith("/artifacts/"):
            return self._artifact(urllib.parse.unquote(path[len("/artifacts/"):]))

        if not self._authed():
            if path.startswith("/api/"):
                return self._json(403, {"ok": False, "error": "cần đăng nhập"})
            return self._send(200, _read("login.html") or "login required", "text/html; charset=utf-8")

        if path == "/" or path == "/index.html":
            return self._send(200, _read("studio.html") or "<h1>Kira Studio</h1>",
                              "text/html; charset=utf-8")
        if path == "/api/status":
            st = manager.status()
            st.update({
                "stats": store.stats(),
                "configured": config.is_ready(),
                "model": config.load().get("kira_model"),
                "sandbox": sandbox.health(),
                "toolchain": tools.toolchain_status(),
            })
            return self._json(200, st)
        if path == "/api/config":
            cfg = config.load()
            return self._json(200, {
                "ok": True,
                "model": cfg.get("kira_model"),
                "models": llm.fetch_models(cfg.get("kira_api_key")),
                "has_key": bool(cfg.get("kira_api_key")),
                "key_mask": config.mask(cfg.get("kira_api_key")),
                "has_token": bool(cfg.get("bot_token")),
                "token_mask": config.mask(cfg.get("bot_token")),
                "daily_limit": cfg.get("daily_limit"),
                "py_daily_limit": cfg.get("py_daily_limit"),
                "sandbox_enabled": cfg.get("sandbox_enabled"),
                "system_prompt": cfg.get("system_prompt") or "",
                "default_prompt": prompts.SYSTEM_PROMPT_VI,
            })
        if path == "/api/files":
            return self._json(200, tools.ws_list(config.workspace(self._uid()), q.get("path") or "."))
        if path == "/api/files/read":
            r = tools.ws_read(config.workspace(self._uid()), q.get("path") or "")
            return self._json(200, r)
        if path == "/api/usage":
            return self._json(200, {
                "chat": store.usage_today(self._uid(), "chat"),
                "py": store.usage_today(self._uid(), "py"),
                "today": store.stats(),
            })
        return self._json(404, {"ok": False, "error": "not found"})

    def _ready(self):
        cfg = config.load()
        tc = tools.toolchain_status()
        return {
            "ok": True,
            "checks": {
                "python": sandbox.health(),
                "gemini_key": bool(cfg.get("kira_api_key")),
                "bot_token": bool(cfg.get("bot_token")),
                "sandbox": bool(cfg.get("sandbox_enabled")),
                "apk_toolchain": all(tc[k] for k in ("aapt2", "d8", "javac", "keytool",
                                                     "apksigner", "zipalign")),
                "ndk": tc["ndk"],
            },
        }

    def _artifact(self, rel):
        if not self._authed():
            return self._json(403, {"ok": False, "error": "forbidden"})
        uid = self._uid()
        root = config.workspace(uid)
        try:
            full = tools.safe_path(root, rel)
        except ValueError:
            return self._json(400, {"ok": False, "error": "bad path"})
        if not os.path.isfile(full):
            return self._json(404, {"ok": False, "error": "not found"})
        with open(full, "rb") as f:
            data = f.read()
        name = os.path.basename(full)
        return self._send(200, data, "application/octet-stream",
                          [("Content-Disposition", 'attachment; filename="%s"' % name)])

    # ---------- POST ----------
    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path == "/login":
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n).decode("utf-8", "replace")
            form = {k: v[0] for k, v in urllib.parse.parse_qs(body).items()}
            if not ADMIN_PASSWORD or form.get("password") == ADMIN_PASSWORD:
                return self._send(302, "", extra=[
                    ("Location", "/"),
                    ("Set-Cookie", "%s=%s; Path=/; HttpOnly; Max-Age=86400" % (COOKIE, _token_hash())),
                ])
            return self._send(200, _read("login.html") or "sai mật khẩu", "text/html; charset=utf-8")

        if not self._authed():
            return self._json(403, {"ok": False, "error": "cần đăng nhập"})

        body = self._body()
        uid = self._uid()
        cfg = config.load()

        if path == "/api/config":
            updates = {}
            if body.get("kira_api_key"):
                updates["kira_api_key"] = body["kira_api_key"]
            if body.get("bot_token"):
                updates["bot_token"] = body["bot_token"]
            if body.get("model"):
                updates["kira_model"] = str(body["model"])[:64]
            if "system_prompt" in body:
                updates["system_prompt"] = str(body["system_prompt"])[:6000]
            for k in ("daily_limit", "py_daily_limit"):
                if k in body:
                    updates[k] = int(body[k] or 0)
            if "sandbox_enabled" in body:
                updates["sandbox_enabled"] = bool(body["sandbox_enabled"])
            if "tools_enabled" in body:
                updates["tools_enabled"] = bool(body["tools_enabled"])
            cfg = config.save(updates)
            if body.get("restart_bot"):
                manager.restart()
            return self._json(200, {"ok": True, "model": cfg.get("kira_model"),
                                    "key_mask": config.mask(cfg.get("kira_api_key"))})

        if path == "/api/chat":
            if not store.take_quota(uid, "chat", int(cfg.get("daily_limit") or 0)):
                return self._json(429, {"ok": False, "error": "hết lượt chat hôm nay"})
            text = str(body.get("message") or "").strip()
            if not text:
                return self._json(400, {"ok": False, "error": "thiếu message"})
            history = store.history(uid, int(cfg.get("max_history") or 12))
            try:
                res = agent.run(cfg, uid, text, history)
            except llm.LLMError as e:
                return self._json(502, {"ok": False, "error": str(e)})
            store.add_message(uid, "user", text)
            store.add_message(uid, "assistant", res["text"])
            return self._json(200, {"ok": True, "text": res["text"], "steps": res["steps"]})

        if path == "/api/run":
            if not store.take_quota(uid, "py", int(cfg.get("py_daily_limit") or 0)):
                return self._json(429, {"ok": False, "error": "hết lượt chạy Python hôm nay"})
            code = str(body.get("code") or "")
            r = sandbox.run_python(code, timeout=body.get("timeout") or cfg.get("py_timeout") or 10)
            return self._json(200, r)

        if path == "/api/files/write":
            return self._json(200, tools.ws_write(config.workspace(uid),
                                                  body.get("path") or "",
                                                  body.get("content") or ""))
        if path == "/api/files/delete":
            return self._json(200, tools.ws_delete(config.workspace(uid), body.get("path") or ""))

        if path == "/api/build/so":
            return self._json(200, tools.build_so(uid, body.get("code") or "",
                                                  name=body.get("name") or "libnative.so",
                                                  abi=body.get("abi") or "arm64-v8a",
                                                  opt=body.get("opt") or "-O2"))
        if path == "/api/build/apk":
            return self._json(200, tools.build_apk(uid, pkg=body.get("pkg") or "com.kira.app",
                                                   label=body.get("label") or "KiraApp",
                                                   min_sdk=int(body.get("min_sdk") or 24),
                                                   target_sdk=int(body.get("target_sdk") or 35),
                                                   java_src=body.get("java_src"),
                                                   native_so_rel=body.get("native_so")))
        if path == "/api/apk/inspect":
            return self._json(200, tools.apk_inspect(uid, body.get("path") or ""))

        return self._json(404, {"ok": False, "error": "not found"})


def serve():
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    print("[web] listening on %s:%s" % (HOST, PORT), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
