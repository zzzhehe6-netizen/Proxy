"""Sandbox Python cho MỌI user.

Thiết kế chống lộ key:
- Chạy bằng `python3 -I -` (isolated mode) trong subprocess riêng, stdin = code.
- env chỉ còn PATH / HOME(tmpdir) / LANG / PYTHONIOENCODING — KHÔNG có
  KIRA_API_KEY, BOT_TOKEN hay bất kỳ biến nào của tiến trình cha.
- Nếu tiến trình chính chạy root: hạ sang uid 65534 (nobody) →
  không đọc được data/config.json (0700, 0600).
- rlimit: RAM 512MB, CPU = timeout, FSIZE 8MB, NPROC 32, NOFILE 64.
- cwd là tmpdir mới, xoá sau khi chạy; không mount gì từ project.
"""
import os
import resource
import shutil
import subprocess
import sys
import tempfile
import time

MAX_CODE = 8000
MAX_OUT = 8000
MEMORY_BYTES = 512 * 1024 * 1024
FSIZE_BYTES = 8 * 1024 * 1024


def strip_fence(text):
    s = (text or "").strip()
    if s.startswith("```"):
        parts = s.split("\n")
        s = "\n".join(parts[1:]) if len(parts) > 1 else ""
        s = s.rstrip()
        if s.endswith("```"):
            s = s[:-3]
    return s.strip()


def python_bin():
    return sys.executable or shutil.which("python3") or "python3"


def _make_limits(timeout):
    def _preexec():
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))
        resource.setrlimit(resource.RLIMIT_CPU, (timeout, timeout + 1))
        resource.setrlimit(resource.RLIMIT_FSIZE, (FSIZE_BYTES, FSIZE_BYTES))
        try:
            resource.setrlimit(resource.RLIMIT_NPROC, (32, 32))
        except Exception:
            pass
        resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
        if os.geteuid() == 0:
            try:
                os.setgid(65534)
                os.setuid(65534)
            except Exception:
                pass
    return _preexec


def run_python(code, timeout=10, max_out=MAX_OUT):
    """Chạy code Python. Trả dict: ok, exit, stdout, stderr, out, ms, truncated, error."""
    code = strip_fence(code or "")
    if not code.strip():
        return {"ok": False, "error": "code rỗng"}
    if len(code) > MAX_CODE:
        return {"ok": False, "error": "code quá dài (tối đa %d ký tự)" % MAX_CODE}
    timeout = max(1, min(int(timeout or 10), 30))
    workdir = tempfile.mkdtemp(prefix="pybox_")
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": workdir,
        "TMPDIR": workdir,
        "LANG": "C.UTF-8",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    started = time.time()
    timed_out = False
    try:
        proc = subprocess.run(
            [python_bin(), "-I", "-"],
            input=code.encode("utf-8"),
            capture_output=True,
            cwd=workdir,
            env=env,
            timeout=timeout,
            preexec_fn=_make_limits(timeout),
        )
        stdout = (proc.stdout or b"").decode("utf-8", "replace")
        stderr = (proc.stderr or b"").decode("utf-8", "replace")
        exit_code = proc.returncode
    except subprocess.TimeoutExpired as e:
        timed_out = True
        stdout = (e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        stderr = "quá %ss, tiến trình đã bị kill" % timeout
        exit_code = -9
    except Exception as e:
        shutil.rmtree(workdir, ignore_errors=True)
        return {"ok": False, "error": "lỗi chạy sandbox: %s" % e}
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    text = stdout
    if stderr.strip():
        text += ("\n" if text else "") + "[stderr]\n" + stderr
    truncated = False
    if len(text) > max_out:
        text = text[:max_out]
        truncated = True
    if timed_out:
        text = (text + "\n" if text.strip() else "") + "[timeout sau %ss]" % timeout
    if not text.strip():
        text = "(không có output, exit code %s)" % exit_code
    return {
        "ok": (exit_code == 0 and not timed_out),
        "exit": exit_code,
        "stdout": stdout[:max_out],
        "stderr": stderr[:max_out],
        "out": text,
        "ms": int((time.time() - started) * 1000),
        "truncated": truncated,
        "timeout": timed_out,
    }


def health():
    r = run_python("print('pong')", timeout=5)
    return bool(r.get("ok")) and "pong" in (r.get("out") or "")
