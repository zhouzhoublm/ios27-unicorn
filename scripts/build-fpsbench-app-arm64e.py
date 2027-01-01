#!/usr/bin/env python3
"""Cross-build native arm64e-apple-ios27.0 K60FpsBench.app on Linux/WSL."""
import json
import pathlib
import struct
import subprocess
import sys
import zlib

ROOT = pathlib.Path("/opt/k60/project/repos/UniXNU-mondrian")
SDK = pathlib.Path("/opt/k60/sdk/iPhoneOS16.5.sdk")
STUBS = pathlib.Path("/opt/k60/sdk/arm64e-stubs")
TURNIP_WRAP = pathlib.Path("/opt/k60/build/turnip-ios27")
SIGNER = ROOT / "scripts/adhoc-sign-macho.py"
SRC_DIR = ROOT / "drivers/FpsBench"
OUT = pathlib.Path("/opt/k60/build/fpsbench-ios27")
APP = OUT / "K60FpsBench.app"


def write_png_icon(path: pathlib.Path, size: int = 120):
    """Write a crisp high-contrast green-on-dark-slate PNG icon (no PIL needed)."""
    rows = []
    for y in range(size):
        row = bytearray([0])  # filter type 0
        for x in range(size):
            # Border + diagonal sweep stripe so it's unmistakable on Home Screen
            cx, cy = x - size / 2, y - size / 2
            border = (x < 6 or x >= size - 6 or y < 6 or y >= size - 6)
            stripe = abs((x - y)) < 10
            box = (abs(cx) < 26 and abs(cy) < 26 and (abs(cx) > 16 or abs(cy) > 16))
            if border or stripe or box:
                row.extend((25, 240, 115, 255))
            else:
                row.extend((14, 18, 28, 255))
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    path.write_bytes(png)


def ensure_uikit_stub():
    """Generate a minimal arm64e UIKit stub dylib from the exact symbols we link."""
    fw_dir = STUBS / "System/Library/Frameworks/UIKit.framework"
    stub_path = fw_dir / "UIKit"
    fw_dir.mkdir(parents=True, exist_ok=True)
    c_src = OUT / "uikit_stub.c"
    c_src.write_text(
        "int UIApplicationMain(int argc, char *argv[], void *p, void *d) { return 0; }\n"
        "void *UIControlEventTouchUpInside;\n"
        "void *UIFontWeightBold;\n"
        "void *UIFontWeightMedium;\n"
        "void *UIFontWeightSemibold;\n"
        "void *OBJC_CLASS_$_UIWindow;\n"
        "void *OBJC_CLASS_$_UIViewController;\n"
        "void *OBJC_CLASS_$_UIView;\n"
        "void *OBJC_CLASS_$_UIResponder;\n"
        "void *OBJC_CLASS_$_UILabel;\n"
        "void *OBJC_CLASS_$_UIButton;\n"
        "void *OBJC_CLASS_$_UIColor;\n"
        "void *OBJC_CLASS_$_UIFont;\n"
        "void *OBJC_CLASS_$_UIScreen;\n"
        "void *OBJC_CLASS_$_UIScrollView;\n"
        "void *OBJC_CLASS_$_UIVisualEffectView;\n"
        "void *OBJC_CLASS_$_UIBlurEffect;\n"
        "void *OBJC_METACLASS_$_UIViewController;\n"
        "void *OBJC_METACLASS_$_UIResponder;\n"
    )
    cc_wrap = TURNIP_WRAP / "clang-arm64e"
    ld_wrap = TURNIP_WRAP / "ld64-arm64e.py"
    subprocess.run([
        str(cc_wrap),
        "-target", "arm64e-apple-ios27.0",
        "-dynamiclib",
        f"--ld-path={ld_wrap}",
        "-Wl,-platform_version,ios,16.0,16.4",
        "-Wl,-install_name,/System/Library/Frameworks/UIKit.framework/UIKit",
        "-o", str(stub_path),
        str(c_src),
    ], check=True)
    print(f"UIKIT STUB READY: {stub_path}")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    APP.mkdir(parents=True, exist_ok=True)
    ensure_uikit_stub()

    cc_wrap = TURNIP_WRAP / "clang-arm64e"
    ld_wrap = TURNIP_WRAP / "ld64-arm64e.py"
    obj = OUT / "main.o"
    exe = APP / "K60FpsBench"

    print("=== [1/3] Compiling K60FpsBench main.m (arm64e) ===")
    subprocess.run([
        str(cc_wrap),
        "-target", "arm64e-apple-ios27.0",
        "-isysroot", str(SDK),
        "-F" + str(SDK / "System/Library/Frameworks"),
        "-fobjc-arc", "-fblocks", "-O2",
        "-fptrauth-calls", "-fptrauth-intrinsics",
        "-Wno-deprecated-declarations",
        "-c", str(SRC_DIR / "main.m"),
        "-o", str(obj),
    ], check=True)

    print("=== [2/3] Linking K60FpsBench (arm64e) ===")
    subprocess.run([
        str(cc_wrap),
        "-target", "arm64e-apple-ios27.0",
        f"--ld-path={ld_wrap}",
        "-Wl,-platform_version,ios,16.0,16.4",
        "-lobjc",
        "-framework", "CoreFoundation",
        "-framework", "UIKit",
        "-framework", "QuartzCore",
        "-framework", "CoreGraphics",
        "-framework", "Foundation",
        "-o", str(exe),
        str(obj),
    ], check=True)

    print("=== [3/3] Packaging & signing K60FpsBench.app ===")
    (APP / "Info.plist").write_bytes((SRC_DIR / "Info.plist").read_bytes())
    write_png_icon(APP / "AppIcon.png", 120)
    sign_out = subprocess.check_output([
        sys.executable, str(SIGNER), str(exe),
        "--ident", "com.k60.fpsbench",
        "--entitlements", str(SRC_DIR / "entitlements.plist"),
    ], text=True).strip()
    print(sign_out)
    cdhash = sign_out.split("cdhash=")[-1]
    (OUT / "cdhash.json").write_text(json.dumps({"K60FpsBench": cdhash}, indent=2) + "\n")
    print(f"APP READY: {APP}")


if __name__ == "__main__":
    main()
