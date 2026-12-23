#!/usr/bin/env python3
"""Build Samsung SM-P613 (gta4xlve) ABL-compliant v2 boot.img + dtbo-fixups.img (or recovery.img).

Verified against P613XXS8CYE1 LinuxLoader.efi disassembly:
  - Header v2, page_size = 4096, header_size = 1660
  - Base DTB must carry qcom,msm-id = <0x1bb 0>, qcom,board-id = <0x22 0>,
    /__symbols__, and >= 4 KiB padding (dtc -@ -p 4096) for ufdt_to_fdt expansion
  - Overlay DTBO (mkdtboimg v0 container) must carry /__fixups__ so ABL's
    ufdt_overlay_do_fixups succeeds
  - Uncompressed kernel image_size must stay <= 0x0520c000 (~82 MiB)

Recommended mode (--mode boot, default):
  - Flash boot.img to `boot` and dtbo-fixups.img to `dtbo`
  - Keeps TWRP / Lineage Recovery 100% untouched in `recovery` (Power + Vol Up)
  - Never touches GPT, `efs`, `persist`, `modemst1/2`, or FRP (`steady`/`persistent`)
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import struct
import subprocess
import tempfile
from pathlib import Path

BOOT_MAGIC = b"ANDROID!"
DTBO_MAGIC = 0xD7B7AB1E
PAGE_SIZE = 4096
HEADER_SIZE_V2 = 1660
MAX_RUNTIME_IMAGE = 0x0520C000
PART_SIZE = 100_663_296  # 96 MiB for boot & recovery on SM-P613


def align(n: int, p: int = PAGE_SIZE) -> int:
    return (n + p - 1) & ~(p - 1)


def pad(data: bytes, p: int = PAGE_SIZE) -> bytes:
    rem = len(data) % p
    return data + (b"\x00" * (p - rem) if rem else b"")


def wrap_dtbo_v0(dtb_overlay: bytes) -> bytes:
    """Wrap a single compiled overlay DTB in a 64-byte mkdtboimg v0 container (matching P613XXS8CYE1 dtbo.img)."""
    header_size = 32
    entry_size = 32
    offset = header_size + entry_size
    total_size = offset + len(dtb_overlay)
    hdr = struct.pack(">IIIIIIII", DTBO_MAGIC, total_size, header_size, entry_size, 1, header_size, PAGE_SIZE, 0)
    entry = struct.pack(">IIIIIIII", len(dtb_overlay), offset, 0, 0, 0, 0, 0, 0)
    return hdr + entry + dtb_overlay


def compile_minimal_dtb(base_dts: Path | None, out_dtb: Path) -> bytes:
    """Compile a base DTB with -@ -p 4096 (keeping /__symbols__ and 4 KiB slack)."""
    if base_dts is not None:
        src = base_dts
    else:
        src = out_dtb.with_suffix(".dts")
        src.write_text(
            '/dts-v1/;\n'
            '/ {\n'
            '\t#address-cells = <2>;\n'
            '\t#size-cells = <2>;\n'
            '\tmodel = "Samsung Galaxy Tab S6 Lite (2022) Wi-Fi";\n'
            '\tcompatible = "samsung,gta4xlvewifi", "qcom,sm7125";\n'
            '\tqcom,msm-id = <0x1bb 0x0>;\n'
            '\tqcom,board-id = <0x22 0x0>;\n'
            '\tchosen { };\n'
            '\tmemory@80000000 { device_type = "memory"; reg = <0x0 0x80000000 0x0 0x0>; };\n'
            '\treserved_memory: reserved-memory {\n'
            '\t\t#address-cells = <2>;\n'
            '\t\t#size-cells = <2>;\n'
            '\t\tranges;\n'
            '\t\tcont_splash_mem: memory@9c000000 { reg = <0x0 0x9c000000 0x0 0x9e4000>; no-map; };\n'
            '\t};\n'
            '\tsoc@0 { #address-cells = <2>; #size-cells = <2>; ranges; };\n'
            '};\n'
        )
    subprocess.run(["dtc", "-@", "-p", "4096", "-I", "dts", "-O", "dtb", "-o", str(out_dtb), str(src)], check=True)
    return out_dtb.read_bytes()


def compile_dtbo_fixups(overlay_dts: Path, out_dtbo: Path) -> bytes:
    subprocess.run(["dtc", "-@", "-I", "dts", "-O", "dtb", "-o", str(out_dtbo), str(overlay_dts)], check=True)
    return wrap_dtbo_v0(out_dtbo.read_bytes())


def build_bootimg_v2(
    kernel_gz: bytes,
    dtb: bytes,
    recovery_dtbo: bytes = b"",
    cmdline: str = "console=null androidboot.hardware=qcom",
    ramdisk: bytes = b"",
) -> bytes:
    """Pack an Android boot image v2 (with optional embedded recovery_dtbo)."""
    kernel_addr = 0x00008000
    ramdisk_addr = 0x02000000
    second_addr = 0x00000000
    tags_addr = 0x01E00000
    dtb_addr = 0x01F00000
    os_version = 0x16000195  # matches stock P613XXS8CYE1 boot.img

    h = hashlib.sha1()
    for blob in (kernel_gz, ramdisk, b"", recovery_dtbo, dtb):
        h.update(blob)
        h.update(struct.pack("<I", len(blob)))
    img_id = h.digest().ljust(32, b"\x00")

    name = b"".ljust(16, b"\x00")
    cmd_bytes = cmdline.encode("ascii")
    cmd_main = cmd_bytes[:512].ljust(512, b"\x00")
    cmd_extra = cmd_bytes[512:1536].ljust(1024, b"\x00")

    rec_dtbo_offset = (PAGE_SIZE + align(len(kernel_gz)) + align(len(ramdisk))) if recovery_dtbo else 0
    header = struct.pack(
        "<8s10I16s512s32s1024sIQIIQ",
        BOOT_MAGIC,
        len(kernel_gz), kernel_addr,
        len(ramdisk), ramdisk_addr,
        0, second_addr,
        tags_addr, PAGE_SIZE,
        2,           # header_version
        os_version,  # os_version
        name,
        cmd_main,
        img_id,
        cmd_extra,
        len(recovery_dtbo),
        rec_dtbo_offset,
        HEADER_SIZE_V2,
        len(dtb),
        dtb_addr,
    )
    assert len(header) == HEADER_SIZE_V2, f"unexpected header size {len(header)}"

    out = bytearray()
    out += pad(header)
    out += pad(kernel_gz)
    if ramdisk:
        out += pad(ramdisk)
    if recovery_dtbo:
        out += pad(recovery_dtbo)
    out += pad(dtb)
    return bytes(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", choices=("boot", "recovery"), default="boot",
                    help="'boot' (default, keeps TWRP/Lineage in recovery) or 'recovery'")
    ap.add_argument("--kernel", required=True, type=Path, help="Raw ARM64 OpenDuet+payload binary (or Image.gz)")
    ap.add_argument("--dtb", type=Path, help="Pre-compiled base DTB (must have /__symbols__ and -p 4096)")
    ap.add_argument("--base-dts", type=Path, help="Optional base DTS to compile with dtc -@ -p 4096")
    ap.add_argument("--overlay-dts", type=Path, default=Path(__file__).resolve().parent.parent / "dtbo/overlay-gta4xlve-fixups.dts")
    ap.add_argument("--out", required=True, type=Path, help="Output boot.img or recovery.img path")
    ap.add_argument("--dtbo-out", type=Path, help="Output companion dtbo-fixups.img path (for --mode boot)")
    ap.add_argument("--pad-partition", action="store_true", help="Zero-pad output to full 96 MiB partition size")
    args = ap.parse_args()

    raw_kernel = args.kernel.read_bytes()
    if raw_kernel[:2] == b"\x1f\x8b":
        kernel_gz = raw_kernel
    else:
        if len(raw_kernel) >= 24:
            image_size = struct.unpack_from("<Q", raw_kernel, 16)[0]
            if image_size > MAX_RUNTIME_IMAGE:
                raise SystemExit(
                    f"ERROR: ARM64 Image runtime size {image_size:#x} exceeds SM-P613 ABL limit {MAX_RUNTIME_IMAGE:#x}"
                )
        kernel_gz = gzip.compress(raw_kernel, compresslevel=6, mtime=0)

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        dtb = args.dtb.read_bytes() if args.dtb else compile_minimal_dtb(args.base_dts, tmp / "base.dtb")
        if b"__symbols__" not in dtb:
            raise SystemExit("ERROR: base DTB lacks /__symbols__ (Samsung ABL will reject it; compile with dtc -@ -p 4096)")
        dtbo_img = compile_dtbo_fixups(args.overlay_dts, tmp / "overlay.dtbo")

    if args.mode == "boot":
        img = build_bootimg_v2(kernel_gz, dtb, recovery_dtbo=b"")
        dtbo_dest = args.dtbo_out or args.out.with_name("dtbo-gta4xlve-fixups.img")
        dtbo_dest.parent.mkdir(parents=True, exist_ok=True)
        dtbo_dest.write_bytes(dtbo_img)
        print(f"Wrote {dtbo_dest} ({len(dtbo_img):,} bytes; Samsung ABL dtbo partition image)")
    else:
        img = build_bootimg_v2(kernel_gz, dtb, recovery_dtbo=dtbo_img)

    if args.pad_partition:
        if len(img) > PART_SIZE:
            raise SystemExit(f"ERROR: image ({len(img)} B) exceeds 96 MiB partition")
        img = img + b"\x00" * (PART_SIZE - len(img))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(img)
    print(f"Wrote {args.out} ({len(img):,} bytes; mode={args.mode}, kernel_gz={len(kernel_gz):,}, dtb={len(dtb):,})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
