# Ubuntu 24.04 + KDE Plasma 5.27（Slot B）适配与修复记录

本目录是在原仓库（主线 Linux 7.4 + Arch Linux ARM/KDE 6 方案）基础上，**把 Slot B 的 Linux 换成了 Ubuntu 24.04 (noble) arm64 + KDE Plasma 5.27 Wayland**，并在 2026-12-26 ~ 12-28 两天里实际刷机、调通外设/电源/桌面后沉淀下来的产物。

- 原项目说明见仓库根目录 [`README.md`](../README.md)（Arch 路线，仍是内核/DTS/补丁的主要来源）。
- 本目录聚焦：**这次实际刷入的镜像、修好的驱动、最终用户态脚本、当前修复状况和交接说明**。
- 阅读顺序建议：
  1. [`docs/STATUS.md`](docs/STATUS.md) — 目前修到什么程度、每个问题的根因与验证方法；
  2. [`docs/HANDOVER.md`](docs/HANDOVER.md) — 换一个 AI / 换一个人接手时的操作手册（连接、重启、编译、避坑）；
  3. [`kernel/README.md`](kernel/README.md) — 键盘驱动修复内容与内核镜像打包要点；
  4. [`system/README.md`](system/README.md) — 用户态文件清单、设备路径映射与行为说明（实体在 [`rootfs/`](rootfs/)）；
  5. [`docs/REFERENCES.md`](docs/REFERENCES.md) — 参考 `code002-2`（sheng/SM8550）仓库后吸收了哪些工程做法、哪些不能照搬。

## 目录

```text
ubuntu/
├── docs/
│   ├── STATUS.md                  # 当前修复状况全景（含已解决/未解决/验证命令）
│   ├── HANDOVER.md                # 交接手册：连接/调试/重建/禁忌
│   └── REFERENCES.md              # 参考 code002-2/sheng 仓库的调研与吸收记录
├── kernel/
│   ├── hid-nanosic-wn8030.c       # 修好的原装磁吸键盘/触控板驱动源码（最终版）
│   ├── 0041-HID-nanosic-wn8030-fix-multipacket-miauth-init.patch
│   └── README.md                  # 另含 0042 触摸屏补丁说明（补丁正本在仓库根 kernel/patches/）
├── rootfs/                        # 设备端 rootfs overlay（2026-12-28 实机拉取，按真实路径镜像，59 个文件）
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
└── tools/                         # 刷机/备份/对时/迁移/打包/自检脚本（make_bootimg.py、validate_repo.sh、validate.yml.example）
```

## 重要产物

| 文件 | 说明 | SHA256 |
| --- | --- | --- |
| `images/boot_touchfix.img`（未入库，设备端 `/root/kernel-build/`） | 2026-12-28 最终内核 `7.4.0-muyu-slim #5`（含 0042 触摸屏防抖补丁），已刷入 `/dev/sde39`（`boot_b`），大小 62,140,416 B | `9d19072779ac54d2351272df6214fcf6b9be19e2bbdf2518fc25c1a34ad96e68` |
| `images/boot_kbd2.img` | 2026-12-27 内核（含 0041 键盘修复，不含 0042），现作回退备份 | `fc879058336a1efcd64cdf11435246df5f76707a29aceffb5213897afdca25bd` |
| `../kernel/patches/0042-Input-novatek-nt36532-spi-hold-contacts-across-brief-blank-frames.patch` | 触摸屏驱动补丁：单次按压被拆成多次触点（屏幕键盘“点 8 出两个 8”） | `b7795ebce52eeea213d3aaf1c59fcfe2ffb68dda3d07a5e94319e99f64e0b384` |
| `images/ubuntu-muyu-rootfs.tar.gz` | Ubuntu 24.04.5 base + 本次适配脚本/桌面的根文件系统（59 MB） | `302a53ed2a13427acc814ce65192537586dda54108d1a4996d733a6dc0f70de0` |

> `boot_kbd2.img` 是 Android boot v4 格式（`ANDROID!` 头 + 内核 Image + DTB + initramfs）。**重新打包时千万不要改动前 4096 字节头里的 `header_size`（offset 20 = 1584）**，详见 `kernel/README.md`。

## 一句话现状

- 原装磁吸悬浮键盘 + 触控板：**内核修复已完成**（0041 补丁，MiAuth 硬件认证通过，状态 `0x23`，键盘/触控板均有事件）；本轮未带键盘，回装后需再复测。
- 屏幕键盘：**已改用 KWin Wayland 原生 `--inputmethod` 拉起的 Maliit**（`maliit-keyboard`，已配置 `en + zh-hans` 拼音），任务栏键盘图标 `run-kbd` 通过 KWin `VirtualKeyboard` D-Bus 切换显隐；自研 `touch-kbd.py` 已停用（文件仅作历史保留在 `rootfs/`）。
- 触摸屏重复输入：**已修复**（内核补丁 0042）。根因是 NT36532 驱动把一次真实按压上报成 2~3 段“按下→16 ms 松开→8 ms 再按”，Maliit 每按一次提交一个字符，于是“点 8 出两个 8”。补丁在驱动里连续空白帧内保持上一个触点，当前镜像为 `boot_touchfix.img`（已刷入、重启后 `uname -a` 为 `#5 ... Dec 28 06:12:07 CST 2026`）。
- WiFi：**驱动正常**（`ath12k/wcn7850`）。NetworkManager 已保存 `<家庭WiFi>`（autoconnect=yes）并实测拿到 IP；之前“密码 <WiFi密码> 连不上”是屏幕键盘重复输入把密码打成了 16 个 8，不是网卡问题。
- 息屏/唤醒：空闲 60 秒或电源键熄屏（`pwrkey-daemon.py`，背光写 0，**不进入 suspend/休眠**）；DPMS 关闭期间触摸屏无上报，现由 `pwrkey-daemon` 检测到面板被关后把触摸/按键都当作唤醒源，点屏或按电源键均可亮屏。
- 账号与安全：普通用户 `ygf`（密码已脱敏，sudo 可用）运行桌面，开机强制密码锁屏，PAM 禁空密码；root 密码同为设备本地设置。
- 软件源：`sudo apt update && sudo apt upgrade` 可用（依赖电脑端 `tools/apt_proxy2.py` 3129 代理），Chrome 官方源已配置，snapd 被 pin -1 屏蔽；2026-12-29 参考 code002-2 的 `15-nosnap.sh` 把仓库里的 `/etc/apt/preferences.d/no-snapd` 改成了更稳的 `Pin: version *`（已计入 `SHA256SUMS`，平板端文件待下次进入 Ubuntu 时覆盖同步）。
- 双系统切换：HyperOS 侧用 Magisk 31.1 root（`/data/adb/switch-slot`），控制中心磁贴包名 `com.muyu.ubuntutile` 显示名已改为「切换Linux」（见 `dualboot/muyu-linux-tile/AndroidManifest.xml`）；旧 KernelSU Next app 已卸载。
- 未完成/待办：原装键盘回装复测、手写笔、WiFi 重启自动重连验证、红外、指纹（RPMB 风险，不碰）、休眠（需 swap + resume 参数）、长期稳定性验证。
