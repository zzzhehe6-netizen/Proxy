"""Bộ công cụ agent + build. Mọi thao tác file bị giới hạn trong workspace của user."""
import os
import shutil
import subprocess
import time
import uuid
import zipfile

from . import config, sandbox

# ---------- path guard ----------
def safe_path(root, rel):
    rel = (rel or "").replace("\\", "/").strip().lstrip("/")
    if not rel:
        rel = "."
    full = os.path.realpath(os.path.join(root, rel))
    base = os.path.realpath(root)
    if full != base and not full.startswith(base + os.sep):
        raise ValueError("đường dẫn nằm ngoài workspace")
    return full


def ws_list(root, rel="."):
    target = safe_path(root, rel)
    if not os.path.exists(target):
        return {"ok": False, "error": "không tồn tại"}
    out = []
    if os.path.isfile(target):
        out.append({"path": os.path.relpath(target, root), "dir": False,
                    "size": os.path.getsize(target)})
    else:
        for dirpath, dirnames, filenames in os.walk(target):
            dirnames[:] = [d for d in dirnames if not d.startswith(".git")]
            for f in sorted(filenames):
                full = os.path.join(dirpath, f)
                out.append({"path": os.path.relpath(full, root), "dir": False,
                            "size": os.path.getsize(full)})
            if len(out) > 400:
                break
    return {"ok": True, "files": out[:400]}


def ws_read(root, rel):
    try:
        target = safe_path(root, rel)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    if not os.path.isfile(target):
        return {"ok": False, "error": "không phải file"}
    if os.path.getsize(target) > 512 * 1024:
        return {"ok": False, "error": "file quá lớn (>512KB)"}
    with open(target, "rb") as f:
        raw = f.read()
    try:
        return {"ok": True, "content": raw.decode("utf-8")}
    except UnicodeDecodeError:
        return {"ok": False, "error": "file nhị phân, không đọc dạng text"}


def ws_write(root, rel, content):
    try:
        target = safe_path(root, rel)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    if len(content.encode("utf-8")) > 512 * 1024:
        return {"ok": False, "error": "nội dung quá lớn (>512KB)"}
    os.makedirs(os.path.dirname(target) or root, exist_ok=True)
    with open(target, "w", encoding="utf-8") as f:
        f.write(content)
    return {"ok": True, "path": os.path.relpath(target, root), "bytes": len(content.encode("utf-8"))}


def ws_delete(root, rel):
    try:
        target = safe_path(root, rel)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    if os.path.isdir(target):
        shutil.rmtree(target)
    elif os.path.isfile(target):
        os.remove(target)
    else:
        return {"ok": False, "error": "không tồn tại"}
    return {"ok": True}


# ---------- toolchain probe ----------
def _have(binary):
    return shutil.which(binary) is not None


def toolchain_status():
    ndk = os.environ.get("ANDROID_NDK_HOME") or os.environ.get("ANDROID_NDK_ROOT") or ""
    return {
        "python": _have("python3") or _have("python"),
        "aapt2": _have("aapt2"),
        "d8": _have("d8"),
        "javac": _have("javac"),
        "keytool": _have("keytool"),
        "apksigner": _have("apksigner"),
        "zipalign": _have("zipalign"),
        "apktool": _have("apktool"),
        "ndk": bool(ndk) and os.path.isdir(ndk),
        "ndk_path": ndk,
    }


# ---------- build .so ----------
ABIS = {
    "arm64-v8a": "aarch64-linux-android26",
    "armeabi-v7a": "armv7a-linux-androideabi26",
}


