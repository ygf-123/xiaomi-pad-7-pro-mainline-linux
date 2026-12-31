# 小米平板 7 Pro（`muyu` / SM8635）主线 Linux 7.4 + Ubuntu 24.04（KDE Plasma 5.27）双系统

**简体中文** | [English](README_EN.md)

> 本仓库记录的是 **这台小米平板 7 Pro**（代号 `muyu`，高通骁龙 8s Gen 3 / **SM8635** `cliffs`）当前真实在用的配置：
> **Slot A 保留原厂 HyperOS 4.0.4.0**，**Slot B 运行主线 Linux `7.4.0-rc3` + Ubuntu 24.04.5 LTS (noble) arm64 + KDE Plasma 5.27 Wayland**，两套系统互不干扰，可随时一键切换。
>
> 早期基于 Arch Linux ARM + KDE Plasma 6 的文档与脚本已由 Ubuntu 24.04 方案取代，仅作历史存档保留（见 [docs/README_ARCH_LEGACY.md](docs/README_ARCH_LEGACY.md)）。

---

## 📌 当前设备配置（实机）

| 项目 | 实际值 |
| --- | --- |
| 机型 | 小米平板 7 Pro（`muyu`，SM8635 / Snapdragon 8s Gen 3） |
| 原厂系统（Slot A） | **HyperOS 4.0.4.0（Android 17，内核 6.1.157）**，Magisk 31.1 root，分区未改动，作为兜底系统 |
| Linux 系统（Slot B） | **Ubuntu 24.04.5 LTS (noble) arm64** + **KDE Plasma 5.27 Wayland**（用户 `ygf`，systemd PID 1） |
| Linux 内核 | 主线 **Linux 7.4.0-rc3**（`muyu-slim` 配置，补丁 0001–0045），当前设备 `boot_b` 为 `boot_usbhost_27.img`（`#27`，在 `#21` 基础上加 USB 双角色 + exFAT，见补丁 0045） |
| 启动链 | bootloader → `boot_b`（Android boot v4：内核 + DTB + initramfs）→ initramfs `/init` → 找 `PARTNAME=linux` → `switch_root` → systemd |
| 根文件系统 | `/dev/sda33`，GPT `PARTNAME=linux`，ext4，约 220 GiB |
| 切换方式 | HyperOS 控制中心磁贴「切换Linux」（`com.muyu.ubuntutile`）→ 重启进 Ubuntu；Ubuntu 桌面「切换回 Android」→ 重启回 HyperOS |
| 维护通道 | USB NCM：平板 `172.16.42.1`，SSH 22（root/ygf）；串口 `/dev/ttyGS0`（Windows COM3，115200） |
| 账号（测试机） | `ygf` / root（默认密码不在仓库公开，见设备本地说明；仅限受信任环境，长期使用请改） |

> 当前刷入的 boot 镜像 `boot_usbhost_27.img`（62,336,811 B，SHA256 `33b0e69fec615b887fd7281d01e906ebee7a6e8870b0220ff11b167bfa87171e`）已收录在仓库 `ubuntu/images/`；`boot_stable_21.img`（62,205,952 B，SHA256 `99e0446b1740f84895a9140a858f3061582c125a1e207de79003389fe26e5867`）是无主机模式的上一版，可作回退镜像；`boot_kbd2.img` 是含 0041 键盘修复、不含 0042 的旧版备份。

---

## 📊 驱动 / 硬件适配状态（Ubuntu 24.04 实测）

### ✅ 已完善并实测通过

