#!/usr/bin/env python3
"""Cross-build true arm64e-apple-ios27.0 NativeAdrenoMetal.bundle on Linux/WSL.

Reuses:
  - /opt/k60/build/pong-userspace/sources/metal2vulkan-ca57f9825976facc (already patched)
  - /opt/k60/build/pong-userspace/cargo-home (offline crates cache)
  - /opt/k60/build/turnip-ios27/turnip/src/freedreno/vulkan/libvulkan_freedreno.dylib
    (already on-device verified in gpu19-step2-run)
  - /opt/k60/build/turnip-ios27/{clang-arm64e,clang++-arm64e,ld64-arm64e.py}
  - /opt/k60/sdk/arm64e-stubs & /opt/k60/sdk/iPhoneOS16.5.sdk
"""
import json
import os
from pathlib import Path
import plistlib
import shlex
import shutil
import subprocess
import sys

ROOT = Path("/opt/k60/project/repos/UniXNU-mondrian")
UNIXNU = Path("/opt/k60/project/repos/UniXNU")
SDK = Path("/opt/k60/sdk/iPhoneOS16.5.sdk")
STUBS = Path("/opt/k60/sdk/arm64e-stubs")
CLANG_DIR = Path("/opt/k60/toolchain/llvm/bin")
CCTOOLS_LD = Path("/opt/k60/toolchain/CommandLineTools/usr/bin/ld")
TURNIP_WRAP = Path("/opt/k60/build/turnip-ios27")
TURNIP_LIB = TURNIP_WRAP / "turnip/src/freedreno/vulkan/libvulkan_freedreno.dylib"
M2V = Path("/opt/k60/build/pong-userspace/sources/metal2vulkan-ca57f9825976facc")
CARGO_HOME = Path("/opt/k60/build/pong-userspace/cargo-home")
LOCK_SEED = Path("/opt/k60/build/pong-userspace/metal/Cargo.lock")
OUT = Path("/opt/k60/build/metal-ios27")
ABI_DIR = ROOT / "drivers/PongAdreno/submit"
METAL_DIR = ROOT / "drivers/PongMetal"
SIGNER = ROOT / "scripts/adhoc-sign-macho.py"
PAC_REWRITER = UNIXNU / "scripts/rust-pac-rewrite.py"

PAC_RENAMES = {
    "_pthread_create": "_nmb_pac_pthread_create",
    "__tlv_atexit": "_nmb_pac_tlv_atexit",
    "_atexit": "_nmb_pac_atexit",
    "__dyld_register_func_for_add_image": "_nmb_pac_dyld_register_func_for_add_image",
    "__Unwind_Backtrace": "_nmb_pac_Unwind_Backtrace",
    "_dlsym": "_nmb_pac_dlsym",
}


def check_macho_arm64e(path: Path):
    hdr = path.read_bytes()[:12]
    magic, cpu, sub = int.from_bytes(hdr[0:4], "little"), int.from_bytes(hdr[4:8], "little"), int.from_bytes(hdr[8:12], "little")
    if (magic, cpu, sub & 0xFFFFFF) != (0xFEEDFACF, 0x0100000C, 2):
        raise SystemExit(f"{path}: expected arm64e Mach-O, got magic={magic:#x} cpu={cpu:#x} sub={sub:#x}")
    print(f"ARM64E OK: {path.name} ({path.stat().st_size} B)")