def build_so(uid, c_code, name="libnative.so", abi="arm64-v8a", opt="-O2", timeout=120):
    """Biên dịch C -> .so bằng NDK clang. Trả dict ok/error/log/artifact."""
    st = toolchain_status()
    if not st["ndk"]:
        return {"ok": False, "error": "chưa có NDK: set ANDROID_NDK_HOME (xem README)"}
    if abi not in ABIS:
        return {"ok": False, "error": "abi không hỗ trợ: %s (chọn %s)" % (abi, ", ".join(ABIS))}
    if not name.endswith(".so"):
        name += ".so"
    name = os.path.basename(name)
    root = config.workspace(uid)
    work = os.path.join(root, "build", "so_" + uuid.uuid4().hex[:8])
    os.makedirs(os.path.join(work, "lib"), exist_ok=True)
    src = os.path.join(work, "src.c")
    out = os.path.join(work, "lib", name)
    with open(src, "w", encoding="utf-8") as f:
        f.write(c_code or "")
    ndk = st["ndk_path"]
    clang = os.path.join(ndk, "toolchains", "llvm", "prebuilt")
    prebuilt = None
    if os.path.isdir(clang):
        prebuilt = os.path.join(clang, os.listdir(clang)[0], "bin", "clang")
    cmd = [
        prebuilt or "clang",
        "--target=" + ABIS[abi],
        "-fPIC", "-shared", opt,
        "-fvisibility=hidden",
        "-Wl,-z,max-page-size=16384",
        "-Wl,--build-id=sha1",
        "-o", out, src,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except Exception as e:
        return {"ok": False, "error": "chạy clang lỗi: %s" % e}
    log = ((proc.stdout or b"") + (proc.stderr or b"")).decode("utf-8", "replace")[:8000]
    if proc.returncode != 0 or not os.path.isfile(out):
        return {"ok": False, "error": "biên dịch thất bại", "log": log}
    # copy vào workspace để user tải
    dest_dir = os.path.join(root, "out", abi)
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, name)
    shutil.copy2(out, dest)
    return {
        "ok": True,
        "abi": abi,
        "artifact": name,
        "rel": os.path.relpath(dest, root),
        "size": os.path.getsize(dest),
        "log": log,
    }


# ---------- build APK (minimal, không cần Gradle) ----------
MANIFEST_TPL = """<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    package="{pkg}"
    android:versionCode="1"
    android:versionName="1.0">
    <uses-sdk android:minSdkVersion="{min_sdk}" android:targetSdkVersion="{target_sdk}"/>
    <application android:label="{label}" android:theme="@android:style/Theme.DeviceDefault.NoActionBar">
        <activity android:name=".MainActivity" android:exported="true">
            <intent-filter>
                <action android:name="android.intent.action.MAIN"/>
                <category android:name="android.intent.category.LAUNCHER"/>
            </intent-filter>
        </activity>
    </application>
</manifest>
"""

MAIN_JAVA = """package {pkg};

import android.app.Activity;
import android.os.Bundle;
import android.widget.TextView;
import android.view.Gravity;

public class MainActivity extends Activity {{
    @Override
    protected void onCreate(Bundle b) {{
        super.onCreate(b);
        TextView tv = new TextView(this);
        tv.setText("{label}");
        tv.setGravity(Gravity.CENTER);
        tv.setTextSize(22);
        setContentView(tv);
    }}
}}
"""


