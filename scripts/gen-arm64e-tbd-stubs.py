#!/usr/bin/env python3
"""Generate true arm64e (cpusubtype 0x80000002) stub .dylib files from iPhoneOS SDK .tbd files
so cctools ld64-956.6 (which has no libtapi) can link arm64e iOS 27 Mach-O binaries on Linux.

Only used for link-time symbol resolution; the guest loads the real system dylibs at runtime.
"""
import argparse
import pathlib
import subprocess
import tempfile
import yaml


class TbdLoader(yaml.SafeLoader):
    pass


TbdLoader.add_multi_constructor(
    "!tapi-tbd",
    lambda loader, suffix, node: loader.construct_mapping(node, deep=True),
)


def parse_tbd_docs(tbd_path: pathlib.Path):
    text = tbd_path.read_text(errors="replace")
    docs = [d for d in yaml.load_all(text, Loader=TbdLoader) if isinstance(d, dict)]
    return docs


def collect_exports(docs, primary_install_name=None):
    install_name = primary_install_name
    symbols = set()
    objc_classes = set()
    objc_ivars = set()
    for doc in docs:
        if not install_name and doc.get("install-name"):
            install_name = doc["install-name"]
        for key in ("exports", "reexports"):
            for entry in doc.get(key) or []:
                if not isinstance(entry, dict):
                    continue
                targets = entry.get("targets") or []
                if targets and not any("arm64e-ios" in t or "arm64-ios" in t for t in targets):
                    continue
                for skey in ("symbols", "weak-symbols"):
                    for s in entry.get(skey) or []:
                        if isinstance(s, str) and not s.startswith("/"):
                            symbols.add(s)
                for c in entry.get("objc-classes") or []:
                    objc_classes.add(c)
                for e in entry.get("objc-eh-types") or []:
                    symbols.add("_OBJC_EHTYPE_$_" + e)
                for iv in entry.get("objc-ivars") or []:
                    objc_ivars.add(iv)
    return install_name, sorted(symbols), sorted(objc_classes), sorted(objc_ivars)


def collect_reexports(docs):
    out = []
    for doc in docs:
        for key in ("re-exports", "reexports", "reexported-libraries"):
            for entry in doc.get(key) or []:
                if not isinstance(entry, dict):
                    continue
                targets = entry.get("targets") or []
                if targets and not any("arm64e-ios" in t or "arm64-ios" in t for t in targets):
                    continue
                for lib in entry.get("libraries") or entry.get("symbols") or []:
                    if isinstance(lib, str) and lib.startswith("/") and lib not in out:
                        out.append(lib)
    return out


def resolve_tbd(sdk: pathlib.Path, install_name: str):
    if install_name.startswith("/usr/lib/"):
        rel = install_name.lstrip("/")
        if rel.endswith(".dylib"):
            cand = sdk / (rel[:-6] + ".tbd")
            if cand.is_file():
                return cand
    if install_name.startswith("/System/Library/Frameworks/"):
        parts = install_name.split("/")
        fw = parts[4]  # X.framework
        cand = sdk / "System/Library/Frameworks" / fw / (fw[:-10] + ".tbd")
        if cand.is_file():
            return cand
    return None


def gather_all(sdk: pathlib.Path, tbd_path: pathlib.Path, seen=None):
    if seen is None:
        seen = set()
    real = tbd_path.resolve()
    if real in seen:
        return None, set(), set(), set()
    seen.add(real)
    docs = parse_tbd_docs(real)
    install_name, syms, cls, ivs = collect_exports(docs)
    all_syms, all_cls, all_ivs = set(syms), set(cls), set(ivs)
    for lib in collect_reexports(docs):
        sub = resolve_tbd(sdk, lib)
        if sub:
            _, s2, c2, i2 = gather_all(sdk, sub, seen)
            all_syms |= s2
            all_cls |= c2
            all_ivs |= i2
    return install_name, all_syms, all_cls, all_ivs


