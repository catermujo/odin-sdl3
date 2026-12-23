#!/usr/bin/env bash

set -e

clone_at_revision() {
    local dir="$1"
    local revision="$2"
    local remote="$3"
    shift 3
    local clone_args=("$@")
    local filtered_clone_args=()
    local has_recurse_submodules=0
    local has_shallow_submodules=0
    local arg
    for arg in "${clone_args[@]}"; do
        case "$arg" in
            --recurse-submodules)
                has_recurse_submodules=1
                ;;
            --shallow-submodules)
                has_shallow_submodules=1
                ;;
            *)
                filtered_clone_args+=("$arg")
                ;;
        esac
    done

    if [ -d "$dir" ] && [ ! -d "$dir/.git" ]; then
        rm -rf "$dir"
    fi

    if [ ! -d "$dir/.git" ]; then
        if ! git clone "${filtered_clone_args[@]}" "$remote" "$dir"; then
            if [ "$has_shallow_submodules" -eq 0 ]; then
                return 1
            fi
            local fallback_args=()
            for arg in "${filtered_clone_args[@]}"; do
                if [ "$arg" = "--depth=1" ] || [ "$arg" = "--depth" ]; then
                    continue
                fi
                fallback_args+=("$arg")
            done
            rm -rf "$dir"
            git clone "${fallback_args[@]}" "$remote" "$dir"
        fi
    fi

    local fetch_ref="$revision"
    if [ "${revision#refs/}" != "$revision" ]; then
        fetch_ref="$revision:$revision"
    fi

    if ! git -C "$dir" rev-parse -q --verify "$revision^{commit}" >/dev/null; then
        git -C "$dir" fetch origin "$fetch_ref"
    fi

    if ! git -C "$dir" -c advice.detachedHead=false checkout -f "$revision"; then
        git -C "$dir" -c advice.detachedHead=false checkout -f FETCH_HEAD
    fi

    if [ "$has_recurse_submodules" -eq 1 ] && [ -f "$dir/.gitmodules" ]; then
        local submodule_args=(--init --recursive)
        if [ "$dir" = "SDL_mixer" ]; then
            submodule_args+=(
                external/flac
                external/ogg
                external/opus
                external/opusfile
                external/tremor
                external/vorbis
            )
        fi

        if git -C "$dir" submodule update "${submodule_args[@]}" --depth 1; then
            return
        fi
        git -C "$dir" submodule sync --recursive
        if git -C "$dir" submodule update "${submodule_args[@]}"; then
            return
        fi

        echo "Submodule pinned revision fetch failed in $dir; retrying pinned refs without shallow mode"
        git -C "$dir" submodule deinit -f --all || true
        rm -rf "$dir/.git/modules"
        git -C "$dir" submodule sync --recursive
        git -C "$dir" submodule update "${submodule_args[@]}"
    fi
}

clone_at_revision SDL refs/tags/release-3.4.20 https://github.com/libsdl-org/SDL --depth=1 --recurse-submodules -j 4 --shallow-submodules
clone_at_revision SDL_image refs/tags/release-3.4.0 https://github.com/libsdl-org/SDL_image --depth=1 --recurse-submodules -j 10 --shallow-submodules
clone_at_revision SDL_ttf 053bbc89517471427748a082583c9eada55c07b5 https://github.com/libsdl-org/SDL_ttf --depth=1 --recurse-submodules -j 10 --shallow-submodules
clone_at_revision SDL_mixer refs/tags/release-3.2.0 https://github.com/libsdl-org/SDL_mixer --depth=1 --recurse-submodules -j 4 --shallow-submodules

linux_arch_dir() {
    case "$(uname -m)" in
        x86_64 | amd64) echo "linux_x64" ;;
        aarch64 | arm64) echo "linux_arm64" ;;
        *) echo "linux_$(uname -m)" ;;
    esac
}

darwin_arch_dir() {
    case "$(uname -m)" in
        x86_64 | amd64) echo "darwin_x64" ;;
        aarch64 | arm64) echo "darwin_arm64" ;;
        *) echo "darwin_$(uname -m)" ;;
    esac
}

copy_shared_family() {
    local src_dir="$1"
    local lib_base="$2"
    local dst_dir="$3"
    local src
    local copied=0
    for src in "$src_dir"/"$lib_base".so*; do
        [ -e "$src" ] || continue
        cp -a "$src" "$dst_dir"/
        copied=1
    done
    if [ "$copied" -eq 0 ]; then
        echo "WARN: no files matched $src_dir/$lib_base.so*"
    fi
}