| 子系统 | 硬件 / 驱动 | 说明 |
| --- | --- | --- |
| SoC / 时钟 / 总线 | SM8635（GCC、RPMh、TLMM、IOMMU、UFS 深度休眠 `spm_lvl=5`） | 三簇被动温控降频、`zstd` ZRAM、单内核继承 Bootloader FDT 内存映射（兼容 8G/12G/16G） |
| 屏幕显示 | 3200×2136 @ 120Hz 双 DSI DSC 1.1，双 KTZ8866 背光 | 自动识别天马/华星面板；240% 缩放 KDE 桌面正常 |
| GPU | Adreno 735（Mesa Freedreno） | KDE Plasma 5.27 Wayland 流畅渲染 |
| 触摸屏 | Novatek NT36532（SPI TDDI） | 补丁 0042 修复触点碎片（点 `8` 不再出两个 `8`）；补丁 0043 支持 s2idle 休眠/唤醒恢复；触摸 IRQ 约 120/s |
| 磁吸键盘 & 触控板 | Nanosic WN8030 + WN8012 | 补丁 0041：多子包解析 + MiAuth 认证状态机 + 主动初始化；全键位、多点触控板、100 级背光、合盖息屏、休眠重连（键盘需带键盘回装复测） |
| 焦点触控笔（P81c） | NT36532 THP + BLE L2CAP ATT | 压感/侧键桥接（`focus_pen_ble.py`，8191 级压感实测正常）、磁吸 Qi 无线反充（修复 `pen_soc=255` 误关）、吸附自动重连（笔的 BLE MAC 为设备本地信息，不在仓库公开）、顶部充电弹窗 + 隐藏托盘电量图标；三个侧键经「笔键设置」可自定义（默认 PageUp / PageDown / Esc，uinput 转发，支持音量/截图/锁屏/鼠标键等） |
| Wi-Fi / 蓝牙 | WCN7850（`ath12k` + `hci_qca`） | Wi-Fi 7 / 蓝牙 5.4；补丁 0044 防止 `qca_suspend` 超时中止整机挂起；睡眠钩子 `muyu-sleep-hooks.sh` 负责睡前解绑 UART、唤醒重绑并恢复蓝牙与笔桥 |
| 音频外放 | 四扬声器 AW88261 + AudioReach | `QUINARY_MI2S_RX`，PipeWire + WirePlumber + UCM2，`muyu-audio-server` |
| 电源管理 | `pwrkey-daemon.py` + `muyu-power-settings.py` | 60 秒无输入关背光（摸屏/按键即亮）；黑屏达 `muyu-power.conf` 的 `auto_suspend_minutes`（默认 5 分钟）自动进真 `s2idle`，睡前按 `lock_on_suspend` 调 KDE 锁屏并等真实 greeter + `LockedHint=yes` + settle 3s 才挂起（用 `setpriv` 调会话总线，避免 `runuser` 新建会话导致 KWin 丢 DRM master 黑屏）；睡眠前后钩子保护蓝牙/笔桥/USB 网络；KDE 菜单睡眠与 `systemctl suspend` 同样走真 `s2idle` |
| 屏幕键盘 | KWin `--inputmethod` + Maliit 2.3.1 | 英文/数字/退格正常，预置 `en`、`zh-hans`；任务栏图标 `run-kbd` 切换；接物理键盘时自动抑制弹出（`muyu-vkbd-guard`） |
| USB-C / 维护通道 | QMP PHY + WCD9395 USBSS | USB NCM 网卡（SSH 生命线）、`ttyGS0` 串口；睡眠唤醒后钩子自动恢复 `usb0`；**主机模式**：插入 U 盘等设备时自动切换为主机并供电（exFAT/FAT32 可挂载），拔掉后插回电脑线自动恢复 USB 网络（补丁 0045 + `CONFIG_USB_DWC3_DUAL_ROLE`）；Dolphin 打开 U 盘需 polkit 规则 `50-muyu-udisks.rules`（§2.31） |
| 桌面体验 | KDE Plasma 5.27 + 自定义 | 中文界面、开始菜单关机/重启/睡眠/睡眠设置/笔键设置、Windows 式托盘（SNI + 拖拽排序/隐藏，`muyu-tray-dnd`）、时间日期在最右、QQ 托盘图标正常（`statusnotifierwatcher`） |
| 双系统切换 | Slot A ↔ Slot B | HyperOS 4.0.4.0 侧 Magisk 31.1 + 「切换Linux」磁贴；Ubuntu 侧 `muyu-reboot-android-gui` / `boot-android` |
| 系统维护 | systemd PID 1 + 自定义服务 | 冷启动 0 failed units；apt 直连阿里云/华为云源、Chrome 官方源、snapd 屏蔽；`muyu-timesync` 恢复时钟 |

### ⚠️ 部分可用 / 待验证

