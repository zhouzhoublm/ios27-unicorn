#!/usr/bin/env python3
"""Cross-build NativeAdrenoMetalV2 (zero-Vulkan, AIR->NIR->IR3->PM4) arm64e-apple-ios27.0 bundle."""
import json
import os
from pathlib import Path
import plistlib
import shlex
import shutil
import subprocess
import sys

SRC = Path("/opt/k60/build/native-metal-phase0/src")
MESA_SRC = Path("/opt/k60/upstream/mesa")
MESA_BLD = Path("/opt/k60/build/mesa-ios27-85fda3b36405")
ROOT = Path("/opt/k60/project/repos/UniXNU-mondrian")
UNIXNU = Path("/opt/k60/project/repos/UniXNU")
SDK = Path("/opt/k60/sdk/iPhoneOS16.5.sdk")
STUBS = Path("/opt/k60/sdk/arm64e-stubs")
TURNIP_WRAP = Path("/opt/k60/build/turnip-ios27")
CCTOOLS_LD = Path("/opt/k60/toolchain/CommandLineTools/usr/bin/ld")
CARGO_HOME = Path("/opt/k60/build/pong-userspace/cargo-home")
OUT = Path("/opt/k60/build/nativemetal-ios27")
SIGNER = ROOT / "scripts/adhoc-sign-macho.py"
PAC_REWRITER = ROOT / "scripts/rust-pac-rewrite.py"

PAC_RENAMES = {
    "_pthread_create": "_nmb_pac_pthread_create",
    "__tlv_atexit": "_nmb_pac_tlv_atexit",
    "_atexit": "_nmb_pac_atexit",
    "___cxa_atexit": "_nmb_pac_cxa_atexit",
    "__dyld_register_func_for_add_image": "_nmb_pac_dyld_register_func_for_add_image",
    "__Unwind_Backtrace": "_nmb_pac_Unwind_Backtrace",
    "_dlsym": "_nmb_pac_dlsym",
}


def check_macho_arm64e(path: Path):
    hdr = path.read_bytes()[:12]
    magic, cpu, sub = (
        int.from_bytes(hdr[0:4], "little"),
        int.from_bytes(hdr[4:8], "little"),
        int.from_bytes(hdr[8:12], "little"),
    )
    if (magic, cpu, sub & 0xFFFFFF) != (0xFEEDFACF, 0x0100000C, 2):
        raise SystemExit(f"{path}: expected arm64e Mach-O, got {magic:#x} {cpu:#x} {sub:#x}")
    print(f"ARM64E OK: {path.name} ({path.stat().st_size} B)")


