# Kira Studio

AI agent platform (web + Telegram bot) dùng **Kira AI** (OpenAI-compatible, mặc định `deepseek-v4-pro`), có:

- **Agent** gọi tool thật: `list_files / read_file / write_file / run_python / build_so / build_apk` (function calling).
- **Python sandbox cho mọi user**: subprocess `python3 -I`, env rỗng (không API key), hạ uid `nobody` nếu chạy root, rlimit RAM 512MB / CPU = timeout / FSIZE 8MB / NPROC 32, timeout 1–30s, output cắt 8KB.
- **Build `.so`** arm64-v8a + armeabi-v7a qua NDK clang (tự phát hiện NDK qua `ANDROID_NDK_HOME`).
- **Build / inspect APK**: aapt2 link → javac → d8 → zipalign → apksigner (debug keystore tự sinh) → verify; kiểm tra APK bằng `aapt2 dump badging` + đọc `classes.dex`/`lib/`.
- **Web UI** dark, mobile-first: Agent · Python · Files · Build · Cấu hình.
- **Telegram bot** (tuỳ chọn): `/py`, `/files`, `/id`, `/reset` + chat qua agent.

## Bảo vệ API key

| Lớp | Cách làm |
|---|---|
| Lưu trữ | `DATA_DIR/config.json` quyền `0600`, thư mục `0700` |
| Web | chỉ trả `key_mask` (4 ký tự đầu/cuối), không bao giờ trả key đầy đủ |
| Sandbox Python | env chỉ còn `PATH/HOME/TMPDIR/LANG/PYTHONIOENCODING`; chạy `-I`; uid 65534 → không đọc được config; cwd tmpdir xoá sau khi chạy |
| Path | `safe_path()` chặn `..` và symlink ra ngoài workspace |
| File tool | mọi thao tác chỉ trong `DATA_DIR/workspaces/<user>` |

## Chạy local

```bash
cd kira-lab
cp .env.example .env            # điền KIRA_API_KEY (và BOT_TOKEN nếu muốn bot)
set -a; . ./.env; set +a
python3 main.py                 # http://localhost:8080
```

Build `.so` cần NDK:

```bash
export ANDROID_NDK_HOME=/opt/android-ndk-r26d
```

Build APK cần `aapt2 d8 javac keytool apksigner zipalign` + android.jar:

```bash
export ANDROID_SDK_ROOT=/usr/lib/android-sdk   # hoặc ANDROID_JAR=/path/android-35/android.jar
```

Kiểm tra:

```bash
curl -s localhost:8080/healthz
curl -s localhost:8080/ready
curl -s -X POST localhost:8080/api/run -H 'content-type: application/json' \
  -H 'X-Client-Id: me' -d '{"code":"print(sum(range(10)))","timeout":5}'
curl -s -X POST localhost:8080/api/chat -H 'content-type: application/json' \
  -H 'X-Client-Id: me' -d '{"message":"tạo file notes.md ghi tiêu đề Hello"}'
```

## Deploy Render

1. Push thư mục `kira-lab/` lên repo GitHub.
2. Render → **New → Blueprint**, chọn repo (dùng `render.yaml`), hoặc **New Web Service** → Runtime **Docker** → Dockerfile path `./Dockerfile`.
3. Điền `KIRA_API_KEY`, `BOT_TOKEN` (nếu cần), `ADMIN_PASSWORD`.
4. Health check: `/healthz`. Endpoint readiness: `/ready`.

Lưu ý free tier: filesystem là tạm — `DATA_DIR` mất khi restart. Muốn giữ dữ liệu, gắn Render Disk tại `/app/data` (mục Add Disk trong service settings) hoặc đổi `DATA_DIR`.

## Docker

```bash
docker build -t kira-studio .
docker run -p 8080:8080 -e KIRA_API_KEY=... -e ADMIN_PASSWORD=... -v $(pwd)/data:/app/data kira-studio
```

Image mặc định **không** có NDK (nhẹ ~500MB). Muốn `build_so` chạy trong container, bỏ comment khối `NDK_URL` trong `Dockerfile`.

## API chính

| Method | Path | Việc |
|---|---|---|
| GET | `/healthz` | liveness |
| GET | `/ready` | checks: python, kira_key, bot_token, apk_toolchain, ndk |
| POST | `/api/chat` | `{message}` → agent run, `steps[]` |
| POST | `/api/run` | `{code, timeout}` → Python sandbox |
| GET/POST | `/api/files`, `/api/files/read`, `/api/files/write`, `/api/files/delete` | workspace |
| POST | `/api/build/so` | `{code, name, abi}` → `.so` |
| POST | `/api/build/apk` | `{pkg, label, native_so?, java_src?}` → `.apk` |
| POST | `/api/apk/inspect` | `{path}` → badging, dex, abis |
| GET/POST | `/api/config` | model, masks, quota, system prompt |
| GET | `/artifacts/<rel>` | tải file từ workspace |

Header `X-Client-Id` phân workspace theo client (web tự sinh, bot dùng `chat_id`).
