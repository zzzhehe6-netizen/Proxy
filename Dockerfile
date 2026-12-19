FROM debian:bookworm-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/app/data
WORKDIR /app

# Python + bộ công cụ build APK (aapt2, d8, apksigner, zipalign, keytool)
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 ca-certificates unzip curl \
      aapt d8 apksigner zipalign default-jdk-headless \
    && rm -rf /var/lib/apt/lists/*

# NDK (tuỳ chọn, thêm ~2GB — bật khi cần build .so)
# ARG NDK_URL=https://dl.google.com/android/repository/android-ndk-r26d-linux.zip
# RUN apt-get update && apt-get install -y --no-install-recommends unzip \
#     && curl -fsSL "$NDK_URL" -o /tmp/ndk.zip && unzip -q /tmp/ndk.zip -d /opt \
#     && rm /tmp/ndk.zip

COPY requirements.txt ./
RUN pip3 install --no-cache-dir --break-system-packages -r requirements.txt || true

COPY main.py ./
COPY app ./app
COPY templates ./templates

RUN useradd -u 65534 -d /app -s /usr/sbin/nologin kira || true \
    && mkdir -p /app/data && chown -R 65534:65534 /app/data && chmod 700 /app/data

USER 65534:65534
EXPOSE 8080
CMD ["python3", "main.py"]