def build_stub(clang: str, lld: str, sdk: pathlib.Path, tbd: pathlib.Path, out_path: pathlib.Path,
               ios_ver: str = "27.0", sdk_ver: str = "16.4", force_install_name: str = None):
    install_name, syms, cls, ivs = gather_all(sdk, tbd)
    if force_install_name:
        install_name = force_install_name
    if not install_name:
        raise RuntimeError(f"No install-name in {tbd}")
    lines = [".text\n"]
    # Emit each exported symbol as a 4-byte ret stub, skipping duplicates or illegal names.
    emitted = set()
    for name in sorted(syms):
        if not name or name in emitted or any(ch in name for ch in " \t\n\"'"):
            continue
        emitted.add(name)
        lines.append(f'.globl "{name}"\n"{name}":\n ret\n')
    for c in sorted(cls):
        for prefix in ("_OBJC_CLASS_$_", "_OBJC_METACLASS_$_"):
            name = prefix + c
            if name in emitted:
                continue
            emitted.add(name)
            lines.append(f'.data\n.p2align 3\n.globl "{name}"\n"{name}":\n .quad 0\n')
    for iv in sorted(ivs):
        name = "_OBJC_IVAR_$_" + iv
        if name in emitted:
            continue
        emitted.add(name)
        lines.append(f'.data\n.p2align 2\n.globl "{name}"\n"{name}":\n .long 0\n')

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        asm = pathlib.Path(tmp) / "stub.s"
        obj = pathlib.Path(tmp) / "stub.o"
        asm.write_text("".join(lines))
        subprocess.run([clang, "-target", "arm64e-apple-ios" + ios_ver, "-c", str(asm), "-o", str(obj)], check=True)
        # Link with ld64.lld-20 (produces valid Mach-O dylib with no libSystem circular dep),
        # then stamp CPU_SUBTYPE_ARM64E | CPU_SUBTYPE_LIB64 (0x80000002) for cctools ld64-956.6.
        subprocess.run([lld, "-arch", "arm64e", "-platform_version", "ios", ios_ver, sdk_ver,
                        "-dylib", "-install_name", install_name, "-no_fixup_chains",
                        str(obj), "-o", str(out_path)], check=True)
        data = bytearray(out_path.read_bytes())
        data[8:12] = (0x80000002).to_bytes(4, "little")
        out_path.write_bytes(data)
    print(f"stub {out_path.name}: install_name={install_name} exports={len(emitted)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sdk", type=pathlib.Path, required=True)
    ap.add_argument("--out", type=pathlib.Path, required=True)
    ap.add_argument("--clang", default="/opt/k60/toolchain/llvm/bin/clang")
    ap.add_argument("--lld", default="ld64.lld-20")
    args = ap.parse_args()

    libs = [
        ("usr/lib/libSystem.B.tbd", "libSystem.B.dylib", "/usr/lib/libSystem.B.dylib"),
        ("usr/lib/libc++.tbd", "libc++.1.dylib", "/usr/lib/libc++.1.dylib"),
        ("usr/lib/libc++abi.tbd", "libc++abi.dylib", "/usr/lib/libc++abi.dylib"),
        ("usr/lib/libobjc.tbd", "libobjc.A.dylib", "/usr/lib/libobjc.A.dylib"),
        ("usr/lib/libz.tbd", "libz.1.dylib", "/usr/lib/libz.1.dylib"),
        ("usr/lib/libiconv.tbd", "libiconv.2.dylib", "/usr/lib/libiconv.2.dylib"),
        ("usr/lib/libresolv.tbd", "libresolv.9.dylib", "/usr/lib/libresolv.9.dylib"),
    ]
    for rel, out_name, inst in libs:
        tbd = args.sdk / rel
        if tbd.is_file():
            build_stub(args.clang, args.lld, args.sdk, tbd, args.out / "usr/lib" / out_name,
                       force_install_name=inst)
    # Convenience symlinks matching -lSystem, -lc++, -lobjc, -lz, etc.
    for short, target in [
        ("libSystem.dylib", "libSystem.B.dylib"),
        ("libc++.dylib", "libc++.1.dylib"),
        ("libobjc.dylib", "libobjc.A.dylib"),
        ("libz.dylib", "libz.1.dylib"),
        ("libiconv.dylib", "libiconv.2.dylib"),
        ("libresolv.dylib", "libresolv.9.dylib"),
    ]:
        link = args.out / "usr/lib" / short
        link.unlink(missing_ok=True)
        link.symlink_to(target)

    for fw in ("Foundation", "CoreFoundation", "Metal", "IOSurface", "QuartzCore", "CoreGraphics", "IOKit"):
        tbd = args.sdk / "System/Library/Frameworks" / f"{fw}.framework" / f"{fw}.tbd"
        if tbd.is_file():
            fw_out = args.out / "System/Library/Frameworks" / f"{fw}.framework" / fw
            # iOS guest dyld cache uses flat /System/Library/Frameworks/IOKit.framework/IOKit.
            inst = f"/System/Library/Frameworks/{fw}.framework/{fw}" if fw == "IOKit" else None
            build_stub(args.clang, args.lld, args.sdk, tbd, fw_out, force_install_name=inst)


if __name__ == "__main__":
    main()
