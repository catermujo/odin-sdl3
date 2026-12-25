#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
BUILD_ROOT="${SDL_MOBILE_BUILD_ROOT:-/Volumes/gamedev/tmp/sdl-mobile-build}"
JOBS="${JOBS:-$(sysctl -n hw.ncpu 2>/dev/null || nproc)}"
IOS_SIM_MIN="${IOS_SIM_MIN:-18.0}"
ANDROID_SDK="${ODIN_ANDROID_SDK:-${ANDROID_SDK_ROOT:-/Volumes/gamedev/android/sdk}}"
ANDROID_NDK="${ODIN_ANDROID_NDK:-$ANDROID_SDK/ndk/28.2.13676358}"
ANDROID_API="${ANDROID_API:-34}"
ANDROID_BUILD_TOOLS="${ANDROID_BUILD_TOOLS:-35.0.0}"
ANDROID_PLATFORM_JAR="$ANDROID_SDK/platforms/android-35/android.jar"

mkdir -p "$BUILD_ROOT"

build_iossim() {
    echo "==> Building SDL3 for iOS Simulator (arm64, minOS $IOS_SIM_MIN)"
    local sdl_build="$BUILD_ROOT/iossim-sdl3"
    local sdl_stage="$BUILD_ROOT/iossim-stage"
    local img_build="$BUILD_ROOT/iossim-sdl3-image"

    rm -rf "$sdl_build" "$sdl_stage" "$img_build"

    cmake -S "$ROOT/SDL" -B "$sdl_build" \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_SYSTEM_NAME=iOS \
        -DCMAKE_OSX_SYSROOT=iphonesimulator \
        -DCMAKE_OSX_ARCHITECTURES=arm64 \
        -DCMAKE_OSX_DEPLOYMENT_TARGET="$IOS_SIM_MIN" \
        -DCMAKE_POLICY_DEFAULT_CMP0127=NEW \
        -DSDL_SHARED=OFF \
        -DSDL_STATIC=ON \
        -DSDL_VULKAN=ON \
        -DSDL_METAL=ON \
        -DSDL_RENDER=ON \
        -DSDL_RENDER_VULKAN=ON \
        -DSDL_TEST_LIBRARY=OFF \
        -DSDL_TESTS=OFF \
        -DSDL_EXAMPLES=OFF \
        -DCMAKE_INSTALL_PREFIX="$sdl_stage"
    cmake --build "$sdl_build" --parallel "$JOBS" --config Release
    cmake --install "$sdl_build" --config Release

    mkdir -p "$ROOT/iossim_arm64"
    cp "$sdl_stage/lib/libSDL3.a" "$ROOT/iossim_arm64/SDL3.iossim.a"

    echo "==> Building SDL3_image for iOS Simulator (arm64)"
    cmake -S "$ROOT/SDL_image" -B "$img_build" \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_SYSTEM_NAME=iOS \
        -DCMAKE_OSX_SYSROOT=iphonesimulator \
        -DCMAKE_OSX_ARCHITECTURES=arm64 \
        -DCMAKE_OSX_DEPLOYMENT_TARGET="$IOS_SIM_MIN" \
        -DCMAKE_PREFIX_PATH="$sdl_stage" \
        -DSDL3_DIR="$sdl_stage/lib/cmake/SDL3" \
        -DBUILD_SHARED_LIBS=OFF \
        -DSDLIMAGE_VENDORED=OFF \
        -DSDLIMAGE_BACKEND_IMAGEIO=ON \
        -DSDLIMAGE_BACKEND_STB=ON \
        -DSDLIMAGE_PNG_LIBPNG=OFF \
        -DSDLIMAGE_AVIF=OFF \
        -DSDLIMAGE_WEBP=OFF \
        -DSDLIMAGE_TIF=OFF \
        -DSDLIMAGE_JXL=OFF \
        -DSDLIMAGE_TESTS=OFF \
        -DSDLIMAGE_SAMPLES=OFF \
        -DSDLIMAGE_INSTALL=OFF
    cmake --build "$img_build" --parallel "$JOBS" --config Release

    mkdir -p "$ROOT/image/iossim_arm64"
    cp "$img_build/libSDL3_image.a" "$ROOT/image/iossim_arm64/SDL3_image.iossim.a"
}