| 项目 | 现状 |
| --- | --- |
| 中文候选词（Maliit 拼音） | 已配置 `zh-hans` 并放大候选栏，实际拼音输入体验尚未充分验证 |
| 内置麦克风 | WCD9395 `AMIC1 + AMIC3` + AudioReach 链路已打通（Arch 侧环回有信号），Ubuntu 侧未实听验收 |
| 后置 50MP / 前置 32MP 摄像头 | 主线内核 CAMSS/OV32D40/S5KJN1 支持已合入（Arch 侧验证过彩色直出），Ubuntu 用户态未安装/未验证 `libcamera` 拍照 |
| 视频硬解 / 编码 | Iris VPU 3.3 VA-API 内核侧已支持（Arch 侧 4K60 硬解验证），Ubuntu 侧未验证 |
| 红外遥控 | 内核/DTS 与 `muyu-ir` 存在，本轮未复测 |
| 平板模式（键盘 360° 反折） | `SW_TABLET_MODE` 已接入 DTS，目前仅记录日志，未做防误触逻辑 |
| 点屏唤醒（LPWG） | 固件 `0x13`/`op_mode=2` 均实测不可用，真睡眠目前靠**电源键**或 RTC 唤醒；关背光假睡眠阶段仍可摸屏即亮 |
| `kscreen-doctor` 稳定性 | 偶发崩溃/需 `QT_QPA_PLATFORM=wayland`，改缩放前先备份配置 |
| 长时间稳定性 | 仅短时/多轮日常验证，未做高负载与频繁休眠压力测试 |

### ⏳ 未适配 / ⛔ 不碰

| 项目 | 状态 |
| --- | --- |
| 侧边指纹（FPC + QTEE `fpcmuy`） | ⛔ **不碰**：需访问 UFS RPMB/KeyMint，存在导致 Slot A HyperOS `/data` 无法解密（`KM_ERROR_INVALID_KEY_BLOB`）及双系统互斥风险；保留 HyperOS 兜底 |
| 线性马达 | ⏳ 未适配 |
| Hibernate（休眠到磁盘） | ⏳ 未启用（仅 `s2idle` 挂起） |

---

## 📁 仓库结构

```text
.
├── README.md                         # 本文件（中文，当前 Ubuntu 24.04 方案）
├── README_EN.md                      # English README
├── LICENSE                           # GPL-2.0
├── kernel/
│   └── patches/                      # 主线 7.4-rc3 补丁 0001–0040 + 0042 触摸屏 + 0043 触摸唤醒 + 0044 hci_qca 挂起
├── ubuntu/                           # ★ 当前实际刷入的 Ubuntu 24.04 方案（主要维护区）
│   ├── docs/
│   │   ├── STATUS.md                 # 修复状况全景（每个问题的根因、验证与当前状态）
│   │   └── HANDOVER.md               # 交接手册：连接/调试/重建/禁忌
│   ├── kernel/
│   │   ├── hid-nanosic-wn8030.c      # 修好的磁吸键盘/触控板驱动（最终版）
│   │   ├── 0041-HID-nanosic-wn8030-fix-multipacket-miauth-init.patch
│   │   └── README.md                 # 0041/0042 说明与 boot 镜像打包要点
│   ├── rootfs/                       # 设备端 rootfs overlay（按真实路径镜像，112 个文件，SHA256SUMS 校验；不含设备本地的 `pen_mac`）
│   │   ├── sbin/muyu-init            # 旧无 systemd 启动入口（systemd 回滚路径）
│   │   ├── etc/systemd/system/       # systemd 服务单元（muyu-*、pwrkey-daemon、focus-pen-ble...）
│   │   ├── home/ygf/.config/         # 关键桌面配置（kdedrc、kwinrulesrc、muyu-power.conf、appletsrc）
│   │   ├── usr/local/bin/            # pwrkey-daemon.py、run-kbd、focus_pen_ble.py、muyu-power-settings.py、muyu-pen-keys.py ...
│   │   ├── usr/local/sbin/           # start-plasma、switch-desktop、muyu-sleep-hooks.sh、muyu-vkbd-guard.py ...
│   │   ├── usr/local/share/muyu/     # tray-dnd QML 补丁（托盘拖拽排序）
│   │   └── SHA256SUMS                # 与设备一致的校验值
│   ├── system/README.md              # overlay 文件清单、设备路径对照与行为说明
│   ├── images/
│   │   ├── boot_usbhost_27.img       # 当前 boot_b 镜像（#27：#21 + USB 主机模式 + exFAT，含 0045）
│   │   ├── boot_stable_21.img        # 上一版 boot 镜像（#21，含 0042/0043/0044，无 USB 主机模式，可回退）
│   │   ├── boot_kbd2.img             # 旧版 boot 镜像（含 0041 键盘修复，不含 0042，作备份）
│   │   └── ubuntu-muyu-rootfs.tar.gz # Ubuntu 24.04.5 base + 适配脚本的根文件系统 tar
│   └── tools/                        # 刷机/备份/迁移脚本；validate_repo.sh 静态自检、make_bootimg.py boot 打包
├── dualboot/                         # A/B 切换工具与 HyperOS 磁贴源码（muyu-linux-tile）
├── rootfs/                           # 历史存档：原 Arch Linux ARM + KDE Plasma 6 定制
├── docs/                             # 历史存档：原 Arch 路线安装/排障文档与截图
└── userspace/                        # 历史存档：侧边指纹 fprintd 等实验代码
```

