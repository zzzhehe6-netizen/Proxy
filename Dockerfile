FROM debian:bookworm-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/app/data \
    ANDROID_SDK_ROOT=/opt/android-sdk \
    ANDROID_JAR=/opt/android-sdk/platforms/android-35/android.jar \
    PATH=/opt/android-sdk/build-tools/34.0.0:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

WORKDIR /app

# python3 + JDK (javac, keytool) — KHÔNG dùng apt cho aapt2/d8/apksigner/zipalign,
# Debian bookworm không còn các package đó (đó là nguyên nhân exit 100 trên Render).
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 ca-certificates unzip curl openjdk-17-jdk-headless \
    && rm -rf /var/lib/apt/lists/*

# Android build-tools r34.0.0 + platform android-35 (android.jar) lấy từ Google
ARG BUILD_TOOLS_URL=https://dl.google.com/android/repository/build-tools_r34-linux.zip
ARG PLATFORM_URL=https://dl.google.com/android/repository/platform-35_r01.zip
RUN mkdir -p /opt/android-sdk/build-tools /opt/android-sdk/platforms \
    && curl -fsSL "$BUILD_TOOLS_URL" -o /tmp/bt.zip \
    && unzip -q /tmp/bt.zip -d /tmp/bt \
    && mv /tmp/bt/android-14 /opt/android-sdk/build-tools/34.0.0 \
    && curl -fsSL "$PLATFORM_URL" -o /tmp/pl.zip \
    && unzip -q /tmp/pl.zip -d /opt/android-sdk/platforms \
    && rm -rf /tmp/bt.zip /tmp/pl.zip /tmp/bt \
    && chmod +x /opt/android-sdk/build-tools/34.0.0/aapt2 \
                /opt/android-sdk/build-tools/34.0.0/d8 \
                /opt/android-sdk/build-tools/34.0.0/apksigner \
                /opt/android-sdk/build-tools/34.0.0/zipalign \
    && chmod -R a+rX /opt/android-sdk \
    && aapt2 version && d8 --version && apksigner --version && javac -version

# NDK (tuỳ chọn, ~2GB — bật khi cần build .so arm64/arm32)
# ARG NDK_URL=https://dl.google.com/android/repository/android-ndk-r26d-linux.zip
# RUN curl -fsSL "$NDK_URL" -o /tmp/ndk.zip && unzip -q /tmp/ndk.zip -d /opt \
#     && rm /tmp/ndk.zip
# ENV ANDROID_NDK_HOME=/opt/android-ndk-r26d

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
