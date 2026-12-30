# Ubuntu 24.04 + KDE Plasma 5.27（Slot B）适配与修复记录

本目录是这台 **小米平板 7 Pro** 当前实际刷入并使用的系统方案：**Slot B 为 Ubuntu 24.04.5 LTS (noble) arm64 + KDE Plasma 5.27 Wayland**，**Slot A 保留原厂 HyperOS 4.0.4.0（Android 17）**，双系统无损切换。2026-12-26 起刷机、调通外设/电源/桌面，并持续维护到 2026-12-30。

- 当前设备配置与驱动完善状态总表见仓库根目录 [`README.md`](../README.md)。
- 原 Arch Linux ARM + KDE Plasma 6 方案已停更，文档归档在 [`../docs/README_ARCH_LEGACY.md`](../docs/README_ARCH_LEGACY.md)。
- 阅读顺序建议：
  1. [`docs/STATUS.md`](docs/STATUS.md) — 截至 2026-12-30 的修复状况全景（§2.1–§2.23：每个问题的根因、修复与验证方法）；
  2. [`docs/HANDOVER.md`](docs/HANDOVER.md) — 换人/AI 接手时的操作手册（连接、重启、编译、避坑）；
  3. [`kernel/README.md`](kernel/README.md) — 键盘驱动 0041、触摸屏 0042、boot 镜像打包要点；
  4. [`system/README.md`](system/README.md) — rootfs overlay 文件清单、systemd 单元与行为说明（实体在 [`rootfs/`](rootfs/)）。

## 目录

```text
ubuntu/
├── docs/
│   ├── STATUS.md                  # 修复状况全景（已解决/未解决/验证命令）
│   └── HANDOVER.md                # 交接手册：连接/调试/重建/禁忌
├── kernel/
│   ├── hid-nanosic-wn8030.c       # 修好的原装磁吸键盘/触控板驱动源码
│   ├── 0041-HID-nanosic-wn8030-fix-multipacket-miauth-init.patch
│   └── README.md                  # 0041/0042 说明与 boot 镜像打包要点
├── rootfs/                        # 设备端 rootfs overlay（按真实路径镜像，112 个文件；设备本地 `pen_mac` 不入库）
│   ├── sbin/muyu-init             # 旧无 systemd 启动入口（systemd 回滚路径）
│   ├── etc/systemd/system/        # systemd 服务单元（muyu-* / pwrkey-daemon / focus-pen-ble ...）
│   ├── home/ygf/.config/          # 关键桌面配置（kdedrc/kwinrulesrc/muyu-power.conf/muyu-pen-keys.conf/appletsrc）
│   ├── usr/local/bin/             # pwrkey-daemon.py、focus_pen_ble.py、muyu-power-settings.py、muyu-pen-keys.py ...
│   ├── usr/local/sbin/            # start-plasma、switch-desktop、muyu-sleep-hooks.sh ...
│   ├── usr/local/share/muyu/      # tray-dnd QML（托盘拖拽排序/隐藏）
│   └── SHA256SUMS                 # 112 项校验值（与设备一致）
├── system/README.md               # overlay 文件清单、设备路径对照与行为说明
├── images/
│   ├── boot_stable_21.img         # 当前 boot_b 镜像（#21，含 0042/0043/0044）
│   ├── boot_kbd2.img              # 旧版 boot 镜像（含 0041 键盘修复，不含 0042，作备份）
│   └── ubuntu-muyu-rootfs.tar.gz  # Ubuntu 24.04.5 根文件系统基线（12-28 导出，刷机用）
└── tools/                         # 刷机/备份/对时/迁移辅助脚本
```

## 重要产物

