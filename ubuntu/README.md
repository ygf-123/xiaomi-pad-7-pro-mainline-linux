# Ubuntu 24.04 + KDE Plasma 5.27（Slot B）适配与修复记录

本目录是在原仓库（主线 Linux 7.4 + Arch Linux ARM/KDE 6 方案）基础上，**把 Slot B 的 Linux 换成了 Ubuntu 24.04 (noble) arm64 + KDE Plasma 5.27 Wayland**，并在 2026-12-26 ~ 12-28 两天里实际刷机、调通外设/电源/桌面后沉淀下来的产物。

- 原项目说明见仓库根目录 [`README.md`](../README.md)（Arch 路线，仍是内核/DTS/补丁的主要来源）。
- 本目录聚焦：**这次实际刷入的镜像、修好的驱动、最终用户态脚本、当前修复状况和交接说明**。
- 阅读顺序建议：
  1. [`docs/STATUS.md`](docs/STATUS.md) — 目前修到什么程度、每个问题的根因与验证方法；
  2. [`docs/HANDOVER.md`](docs/HANDOVER.md) — 换一个 AI / 换一个人接手时的操作手册（连接、重启、编译、避坑）；
  3. [`kernel/README.md`](kernel/README.md) — 键盘驱动修复内容与内核镜像打包要点；
  4. [`system/README.md`](system/README.md) — 用户态文件清单、设备路径映射与行为说明（实体在 [`rootfs/`](rootfs/)）。

## 目录

```text
ubuntu/
├── docs/
│   ├── STATUS.md                  # 当前修复状况全景（含已解决/未解决/验证命令）
│   └── HANDOVER.md                # 交接手册：连接/调试/重建/禁忌
├── kernel/
│   ├── hid-nanosic-wn8030.c       # 修好的原装磁吸键盘/触控板驱动源码（最终版）
│   └── 0041-HID-nanosic-wn8030-fix-multipacket-miauth-init.patch
├── rootfs/                        # 设备端 rootfs overlay（2026-12-28 实机拉取，按真实路径镜像，53 个文件）
│   ├── sbin/muyu-init             # 启动总入口
│   ├── usr/local/bin/             # pwrkey-daemon.py / touch-kbd.py / run-kbd / xiaomi_devauth ...
│   ├── usr/local/sbin/            # switch-desktop / start-plasma / muyu-logind-bridge.py ...
│   ├── usr/share/                 # muyu-*.desktop、ALSA 片段
│   ├── etc/                       # udev / apt / pam / NetworkManager / dbus / udhcpc / muyu
│   └── SHA256SUMS                 # 与设备逐字节一致的校验值
├── system/README.md               # overlay 文件清单、设备路径对照与行为说明
├── images/
│   ├── boot_kbd2.img              # 最终 boot 镜像（修复后的键盘驱动 + 正确 boot 头）
│   └── ubuntu-muyu-rootfs.tar.gz  # Ubuntu 24.04 根文件系统基线（刷机用）
└── tools/                         # 刷机/备份/对时/迁移辅助脚本（含 Windows 端 apt 代理）
```

## 重要产物

| 文件 | 说明 | SHA256 |
| --- | --- | --- |
| `images/boot_kbd2.img` | 2026-12-27 最终内核，已刷入 `/dev/sde39`（`boot_b`） | `fc879058336a1efcd64cdf11435246df5f76707a29aceffb5213897afdca25bd` |
| `images/ubuntu-muyu-rootfs.tar.gz` | Ubuntu 24.04.5 base + 本次适配脚本/桌面的根文件系统（59 MB） | `302a53ed2a13427acc814ce65192537586dda54108d1a4996d733a6dc0f70de0` |

> `boot_kbd2.img` 是 Android boot v4 格式（`ANDROID!` 头 + 内核 Image + DTB + initramfs）。**重新打包时千万不要改动前 4096 字节头里的 `header_size`（offset 20 = 1584）**，详见 `kernel/README.md`。

## 一句话现状

- 原装磁吸悬浮键盘 + 触控板：**已完整工作**（MiAuth 硬件认证通过，状态 `0x23`，键盘/触控板均有事件）。
- 屏幕键盘：**已重做**为 4 行大按键 + `123` 数字符号页 + 退格长按连发 + 中文标点条，任务栏图标点击切换；Maliit 方案实测不可用已放弃。
- 电源：60 秒空闲关屏（不睡眠）、任意输入唤醒、合盖熄屏+锁屏+键盘背光同步熄灭、开盖恢复。
- 账号与安全：普通用户 `ygf`（密码已脱敏，sudo 可用）运行桌面，开机强制密码锁屏，PAM 禁空密码；root 密码同为设备本地设置。
- 软件源：`sudo apt update && sudo apt upgrade` 可用（依赖电脑端 `tools/apt_proxy2.py` 3129 代理），Chrome 官方源已配置，snapd 被 pin -1 屏蔽。
- 未完成/待办：WiFi 自动重连、红外、指纹（RPMB 风险，不碰）、休眠（需 swap + resume 参数）、真实长期稳定性验证。