build_android() {
    if [ ! -d "$ANDROID_NDK" ]; then
        echo "ERROR: Android NDK not found at $ANDROID_NDK" >&2
        exit 1
    fi
    local toolchain="$ANDROID_NDK/build/cmake/android.toolchain.cmake"
    local sdl_build="$BUILD_ROOT/android-sdl3"
    local sdl_stage="$BUILD_ROOT/android-stage"
    local img_build="$BUILD_ROOT/android-sdl3-image"
    local java_build="$BUILD_ROOT/android-java"

    rm -rf "$sdl_build" "$sdl_stage" "$img_build" "$java_build"

    echo "==> Building SDL3 for Android (arm64-v8a, API $ANDROID_API)"
    cmake -S "$ROOT/SDL" -B "$sdl_build" \
        -DCMAKE_TOOLCHAIN_FILE="$toolchain" \
        -DANDROID_ABI=arm64-v8a \
        -DANDROID_PLATFORM="android-$ANDROID_API" \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_POLICY_DEFAULT_CMP0127=NEW \
        -DSDL_SHARED=ON \
        -DSDL_STATIC=OFF \
        -DSDL_VULKAN=ON \
        -DSDL_RENDER=ON \
        -DSDL_RENDER_VULKAN=ON \
        -DSDL_TEST_LIBRARY=OFF \
        -DSDL_TESTS=OFF \
        -DSDL_EXAMPLES=OFF \
        -DCMAKE_INSTALL_PREFIX="$sdl_stage"
    cmake --build "$sdl_build" --parallel "$JOBS" --config Release
    cmake --install "$sdl_build" --config Release

    mkdir -p "$ROOT/android_arm64"
    cp "$sdl_stage/lib/libSDL3.so" "$ROOT/android_arm64/libSDL3.so"

    echo "==> Building SDL3_image for Android (arm64-v8a, API $ANDROID_API)"
    cmake -S "$ROOT/SDL_image" -B "$img_build" \
        -DCMAKE_TOOLCHAIN_FILE="$toolchain" \
        -DANDROID_ABI=arm64-v8a \
        -DANDROID_PLATFORM="android-$ANDROID_API" \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_PREFIX_PATH="$sdl_stage" \
        -DSDL3_DIR="$sdl_stage/lib/cmake/SDL3" \
        -DBUILD_SHARED_LIBS=ON \
        -DSDLIMAGE_VENDORED=OFF \
        -DSDLIMAGE_DEPS_SHARED=OFF \
        -DSDLIMAGE_BACKEND_STB=ON \
        -DSDLIMAGE_PNG_LIBPNG=OFF \
        -DSDLIMAGE_AVIF=OFF \
        -DSDLIMAGE_WEBP=OFF \
        -DSDLIMAGE_TIF=OFF \
        -DSDLIMAGE_JXL=OFF \
        -DSDLIMAGE_TESTS=OFF \
        -DSDLIMAGE_SAMPLES=OFF \
        -DSDLIMAGE_INSTALL=OFF
    cmake --build "$img_build" --parallel "$JOBS" --config Release

    mkdir -p "$ROOT/image/android_arm64"
    cp "$img_build/libSDL3_image.so" "$ROOT/image/android_arm64/libSDL3_image.so"

    echo "==> Compiling SDL3 Java activity classes to DEX"
    mkdir -p "$java_build/classes" "$java_build/dex"
    local java_bin="${JAVA_HOME:+$JAVA_HOME/bin/}"
    local d8_bin="$ANDROID_SDK/build-tools/$ANDROID_BUILD_TOOLS/d8"
    "${java_bin}javac" \
        --release 8 \
        -cp "$ANDROID_PLATFORM_JAR" \
        -d "$java_build/classes" \
        "$ROOT"/SDL/android-project/app/src/main/java/org/libsdl/app/*.java
    "$d8_bin" \
        --min-api 29 \
        --lib "$ANDROID_PLATFORM_JAR" \
        --output "$java_build/dex" \
        $(find "$java_build/classes" -name '*.class')
    cp "$java_build/dex/classes.dex" "$ROOT/android_arm64/sdl3_classes.dex"
}

TARGET="${1:-all}"
case "$TARGET" in
    iossim)  build_iossim ;;
    android) build_android ;;
    all)     build_iossim; build_android ;;
    *) echo "Usage: $0 [iossim|android|all]" >&2; exit 1 ;;
esac

echo "==> Done building mobile SDL3 artifacts ($TARGET)"
