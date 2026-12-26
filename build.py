#!/usr/bin/env python3
"""Build SDL3, SDL3_image, SDL3_ttf, and SDL3_mixer native libraries for odin-sdl3."""

from __future__ import annotations

import argparse
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class UpstreamRepo:
    name: str
    revision: str
    remote: str
    clone_jobs: int
    submodule_paths: tuple[str, ...] = ()


UPSTREAMS: tuple[UpstreamRepo, ...] = (
    UpstreamRepo(
        name="SDL",
        revision="refs/tags/release-3.4.20",
        remote="https://github.com/libsdl-org/SDL",
        clone_jobs=4,
    ),
    UpstreamRepo(
        name="SDL_image",
        revision="refs/tags/release-3.4.0",
        remote="https://github.com/libsdl-org/SDL_image",
        clone_jobs=10,
    ),
    UpstreamRepo(
        name="SDL_ttf",
        revision="053bbc89517471427748a082583c9eada55c07b5",
        remote="https://github.com/libsdl-org/SDL_ttf",
        clone_jobs=10,
    ),
    UpstreamRepo(
        name="SDL_mixer",
        revision="refs/tags/release-3.2.0",
        remote="https://github.com/libsdl-org/SDL_mixer",
        clone_jobs=4,
        submodule_paths=(
            "external/flac",
            "external/ogg",
            "external/opus",
            "external/opusfile",
            "external/tremor",
            "external/vorbis",
        ),
    ),
)

MOBILE_UPSTREAM_NAMES = {"SDL", "SDL_image"}

DARWIN_DEFAULT_DEPLOYMENT_TARGET = "26.0"
DEFAULT_ANDROID_SDK = Path("/Volumes/gamedev/android/sdk")
DEFAULT_ANDROID_API = "34"
DEFAULT_IOS_MIN_OS = "18.0"

DARWIN_IMAGE_EXTERNAL_DYLIBS: tuple[str, ...] = (
    "libaom.3.dylib",
    "libaom_version.dylib",
    "libavif.16.dylib",
    "libdav1d.6.dylib",
    "libpng16.16.dylib",
    "libwebp.7.dylib",
    "libwebpdemux.2.dylib",
)

LINUX_REQUIRED_SDL_STRINGS: tuple[str, ...] = (
    "vkCreateXlibSurfaceKHR failed",
    "XcursorImageLoadCursor",
)

CACHE_SUMMARY_KEYS = {
    "CMAKE_SYSTEM_NAME",
    "CMAKE_SYSTEM_PROCESSOR",
    "UNIX",
    "LINUX",
    "SDL_VIDEO",
    "SDL_X11",
    "SDL_X11_XCURSOR",
    "SDL_WAYLAND",
    "SDL_VULKAN",
    "SDL_METAL",
    "SDL_CAMERA",
    "SDL_VIRTUAL_JOYSTICK",
    "SDL_RENDER_VULKAN",
}

HEADER_COPIES: tuple[tuple[str, str], ...] = (
    ("SDL/include/SDL3", "include"),
    ("SDL_image/include/SDL3_image", "image/include"),
    ("SDL_ttf/include/SDL3_ttf", "ttf/include"),
    ("SDL_mixer/include/SDL3_mixer", "mixer/include"),
)


def format_cmd(cmd: list[str], cwd: Path | None = None) -> str:
    rendered = " ".join(shlex.quote(part) for part in cmd)
    if cwd is not None:
        return f"(cd {shlex.quote(str(cwd))} && {rendered})"
    return rendered


def run_cmd(
    cmd: list[str],
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    capture: bool = False,
    dry_run: bool = False,
) -> subprocess.CompletedProcess[str]:
    if dry_run:
        print(f"[dry-run] {format_cmd(cmd, cwd=cwd)}")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    try:
        return subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
            check=True,
            text=True,
            capture_output=capture,
        )
    except FileNotFoundError as exc:
        raise SystemExit(f"Required executable not found: {cmd[0]}") from exc
    except subprocess.CalledProcessError as exc:
        details = ""
        if capture:
            stderr = (exc.stderr or "").strip()
            stdout = (exc.stdout or "").strip()
            details = f"\n{stderr or stdout}" if (stderr or stdout) else ""
        raise SystemExit(f"Command failed ({exc.returncode}): {format_cmd(cmd, cwd=cwd)}{details}") from exc


def detect_os() -> str:
    system = platform.system().lower()
    if system == "darwin":
        return "darwin"
    if system == "linux":
        return "linux"
    if system == "windows":
        return "windows"
    raise SystemExit(f"Unsupported host OS: {platform.system()}")


def normalize_arch(raw_arch: str, host_os: str, target: str) -> str:
    arch = raw_arch.strip().lower()
    if arch in {"x86_64", "amd64", "x64"}:
        return "x64"
    if arch in {"aarch64", "arm64", "arm64-v8a"}:
        return "arm64"
    if target == "host" and host_os == "windows" and arch == "x86":
        return "x64"
    raise SystemExit(f"Unsupported architecture for {target}: {raw_arch}")


def resolve_arch(host_os: str, target: str, arch_override: str | None) -> str:
    if target == "host":
        if arch_override:
            return normalize_arch(arch_override, host_os, target)
        if host_os == "windows":
            raw = os.environ.get("VSCMD_ARG_TGT_ARCH") or os.environ.get("PROCESSOR_ARCHITECTURE") or platform.machine()
        else:
            raw = platform.machine()
        return normalize_arch(raw, host_os, target)

    arch = normalize_arch(arch_override, host_os, target) if arch_override else "arm64"
    if target == "ios" and arch != "arm64":
        raise SystemExit(f"iOS target supports arm64 only (got --arch {arch_override})")
    if arch not in {"arm64", "x64"}:
        raise SystemExit(f"Unsupported architecture for {target}: {arch}")
    return arch


def resolve_mode(target: str, mode_override: str | None) -> str:
    if target in {"ios", "iossim"}:
        mode = mode_override or "static"
        if mode != "static":
            raise SystemExit(f"Target {target} supports static linkage only (got --mode {mode})")
        return mode
    if target == "android":
        return mode_override or "shared"
    return mode_override or "all"


def version_sort_key(name: str) -> tuple[int, ...]:
    parts = [int(token) for token in re.findall(r"\d+", name)]
    return tuple(parts) if parts else (0,)


def resolve_android_sdk(dry_run: bool) -> Path:
    for var in ("ODIN_ANDROID_SDK", "ANDROID_SDK_ROOT", "ANDROID_HOME"):
        value = os.environ.get(var)
        if value:
            candidate = Path(value).expanduser()
            if candidate.is_dir():
                return candidate
    if DEFAULT_ANDROID_SDK.is_dir():
        return DEFAULT_ANDROID_SDK
    if dry_run:
        return Path("<ANDROID_SDK>")
    raise SystemExit(
        "Android SDK not found. Set ODIN_ANDROID_SDK, ANDROID_SDK_ROOT, or ANDROID_HOME."
    )