def build_apk(uid, pkg="com.kira.app", label="KiraApp", min_sdk=24, target_sdk=35,
              java_src=None, native_so_rel=None, timeout=240):
    """Build APK tối giản: aapt2 compile/link -> javac -> d8 -> zip -> zipalign -> apksigner."""
    st = toolchain_status()
    need = [k for k in ("aapt2", "d8", "javac", "keytool", "apksigner", "zipalign") if not st[k]]
    if need:
        return {"ok": False, "error": "thiếu công cụ build: " + ", ".join(need)}
    if not pkg or "." not in pkg:
        return {"ok": False, "error": "package phải dạng com.example.app"}
    root = config.workspace(uid)
    work = os.path.join(root, "build", "apk_" + uuid.uuid4().hex[:8])
    os.makedirs(os.path.join(work, "res"), exist_ok=True)
    os.makedirs(os.path.join(work, "src", pkg.replace(".", "/")), exist_ok=True)
    os.makedirs(os.path.join(work, "classes"), exist_ok=True)
    os.makedirs(os.path.join(work, "dex"), exist_ok=True)
    steps = []

    manifest = os.path.join(work, "AndroidManifest.xml")
    with open(manifest, "w", encoding="utf-8") as f:
        f.write(MANIFEST_TPL.format(pkg=pkg, label=label, min_sdk=min_sdk, target_sdk=target_sdk))

    src_file = os.path.join(work, "src", pkg.replace(".", "/"), "MainActivity.java")
    with open(src_file, "w", encoding="utf-8") as f:
        f.write(java_src or MAIN_JAVA.format(pkg=pkg, label=label.replace('"', "'")))

    def run(cmd, cwd=work, t=timeout):
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=t)
        steps.append({"cmd": os.path.basename(cmd[0]), "exit": p.returncode,
                      "log": ((p.stdout or b"") + (p.stderr or b"")).decode("utf-8", "replace")[-2000:]})
        return p

    android_jar = None
    for cand in ("ANDROID_JAR", "ANDROID_PLATFORM_JAR"):
        if os.environ.get(cand) and os.path.isfile(os.environ[cand]):
            android_jar = os.environ[cand]
    if not android_jar:
        sdk = os.environ.get("ANDROID_SDK_ROOT") or os.environ.get("ANDROID_HOME") or ""
        if sdk and os.path.isdir(os.path.join(sdk, "platforms")):
            plats = sorted(os.listdir(os.path.join(sdk, "platforms")))
            if plats:
                android_jar = os.path.join(sdk, "platforms", plats[-1], "android.jar")
    if not android_jar or not os.path.isfile(android_jar):
        return {"ok": False, "error": "không tìm thấy android.jar: set ANDROID_SDK_ROOT hoặc ANDROID_JAR"}

    # 1. aapt2 link (có manifest + R.java)
    gen = os.path.join(work, "gen")
    os.makedirs(gen, exist_ok=True)
    unsigned = os.path.join(work, "unsigned.apk")
    p = run(["aapt2", "link", "-o", unsigned, "--manifest", manifest,
             "-I", android_jar, "--java", gen, "--min-sdk-version", str(min_sdk),
             "--target-sdk-version", str(target_sdk)])
    if p.returncode != 0:
        return {"ok": False, "error": "aapt2 link thất bại", "steps": steps}

    # 2. javac
    java_files = [src_file]
    rjava = os.path.join(gen, pkg.replace(".", "/"), "R.java")
    if os.path.isfile(rjava):
        java_files.append(rjava)
    p = run(["javac", "-classpath", android_jar, "-d", os.path.join(work, "classes")] + java_files)
    if p.returncode != 0:
        return {"ok": False, "error": "javac thất bại", "steps": steps}

    # 3. d8
    classes = []
    for dp, _, fns in os.walk(os.path.join(work, "classes")):
        for fn in fns:
            if fn.endswith(".class"):
                classes.append(os.path.join(dp, fn))
    p = run(["d8", "--min-api", str(min_sdk), "--output", os.path.join(work, "dex"),
             "--lib", android_jar] + classes)
    if p.returncode != 0:
        return {"ok": False, "error": "d8 thất bại", "steps": steps}
    dex_file = os.path.join(work, "dex", "classes.dex")
    if not os.path.isfile(dex_file):
        return {"ok": False, "error": "d8 không sinh classes.dex", "steps": steps}

    # 4. ghép dex + jniLibs vào apk
    with zipfile.ZipFile(unsigned, "a", zipfile.ZIP_DEFLATED) as z:
        z.write(dex_file, "classes.dex")
        if native_so_rel:
            try:
                so_full = safe_path(root, native_so_rel)
                abi = os.path.basename(os.path.dirname(so_full))
                z.write(so_full, "lib/%s/%s" % (abi, os.path.basename(so_full)))
            except Exception as e:
                return {"ok": False, "error": "thêm .so lỗi: %s" % e}

    # 5. zipalign
    aligned = os.path.join(work, "aligned.apk")
    p = run(["zipalign", "-f", "-p", "4", unsigned, aligned])
    if p.returncode != 0:
        return {"ok": False, "error": "zipalign thất bại", "steps": steps}

    # 6. keystore debug
    ks = os.path.join(work, "debug.keystore")
    p = run(["keytool", "-genkeypair", "-keystore", ks, "-storepass", "android",
             "-keypass", "android", "-alias", "debug", "-keyalg", "RSA", "-keysize", "2048",
             "-validity", "10000", "-dname", "CN=Kira Lab"])
    if p.returncode != 0:
        return {"ok": False, "error": "keytool thất bại", "steps": steps}

    signed = os.path.join(work, "signed.apk")
    p = run(["apksigner", "sign", "--ks", ks, "--ks-pass", "pass:android",
             "--key-pass", "pass:android", "--out", signed, aligned])
    if p.returncode != 0:
        return {"ok": False, "error": "apksigner thất bại", "steps": steps}

    # 7. verify
    p = run(["apksigner", "verify", "--verbose", signed])
    verified = p.returncode == 0

    out_dir = os.path.join(root, "out", "apk")
    os.makedirs(out_dir, exist_ok=True)
    artifact = "%s-%s.apk" % (pkg.replace(".", "_"), uuid.uuid4().hex[:6])
    dest = os.path.join(out_dir, artifact)
    shutil.copy2(signed, dest)
    return {
        "ok": True,
        "artifact": artifact,
        "rel": os.path.relpath(dest, root),
        "size": os.path.getsize(dest),
        "package": pkg,
        "verified": verified,
        "steps": steps,
    }


