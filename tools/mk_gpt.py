#!/usr/bin/env python3
"""按目标磁盘总扇区数，生成 AX1800 Pro（ipq60xx / jdcloud_re-ss-01）扩容 GPT。

用法:
  python mk_gpt.py --disk 119783424          # 64G 版（会复现现有 gpt-final-*.bin）
  python mk_gpt.py --disk 250069680          # 128G 版（扇区数从新机读出来填）

扇区数读取（在新机上）:
  cat /sys/block/mmcblk0/size

产物:
  gpt-<disk>-primary.bin  (17408 字节，写 mmcblk0 偏移 0)
  gpt-<disk>-backup.bin   (16896 字节，写 mmcblk0 末尾 33 扇区)
"""
import argparse
import struct
import zlib

LINUX_FS = bytes.fromhex("af3dc60f838472478e793d69d8477de4")

# 第 24 扇区（1-based）开始的数据区起点，与原厂 plugin 分区起始一致
DATA_START = 4441122
ROOTFS_DATA_SECTORS = 8388608   # 4 GiB
ENTRY_SIZE = 128
ENTRY_COUNT = 128
STOCK_TEMPLATE = "gpt-ss-01-rootfs2048M-hlos12M.bin"  # 已含 rootfs 2G / HLOS 12M


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--disk", type=int, required=True, help="eMMC 总扇区数")
    ap.add_argument("--src", default=STOCK_TEMPLATE, help="基础母版 GPT（主表，17408 字节）")
    ap.add_argument("--out-dir", default=".", help="输出目录")
    args = ap.parse_args()

    data = bytearray(open(args.src, "rb").read())
    if len(data) < 17408:
        raise SystemExit(f"母版长度异常: {len(data)}")

    hsize = struct.unpack("<I", data[512 + 12:512 + 16])[0]
    entlba, nent, esize, _ = struct.unpack("<QIII", data[512 + 72:512 + 92])
    ent_off = entlba * 512

    def ent(p: int) -> int:
        return ent_off + (p - 1) * esize

    def set_name(p: int, name: str) -> None:
        o = ent(p)
        raw = name.encode("utf-16le")
        data[o + 56:o + esize] = raw + b"\x00" * (esize - 56 - len(raw))

    def set_range(p: int, start: int, end: int) -> None:
        o = ent(p)
        data[o + 32:o + 40] = struct.pack("<Q", start)
        data[o + 40:o + 48] = struct.pack("<Q", end)

    def set_type(p: int, guid: bytes) -> None:
        data[ent(p):ent(p) + 16] = guid

    def wipe(p: int) -> None:
        o = ent(p)
        data[o:o + esize] = b"\x00" * esize

    last_usable = args.disk - 34

    set_name(22, "legacy_data")                      # 原 20M 小分区，改名避免冲突
    set_type(24, LINUX_FS)                           # p24 → rootfs_data 4G
    set_name(24, "rootfs_data")
    set_range(24, DATA_START, DATA_START + ROOTFS_DATA_SECTORS - 1)
    set_type(25, LINUX_FS)                           # p25 → storage 用满剩余
    set_name(25, "storage")
    set_range(25, DATA_START + ROOTFS_DATA_SECTORS, last_usable)
    wipe(26)                                         # 原 swap
    wipe(27)                                         # 原 64G 的 storage

    ents = bytes(data[ent_off:ent_off + nent * esize])
    data[512 + 24:512 + 32] = struct.pack("<Q", 1)               # MyLBA
    data[512 + 32:512 + 40] = struct.pack("<Q", args.disk - 1)   # AlternateLBA
    data[512 + 40:512 + 48] = struct.pack("<Q", 34)              # FirstUsable
    data[512 + 48:512 + 56] = struct.pack("<Q", last_usable)     # LastUsable
    data[512 + 88:512 + 92] = struct.pack("<I", zlib.crc32(ents) & 0xFFFFFFFF)
    data[512 + 16:512 + 20] = b"\x00\x00\x00\x00"
    data[512 + 16:512 + 20] = struct.pack("<I", zlib.crc32(bytes(data[512:512 + hsize])) & 0xFFFFFFFF)

    out_p = f"{args.out_dir}/gpt-{args.disk}-primary.bin"
    open(out_p, "wb").write(data[0:17408])

    bkp = bytearray(33 * 512)
    bkp[0:len(ents)] = ents
    bh = bytearray(data[512:512 + hsize])
    bh[24:32] = struct.pack("<Q", args.disk - 1)      # MyLBA
    bh[32:40] = struct.pack("<Q", 1)                  # AlternateLBA
    bh[72:80] = struct.pack("<Q", args.disk - 33)     # PartitionEntryLBA
    bh[16:20] = b"\x00\x00\x00\x00"
    bh[16:20] = struct.pack("<I", zlib.crc32(bytes(bh)) & 0xFFFFFFFF)
    bkp[32 * 512:32 * 512 + hsize] = bh

    out_b = f"{args.out_dir}/gpt-{args.disk}-backup.bin"
    open(out_b, "wb").write(bkp)

    print(f"disk={args.disk} last_usable={last_usable} storage={last_usable - (DATA_START + ROOTFS_DATA_SECTORS) + 1} sectors")
    print("primary:", out_p)
    print("backup :", out_b)


if __name__ == "__main__":
    main()