require_cmake_bool_on() {
    local cache_file="$1"
    local key="$2"
    if ! grep -Eq "^${key}:[^=]*=(ON|TRUE|1|YES)$" "$cache_file"; then
        echo "ERROR: ${key} is not ON in ${cache_file}"
        echo "------ SDL CMake cache summary ------"
        grep -E "^(CMAKE_SYSTEM_NAME|CMAKE_SYSTEM_PROCESSOR|UNIX|LINUX|SDL_VIDEO|SDL_X11|SDL_WAYLAND|SDL_VULKAN|SDL_RENDER_VULKAN):" "$cache_file" || true
        echo "-------------------------------------"
        exit 1
    fi
}

require_cmake_bool_off() {
    local cache_file="$1"
    local key="$2"
    if ! grep -Eq "^${key}:[^=]*=(OFF|FALSE|0|NO)$" "$cache_file"; then
        echo "ERROR: ${key} is not OFF in ${cache_file}"
        echo "------ SDL CMake cache summary ------"
        grep -E "^(CMAKE_SYSTEM_NAME|CMAKE_SYSTEM_PROCESSOR|UNIX|LINUX|SDL_VIDEO|SDL_X11|SDL_WAYLAND|SDL_VULKAN|SDL_RENDER_VULKAN):" "$cache_file" || true
        echo "-------------------------------------"
        exit 1
    fi
}

require_file_contains() {
    local file="$1"
    local needle="$2"
    if ! strings "$file" | grep -Fq "$needle"; then
        echo "ERROR: expected '$needle' in $file"
        exit 1
    fi
}