def main():
    cc_wrap = TURNIP_WRAP / "clang-arm64e"
    cxx_wrap = TURNIP_WRAP / "clang++-arm64e"
    ld_wrap = TURNIP_WRAP / "ld64-arm64e.py"

    obj_dir = OUT / "obj"
    bundle_dir = OUT / "NativeAdrenoMetal.bundle"
    obj_dir.mkdir(parents=True, exist_ok=True)
    if bundle_dir.exists():
        shutil.rmtree(bundle_dir)
    bundle_dir.mkdir(parents=True)

    c_flags = [
        "-target", "arm64e-apple-ios27.0",
        "-isysroot", str(SDK),
        "-F" + str(SDK / "System/Library/Frameworks"),
        "-fstack-protector-strong",
        "-fptrauth-calls", "-fptrauth-intrinsics",
        "-DTARGET_OS_IOS=1", "-DTARGET_OS_OSX=0",
    ]
    cpp_flags = c_flags + [
        "-stdlib=libc++", "-nostdinc++",
        "-isystem", str(SDK / "usr/include/c++/v1"),
    ]
    inc_flags = [
        f"-I{SRC / 'schema/include'}",
        f"-I{SRC / 'cpp/pm4-a740/include'}",
        f"-I{SRC / 'cpp/pm4-a740/third_party/mesa-registers/generated'}",
        f"-I{SRC / 'cpp/air-to-nir/include'}",
        f"-I{SRC / 'cpp/air-to-nir/src'}",
        f"-I{SRC / 'cpp/compiler-shim/include'}",
        f"-I{SRC / 'objc/NativeAdrenoMetalV2'}",
    ]
    mesa_inc = [
        f"-isystem{MESA_SRC / 'include'}",
        f"-isystem{MESA_SRC / 'src'}",
        f"-isystem{MESA_SRC / 'src/compiler'}",
        f"-isystem{MESA_SRC / 'src/compiler/nir'}",
        f"-isystem{MESA_SRC / 'src/freedreno'}",
        f"-isystem{MESA_SRC / 'src/freedreno/common'}",
        f"-isystem{MESA_SRC / 'src/freedreno/ir3'}",
        f"-isystem{MESA_BLD / 'src'}",
        f"-isystem{MESA_BLD / 'src/compiler'}",
        f"-isystem{MESA_BLD / 'src/compiler/nir'}",
        f"-isystem{MESA_BLD / 'src/freedreno/ir3'}",
        f"-isystem{MESA_BLD / 'src/freedreno/isa'}",
    ]
    mesa_defs = [
        "-DNM_AIR_HAS_MESA=1", "-DNDEBUG",
        "-DHAVE_FUNC_ATTRIBUTE_PACKED=1",
        "-DUTIL_ARCH_LITTLE_ENDIAN=1", "-DUTIL_ARCH_BIG_ENDIAN=0",
        "-DHAVE_PTHREAD=1", "-DHAVE_TIMESPEC_GET=1", "-DHAVE_STRUCT_TIMESPEC=1",
    ]

    # 1. Build Rust native-metal-v2-ffi (arm64e-apple-ios, zero external crates)
    print("=== [1/5] Building Rust native-metal-v2-ffi (arm64e-apple-ios) ===")
    env = os.environ.copy()
    env["CARGO_HOME"] = str(CARGO_HOME)
    env["RUSTC_BOOTSTRAP"] = "1"
    env["IPHONEOS_DEPLOYMENT_TARGET"] = "27.0"
    env["PATH"] = f"/opt/k60/venv-gpu/bin:/root/.cargo/bin:/usr/bin:/bin:{env.get('PATH','')}"
    env["CC_arm64e_apple_ios"] = str(cc_wrap)
    env["CXX_arm64e_apple_ios"] = str(cxx_wrap)
    env["CFLAGS_arm64e_apple_ios"] = shlex.join(c_flags)
    env["CXXFLAGS_arm64e_apple_ios"] = shlex.join(cpp_flags)
    env["AR_arm64e_apple_ios"] = "llvm-ar-18"
    env["CARGO_TARGET_ARM64E_APPLE_IOS_LINKER"] = str(cc_wrap)
    env["CARGO_TARGET_ARM64E_APPLE_IOS_RUSTFLAGS"] = (
        f"-C link-arg=--ld-path={ld_wrap} -C link-arg=-Wl,-platform_version,ios,27.0,16.4"
    )
    target_dir = OUT / "cargo-target"
    subprocess.run([
        "cargo", "+1.98.0", "-Z", "build-std=std,panic_unwind",
        "build", "--release", "--offline",
        "--manifest-path", str(SRC / "rust/native-metal-v2-ffi/Cargo.toml"),
        "--target", "arm64e-apple-ios",
        "--target-dir", str(target_dir),
    ], env=env, cwd=str(SRC), check=True)
    rust_a = target_dir / "arm64e-apple-ios/release/libnative_metal_v2_ffi.a"
    rust_pac_a = obj_dir / "libnative_metal_v2_ffi_pac.a"
    subprocess.run([
        "llvm-objcopy-18",
        *[f"--redefine-sym={a}={b}" for a, b in PAC_RENAMES.items()],
        str(rust_a), str(rust_pac_a),
    ], check=True)

    # 2. Compile C++ (compiler-shim, pm4-a740, air-to-nir) in parallel
    print("=== [2/5] Compiling C++ compiler-shim + pm4-a740 + air-to-nir (arm64e) ===")
    cpp_units = [
        ("compiler_shim", SRC / "cpp/compiler-shim/src/compiler_shim.cpp", False),
        *[("pm4_" + n, SRC / f"cpp/pm4-a740/src/{n}.cpp", False)
          for n in ("ib_writer", "emitter", "sysmem_3d", "gmem_a740", "ubwc_a740", "descriptors_a740")],
        *[("air_" + n, SRC / f"cpp/air-to-nir/src/{n}.cpp", True)
          for n in ("mtlb_parser", "bitcode_reader", "air_metadata", "air_to_nir", "ir3_pipeline", "air_to_nir_cabi", "air_cache")],
    ]
    procs = []
    objs = []
    for tag, src, with_mesa in cpp_units:
        out_o = obj_dir / f"{tag}.o"
        objs.append(out_o)
        if out_o.exists() and out_o.stat().st_mtime >= src.stat().st_mtime:
            continue
        cmd = [
            str(cxx_wrap), *cpp_flags, "-std=c++20", "-Os", "-fPIC",
            "-Wno-deprecated-declarations", "-Wno-missing-field-initializers",
            "-Wno-type-limits", "-Wno-unused-function",
            *inc_flags,
            *(mesa_defs + mesa_inc if with_mesa else ["-DNDEBUG"]),
            "-c", str(src), "-o", str(out_o),
        ]
        procs.append((tag, subprocess.Popen(cmd)))
    for tag, p in procs:
        if p.wait() != 0:
            raise SystemExit(f"Compile failed: {tag}")

    # 3. Compile RustPacBoundary.c & NativeAdrenoMetalV2.mm
    print("=== [3/5] Compiling RustPacBoundary.c + NativeAdrenoMetalV2.mm (arm64e) ===")
    pac_o = obj_dir / "RustPacBoundary.o"
    subprocess.run([
        str(cc_wrap), *c_flags, "-std=c11", "-Os", "-fPIC",
        "-c", str(SRC / "objc/NativeAdrenoMetalV2/RustPacBoundary.c"),
        "-o", str(pac_o),
    ], check=True)
    mm_o = obj_dir / "NativeAdrenoMetalV2.o"
    subprocess.run([
        str(cxx_wrap), *cpp_flags,
        "-std=c++20", "-fobjc-arc", "-fblocks", "-Os", "-fPIC",
        "-Wno-deprecated-declarations", "-Wno-missing-field-initializers",
        "-Wno-nullability-completeness", "-Wno-availability",
        "-include", str(ROOT / "patches/native-metal/ios16_metal_shim.h"),
        *inc_flags,
        "-c", str(SRC / "objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm"),
        "-o", str(mm_o),
    ], check=True)

    # 4. Link NativeAdrenoMetal.bundle/NativeAdrenoMetal + PAC rewrite
    print("=== [4/5] Linking NativeAdrenoMetalV2 bundle executable + PAC rewrite ===")
    mesa_libs = [
        MESA_BLD / "src/freedreno/ir3/libfreedreno_ir3.a",
        MESA_BLD / "src/freedreno/isa/libir3encode.a",
        MESA_BLD / "src/freedreno/isa/libir3decode.a",
        MESA_BLD / "src/freedreno/common/libfreedreno_common.a",
        MESA_BLD / "src/compiler/nir/libnir.a",
        MESA_BLD / "src/compiler/isaspec/libisaspec.a",
        MESA_BLD / "src/compiler/libcompiler.a",
        MESA_BLD / "src/util/libmesa_util.a",
        MESA_BLD / "src/c11/impl/libmesa_util_c11.a",
        MESA_BLD / "src/util/libmesa_util_simd.a",
        MESA_BLD / "src/util/blake3/libblake3.a",
    ]
    exe = bundle_dir / "NativeAdrenoMetal"
    map_path = obj_dir / "NativeAdrenoMetal.map"
    subprocess.run([
        str(CCTOOLS_LD),
        "-arch", "arm64e",
        "-platform_version", "ios", "27.0", "16.4",
        "-dylib",
        "-install_name", "@rpath/NativeAdrenoMetal.bundle/NativeAdrenoMetal",
        "-map", str(map_path),
        f"-L{STUBS / 'usr/lib'}",
        f"-F{STUBS / 'System/Library/Frameworks'}",
        str(mm_o),
        str(pac_o),
        *[str(o) for o in objs],
        "-force_load", str(rust_pac_a),
        *[str(lib) for lib in mesa_libs],
        "-lSystem", "-lc++abi", "-lc++", "-lobjc", "-liconv", "-lresolv", "-lz",
        "-framework", "CoreFoundation",
        "-framework", "Foundation",
        "-framework", "IOKit",
        "-framework", "Metal",
        "-framework", "IOSurface",
        "-framework", "QuartzCore",
        "-framework", "CoreGraphics",
        "-o", str(exe),
    ], check=True)
    subprocess.run([
        sys.executable, str(PAC_REWRITER), str(exe), str(map_path), "libnative_metal_v2_ffi_pac.a"
    ], check=True)
    subprocess.run(["llvm-strip-18", "-x", str(exe)], check=True)
    check_macho_arm64e(exe)

    # 5. Info.plist + ad-hoc sign
    print("=== [5/5] Writing Info.plist & ad-hoc signing ===")
    (bundle_dir / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": "com.k60.NativeAdrenoMetal",
        "CFBundleName": "NativeAdrenoMetal",
        "CFBundleExecutable": "NativeAdrenoMetal",
        "CFBundlePackageType": "BNDL",
        "CFBundleVersion": "2",
        "CFBundleShortVersionString": "2",
        "NSPrincipalClass": "NativeAdrenoMetalDevice",
        "MinimumOSVersion": "27.0",
        "MetalPluginName": "NativeAdrenoMetal",
        "MetalPluginClassName": "NativeAdrenoMetalDevice",
        "CFBundleSupportedPlatforms": ["iPhoneOS"],
    }, fmt=plistlib.FMT_XML))
    out = subprocess.check_output([
        sys.executable, str(SIGNER), str(exe), "--ident", "com.k60.NativeAdrenoMetal"
    ], text=True).strip()
    print(out)
    cdhash = out.split("cdhash=")[-1]
    (OUT / "cdhashes.json").write_text(json.dumps({"NativeAdrenoMetal": cdhash}, indent=2) + "\n")
    print(f"NATIVEMETAL_V2_BUNDLE_READY: {bundle_dir} cdhash={cdhash}")


if __name__ == "__main__":
    main()