def apk_inspect(uid, rel, timeout=180):
    """Thông tin APK trong workspace: package, version, permissions, abi, dex count."""
    root = config.workspace(uid)
    try:
        path = safe_path(root, rel)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    if not os.path.isfile(path):
        return {"ok": False, "error": "không có file"}
    out = {"ok": True, "file": rel, "size": os.path.getsize(path)}
    if _have("aapt2"):
        p = subprocess.run(["aapt2", "dump", "badging", path], capture_output=True, timeout=timeout)
        out["badging"] = (p.stdout or b"").decode("utf-8", "replace")[:4000]
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        out["dex"] = [n for n in names if n.endswith(".dex")]
        out["abis"] = sorted({n.split("/")[1] for n in names if n.startswith("lib/") and n.count("/") >= 2})
        out["entries"] = len(names)
    return out


# ---------- tool schema cho LLM ----------
TOOLS = [
    {"type": "function", "function": {
        "name": "list_files", "description": "Liệt kê file trong workspace của người dùng",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "thư mục con, mặc định ."}}}}},
    {"type": "function", "function": {
        "name": "read_file", "description": "Đọc nội dung file text trong workspace",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}},
            "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "write_file", "description": "Tạo/ghi đè file trong workspace (tạo thư mục nếu cần)",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"]}}},
    {"type": "function", "function": {
        "name": "run_python", "description": "Chạy code Python trong sandbox cô lập, trả stdout/stderr",
        "parameters": {"type": "object", "properties": {
            "code": {"type": "string"}, "timeout": {"type": "integer"}},
            "required": ["code"]}}},
    {"type": "function", "function": {
        "name": "build_so", "description": "Biên dịch code C thành thư viện .so cho arm64-v8a hoặc armeabi-v7a",
        "parameters": {"type": "object", "properties": {
            "code": {"type": "string"}, "name": {"type": "string"},
            "abi": {"type": "string", "enum": ["arm64-v8a", "armeabi-v7a"]}},
            "required": ["code", "name", "abi"]}}},
    {"type": "function", "function": {
        "name": "build_apk", "description": "Build APK tối giản từ package name + nhãn (tuỳ chọn gắn .so)",
        "parameters": {"type": "object", "properties": {
            "pkg": {"type": "string"}, "label": {"type": "string"},
            "native_so": {"type": "string", "description": "đường dẫn tương đối trong workspace, tuỳ chọn"}},
            "required": ["pkg", "label"]}}},
]


def dispatch(uid, name, args):
    """Chạy một tool call từ LLM. Trả chuỗi kết quả (không bao giờ ném exception)."""
    root = config.workspace(uid)
    try:
        if name == "list_files":
            r = ws_list(root, args.get("path") or ".")
        elif name == "read_file":
            r = ws_read(root, args.get("path") or "")
        elif name == "write_file":
            r = ws_write(root, args.get("path") or "", args.get("content") or "")
        elif name == "run_python":
            r = sandbox.run_python(args.get("code") or "", timeout=args.get("timeout") or 10)
        elif name == "build_so":
            r = build_so(uid, args.get("code") or "", name=args.get("name") or "libnative.so",
                         abi=args.get("abi") or "arm64-v8a")
        elif name == "build_apk":
            r = build_apk(uid, pkg=args.get("pkg") or "com.kira.app",
                          label=args.get("label") or "KiraApp",
                          native_so_rel=args.get("native_so"))
        else:
            r = {"ok": False, "error": "tool không tồn tại: %s" % name}
    except Exception as e:
        r = {"ok": False, "error": "tool lỗi: %s" % e}
    import json
    return json.dumps(r, ensure_ascii=False)[:6000]