# Apply patches
for patch in patches/*.patch; do
    [ -f "$patch" ] && git -C SDL am --3way "$PWD/$patch" 2>/dev/null || true
done

EXTRA_CMAKE_FLAGS=()
HOST_OS="$(uname -s)"
if [ "$HOST_OS" = 'Linux' ]; then
    # Vendored Vorbis in SDL_mixer expects HAVE_ALLOCA_H from autotools; define it explicitly in our CMake flow.
    # Force SDL's Vulkan codepaths at compile-definition level because SDL's dep_option gate can evaluate
    # SDL_VULKAN=OFF on some modern CMake/policy combos despite Linux + SDL_VIDEO being enabled.
    EXTRA_CMAKE_FLAGS+=(-DCMAKE_C_FLAGS=-DHAVE_ALLOCA_H=1\ -DSDL_VIDEO_VULKAN=1)
fi
if [ "$HOST_OS" = 'Linux' ] || [ "$HOST_OS" = 'Darwin' ]; then
    # SDL sets cmake_minimum_required(VERSION 3.16), so CMP0127 defaults to OLD and
    # cmake_dependent_option() OR-conditions (like SDL_VULKAN deps) can evaluate incorrectly to OFF on modern CMake.
    EXTRA_CMAKE_FLAGS+=(-DCMAKE_POLICY_DEFAULT_CMP0127=NEW)
    EXTRA_CMAKE_FLAGS+=(-DSDL_VULKAN=ON)
fi
if [ "$HOST_OS" = 'Linux' ]; then
    # Linux runtime expects Vulkan-capable SDL window backend; force these toggles and fail during configure if not satisfiable.
    EXTRA_CMAKE_FLAGS+=(
        # Wayland has no native CPU framebuffer; the startup splash needs SDL texture rendering.
        -DSDL_RENDER=ON
        -DSDL_RENDER_VULKAN=ON
        -DSDL_X11=ON
        -DSDL_X11_XCURSOR=ON
    )
fi
if [ "$HOST_OS" = 'Darwin' ]; then
    EXTRA_CMAKE_FLAGS+=(-DSDL_METAL=ON)
fi

# Reconfigure from a clean cache so host/platform flips (or old option values) cannot silently disable Vulkan/X11.
rm -f libs/CMakeCache.txt
rm -rf libs/CMakeFiles
cmake -S . -B libs -DSDL_SHARED=ON -DSDL_STATIC=OFF -DSDL_VIRTUAL_JOYSTICK=OFF -DBUILD_SHARED_LIBS=ON -DCMAKE_BUILD_TYPE=Release -DSDLIMAGE_AVIF=ON "${EXTRA_CMAKE_FLAGS[@]}"
require_cmake_bool_off libs/CMakeCache.txt SDL_VIRTUAL_JOYSTICK
require_cmake_bool_on libs/CMakeCache.txt SDL_CAMERA
if [ "$HOST_OS" = 'Linux' ]; then
    require_cmake_bool_on libs/CMakeCache.txt SDL_X11
    require_cmake_bool_on libs/CMakeCache.txt SDL_X11_XCURSOR
    require_cmake_bool_on libs/CMakeCache.txt SDL_VULKAN
fi
if [ "$HOST_OS" = 'Darwin' ]; then
    require_cmake_bool_on libs/CMakeCache.txt SDL_VULKAN
    require_cmake_bool_on libs/CMakeCache.txt SDL_METAL
fi
if [ "$HOST_OS" = 'Darwin' ]; then
    ARCH_DIR=$(darwin_arch_dir)
    mkdir -p "$ARCH_DIR" "image/$ARCH_DIR" "ttf/$ARCH_DIR" "mixer/$ARCH_DIR"
    BUILD_JOBS=$(sysctl -n hw.ncpu)
    LIB_EXT=dylib
else
    BUILD_JOBS=$(nproc)
    LIB_EXT=so
fi
# Both builds need an explicit job count; bare --parallel ignores CMAKE_BUILD_PARALLEL_LEVEL.
cmake --build libs --parallel "$BUILD_JOBS" --config Release
cmake -S . -B libs_virtual -DSDL_SHARED=ON -DSDL_STATIC=OFF -DBUILD_SHARED_LIBS=ON -DCMAKE_BUILD_TYPE=Release -DSDLIMAGE_AVIF=OFF -DSDL_VIRTUAL_JOYSTICK=ON "${EXTRA_CMAKE_FLAGS[@]}"
require_cmake_bool_on libs_virtual/CMakeCache.txt SDL_VIRTUAL_JOYSTICK
cmake --build libs_virtual --target SDL3-shared --config Release --parallel "$BUILD_JOBS"
if [ "$HOST_OS" = 'Linux' ]; then
    require_file_contains "libs/SDL/libSDL3.so" "vkCreateXlibSurfaceKHR failed"
    require_file_contains "libs/SDL/libSDL3.so" "XcursorImageLoadCursor"
fi

if [ "$HOST_OS" = 'Darwin' ]; then
    # Keep only ABI-major SDL dylib names in vendor output; Odin bindings import these directly to avoid duplicate unversioned aliases.
    cp libs/SDL/libSDL3.0.dylib "$ARCH_DIR"/
    mkdir -p "$ARCH_DIR/virtual"
    cp libs_virtual/SDL/libSDL3.0.dylib "$ARCH_DIR/virtual"/
    cp libs/SDL_image/libSDL3_image.0.dylib "image/$ARCH_DIR"/
    cp libs/SDL_ttf/libSDL3_ttf.0.dylib "ttf/$ARCH_DIR"/
    cp libs/SDL_mixer/libSDL3_mixer.0.dylib "mixer/$ARCH_DIR"/
else
    ARCH_DIR=$(linux_arch_dir)
    mkdir -p "$ARCH_DIR" "$ARCH_DIR/virtual" "image/$ARCH_DIR" "ttf/$ARCH_DIR" "mixer/$ARCH_DIR"
    copy_shared_family libs/SDL libSDL3 "$ARCH_DIR"
    copy_shared_family libs_virtual/SDL libSDL3 "$ARCH_DIR/virtual"
    copy_shared_family libs/SDL_image libSDL3_image "image/$ARCH_DIR"
    copy_shared_family libs/SDL_ttf libSDL3_ttf "ttf/$ARCH_DIR"
    copy_shared_family libs/SDL_mixer libSDL3_mixer "mixer/$ARCH_DIR"
fi
if [ "$HOST_OS" = 'Darwin' ]; then
    # Stage only ABI-major external SDL_image dylibs so vendor output does not duplicate unversioned and patch-level aliases.
    for dylib in \
        libaom.3.dylib \
        libaom_version.dylib \
        libavif.16.dylib \
        libdav1d.6.dylib \
        libpng16.16.dylib \
        libwebp.7.dylib \
        libwebpdemux.2.dylib; do
        src="$(find libs/SDL_image/external -type f -name "$dylib" -print -quit)"
        if [ -n "$src" ]; then
            cp "$src" "image/$ARCH_DIR"/
        fi
    done
else
    # NOTE: do we actually need aom?
    find libs/SDL_image/external \
        \( -type f -o -type l \) \
        -name "*.so*" \
        -exec cp -a {} "image/$ARCH_DIR"/ \;
fi

cp -r SDL/include/SDL3/* include
cp -r SDL_image/include/SDL3_image/* image/include
cp -r SDL_ttf/include/SDL3_ttf/* ttf/include
cp -r SDL_mixer/include/SDL3_mixer/* mixer/include