def main():
    if not TURNIP_LIB.is_file():
        raise SystemExit(f"Missing Turnip library: {TURNIP_LIB}")
    if not M2V.is_dir():
        raise SystemExit(f"Missing metal2vulkan source: {M2V}")

    bridge_dir = OUT / "bridge"
    bundle_dir = OUT / "NativeAdrenoMetal.bundle"
    bridge_dir.mkdir(parents=True, exist_ok=True)
    if bundle_dir.exists():
        shutil.rmtree(bundle_dir)
    bundle_dir.mkdir(parents=True)

    cc_wrap = TURNIP_WRAP / "clang-arm64e"
    cxx_wrap = TURNIP_WRAP / "clang++-arm64e"
    ld_wrap = TURNIP_WRAP / "ld64-arm64e.py"
    c_flags = [
        "-target", "arm64e-apple-ios27.0",
        "-isysroot", str(SDK),
        "-F" + str(SDK / "System/Library/Frameworks"),
        "-fstack-protector-strong",
        "-fptrauth-calls", "-fptrauth-intrinsics",
    ]
    cpp_flags = c_flags + [
        "-stdlib=libc++", "-nostdinc++",
        "-isystem", str(SDK / "usr/include/c++/v1"),
    ]

    # 1. Compile NativeBridgeMetalFrontend.mm
    frontend_obj = bridge_dir / "NativeBridgeMetalFrontend.o"
    print("=== [1/5] Compiling NativeBridgeMetalFrontend.mm (arm64e) ===")
    subprocess.run([
        str(cxx_wrap), *cpp_flags,
        "-std=c++17", "-fobjc-arc", "-fblocks", "-Os",
        "-Wno-deprecated-declarations", "-Wno-missing-field-initializers",
        f"-I{METAL_DIR}", f"-I{ABI_DIR}",
        "-c", str(METAL_DIR / "NativeBridgeMetalFrontend.mm"),
        "-o", str(frontend_obj),
    ], check=True)

    # 2. Build Rust bridge staticlib (arm64e-apple-ios, -Z build-std=std,panic_unwind, offline)
    print("=== [2/5] Building libpong_metal_bridge.a (Rust 1.98.0 arm64e-apple-ios) ===")
    manifest = bridge_dir / "Cargo.toml"
    manifest.write_text("\n".join([
        "[package]", 'name = "pong-metal-bridge"', 'version = "0.1.0"',
        'edition = "2024"', 'rust-version = "1.98"', "[workspace]",
        "[lib]", 'crate-type = ["staticlib"]',
        "path = " + json.dumps(str(METAL_DIR / "bridge/lib.rs")),
        "[dependencies]",
        "metal2vulkan = { path = " + json.dumps(str(M2V / "crates/metal2vulkan")) + ', features = ["ash"] }',
        "metal2vulkan-runtime = { path = " + json.dumps(str(M2V / "crates/metal2vulkan-runtime")) + " }",
        'libc = "=0.2.191"',
        'serde_json = "=1.0.154"',
        'sha2 = "=0.10.9"',
        "[profile.release]", 'panic = "unwind"', "debug = 0", "",
    ]))
    if LOCK_SEED.is_file() and not (bridge_dir / "Cargo.lock").is_file():
        shutil.copyfile(LOCK_SEED, bridge_dir / "Cargo.lock")

    env = dict(os.environ)
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy",
              "SDKROOT", "DEVELOPER_DIR", "MACOSX_DEPLOYMENT_TARGET"):
        env.pop(k, None)
    env["PATH"] = f"/root/.cargo/bin:{CLANG_DIR}:{env.get('PATH', '')}"
    env["CARGO_HOME"] = str(CARGO_HOME)
    env["RUSTC_BOOTSTRAP"] = "1"
    env["IPHONEOS_DEPLOYMENT_TARGET"] = "27.0"
    env["CC_arm64e_apple_ios"] = str(cc_wrap)
    env["CXX_arm64e_apple_ios"] = str(cxx_wrap)
    env["CFLAGS_arm64e_apple_ios"] = shlex.join(c_flags)
    env["CXXFLAGS_arm64e_apple_ios"] = shlex.join(cpp_flags)
    env["AR_arm64e_apple_ios"] = "llvm-ar-18"
    env["CARGO_TARGET_ARM64E_APPLE_IOS_LINKER"] = str(cc_wrap)
    env["CARGO_TARGET_ARM64E_APPLE_IOS_RUSTFLAGS"] = f"-C link-arg=--ld-path={ld_wrap} -C link-arg=-Wl,-platform_version,ios,27.0,16.4"

    target_dir = OUT / "cargo-target"
    subprocess.run([
        "cargo", "+1.98.0", "-Z", "build-std=std,panic_unwind",
        "build", "--release",
        "--manifest-path", str(manifest),
        "--target", "arm64e-apple-ios",
        "--target-dir", str(target_dir),
    ], env=env, cwd=str(bridge_dir), check=True)

    archive = target_dir / "arm64e-apple-ios/release/libpong_metal_bridge.a"
    pac_archive = bridge_dir / "libpong_metal_bridge_pac.a"
    subprocess.run([
        "llvm-objcopy-18",
        *[f"--redefine-sym={a}={b}" for a, b in PAC_RENAMES.items()],
        str(archive), str(pac_archive),
    ], check=True)

    # 3. Compile RustPacBoundary.c and link PongMetalBridge.dylib (with PAC rewrite)
    print("=== [3/5] Linking PongMetalBridge.dylib + PAC rewrite ===")
    boundary_obj = bridge_dir / "RustPacBoundary.o"
    subprocess.run([
        str(cc_wrap), *c_flags, "-std=c11",
        "-c", str(METAL_DIR / "bridge/RustPacBoundary.c"),
        "-o", str(boundary_obj),
    ], check=True)

    bridge_dylib = bundle_dir / "PongMetalBridge.dylib"
    bridge_map = bridge_dir / "PongMetalBridge.map"
    subprocess.run([
        str(CCTOOLS_LD),
        "-arch", "arm64e",
        "-platform_version", "ios", "27.0", "16.4",
        "-dylib",
        "-install_name", "@rpath/PongMetalBridge.dylib",
        "-map", str(bridge_map),
        f"-L{STUBS / 'usr/lib'}",
        f"-F{STUBS / 'System/Library/Frameworks'}",
        str(frontend_obj),
        str(boundary_obj),
        "-force_load", str(pac_archive),
        "-lSystem", "-lc++abi", "-lc++", "-lobjc", "-liconv", "-lresolv",
        "-framework", "CoreFoundation",
        "-framework", "Foundation",
        "-framework", "Metal",
        "-framework", "IOSurface",
        "-framework", "QuartzCore",
        "-framework", "CoreGraphics",
        "-o", str(bridge_dylib),
    ], check=True)
    subprocess.run([sys.executable, str(PAC_REWRITER), str(bridge_dylib), str(bridge_map), "libpong_metal_bridge_pac.a"], check=True)
    subprocess.run(["llvm-strip-18", "-x", str(bridge_dylib)], check=True)
    check_macho_arm64e(bridge_dylib)

    # 4. Compile & link NativeAdrenoMetal bundle executable
    print("=== [4/5] Building NativeAdrenoMetal bundle executable ===")
    plugin_obj = bridge_dir / "PongMetalPlugin27.o"
    subprocess.run([
        str(cxx_wrap), *cpp_flags,
        "-std=c++17", "-fobjc-arc", "-fblocks", "-Os",
        "-Wno-deprecated-declarations", "-Wno-missing-field-initializers",
        f"-I{METAL_DIR}", f"-I{ABI_DIR}",
        "-c", str(METAL_DIR / "PongMetalPlugin27.mm"),
        "-o", str(plugin_obj),
    ], check=True)
    plugin_exe = bundle_dir / "NativeAdrenoMetal"
    subprocess.run([
        str(CCTOOLS_LD),
        "-arch", "arm64e",
        "-platform_version", "ios", "27.0", "16.4",
        "-dylib",
        "-rpath", "@loader_path",
        "-install_name", "@rpath/NativeAdrenoMetal.bundle/NativeAdrenoMetal",
        f"-L{STUBS / 'usr/lib'}",
        f"-F{STUBS / 'System/Library/Frameworks'}",
        str(plugin_obj),
        str(bridge_dylib),
        "-lSystem", "-lc++abi", "-lc++", "-lobjc",
        "-framework", "CoreFoundation",
        "-framework", "Foundation",
        "-framework", "Metal",
        "-o", str(plugin_exe),
    ], check=True)
    subprocess.run(["llvm-strip-18", "-x", str(plugin_exe)], check=True)
    check_macho_arm64e(plugin_exe)

    # 5. Copy verified Turnip, emit Info.plist & seed files, and ad-hoc sign all 3 binaries
    print("=== [5/5] Assembling & signing NativeAdrenoMetal.bundle ===")
    turnip_out = bundle_dir / "libvulkan_freedreno.dylib"
    shutil.copyfile(TURNIP_LIB, turnip_out)
    subprocess.run(["llvm-strip-18", "-x", str(turnip_out)], check=True)
    check_macho_arm64e(turnip_out)

    (bundle_dir / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": "com.k60.NativeAdrenoMetal",
        "CFBundleName": "NativeAdrenoMetal",
        "CFBundleExecutable": "NativeAdrenoMetal",
        "CFBundlePackageType": "BNDL",
        "CFBundleVersion": "1",
        "CFBundleShortVersionString": "1",
        "NSPrincipalClass": "NativeAdrenoMetalDevice",
        "MinimumOSVersion": "27.0",
        "MetalPluginName": "NativeAdrenoMetal",
        "MetalPluginClassName": "NativeAdrenoMetalDevice",
        "CFBundleSupportedPlatforms": ["iPhoneOS"],
    }, fmt=plistlib.FMT_XML))

    clients = ["backboardd", "SpringBoard"]
    (OUT / "NativeAdrenoMetal.clients").write_text("\n".join(clients) + "\n")
    (OUT / "NativeAdrenoMetal.publish").write_text("1\n")

    hashes = {}
    for name, ident in [
        ("libvulkan_freedreno.dylib", "com.k60.libvulkan_freedreno"),
        ("PongMetalBridge.dylib", "com.k60.PongMetalBridge"),
        ("NativeAdrenoMetal", "com.k60.NativeAdrenoMetal"),
    ]:
        out = subprocess.check_output([
            sys.executable, str(SIGNER), str(bundle_dir / name), "--ident", ident
        ], text=True).strip()
        print(out)
        hashes[name] = out.split("cdhash=")[-1]
    (OUT / "cdhashes.json").write_text(json.dumps(hashes, indent=2) + "\n")
    print(f"BUNDLE READY: {bundle_dir}")


if __name__ == "__main__":
    main()