def resolve_android_ndk(sdk: Path, dry_run: bool) -> tuple[Path, Path]:
    ndk: Path | None = None
    for var in ("ODIN_ANDROID_NDK", "ANDROID_NDK_HOME", "ANDROID_NDK_ROOT"):
        value = os.environ.get(var)
        if value:
            candidate = Path(value).expanduser()
            if candidate.is_dir():
                ndk = candidate
                break

    if ndk is None and sdk.is_dir():
        ndk_root = sdk / "ndk"
        if ndk_root.is_dir():
            candidates = [p for p in ndk_root.iterdir() if p.is_dir()]
            if candidates:
                ndk = max(candidates, key=lambda p: version_sort_key(p.name))

    if ndk is None:
        if dry_run:
            fake_ndk = Path("<ANDROID_NDK>")
            return fake_ndk, fake_ndk / "toolchains" / "llvm" / "prebuilt" / "<host>" / "bin"
        raise SystemExit(
            "Android NDK not found. Set ODIN_ANDROID_NDK, ANDROID_NDK_HOME, ANDROID_NDK_ROOT, "
            "or install an NDK under the Android SDK."
        )

    prebuilt_bins = sorted(p for p in (ndk / "toolchains" / "llvm" / "prebuilt").glob("*/bin") if p.is_dir())
    if not prebuilt_bins:
        if dry_run:
            return ndk, ndk / "toolchains" / "llvm" / "prebuilt" / "<host>" / "bin"
        raise SystemExit(f"Android NDK LLVM prebuilt bin directory not found under {ndk}")

    return ndk, prebuilt_bins[0]


def resolve_android_dex_tools(sdk: Path, dry_run: bool) -> tuple[str, Path, Path]:
    java_home = os.environ.get("JAVA_HOME")
    javac_name = "javac.exe" if os.name == "nt" else "javac"
    javac_bin = str(Path(java_home) / "bin" / javac_name) if java_home else "javac"

    d8_name = "d8.bat" if os.name == "nt" else "d8"
    d8_path: Path | None = None
    if sdk.is_dir():
        build_tools_override = os.environ.get("ANDROID_BUILD_TOOLS")
        if build_tools_override:
            candidate = sdk / "build-tools" / build_tools_override / d8_name
            if candidate.is_file():
                d8_path = candidate
        if d8_path is None:
            bt_root = sdk / "build-tools"
            if bt_root.is_dir():
                for version_dir in sorted(
                    (p for p in bt_root.iterdir() if p.is_dir()),
                    key=lambda p: version_sort_key(p.name),
                    reverse=True,
                ):
                    candidate = version_dir / d8_name
                    if candidate.is_file():
                        d8_path = candidate
                        break

    platform_jar: Path | None = None
    if sdk.is_dir():
        platforms_root = sdk / "platforms"
        if platforms_root.is_dir():
            for plat_dir in sorted(
                (p for p in platforms_root.iterdir() if p.is_dir() and p.name.startswith("android-")),
                key=lambda p: version_sort_key(p.name),
                reverse=True,
            ):
                jar = plat_dir / "android.jar"
                if jar.is_file():
                    platform_jar = jar
                    break

    if d8_path is None:
        if dry_run:
            d8_path = sdk / "build-tools" / "<version>" / d8_name
        else:
            raise SystemExit(f"Android build-tools {d8_name} not found under {sdk / 'build-tools'}")
    if platform_jar is None:
        if dry_run:
            platform_jar = sdk / "platforms" / "android-<ver>" / "android.jar"
        else:
            raise SystemExit(f"Android platform android.jar not found under {sdk / 'platforms'}")

    return javac_bin, d8_path, platform_jar


def build_env(host_os: str, target: str) -> tuple[dict[str, str], str | None]:
    env = os.environ.copy()
    deployment_target: str | None = None
    if target == "host" and host_os == "darwin":
        deployment_target = env.get("MACOSX_DEPLOYMENT_TARGET") or DARWIN_DEFAULT_DEPLOYMENT_TARGET
        env["MACOSX_DEPLOYMENT_TARGET"] = deployment_target
    elif host_os == "windows":
        # Managed builds must finish with their MSBuild workers instead of retaining broker processes.
        env["MSBUILDDISABLENODEREUSE"] = "1"
    return env, deployment_target


def git_rev_exists(repo_dir: Path, revision: str) -> bool:
    result = subprocess.run(
        ["git", "-C", str(repo_dir), "rev-parse", "-q", "--verify", f"{revision}^{{commit}}"],
        check=False,
        text=True,
        capture_output=True,
    )
    return result.returncode == 0


def ensure_upstream_repo(base_dir: Path, repo: UpstreamRepo, dry_run: bool) -> None:
    repo_dir = base_dir / repo.name
    if repo_dir.exists() and not (repo_dir / ".git").exists():
        if dry_run:
            print(f"[dry-run] rm -rf {repo_dir}")
        else:
            shutil.rmtree(repo_dir)

    if not (repo_dir / ".git").exists():
        print(f"Cloning {repo.remote} into {repo_dir.name}...")
        shallow_cmd = ["git", "clone", "--depth=1", "-j", str(repo.clone_jobs), repo.remote, str(repo_dir)]
        if dry_run:
            run_cmd(shallow_cmd, dry_run=True)
        else:
            result = subprocess.run(shallow_cmd, check=False, text=True)
            if result.returncode != 0:
                if repo_dir.exists():
                    shutil.rmtree(repo_dir)
                run_cmd(["git", "clone", "-j", str(repo.clone_jobs), repo.remote, str(repo_dir)])

    fetch_ref = f"{repo.revision}:{repo.revision}" if repo.revision.startswith("refs/") else repo.revision
    if dry_run:
        print(f"[dry-run] ensure {repo.name} is checked out at {repo.revision}")
    else:
        if not git_rev_exists(repo_dir, repo.revision):
            shallow_fetch = subprocess.run(
                ["git", "-C", str(repo_dir), "fetch", "--depth=1", "origin", fetch_ref],
                check=False,
                text=True,
            )
            if shallow_fetch.returncode != 0:
                run_cmd(["git", "-C", str(repo_dir), "fetch", "origin", fetch_ref])

        checkout = subprocess.run(
            ["git", "-C", str(repo_dir), "-c", "advice.detachedHead=false", "checkout", "-f", "--detach", repo.revision],
            check=False,
            text=True,
        )
        if checkout.returncode != 0:
            run_cmd(
                [
                    "git",
                    "-C",
                    str(repo_dir),
                    "-c",
                    "advice.detachedHead=false",
                    "checkout",
                    "-f",
                    "--detach",
                    "FETCH_HEAD",
                ]
            )

    if dry_run:
        if repo.submodule_paths:
            print(f"[dry-run] update submodules in {repo.name}: {', '.join(repo.submodule_paths)}")
        else:
            print(f"[dry-run] update submodules in {repo.name} (if .gitmodules exists)")
        return

    if (repo_dir / ".gitmodules").is_file():
        sub_paths = list(repo.submodule_paths)
        shallow_sub = subprocess.run(
            ["git", "-C", str(repo_dir), "submodule", "update", "--init", "--recursive", "--depth", "1", *sub_paths],
            check=False,
            text=True,
        )
        if shallow_sub.returncode == 0:
            return

        run_cmd(["git", "-C", str(repo_dir), "submodule", "sync", "--recursive"])
        full_sub = subprocess.run(
            ["git", "-C", str(repo_dir), "submodule", "update", "--init", "--recursive", *sub_paths],
            check=False,
            text=True,
        )
        if full_sub.returncode == 0:
            return

        print(f"Submodule pinned revision fetch failed in {repo.name}; retrying pinned refs without shallow mode")
        subprocess.run(
            ["git", "-C", str(repo_dir), "submodule", "deinit", "-f", "--all"],
            check=False,
            text=True,
        )
        modules_dir = repo_dir / ".git" / "modules"
        if modules_dir.exists():
            shutil.rmtree(modules_dir)
        run_cmd(["git", "-C", str(repo_dir), "submodule", "sync", "--recursive"])
        run_cmd(["git", "-C", str(repo_dir), "submodule", "update", "--init", "--recursive", *sub_paths])