---

## 🛠️ 快速上手

- **看现状**：先读 [`ubuntu/docs/STATUS.md`](ubuntu/docs/STATUS.md)（截至 2026-12-30，含 §2.1–§2.23 全部修复与当前未完成项）。
- **接手调试**：读 [`ubuntu/docs/HANDOVER.md`](ubuntu/docs/HANDOVER.md)（SSH/串口连接、重启与恢复、内核编译、boot 打包避坑）。
- **用户态文件**：[`ubuntu/system/README.md`](ubuntu/system/README.md)（rootfs overlay 清单与行为说明）。
- **内核驱动**：[`ubuntu/kernel/README.md`](ubuntu/kernel/README.md)（WN8030 键盘修复、0042 触摸屏防抖、boot v4 打包）。
- **历史方案**：[`docs/README_ARCH_LEGACY.md`](docs/README_ARCH_LEGACY.md)（原 Arch Linux ARM + KDE Plasma 6 说明，已停更）。

### 红线（务必遵守）

1. **绝不写 `/dev/sde11`（`boot_a`）、不改 GPT/分区表、不动 Slot A 内容**；Slot B 引导失败时 `fastboot --set-active=b` 可切回。
2. **不碰 RPMB、不做指纹录入/TA 写操作**。
3. 修改 `/sbin/muyu-init`、`/usr/local/sbin/*` 等启动关键路径前先备份（`cp -a x x.bak-时间`），改后 `bash -n` / `python3 -m py_compile` 校验再重启。
4. 测试机 SSH 默认口令较弱（不在仓库公开），请自行改用强密码；仅限受信任 USB NCM / 家庭内网使用。

---

## 🙏 致谢

- **[map220v](https://github.com/map220v)** — `hid-nanosic-wn8030` 磁吸键盘驱动与 `sheng_devauth` QTEE 认证方案。
- **[radxa-pkg/qcom-va-driver](https://github.com/radxa-pkg/qcom-va-driver)** — 高通 Iris VPU 用户态 VA-API 零拷贝驱动与内核 HFI/V4L2 补丁参考。
- **[UniXNU/UniXNU-sheng](https://github.com/UniXNU/UniXNU-sheng)** & **[ianchb/sm8550-mainline](https://github.com/ianchb/sm8550-mainline)** — Nanosic WN8030 背光协议（`0x23`）与 Consumer Control 多媒体键参考。
- **[sonicepro/Linux-xiaomi-sheng](https://github.com/sonicepro/Linux-xiaomi-sheng)** — 小米平板 6S Pro Linux 打包与 `devauth` 集成参考。
- **yym108** — 睡眠守护钩子与 `focus_pen_ble.py` 原生 L2CAP ATT 参考实现。
- **Junjie Cao** — 上游 `panel-novatek-nt36532.c` 面板驱动框架参考。
- **高通与 Linux 主线社区** — SM8635/SM8650 底层驱动、`qcomtee`、`ath12k`、Freedreno/Mesa 及 AudioReach。
- **Ubuntu & KDE** — ARM64 桌面生态。

---

## 📜 开源协议

- 根目录 [`LICENSE`](LICENSE) 为 **GNU General Public License v2.0**。
- 内核驱动补丁遵循原文件协议（驱动 GPL-2.0-only，DTS BSD-3-Clause，dt-bindings GPL-2.0-only OR BSD-2-Clause）。
- 用户态脚本、工具与 QML 补丁除非另有说明，均遵循 **GPL-2.0-or-later**。