| 文件 | 说明 | SHA256 |
| --- | --- | --- |
| `images/boot_stable_21.img`（设备端 `/root/kernel-build/` 同款） | 当前 `boot_b` 内核 `7.4.0-muyu-slim #21`（含 0042/0043/0044，62,205,952 B） | `99e0446b1740f84895a9140a858f3061582c125a1e207de79003389fe26e5867` |
| `boot_touchfix.img`（设备端 `/root/kernel-build/`，回滚备份） | 内核 `#5`（含 0042，不含 0043/0044，62,140,416 B） | `9d19072779ac54d2351272df6214fcf6b9be19e2bbdf2518fc25c1a34ad96e68` |
| `images/boot_kbd2.img` | 12-27 内核（含 0041 键盘修复，不含 0042，62,140,416 B） | `fc879058336a1efcd64cdf11435246df5f76707a29aceffb5213897afdca25bd` |
| `../kernel/patches/0042-*.patch` | 触摸屏防抖（空白帧保持触点） | `b7795ebce52eeea213d3aaf1c59fcfe2ffb68dda3d07a5e94319e99f64e0b384` |
| `../kernel/patches/0043-*.patch` | 触摸屏 s2idle 挂起/唤醒（`device_init_wakeup`、LPWG/深睡命令、`enable_irq_wake`、重下固件） | — |
| `../kernel/patches/0044-*.patch` | `hci_qca` 挂起超时不中止整机 s2idle | — |
| `images/ubuntu-muyu-rootfs.tar.gz` | Ubuntu 24.04.5 base + 适配脚本/桌面（58 MB，12-28 版本；最新 overlay 见 `rootfs/`）。**已脱敏**：`etc/shadow` 口令哈希置为锁定（`!`），刷机后请 `chroot ... passwd root` 或首次启动后设置密码 | `1fa52f57b72cb034eba2e3a9ee2dff477460b5a61ac1b8ca886e26963e75a853` |

> boot 镜像是 Android boot v4 格式（`ANDROID!` 头 + 内核 Image + DTB + initramfs）。**重新打包时不要改动前 4096 字节头里的 `header_size`（offset 20 = 1584）**，详见 `kernel/README.md`。

## 一句话现状（截至 2026-12-30）

- **系统**：Ubuntu 24.04.5 LTS (noble) arm64 + KDE Plasma 5.27 Wayland，systemd PID 1（冷启动 0 failed units），用户 `ygf`；Slot A 为 HyperOS 4.0.4.0（Android 17，Magisk 31.1），分区未动。
- **内核**：主线 Linux 7.4.0-rc3（`muyu-slim`，补丁 0001–0044；`boot_b` 当前为 `boot_stable_21.img` `#21`）。
- **已完善**：显示（3200×2136 120Hz 双 DSI DSC + 双 KTZ8866）、GPU Freedreno、触摸屏 NT36532（0042 防重复触点 + 0043 挂起恢复）、磁吸键盘/触控板 WN8030（0041 多子包 + MiAuth，待带键盘复测）、焦点笔 P81c（BLE 压感/侧键桥 + 磁吸 Qi 反充 + 自动重连 + 弹窗/托盘电量）、Wi-Fi/蓝牙 WCN7850（0044 + 睡眠钩子）、四扬声器 AudioReach、分级电源管理（60s 熄屏摸屏即亮 → 5 分钟自动真 `s2idle` + 睡前锁屏，`setpriv` 修复 DRM master 丢失黑屏）、KWin + Maliit 屏幕键盘、Windows 式托盘（拖拽排序/隐藏 + QQ 图标）、USB NCM SSH 维护通道。
- **部分/待验证**：中文拼音候选、麦克风实听、摄像头与视频硬解（Ubuntu 用户态未验证）、红外、键盘 360° 反折平板模式、点屏 LPWG 唤醒（真睡眠靠电源键/RTC）、长时间稳定性。
- **未做/红线**：线性马达未适配；hibernate 未启用；侧边指纹 ⛔ 不碰（RPMB/KeyMint 风险，保留 HyperOS 兜底）。
- **文档**：`docs/STATUS.md` 已更新到 §2.23（含 12-30 的 systemd 迁移、分级睡眠、睡眠锁屏竞态与 DRM master 根因修复）。
