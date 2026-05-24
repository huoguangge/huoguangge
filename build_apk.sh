#!/bin/bash
# 火灮阁 APK 一键构建
set -e
cd "$(dirname "$0")"

echo "火灮阁 APK 构建器"
echo "================"

# 1. 复制最新离线文件到 Android assets
echo "[1/3] 同步离线文件..."
mkdir -p android/app/src/main/assets
cp offline_app/*.html android/app/src/main/assets/
cp offline_app/*.js android/app/src/main/assets/
echo "  已同步 $(ls offline_app/*.js offline_app/*.html | wc -l) 个文件"

# 2. 检查 JDK
echo "[2/3] 检查 JDK..."
if ! command -v java &>/dev/null; then
    echo "  未找到 Java，正在安装 JDK 17..."
    JDK_DIR="$HOME/.huoguangge/jdk-17"
    mkdir -p "$JDK_DIR"
    JDK_URL="https://github.com/adoptium/temurin17-binaries/releases/download/jdk-17.0.9%2B9/OpenJDK17U-jdk_x64_mac_hotspot_17.0.9_9.tar.gz"
    curl -L --progress-bar "$JDK_URL" -o /tmp/jdk17.tar.gz
    tar xzf /tmp/jdk17.tar.gz -C "$JDK_DIR" --strip-components=1
    rm /tmp/jdk17.tar.gz
    echo "  JDK 17 安装完成"
fi
export JAVA_HOME="$HOME/.huoguangge/jdk-17"
export PATH="$JAVA_HOME/bin:$PATH"

# 3. 检查 Android SDK
echo "[3/3] 构建 APK..."
SDK_DIR="$HOME/.huoguangge/android-sdk"
export ANDROID_SDK_ROOT="$SDK_DIR"

if [ ! -f "$SDK_DIR/platforms/android-34/source.properties" ]; then
    echo "  安装 Android SDK (约 200MB，仅首次)..."
    mkdir -p "$SDK_DIR"
    CMDLINE_URL="https://dl.google.com/android/repository/commandlinetools-mac-11076708_latest.zip"
    curl -L --progress-bar "$CMDLINE_URL" -o /tmp/cmdline.zip
    unzip -qo /tmp/cmdline.zip -d /tmp/cmdline
    mkdir -p "$SDK_DIR/cmdline-tools"
    mv /tmp/cmdline/cmdline-tools "$SDK_DIR/cmdline-tools/latest"
    rm -rf /tmp/cmdline /tmp/cmdline.zip
    yes | "$SDK_DIR/cmdline-tools/latest/bin/sdkmanager" --sdk_root="$SDK_DIR" \
        "platforms;android-34" "build-tools;34.0.0" "platform-tools" 2>/dev/null || true
fi

# Generate Gradle wrapper
cd android
if [ ! -f gradlew ]; then
    GRADLE_URL="https://services.gradle.org/distributions/gradle-8.2-bin.zip"
    curl -L --progress-bar "$GRADLE_URL" -o /tmp/gradle.zip
    unzip -qo /tmp/gradle.zip -d /tmp/gradle
    /tmp/gradle/gradle-8.2/bin/gradle wrapper --gradle-version 8.2 2>/dev/null
    rm -rf /tmp/gradle /tmp/gradle.zip
fi

./gradlew assembleDebug 2>&1 | tail -20

APK="app/build/outputs/apk/debug/app-debug.apk"
if [ -f "$APK" ]; then
    cp "$APK" ../火灮阁.apk
    echo ""
    echo "============================"
    echo "  APK 构建成功！"
    echo "  文件: $(cd .. && pwd)/火灮阁.apk"
    echo "  传到手机安装即可"
    echo "  无需服务器，完全离线运行"
    echo "============================"
else
    echo "构建失败"
    exit 1
fi