def apply_sdl_patches(base_dir: Path, dry_run: bool) -> None:
    sdl_dir = base_dir / "SDL"
    patches_dir = base_dir / "patches"
    if not patches_dir.is_dir():
        return
    patch_files = sorted(path for path in patches_dir.glob("*.patch") if path.is_file())
    if not patch_files:
        return

    if dry_run:
        for patch in patch_files:
            print(f"[dry-run] apply patch {patch.name} onto {sdl_dir.name}")
        return

    if (sdl_dir / ".git" / "rebase-apply").exists():
        subprocess.run(["git", "-C", str(sdl_dir), "am", "--abort"], check=False, text=True, capture_output=True)

    git_env = os.environ.copy()
    git_env.setdefault("GIT_COMMITTER_NAME", "SDL Build")
    git_env.setdefault("GIT_COMMITTER_EMAIL", "sdl-build@localhost")
    git_env.setdefault("GIT_AUTHOR_NAME", "SDL Build")
    git_env.setdefault("GIT_AUTHOR_EMAIL", "sdl-build@localhost")

    for patch in patch_files:
        already_applied = subprocess.run(
            ["git", "-C", str(sdl_dir), "apply", "--ignore-space-change", "--reverse", "--check", str(patch)],
            check=False,
            text=True,
            capture_output=True,
        )
        if already_applied.returncode == 0:
            continue

        result = subprocess.run(
            ["git", "-C", str(sdl_dir), "am", "--3way", str(patch)],
            env=git_env,
            check=False,
            text=True,
            capture_output=True,
        )
        if result.returncode != 0:
            subprocess.run(["git", "-C", str(sdl_dir), "am", "--abort"], check=False, text=True, capture_output=True)
            recheck = subprocess.run(
                ["git", "-C", str(sdl_dir), "apply", "--ignore-space-change", "--reverse", "--check", str(patch)],
                check=False,
                text=True,
                capture_output=True,
            )
            if recheck.returncode == 0:
                continue
            details = (result.stderr or result.stdout or "").strip()
            raise SystemExit(f"Failed to apply patch {patch.name} onto SDL:\n{details}")


def clean_cmake_cache(build_dir: Path, dry_run: bool) -> None:
    cache_file = build_dir / "CMakeCache.txt"
    cmake_files = build_dir / "CMakeFiles"
    if dry_run:
        print(f"[dry-run] clean CMake cache in {build_dir.name}")
        return
    if cache_file.exists():
        cache_file.unlink()
    if cmake_files.exists():
        shutil.rmtree(cmake_files)


def parse_cmake_cache(cache_file: Path) -> dict[str, str]:
    if not cache_file.is_file():
        raise SystemExit(f"CMakeCache.txt not found: {cache_file}")
    values: dict[str, str] = {}
    pattern = re.compile(r"^([^:#=\s]+):[^=]*=(.*)$")
    for line in cache_file.read_text(encoding="utf-8", errors="replace").splitlines():
        match = pattern.match(line)
        if match:
            values[match.group(1)] = match.group(2).strip()
    return values


def require_cmake_bool(cache_file: Path, key: str, expected: bool) -> None:
    values = parse_cmake_cache(cache_file)
    raw = values.get(key, "")
    upper = raw.upper()
    truthy = upper in {"ON", "TRUE", "1", "YES"}
    falsy = upper in {"OFF", "FALSE", "0", "NO"}
    ok = truthy if expected else falsy
    if not ok:
        expected_label = "ON" if expected else "OFF"
        summary_lines = [
            f"  {name}={values[name]}" for name in sorted(CACHE_SUMMARY_KEYS) if name in values
        ]
        summary = "\n".join(summary_lines)
        raise SystemExit(
            f"ERROR: {key} is {raw or '<unset>'} (expected {expected_label}) in {cache_file}\n"
            f"------ SDL CMake cache summary ------\n{summary}\n"
            "-------------------------------------"
        )


def require_binary_contains(file_path: Path, needle: str) -> None:
    if not file_path.is_file():
        raise SystemExit(f"Expected binary missing for symbol check: {file_path}")
    data = file_path.read_bytes()
    if needle.encode("ascii") not in data:
        raise SystemExit(f"ERROR: expected {needle!r} in {file_path}")


def extra_cmake_flags(host_os: str, arch: str, mode: str, deployment_target: str | None) -> list[str]:
    flags: list[str] = []
    if host_os == "linux":
        if mode == "shared":
            # Vendored Vorbis in SDL_mixer expects HAVE_ALLOCA_H from autotools; define it explicitly in our CMake flow.
            # Force SDL's Vulkan codepaths at compile-definition level because SDL's dep_option gate can evaluate
            # SDL_VULKAN=OFF on some modern CMake/policy combos despite Linux + SDL_VIDEO being enabled.
            flags.append("-DCMAKE_C_FLAGS=-DHAVE_ALLOCA_H=1 -DSDL_VIDEO_VULKAN=1")
        else:
            flags.append("-DCMAKE_C_FLAGS=-DHAVE_ALLOCA_H=1")
        flags.extend(
            [
                "-DCMAKE_POLICY_DEFAULT_CMP0127=NEW",
                "-DSDL_VULKAN=ON",
                "-DSDL_CAMERA=ON",
                "-DSDL_RENDER=ON",
                "-DSDL_RENDER_VULKAN=ON",
                "-DSDL_X11=ON",
                "-DSDL_X11_XCURSOR=ON",
            ]
        )
    elif host_os == "darwin":
        assert deployment_target is not None
        flags.extend(
            [
                f"-DCMAKE_OSX_DEPLOYMENT_TARGET={deployment_target}",
                "-DCMAKE_POLICY_DEFAULT_CMP0127=NEW",
                "-DSDL_VULKAN=ON",
                "-DSDL_METAL=ON",
                "-DSDL_CAMERA=ON",
            ]
        )
    elif host_os == "windows":
        flags.extend(
            [
                "-A",
                arch,
                "-DSDL_VULKAN=ON",
                "-DSDL_CAMERA=ON",
            ]
        )
    return flags


