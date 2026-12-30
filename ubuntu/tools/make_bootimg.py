#!/usr/bin/env python3
"""用现有 boot_kbd2.img 的 Android boot v4 头重新打包 muyu 的 boot 镜像。

背景 / 参考来源：
  code002-2/ubuntu-sheng 的 scripts/host/11-make-bootimg.sh 用 AOSP mkbootimg
  从 Image + dtb 重新生成 boot.img。但那套参数（boot v0 头、base/kernel_offset/
  tags_offset）不能直接用于小米平板 7 Pro（muyu）：实测我们的 boot 是 Android
  boot v4 头（header_version=4，offset 20 的 header_size=1584，4096 字节页对齐），
  改动头字段会导致设备无法启动。
  所以本脚本采用「复用模板镜像前 4096 字节头、只更新 offset 8 的 kernel_size」
  的方式：和之前手工改 Python 脚本的做法等价，但固化成可校验、可复现的工具。

用法：
  # 检查模板头
  python3 ubuntu/tools/make_bootimg.py --check ubuntu/images/boot_kbd2.img
  # 用内核 Image（可再拼 dtb）打包
  python3 ubuntu/tools/make_bootimg.py \
      --template ubuntu/images/boot_kbd2.img \
      --image /root/kernel-build/arch/arm64/boot/Image \
      --dtb /root/kernel-build/arch/arm64/boot/dts/qcom/muyu.dtb \
      --output boot_new.img
  # 直接给 payload（Image [+ dtb] 已拼好的文件）
  python3 ubuntu/tools/make_bootimg.py --template ... --payload payload.bin --output boot_new.img
  # 自检：从模板拆出 payload 再打回去，结果应与模板逐字节一致
  python3 ubuntu/tools/make_bootimg.py --self-test ubuntu/images/boot_kbd2.img
"""
from __future__ import annotations

import argparse
import hashlib
import os
import struct
import sys
import tempfile

PAGE = 4096
MAGIC = b"ANDROID!"
V4_HEADER_SIZE = 1584


def die(msg: str) -> "NoReturn":  # type: ignore[name-defined]
    print(f"[make_bootimg] 错误：{msg}", file=sys.stderr)
    raise SystemExit(1)


def inspect_header(header: bytes) -> dict:
    if len(header) < PAGE:
        die(f"镜像不足一个 4096 字节页（实际 {len(header)} 字节）")
    if header[:8] != MAGIC:
        die(f"不是 Android boot 镜像（magic={header[:8]!r}，期望 {MAGIC!r}）")
    kernel_size = struct.unpack_from("<I", header, 8)[0]
    header_size = struct.unpack_from("<I", header, 20)[0]
    header_version = struct.unpack_from("<I", header, 40)[0]
    if header_version != 4:
        die(f"模板 header_version={header_version}，本脚本只支持实测的 v4 头")
    if header_size != V4_HEADER_SIZE:
        die(f"模板 header_size={header_size}，与实测的 {V4_HEADER_SIZE} 不符，拒绝继续")
    return {
        "kernel_size": kernel_size,
        "header_size": header_size,
        "header_version": header_version,
    }


def read_template(path: str) -> tuple[bytes, dict]:
    if not os.path.isfile(path):
        die(f"模板不存在：{path}")
    with open(path, "rb") as fh:
        header = fh.read(PAGE)
    info = inspect_header(header)
    size = os.path.getsize(path)
    if info["kernel_size"] > size - PAGE:
        die(
            f"模板长度异常：file={size}, 头里 kernel_size={info['kernel_size']} "
            f"超出实际 payload 区 {size - PAGE}"
        )
    return header, info


def pack(template: str, payload: bytes, output: str, force: bool = False) -> str:
    header, info = read_template(template)
    if not payload:
        die("payload 为空")
    if os.path.exists(output) and not force:
        die(f"输出已存在：{output}（确认覆盖请加 --force）")
    new_header = bytearray(header)
    struct.pack_into("<I", new_header, 8, len(payload))
    # 只改 kernel_size，不动 header_size / header_version / cmdline 等任何字段。
    total = PAGE + len(payload)
    pad = (-total) % PAGE
    tmp = output + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(new_header)
        fh.write(payload)
        if pad:
            fh.write(b"\x00" * pad)
    os.replace(tmp, output)
    h = hashlib.sha256()
    with open(output, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    print(
        f"[make_bootimg] 已生成 {output}\n"
        f"  payload={len(payload)} B  pad={pad} B  total={total + pad} B\n"
        f"  header_version={info['header_version']} header_size={info['header_size']} "
        f"kernel_size={len(payload)}\n"
        f"  sha256={h.hexdigest()}"
    )
    return h.hexdigest()


def load_payload(args: argparse.Namespace) -> bytes:
    if args.payload:
        if args.image or args.dtb:
            die("--payload 不能和 --image/--dtb 同时使用")
        with open(args.payload, "rb") as fh:
            return fh.read()
    if not args.image:
        die("需要 --image 或 --payload")
    with open(args.image, "rb") as fh:
        data = fh.read()
    if args.dtb:
        with open(args.dtb, "rb") as fh:
            data += fh.read()
    return data


def self_test(template: str) -> None:
    header, info = read_template(template)
    with open(template, "rb") as fh:
        blob = fh.read()
    payload = blob[PAGE : PAGE + info["kernel_size"]]
    out_dir = tempfile.mkdtemp(prefix="muyu-bootimg-selftest-")
    out = os.path.join(out_dir, "repacked.img")
    sha = pack(template, payload, out)
    with open(template, "rb") as fh:
        orig_sha = hashlib.sha256(fh.read()).hexdigest()
    ok = sha == orig_sha
    os.unlink(out)
    os.rmdir(out_dir)
    if not ok:
        die(f"自检失败：重打包 sha256={sha} != 模板 {orig_sha}")
    print(f"[make_bootimg] 自检通过：重打包结果与模板逐字节一致（{orig_sha}）")


def main() -> None:
    ap = argparse.ArgumentParser(description="复用 Android boot v4 头重新打包 muyu boot 镜像")
    ap.add_argument("--template", help="带正确 boot 头的模板镜像（如 ubuntu/images/boot_kbd2.img）")
    ap.add_argument("--check", metavar="IMAGE", help="只检查镜像头并打印字段")
    ap.add_argument("--self-test", metavar="IMAGE", help="拆出 payload 再打回，校验与模板一致")
    ap.add_argument("--image", help="内核 Image 文件")
    ap.add_argument("--dtb", help="可选：追加在 Image 后面的 dtb 文件")
    ap.add_argument("--payload", help="已拼好的 payload（Image [+ dtb]）")
    ap.add_argument("--output", "-o", help="输出镜像路径")
    ap.add_argument("--force", action="store_true", help="允许覆盖已存在的输出")
    args = ap.parse_args()

    if args.check:
        _, info = read_template(args.check)
        size = os.path.getsize(args.check)
        print(f"模板正常：{args.check}（{size} B） {info}")
        return
    if args.self_test:
        self_test(args.self_test)
        return
    if not args.template:
        die("缺少 --template")
    if not args.output:
        die("缺少 --output")
    pack(args.template, load_payload(args), args.output, force=args.force)


if __name__ == "__main__":
    main()