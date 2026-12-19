"""Vòng agent: gọi Kira AI -> thực thi tool call -> trả kết quả -> lặp tới khi có câu trả lời."""
import json

from . import config, llm, prompts, tools
from . import sandbox

MAX_STEPS = 6


def run(cfg, uid, user_text, history=None, on_event=None):
    """Trả dict: text, steps[{tool, args, result}], usage._"""
    def emit(ev):
        if on_event:
            try:
                on_event(ev)
            except Exception:
                pass

    sys_prompt = cfg.get("system_prompt") or prompts.SYSTEM_PROMPT_VI
    messages = prompts.build_messages(sys_prompt, history or [], user_text)
    use_tools = bool(cfg.get("tools_enabled", True)) and bool(cfg.get("sandbox_enabled", True))
    steps = []
    final = ""
    for i in range(MAX_STEPS):
        emit({"type": "thinking", "step": i})
        msg = llm.complete(cfg, messages, tools=tools.TOOLS if use_tools else None)
        calls = msg.get("tool_calls") or []
        if not calls:
            final = msg.get("content") or ""
            break
        # ghi message assistant kèm tool_calls
        messages.append({"role": "assistant", "content": msg.get("content") or "",
                         "tool_calls": calls})
        for c in calls:
            fn = (c.get("function") or {})
            name = fn.get("name") or ""
            raw_args = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
            except Exception:
                args = {}
            emit({"type": "tool_start", "tool": name, "args": _brief(args)})
            result = tools.dispatch(uid, name, args)
            steps.append({"tool": name, "args": _brief(args), "result": result[:1500]})
            emit({"type": "tool_result", "tool": name, "result": result[:1500]})
            messages.append({"role": "tool", "tool_call_id": c.get("id") or "call_0",
                             "content": result})
    if not final:
        final = "Đã chạy %d bước nhưng chưa có câu trả lời cuối. Thử lại với yêu cầu ngắn hơn." % len(steps)
    return {"text": final, "steps": steps}


def _brief(args):
    out = {}
    for k, v in (args or {}).items():
        s = str(v)
        out[k] = s[:120] + ("…" if len(s) > 120 else "")
    return out
