import json
import os
import threading
import time
import traceback
import urllib.error
import urllib.request

from . import agent, config, prompts, sandbox, store, tools

TG_API_BASE = os.environ.get("TG_API_BASE", "https://api.telegram.org").rstrip("/")
MAX_TG_LEN = 3900


def log(*args):
    print("[bot]", *args, flush=True)


def _split(text, size=MAX_TG_LEN):
    text = text or ""
    parts = []
    while len(text) > size:
        cut = text.rfind("\n", 0, size)
        if cut < size // 2:
            cut = size
        parts.append(text[:cut])
        text = text[cut:].lstrip("\n")
    if text:
        parts.append(text)
    return parts or [""]


class BotRunner(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True, name="telegram-poll")
        self.stop_event = threading.Event()
        self.status = {"state": "starting", "username": "", "error": "", "since": int(time.time())}

    def api(self, method, params=None, timeout=35):
        token = config.load().get("bot_token")
        if not token:
            raise RuntimeError("chưa có bot token")
        url = "%s/bot%s/%s" % (TG_API_BASE, token, method)
        data = None
        headers = {"User-Agent": "kira-studio/1.0"}
        if params:
            data = json.dumps(params).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            raw = ""
            try:
                raw = e.read().decode("utf-8", "replace")
                payload = json.loads(raw)
            except Exception:
                raise RuntimeError("HTTP %s %s" % (e.code, raw[:200]))
        if not payload.get("ok"):
            raise RuntimeError(str(payload.get("description") or payload)[:300])
        return payload.get("result")

    def send(self, chat_id, text, reply_to=None):
        for chunk in _split(text):
            params = {"chat_id": chat_id, "text": chunk, "disable_web_page_preview": True}
            if reply_to:
                params["reply_to_message_id"] = reply_to
            try:
                self.api("sendMessage", params)
            except Exception as e:
                log("send lỗi:", e)
                return

    def typing(self, chat_id):
        try:
            self.api("sendChatAction", {"chat_id": chat_id, "action": "typing"}, timeout=10)
        except Exception:
            pass

    def handle_update(self, update):
        msg = update.get("message") or update.get("edited_message") or {}
        chat = msg.get("chat") or {}
        chat_id = chat.get("id")
        text = (msg.get("text") or "").strip()
        if not chat_id or not text:
            return
        if chat.get("type") not in ("private", "group", "supergroup"):
            return
        cfg = config.load()
        cmd = text.split()[0].lower().split("@")[0] if text.startswith("/") else ""

        if cmd in ("/start", "/help"):
            store.add_message(chat_id, "user", text)
            self.send(chat_id, prompts.WELCOME_VI)
            return
        if cmd == "/reset":
            store.clear_history(chat_id)
            self.send(chat_id, "Đã xoá lịch sử chat.")
            return
        if cmd in ("/id", "/me"):
            used = store.usage_today(chat_id)
            limit = int(cfg.get("daily_limit") or 0)
            left = "không giới hạn" if limit <= 0 else max(0, limit - used)
            self.send(chat_id, "ID: %s\nHôm nay: %s/%s\nCòn lại: %s" % (chat_id, used, limit or "∞", left))
            return
        if cmd == "/files":
            r = tools.ws_list(config.workspace(chat_id))
            self.send(chat_id, json.dumps(r, ensure_ascii=False)[:3000])
            return
        if cmd == "/py":
            code = sandbox.strip_fence(text[len("/py"):])
            if not code:
                self.send(chat_id, "Cách dùng: /py print(1+1)")
                return
            if not store.take_quota(chat_id, "py", int(cfg.get("py_daily_limit") or 0)):
                self.send(chat_id, "Hết lượt /py hôm nay.")
                return
            r = sandbox.run_python(code, timeout=cfg.get("py_timeout") or 10)
            self.send(chat_id, r.get("out") or r.get("error") or "(trống)")
            return

        if not store.take_quota(chat_id, "chat", int(cfg.get("daily_limit") or 0)):
            self.send(chat_id, "Hôm nay bạn dùng hết lượt chat rồi. Mai quay lại nhé.")
            return

        self.typing(chat_id)
        history = store.history(chat_id, int(cfg.get("max_history") or 12))
        try:
            res = agent.run(cfg, chat_id, text, history)
        except Exception as e:
            log("agent lỗi:", e)
            self.send(chat_id, "Lỗi gọi Kira AI: %s" % e)
            return
        answer = res.get("text") or ""
        store.add_message(chat_id, "user", text)
        store.add_message(chat_id, "assistant", answer)
        self.send(chat_id, answer, reply_to=msg.get("message_id"))

    def run(self):
        cfg = config.load()
        if not cfg.get("bot_token"):
            self.status.update(state="no_token", error="Chưa có bot token")
            return
        try:
            self.api("deleteWebhook", {"drop_pending_updates": False}, timeout=15)
            me = self.api("getMe", None, timeout=15)
            self.status.update(state="running", username=me.get("username", ""), error="",
                               since=int(time.time()))
            log("đang chạy với bot @%s" % me.get("username", ""))
        except Exception as e:
            self.status.update(state="error", error=str(e)[:300])
            log("khởi động lỗi:", e)
            return
        offset = 0
        while not self.stop_event.is_set():
            try:
                updates = self.api("getUpdates", {
                    "offset": offset, "timeout": 25,
                    "allowed_updates": ["message", "edited_message"]}, timeout=40)
            except Exception as e:
                if self.stop_event.is_set():
                    break
                log("getUpdates lỗi:", e)
                self.status.update(error=str(e)[:300])
                time.sleep(5)
                continue
            self.status.update(error="")
            for upd in updates or []:
                offset = max(offset, int(upd.get("update_id", 0)) + 1)
                try:
                    self.handle_update(upd)
                except Exception:
                    log("handle lỗi:\n" + traceback.format_exc()[:800])
        self.status.update(state="stopped")

    def stop(self):
        self.stop_event.set()


class BotManager:
    def __init__(self):
        self._lock = threading.Lock()
        self._runner = None

    def start(self):
        with self._lock:
            old = self._runner
            if old and old.is_alive():
                old.stop()
                old.join(timeout=3)
            runner = BotRunner()
            runner.start()
            self._runner = runner
            return runner

    def restart(self):
        return self.start()

    def status(self):
        runner = self._runner
        if not runner:
            return {"state": "idle", "username": "", "error": ""}
        st = dict(runner.status)
        st["alive"] = runner.is_alive()
        return st


manager = BotManager()