def build_dirs(base_dir: Path, host_os: str) -> tuple[Path, Path, Path]:
    if host_os == "windows":
        return base_dir / "build", base_dir / "build_virtual", base_dir / "build_static"
    return base_dir / "libs", base_dir / "libs_virtual", base_dir / "build_static"


def copy_entry_preserve_symlink(src: Path, dst: Path) -> None:
    if dst.is_symlink() or dst.exists():
        dst.unlink()
    if src.is_symlink():
        os.symlink(os.readlink(src), dst)
    else:
        shutil.copy2(src, dst)


def copy_file_deref(src: Path, dst: Path, dry_run: bool) -> None:
    if dry_run:
        print(f"[dry-run] copy {src} -> {dst}")
        return
    if not src.is_file():
        raise SystemExit(f"Expected build output missing: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_symlink():
        dst.unlink()
    shutil.copy2(src, dst)


def copy_shared_family_linux(src_dir: Path, lib_base: str, dst_dir: Path, dry_run: bool) -> None:
    if dry_run:
        print(f"[dry-run] copy {src_dir}/{lib_base}.so* -> {dst_dir}/")
        return
    dst_dir.mkdir(parents=True, exist_ok=True)
    matches = sorted(src_dir.glob(f"{lib_base}.so*"))
    if not matches:
        raise SystemExit(f"No shared library files matched {src_dir / f'{lib_base}.so*'}")
    for src in matches:
        copy_entry_preserve_symlink(src, dst_dir / src.name)


def copy_headers(base_dir: Path, dry_run: bool) -> None:
    for src_rel, dst_rel in HEADER_COPIES:
        src_dir = base_dir / src_rel
        dst_dir = base_dir / dst_rel
        if dry_run:
            print(f"[dry-run] copy headers {src_dir} -> {dst_dir}")
            continue
        if not src_dir.is_dir():
            raise SystemExit(f"Expected header directory missing: {src_dir}")
        shutil.copytree(src_dir, dst_dir, dirs_exist_ok=True)


def build_shared(
    base_dir: Path,
    host_os: str,
    arch: str,
    jobs: int,
    env: dict[str, str],
    deployment_target: str | None,
    dry_run: bool,
) -> None:
    shared_dir, virtual_dir, _ = build_dirs(base_dir, host_os)
    extra = extra_cmake_flags(host_os, arch, "shared", deployment_target)
    arch_dir = f"{host_os}_{arch}"

    clean_cmake_cache(shared_dir, dry_run=dry_run)
    shared_configure = [
        "cmake",
        "-S",
        str(base_dir),
        "-B",
        str(shared_dir),
        "-DSDL_SHARED=ON",
        "-DSDL_STATIC=OFF",
        "-DSDL_VIRTUAL_JOYSTICK=OFF",
        "-DBUILD_SHARED_LIBS=ON",
        "-DCMAKE_BUILD_TYPE=Release",
        "-DSDLIMAGE_AVIF=ON",
        *extra,
    ]
    if host_os == "windows":
        shared_configure.append("-DSDLIMAGE_AVIF_SAVE=OFF")

    print(f"Configuring shared SDL build in {shared_dir.name}...")
    run_cmd(shared_configure, env=env, dry_run=dry_run)

    if not dry_run:
        cache_file = shared_dir / "CMakeCache.txt"
        require_cmake_bool(cache_file, "SDL_VIRTUAL_JOYSTICK", False)
        require_cmake_bool(cache_file, "SDL_CAMERA", True)
        require_cmake_bool(cache_file, "SDL_VULKAN", True)
        if host_os == "darwin":
            require_cmake_bool(cache_file, "SDL_METAL", True)
        elif host_os == "linux":
            require_cmake_bool(cache_file, "SDL_X11", True)
            require_cmake_bool(cache_file, "SDL_X11_XCURSOR", True)

    print(f"Building shared SDL libraries ({jobs} jobs)...")
    run_cmd(
        ["cmake", "--build", str(shared_dir), "--parallel", str(jobs), "--config", "Release"],
        env=env,
        dry_run=dry_run,
    )

    clean_cmake_cache(virtual_dir, dry_run=dry_run)
    virtual_configure = [
        "cmake",
        "-S",
        str(base_dir),
        "-B",
        str(virtual_dir),
        "-DSDL_SHARED=ON",
        "-DSDL_STATIC=OFF",
        "-DBUILD_SHARED_LIBS=ON",
        "-DCMAKE_BUILD_TYPE=Release",
        "-DSDLIMAGE_AVIF=OFF",
        "-DSDL_VIRTUAL_JOYSTICK=ON",
        *extra,
    ]
    print(f"Configuring virtual-joystick SDL build in {virtual_dir.name}...")
    run_cmd(virtual_configure, env=env, dry_run=dry_run)

    if not dry_run:
        require_cmake_bool(virtual_dir / "CMakeCache.txt", "SDL_VIRTUAL_JOYSTICK", True)

    print(f"Building virtual-joystick SDL3-shared ({jobs} jobs)...")
    run_cmd(
        [
            "cmake",
            "--build",
            str(virtual_dir),
            "--target",
            "SDL3-shared",
            "--config",
            "Release",
            "--parallel",
            str(jobs),
        ],
        env=env,
        dry_run=dry_run,
    )

    if host_os == "linux" and not dry_run:
        sdl_so = shared_dir / "SDL" / "libSDL3.so"
        for needle in LINUX_REQUIRED_SDL_STRINGS:
            require_binary_contains(sdl_so, needle)

    if host_os == "darwin":
        # Keep only ABI-major SDL dylib names in vendor output; Odin bindings import these directly.
        copy_file_deref(shared_dir / "SDL" / "libSDL3.0.dylib", base_dir / arch_dir / "libSDL3.0.dylib", dry_run)
        copy_file_deref(
            virtual_dir / "SDL" / "libSDL3.0.dylib",
            base_dir / arch_dir / "virtual" / "libSDL3.0.dylib",
            dry_run,
        )
        copy_file_deref(
            shared_dir / "SDL_image" / "libSDL3_image.0.dylib",
            base_dir / "image" / arch_dir / "libSDL3_image.0.dylib",
            dry_run,
        )
        copy_file_deref(
            shared_dir / "SDL_ttf" / "libSDL3_ttf.0.dylib",
            base_dir / "ttf" / arch_dir / "libSDL3_ttf.0.dylib",
            dry_run,
        )
        copy_file_deref(
            shared_dir / "SDL_mixer" / "libSDL3_mixer.0.dylib",
            base_dir / "mixer" / arch_dir / "libSDL3_mixer.0.dylib",
            dry_run,
        )
        ext_root = shared_dir / "SDL_image" / "external"
        image_out = base_dir / "image" / arch_dir
        for dylib_name in DARWIN_IMAGE_EXTERNAL_DYLIBS:
            if dry_run:
                print(f"[dry-run] stage external {dylib_name} -> {image_out / dylib_name}")
                continue
            found = next((p for p in sorted(ext_root.rglob(dylib_name)) if p.is_file()), None)
            if found is not None:
                copy_file_deref(found, image_out / dylib_name, dry_run=False)
    elif host_os == "linux":
        copy_shared_family_linux(shared_dir / "SDL", "libSDL3", base_dir / arch_dir, dry_run)
        copy_shared_family_linux(virtual_dir / "SDL", "libSDL3", base_dir / arch_dir / "virtual", dry_run)
        copy_shared_family_linux(shared_dir / "SDL_image", "libSDL3_image", base_dir / "image" / arch_dir, dry_run)
        copy_shared_family_linux(shared_dir / "SDL_ttf", "libSDL3_ttf", base_dir / "ttf" / arch_dir, dry_run)
        copy_shared_family_linux(shared_dir / "SDL_mixer", "libSDL3_mixer", base_dir / "mixer" / arch_dir, dry_run)
        ext_root = shared_dir / "SDL_image" / "external"
        image_out = base_dir / "image" / arch_dir
        if dry_run:
            print(f"[dry-run] copy {ext_root}/**/*.so* -> {image_out}/")
        elif ext_root.is_dir():
            image_out.mkdir(parents=True, exist_ok=True)
            for src in sorted(ext_root.rglob("*.so*")):
                if src.is_file() or src.is_symlink():
                    copy_entry_preserve_symlink(src, image_out / src.name)
    elif host_os == "windows":
        copies = [
            (shared_dir / "SDL" / "Release" / "SDL3.lib", base_dir / arch_dir / "SDL3.lib"),
            (shared_dir / "SDL" / "Release" / "SDL3.dll", base_dir / arch_dir / "SDL3.dll"),
            (virtual_dir / "SDL" / "Release" / "SDL3.lib", base_dir / arch_dir / "virtual" / "SDL3.lib"),
            (virtual_dir / "SDL" / "Release" / "SDL3.dll", base_dir / arch_dir / "virtual" / "SDL3.dll"),
            (shared_dir / "SDL_image" / "Release" / "SDL3_image.lib", base_dir / "image" / arch_dir / "SDL3_image.lib"),
            (shared_dir / "SDL_image" / "Release" / "SDL3_image.dll", base_dir / "image" / arch_dir / "SDL3_image.dll"),
            (shared_dir / "SDL_mixer" / "Release" / "SDL3_mixer.lib", base_dir / "mixer" / arch_dir / "SDL3_mixer.lib"),
            (shared_dir / "SDL_mixer" / "Release" / "SDL3_mixer.dll", base_dir / "mixer" / arch_dir / "SDL3_mixer.dll"),
            (shared_dir / "SDL_ttf" / "Release" / "SDL3_ttf.lib", base_dir / "ttf" / arch_dir / "SDL3_ttf.lib"),
            (shared_dir / "SDL_ttf" / "Release" / "SDL3_ttf.dll", base_dir / "ttf" / arch_dir / "SDL3_ttf.dll"),
        ]
        for src, dst in copies:
            copy_file_deref(src, dst, dry_run)
        ext_root = shared_dir / "SDL_image" / "external"
        image_out = base_dir / "image" / arch_dir
        if dry_run:
            print(f"[dry-run] copy {ext_root}/**/*.dll -> {image_out}/")
        elif ext_root.is_dir():
            for src in sorted(ext_root.rglob("*.dll")):
                if src.is_file():
                    copy_file_deref(src, image_out / src.name, dry_run=False)


def build_static(
    base_dir: Path,
    host_os: str,
    arch: str,
    jobs: int,
    env: dict[str, str],
    deployment_target: str | None,
    dry_run: bool,
) -> None:
    _, _, static_dir = build_dirs(base_dir, host_os)
    extra = extra_cmake_flags(host_os, arch, "static", deployment_target)
    arch_dir = f"{host_os}_{arch}"

    clean_cmake_cache(static_dir, dry_run=dry_run)
    static_configure = [
        "cmake",
        "-S",
        str(base_dir),
        "-B",
        str(static_dir),
        "-DSDL_SHARED=OFF",
        "-DSDL_STATIC=ON",
        "-DBUILD_SHARED_LIBS=OFF",
        "-DCMAKE_BUILD_TYPE=Release",
        "-DSDLIMAGE_AVIF=ON",
        *extra,
    ]
    if host_os == "windows":
        # Keep WebP enabled through its shipped DLLs; stale static-codec caches leave unresolved WebP symbols.
        static_configure.extend(
            [
                "-DSDLIMAGE_WEBP_SHARED=ON",
                "-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded",
            ]
        )

    print(f"Configuring static SDL build in {static_dir.name}...")
    run_cmd(static_configure, env=env, dry_run=dry_run)

    if not dry_run:
        cache_file = static_dir / "CMakeCache.txt"
        require_cmake_bool(cache_file, "SDL_CAMERA", True)
        require_cmake_bool(cache_file, "SDL_VULKAN", True)
        if host_os == "darwin":
            require_cmake_bool(cache_file, "SDL_METAL", True)
        elif host_os == "linux":
            require_cmake_bool(cache_file, "SDL_X11", True)
            require_cmake_bool(cache_file, "SDL_X11_XCURSOR", True)

    print(f"Building static SDL libraries ({jobs} jobs)...")
    run_cmd(
        ["cmake", "--build", str(static_dir), "--parallel", str(jobs), "--config", "Release"],
        env=env,
        dry_run=dry_run,
    )

    if host_os == "darwin":
        copies = [
            (static_dir / "SDL" / "libSDL3.a", base_dir / arch_dir / "SDL3.darwin.a"),
            (static_dir / "SDL_image" / "libSDL3_image.a", base_dir / "image" / arch_dir / "SDL3_image.darwin.a"),
            (static_dir / "SDL_ttf" / "libSDL3_ttf.a", base_dir / "ttf" / arch_dir / "SDL3_ttf.darwin.a"),
            (static_dir / "SDL_mixer" / "libSDL3_mixer.a", base_dir / "mixer" / arch_dir / "SDL3_mixer.darwin.a"),
        ]
    elif host_os == "linux":
        copies = [
            (static_dir / "SDL" / "libSDL3.a", base_dir / arch_dir / "SDL3.linux.a"),
            (static_dir / "SDL_image" / "libSDL3_image.a", base_dir / "image" / arch_dir / "SDL3_image.linux.a"),
            (static_dir / "SDL_ttf" / "libSDL3_ttf.a", base_dir / "ttf" / arch_dir / "SDL3_ttf.linux.a"),
            (static_dir / "SDL_mixer" / "libSDL3_mixer.a", base_dir / "mixer" / arch_dir / "SDL3_mixer.linux.a"),
        ]
    elif host_os == "windows":
        copies = [
            (static_dir / "SDL" / "Release" / "SDL3-static.lib", base_dir / arch_dir / "SDL3_static.lib"),
            (
                static_dir / "SDL_image" / "Release" / "SDL3_image-static.lib",
                base_dir / "image" / arch_dir / "SDL3_image_static.lib",
            ),
            (
                static_dir / "SDL_mixer" / "Release" / "SDL3_mixer-static.lib",
                base_dir / "mixer" / arch_dir / "SDL3_mixer_static.lib",
            ),
            (
                static_dir / "SDL_ttf" / "Release" / "SDL3_ttf-static.lib",
                base_dir / "ttf" / arch_dir / "SDL3_ttf_static.lib",
            ),
        ]
    else:
        raise SystemExit(f"Unsupported host OS: {host_os}")

    for src, dst in copies:
        copy_file_deref(src, dst, dry_run)


def build_ios_family(
    base_dir: Path,
    target: str,
    arch: str,
    ios_min_os: str,
    jobs: int,
    env: dict[str, str],
    dry_run: bool,
) -> None:
    sysroot = "iphoneos" if target == "ios" else "iphonesimulator"
    cmake_arch = "arm64" if arch == "arm64" else "x86_64"
    out_dir = f"{target}_{arch}"
    build_root = base_dir / f"build_static_{target}_{arch}"
    sdl_build = build_root / "sdl3"
    sdl_stage = build_root / "stage"
    img_build = build_root / "sdl3-image"

    if dry_run:
        print(f"[dry-run] rm -rf {build_root}")
    elif build_root.exists():
        shutil.rmtree(build_root)

    print(f"Building SDL3 for {target} ({cmake_arch}, minOS {ios_min_os})...")
    run_cmd(
        [
            "cmake",
            "-S",
            str(base_dir / "SDL"),
            "-B",
            str(sdl_build),
            "-DCMAKE_BUILD_TYPE=Release",
            "-DCMAKE_SYSTEM_NAME=iOS",
            f"-DCMAKE_OSX_SYSROOT={sysroot}",
            f"-DCMAKE_OSX_ARCHITECTURES={cmake_arch}",
            f"-DCMAKE_OSX_DEPLOYMENT_TARGET={ios_min_os}",
            "-DCMAKE_POLICY_DEFAULT_CMP0127=NEW",
            "-DSDL_SHARED=OFF",
            "-DSDL_STATIC=ON",
            "-DSDL_VULKAN=ON",
            "-DSDL_METAL=ON",
            "-DSDL_RENDER=ON",
            "-DSDL_RENDER_VULKAN=ON",
            "-DSDL_TEST_LIBRARY=OFF",
            "-DSDL_TESTS=OFF",
            "-DSDL_EXAMPLES=OFF",
            f"-DCMAKE_INSTALL_PREFIX={sdl_stage}",
        ],
        env=env,
        dry_run=dry_run,
    )
    run_cmd(
        ["cmake", "--build", str(sdl_build), "--parallel", str(jobs), "--config", "Release"],
        env=env,
        dry_run=dry_run,
    )
    run_cmd(["cmake", "--install", str(sdl_build), "--config", "Release"], env=env, dry_run=dry_run)
    copy_file_deref(sdl_stage / "lib" / "libSDL3.a", base_dir / out_dir / f"SDL3.{target}.a", dry_run)

    print(f"Building SDL3_image for {target} ({cmake_arch})...")
    run_cmd(
        [
            "cmake",
            "-S",
            str(base_dir / "SDL_image"),
            "-B",
            str(img_build),
            "-DCMAKE_BUILD_TYPE=Release",
            "-DCMAKE_SYSTEM_NAME=iOS",
            f"-DCMAKE_OSX_SYSROOT={sysroot}",
            f"-DCMAKE_OSX_ARCHITECTURES={cmake_arch}",
            f"-DCMAKE_OSX_DEPLOYMENT_TARGET={ios_min_os}",
            f"-DCMAKE_PREFIX_PATH={sdl_stage}",
            f"-DSDL3_DIR={sdl_stage / 'lib' / 'cmake' / 'SDL3'}",
            "-DBUILD_SHARED_LIBS=OFF",
            "-DSDLIMAGE_VENDORED=OFF",
            "-DSDLIMAGE_BACKEND_IMAGEIO=ON",
            "-DSDLIMAGE_BACKEND_STB=ON",
            "-DSDLIMAGE_PNG_LIBPNG=OFF",
            "-DSDLIMAGE_AVIF=OFF",
            "-DSDLIMAGE_WEBP=OFF",
            "-DSDLIMAGE_TIF=OFF",
            "-DSDLIMAGE_JXL=OFF",
            "-DSDLIMAGE_TESTS=OFF",
            "-DSDLIMAGE_SAMPLES=OFF",
            "-DSDLIMAGE_INSTALL=OFF",
        ],
        env=env,
        dry_run=dry_run,
    )
    run_cmd(
        ["cmake", "--build", str(img_build), "--parallel", str(jobs), "--config", "Release"],
        env=env,
        dry_run=dry_run,
    )
    copy_file_deref(
        img_build / "libSDL3_image.a",
        base_dir / "image" / out_dir / f"SDL3_image.{target}.a",
        dry_run,
    )


def build_android_variant(
    base_dir: Path,
    arch: str,
    mode: str,
    android_api: str,
    jobs: int,
    env: dict[str, str],
    dry_run: bool,
) -> None:
    sdk = resolve_android_sdk(dry_run=dry_run)
    ndk, _ = resolve_android_ndk(sdk, dry_run=dry_run)
    toolchain = ndk / "build" / "cmake" / "android.toolchain.cmake"
    abi = "arm64-v8a" if arch == "arm64" else "x86_64"
    out_dir = f"android_{arch}"
    build_root = base_dir / f"build_{mode}_android_{arch}"
    sdl_build = build_root / "sdl3"
    sdl_stage = build_root / "stage"
    img_build = build_root / "sdl3-image"

    if dry_run:
        print(f"[dry-run] rm -rf {build_root}")
    elif build_root.exists():
        shutil.rmtree(build_root)

    is_shared = mode == "shared"
    print(f"Building SDL3 ({mode}) for Android ({abi}, API {android_api})...")
    run_cmd(
        [
            "cmake",
            "-S",
            str(base_dir / "SDL"),
            "-B",
            str(sdl_build),
            f"-DCMAKE_TOOLCHAIN_FILE={toolchain}",
            f"-DANDROID_ABI={abi}",
            f"-DANDROID_PLATFORM=android-{android_api}",
            "-DCMAKE_BUILD_TYPE=Release",
            "-DCMAKE_POLICY_DEFAULT_CMP0127=NEW",
            f"-DSDL_SHARED={'ON' if is_shared else 'OFF'}",
            f"-DSDL_STATIC={'OFF' if is_shared else 'ON'}",
            "-DSDL_VULKAN=ON",
            "-DSDL_RENDER=ON",
            "-DSDL_RENDER_VULKAN=ON",
            "-DSDL_TEST_LIBRARY=OFF",
            "-DSDL_TESTS=OFF",
            "-DSDL_EXAMPLES=OFF",
            f"-DCMAKE_INSTALL_PREFIX={sdl_stage}",
        ],
        env=env,
        dry_run=dry_run,
    )
    run_cmd(
        ["cmake", "--build", str(sdl_build), "--parallel", str(jobs), "--config", "Release"],
        env=env,
        dry_run=dry_run,
    )
    run_cmd(["cmake", "--install", str(sdl_build), "--config", "Release"], env=env, dry_run=dry_run)

    if is_shared:
        copy_file_deref(sdl_stage / "lib" / "libSDL3.so", base_dir / out_dir / "libSDL3.so", dry_run)
    else:
        copy_file_deref(sdl_stage / "lib" / "libSDL3.a", base_dir / out_dir / "SDL3.android.a", dry_run)

    print(f"Building SDL3_image ({mode}) for Android ({abi}, API {android_api})...")
    run_cmd(
        [
            "cmake",
            "-S",
            str(base_dir / "SDL_image"),
            "-B",
            str(img_build),
            f"-DCMAKE_TOOLCHAIN_FILE={toolchain}",
            f"-DANDROID_ABI={abi}",
            f"-DANDROID_PLATFORM=android-{android_api}",
            "-DCMAKE_BUILD_TYPE=Release",
            f"-DCMAKE_PREFIX_PATH={sdl_stage}",
            f"-DSDL3_DIR={sdl_stage / 'lib' / 'cmake' / 'SDL3'}",
            f"-DBUILD_SHARED_LIBS={'ON' if is_shared else 'OFF'}",
            "-DSDLIMAGE_VENDORED=OFF",
            "-DSDLIMAGE_DEPS_SHARED=OFF",
            "-DSDLIMAGE_BACKEND_STB=ON",
            "-DSDLIMAGE_PNG_LIBPNG=OFF",
            "-DSDLIMAGE_AVIF=OFF",
            "-DSDLIMAGE_WEBP=OFF",
            "-DSDLIMAGE_TIF=OFF",
            "-DSDLIMAGE_JXL=OFF",
            "-DSDLIMAGE_TESTS=OFF",
            "-DSDLIMAGE_SAMPLES=OFF",
            "-DSDLIMAGE_INSTALL=OFF",
        ],
        env=env,
        dry_run=dry_run,
    )
    run_cmd(
        ["cmake", "--build", str(img_build), "--parallel", str(jobs), "--config", "Release"],
        env=env,
        dry_run=dry_run,
    )

    if is_shared:
        copy_file_deref(img_build / "libSDL3_image.so", base_dir / "image" / out_dir / "libSDL3_image.so", dry_run)
        build_android_dex(base_dir, sdk, build_root / "java", base_dir / out_dir / "sdl3_classes.dex", env, dry_run)
    else:
        copy_file_deref(
            img_build / "libSDL3_image.a",
            base_dir / "image" / out_dir / "SDL3_image.android.a",
            dry_run,
        )


def build_android_dex(
    base_dir: Path,
    sdk: Path,
    java_build: Path,
    dex_dst: Path,
    env: dict[str, str],
    dry_run: bool,
) -> None:
    javac_bin, d8_path, platform_jar = resolve_android_dex_tools(sdk, dry_run=dry_run)
    java_src_dir = base_dir / "SDL" / "android-project" / "app" / "src" / "main" / "java" / "org" / "libsdl" / "app"
    classes_dir = java_build / "classes"
    dex_dir = java_build / "dex"

    print("Compiling SDL3 Java activity classes to DEX...")
    if dry_run:
        run_cmd(
            [
                javac_bin,
                "--release",
                "8",
                "-cp",
                str(platform_jar),
                "-d",
                str(classes_dir),
                str(java_src_dir / "*.java"),
            ],
            env=env,
            dry_run=True,
        )
        run_cmd(
            [
                str(d8_path),
                "--min-api",
                "29",
                "--lib",
                str(platform_jar),
                "--output",
                str(dex_dir),
                str(classes_dir / "**/*.class"),
            ],
            env=env,
            dry_run=True,
        )
        copy_file_deref(dex_dir / "classes.dex", dex_dst, dry_run=True)
        return

    java_sources = sorted(str(p) for p in java_src_dir.glob("*.java") if p.is_file())
    if not java_sources:
        raise SystemExit(f"No SDL3 Android Java sources found under {java_src_dir}")

    classes_dir.mkdir(parents=True, exist_ok=True)
    dex_dir.mkdir(parents=True, exist_ok=True)
    run_cmd(
        [javac_bin, "--release", "8", "-cp", str(platform_jar), "-d", str(classes_dir), *java_sources],
        env=env,
    )
    class_files = sorted(str(p) for p in classes_dir.rglob("*.class") if p.is_file())
    if not class_files:
        raise SystemExit(f"No compiled Java class files found under {classes_dir}")

    run_cmd(
        [str(d8_path), "--min-api", "29", "--lib", str(platform_jar), "--output", str(dex_dir), *class_files],
        env=env,
    )
    copy_file_deref(dex_dir / "classes.dex", dex_dst, dry_run=False)


def expected_artifacts(base_dir: Path, host_os: str, target: str, arch: str, mode: str) -> list[Path]:
    modes = ("shared", "static") if mode == "all" else (mode,)
    files: list[Path] = []

    if target in {"ios", "iossim"}:
        out_dir = f"{target}_{arch}"
        return [
            base_dir / out_dir / f"SDL3.{target}.a",
            base_dir / "image" / out_dir / f"SDL3_image.{target}.a",
        ]

    if target == "android":
        out_dir = f"android_{arch}"
        for item in modes:
            if item == "shared":
                files.extend(
                    [
                        base_dir / out_dir / "libSDL3.so",
                        base_dir / "image" / out_dir / "libSDL3_image.so",
                        base_dir / out_dir / "sdl3_classes.dex",
                    ]
                )
            else:
                files.extend(
                    [
                        base_dir / out_dir / "SDL3.android.a",
                        base_dir / "image" / out_dir / "SDL3_image.android.a",
                    ]
                )
        return files

    arch_dir = f"{host_os}_{arch}"
    for item in modes:
        if host_os == "darwin":
            if item == "shared":
                files.extend(
                    [
                        base_dir / arch_dir / "libSDL3.0.dylib",
                        base_dir / arch_dir / "virtual" / "libSDL3.0.dylib",
                        base_dir / "image" / arch_dir / "libSDL3_image.0.dylib",
                        base_dir / "ttf" / arch_dir / "libSDL3_ttf.0.dylib",
                        base_dir / "mixer" / arch_dir / "libSDL3_mixer.0.dylib",
                        *(base_dir / "image" / arch_dir / dylib for dylib in DARWIN_IMAGE_EXTERNAL_DYLIBS),
                    ]
                )
            else:
                files.extend(
                    [
                        base_dir / arch_dir / "SDL3.darwin.a",
                        base_dir / "image" / arch_dir / "SDL3_image.darwin.a",
                        base_dir / "ttf" / arch_dir / "SDL3_ttf.darwin.a",
                        base_dir / "mixer" / arch_dir / "SDL3_mixer.darwin.a",
                    ]
                )
        elif host_os == "linux":
            if item == "shared":
                files.extend(
                    [
                        base_dir / arch_dir / "libSDL3.so",
                        base_dir / arch_dir / "virtual" / "libSDL3.so",
                        base_dir / "image" / arch_dir / "libSDL3_image.so",
                        base_dir / "ttf" / arch_dir / "libSDL3_ttf.so",
                        base_dir / "mixer" / arch_dir / "libSDL3_mixer.so",
                    ]
                )
            else:
                files.extend(
                    [
                        base_dir / arch_dir / "SDL3.linux.a",
                        base_dir / "image" / arch_dir / "SDL3_image.linux.a",
                        base_dir / "ttf" / arch_dir / "SDL3_ttf.linux.a",
                        base_dir / "mixer" / arch_dir / "SDL3_mixer.linux.a",
                    ]
                )
        elif host_os == "windows":
            if item == "shared":
                files.extend(
                    [
                        base_dir / arch_dir / "SDL3.lib",
                        base_dir / arch_dir / "SDL3.dll",
                        base_dir / arch_dir / "virtual" / "SDL3.lib",
                        base_dir / arch_dir / "virtual" / "SDL3.dll",
                        base_dir / "image" / arch_dir / "SDL3_image.lib",
                        base_dir / "image" / arch_dir / "SDL3_image.dll",
                        base_dir / "ttf" / arch_dir / "SDL3_ttf.lib",
                        base_dir / "ttf" / arch_dir / "SDL3_ttf.dll",
                        base_dir / "mixer" / arch_dir / "SDL3_mixer.lib",
                        base_dir / "mixer" / arch_dir / "SDL3_mixer.dll",
                    ]
                )
            else:
                files.extend(
                    [
                        base_dir / arch_dir / "SDL3_static.lib",
                        base_dir / "image" / arch_dir / "SDL3_image_static.lib",
                        base_dir / "ttf" / arch_dir / "SDL3_ttf_static.lib",
                        base_dir / "mixer" / arch_dir / "SDL3_mixer_static.lib",
                    ]
                )
    return files


def verify_artifacts(base_dir: Path, host_os: str, target: str, arch: str, mode: str) -> None:
    artifacts = expected_artifacts(base_dir, host_os, target, arch, mode)
    missing_or_empty: list[Path] = []
    for path in artifacts:
        if not path.is_file() or path.stat().st_size == 0:
            missing_or_empty.append(path)
    if missing_or_empty:
        formatted = "\n".join(f"  - {path}" for path in missing_or_empty)
        raise SystemExit(f"Missing or empty artifacts:\n{formatted}")
    for path in artifacts:
        print(f"Verified {path} ({path.stat().st_size} bytes)")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build SDL3 native libraries for odin-sdl3.")
    parser.add_argument(
        "--target",
        choices=("host", "android", "ios", "iossim"),
        default="host",
        help="Target platform (default: host).",
    )
    parser.add_argument(
        "--mode",
        choices=("all", "shared", "static"),
        default=None,
        help="Build mode to run or verify (default: all for host, shared for android, static for ios/iossim).",
    )
    parser.add_argument(
        "--arch",
        default=None,
        help="Target architecture override (x64 or arm64; auto-detected for host, arm64 for mobile).",
    )
    parser.add_argument(
        "--android-api",
        default=os.environ.get("ANDROID_API", DEFAULT_ANDROID_API),
        help=f"Android API level (default: ANDROID_API or {DEFAULT_ANDROID_API}).",
    )
    parser.add_argument(
        "--ios-min-os",
        default=os.environ.get("IOS_MIN_OS") or os.environ.get("IOS_SIM_MIN") or DEFAULT_IOS_MIN_OS,
        help=f"Minimum iOS / iOS Simulator OS version (default: IOS_MIN_OS/IOS_SIM_MIN or {DEFAULT_IOS_MIN_OS}).",
    )
    parser.add_argument(
        "--jobs",
        type=int,
        default=os.cpu_count() or 1,
        help="Number of parallel build jobs (default: CPU count).",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Verify expected artifacts exist and are non-empty without building.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned actions without executing mutating commands.",
    )
    args = parser.parse_args(argv)
    if args.jobs < 1:
        parser.error("--jobs must be at least 1")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    base_dir = Path(__file__).resolve().parent
    host_os = detect_os()
    if args.target in {"ios", "iossim"} and host_os != "darwin":
        raise SystemExit(f"Target {args.target} requires macOS (current host: {platform.system()})")

    arch = resolve_arch(host_os, args.target, args.arch)
    mode = resolve_mode(args.target, args.mode)
    env, deployment_target = build_env(host_os, args.target)

    if args.verify_only:
        verify_artifacts(base_dir, host_os, args.target, arch, mode)
        return 0

    repos = UPSTREAMS if args.target == "host" else tuple(r for r in UPSTREAMS if r.name in MOBILE_UPSTREAM_NAMES)
    for repo in repos:
        ensure_upstream_repo(base_dir, repo, dry_run=args.dry_run)
    apply_sdl_patches(base_dir, dry_run=args.dry_run)

    modes = ("shared", "static") if mode == "all" else (mode,)
    if args.target == "host":
        for item in modes:
            if item == "shared":
                build_shared(base_dir, host_os, arch, args.jobs, env, deployment_target, dry_run=args.dry_run)
            else:
                build_static(base_dir, host_os, arch, args.jobs, env, deployment_target, dry_run=args.dry_run)
        copy_headers(base_dir, dry_run=args.dry_run)
    elif args.target in {"ios", "iossim"}:
        build_ios_family(base_dir, args.target, arch, args.ios_min_os, args.jobs, env, dry_run=args.dry_run)
    elif args.target == "android":
        for item in modes:
            build_android_variant(base_dir, arch, item, args.android_api, args.jobs, env, dry_run=args.dry_run)

    if args.dry_run:
        label = f"{host_os}_{arch}" if args.target == "host" else f"{args.target}_{arch}"
        print(f"[dry-run] verify {mode} artifacts for {label}")
        return 0

    verify_artifacts(base_dir, host_os, args.target, arch, mode)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
