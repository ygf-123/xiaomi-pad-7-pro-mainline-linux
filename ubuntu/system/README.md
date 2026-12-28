# 用户态文件（Rootfs Overlay）说明

所有脚本运行环境：Ubuntu 24.04 arm64，**无 systemd**（PID 1 是 initramfs 的 `/bin/sh /init`，随后 chroot 执行 `/sbin/muyu-init`）。
桌面会话用户 `ygf`（uid 1000），运行时目录 `/run/user/1000`，会话总线 `unix:path=/run/user/1000/bus`。root 负责硬件守护。

**2026-12-28 已从平板实机拉取最终版本（当晚二次比对并刷新 14 个文件、补入 6 个文件）**，按设备真实路径镜像在 [`../rootfs/`](../rootfs/)：

```
rootfs/
├── SHA256SUMS                      # 59 个文件的校验值（与设备一致，自身除外）
├── sbin/muyu-init                  # 启动总入口
├── usr/local/bin/                  # 17 个：pwrkey-daemon.py、run-kbd、start-desktop、touch-kbd.py(已停用存档)、
│                                   #       run-phosh/weston-run、辅助工具（细节见下表）
├── usr/local/sbin/                 # 16 个：switch-desktop、start-plasma、muyu-plasma-postsetup、
│                                   #       muyu-kde-power-service.py、muyu-wifi-watchdog.py、logind 桥、
│                                   #       电源动作、音频/蓝牙、键盘认证、poweroff/reboot 等
├── usr/local/share/muyu-audio/     # ALSA 拓扑片段
├── usr/share/applications/         # 9 个 muyu-*.desktop（含 phosh/weston 备用桌面入口）
└── etc/                            # udev / apt / pam / NetworkManager / dbus / udhcpc / muyu 配置
```

## 安装方法

对已有 Ubuntu 根文件系统（`images/ubuntu-muyu-rootfs.tar.gz` 解包后或运行中的系统）：

```bash
cp -a ubuntu/rootfs/. /            # 保留权限位；覆盖 /sbin/muyu-init 等
# 需要时重算校验： cd / && sha256sum -c /path/to/rootfs/SHA256SUMS
```

> `rootfs/` 里的文件权限位就是设备上的真实权限（脚本 755，配置 644）。`xiaomi_devauth` 是 aarch64 ELF，运行时还需要固件 `/lib/firmware/devauth.mbn`（来自原厂固件备份，不在本仓库）。

## 全部文件对照表

| 设备路径 | 作用 |
| --- | --- |
| `/sbin/muyu-init` | 启动总入口：挂载、设备权限、清理运行时、root 硬件守护（电源/键盘认证/音频/蓝牙）、`runuser -u ygf` 启动桌面 |
| **usr/local/bin** | |
| `pwrkey-daemon.py` | 60s 空闲熄屏、合盖锁屏（`SW_LID`）、键盘背光 `nanosic::kbd_backlight` 联动、电源键切换；识别外部 DPMS 关屏并允许触摸/按键唤醒；不触发 suspend |
| `touch-kbd.py` | 旧自研 uinput 屏幕键盘 v2（**已停用**，仅作存档；现用 KWin + Maliit） |
| `run-kbd` | 任务栏「屏幕键盘」图标入口：通过 KWin `org.kde.KWin /VirtualKeyboard` D-Bus（`visible` / `active` / `forceActivate`）切换 Maliit 屏幕键盘显隐 |
| `start-desktop` | `runuser -u ygf -- /usr/local/sbin/switch-desktop "$DESKTOP"` |
| `muyu-net` | WiFi/NM/dhcp/resolv 初始化与时间同步入口 |
| `wifi-connect` | 命令行连接 WiFi（`wifi-connect <SSID> <密码>`） |
| `muyu-timesync` | 时间同步（RTC 回退/网络校时） |
| `muyu-ir` | 红外发射控制（consumer IR） |
| `muyu-pen-charger-lite.py` | 手写笔充电管理 |
| `muyu-reboot-android-gui` `boot-android` | 切回 Slot A 重启进入 HyperOS（逆操作在 HyperOS 侧用「切换Linux」磁贴 / `/data/adb/switch-slot`） |
| `run-phosh` `weston-run` | 备用 Phosh / Weston 西文桌面入口（当前默认 KDE） |
| `run-browser` `run-edit` `run-files` | 桌面启动器包装（Chrome / 编辑器 / 文件管理器） |
| `xiaomi_devauth` | MiAuth 离线 token 计算（aarch64 ELF，经 `/dev/nanosic_auth` 对接内核；需 `/lib/firmware/devauth.mbn`） |
| **usr/local/sbin** | |
| `switch-desktop` | 启动 KDE 会话前准备（ygf 环境、单会话总线、清理残留 socket、选 Xwayland 显示号） |
| `start-plasma` | 拉起 `kwin_wayland --inputmethod /usr/bin/maliit-keyboard`（屏幕键盘）、plasmashell、kded5、muyu-kde-power-service、muyu-lock-on-boot；不再启动 fcitx5/旧自研键盘 |
| `muyu-plasma-postsetup` | 240% 缩放、主题、任务栏等 Plasma 配置下发 |
| `muyu-logind-bridge.py` | root 运行的 `org.freedesktop.login1` 兼容桥：电源方法 + `Session.TakeDevice` 把 DRM/输入 fd 交给 KWin |
| `muyu-kbd-auto.py` | 旧自研键盘保活（**已停用**，仅作存档） |
| `muyu-kde-power-service.py` | 实现 `org.kde.Shutdown`（logoutAndShutdown/Reboot），转发给 logind 桥，修开始菜单关机/重启无效 |
| `muyu-wifi-watchdog.py` | wpa_supplicant + busybox udhcpc 的 WiFi 兜底守护（当前由 NetworkManager 管理，脚本未运行，备用） |
| `muyu-lock-on-boot.py` | 开机后等待 KDE screensaver 就绪并 `Lock()`（`/etc/muyu/no-boot-lock` 可临时禁用） |
| `muyu-kbd-auth` | 看门狗：等 `/dev/nanosic_auth` + `/dev/tee0` 后重启 `xiaomi_devauth` |
| `muyu-power-action.sh` | 开始菜单 关机/重启/睡眠 动作实现 |
| `muyu-audio-server` `setup-audio` | Audioreach/Q6APM 音频服务与 ALSA 配置 |
| `muyu-bt-start` `muyu-bt-resume.py` | 蓝牙固件加载与恢复 |
| `poweroff` `reboot` | sysrq 安全落盘 + busybox 强关机/重启，并记录 `/var/lib/muyu-time` |
| **usr/share** | |
| `applications/muyu-{touch-kbd,shutdown,reboot,suspend,terminal,keyboard,android,phosh,weston}.desktop` | 任务栏/开始菜单/桌面启动器（phosh/weston 为备用桌面） |
| `muyu-audio/50-muyu-q6apm.conf` | ALSA 拓扑引用片段 |
| **etc** | |
| `udev/rules.d/99-muyu-uinput.rules` | `/dev/uinput` 0666 |
| `udev/rules.d/99-muyu-drm.rules` | `card0`/`renderD128` → video 组 660 |
| `udev/rules.d/81-muyu-ssc-sensors.rules` | 传感器 SSC 代理与加速度计安装矩阵 |
| `apt/apt.conf.d/99proxy` | 指向电脑代理 `172.16.42.3:3129`（HTTPS CONNECT） |
| `apt/detect-proxy.sh` `apt/sources.list.d/google-chrome.sources` | 代理探测 / Chrome 官方 arm64 源 |
| `apt/preferences.d/no-snapd` | 屏蔽 snapd（优先级 -1） |
| `pam.d/kde` | 走 `common-*`（`common-auth` 必须去掉 `pam_unix.so nullok` 才禁止空密码） |
| `NetworkManager/conf.d/90-muyu-wifi.conf` `99-muyu-unmanaged.conf` | NM DNS 策略 + 忽略 `usb0`/`dummy0` |
| `dbus-1/system.d/muyu-logind-bridge.conf` | 允许 root 桥 own `org.freedesktop.login1` |
| `udhcpc/default.script` | busybox dhcp 客户端脚本 |
| `muyu/default-desktop` `muyu/phoc.ini` `muyu/wireplumber-alsa-only.conf` | 默认桌面选择（`kde`）、Phosh 配置、WirePlumber 纯 ALSA 配置 |

## 未纳入 overlay 的设备端配置

- **用户桌面配置**（任务栏厚度 42、240% 缩放、收藏菜单、桌面图标）：位于 `/home/ygf/.config/plasma-org.kde.plasma.desktop-appletsrc`、`/home/ygf/.config/kcminputrc` 等，随 `images/ubuntu-muyu-rootfs.tar.gz` 一起提供，未单独拆出。
- **WiFi 凭据**：`/etc/wpa_supplicant.conf`、`/etc/NetworkManager/system-connections/*.nmconnection` 含明文 PSK，**故意不放进仓库**。
- **固件**：`/lib/firmware/devauth.mbn` 等来自原厂分区备份，不入库。
- `/etc/pam.d/common-auth`：请在 Ubuntu 默认文件上手工删除 `nullok`，不要直接用 overlay 覆盖整份 PAM 配置。

## 关键行为说明

### pwrkey-daemon.py（root 运行）
- 监听所有 `/dev/input/event*`；60 秒无输入 → 屏幕背光（`/sys/class/backlight/*/brightness`）与键盘背光（`/sys/class/leds/nanosic::kbd_backlight/brightness`）写 0；
- 电源键（`KEY_POWER`）切换熄屏/亮屏；任意键/触摸/鼠标唤醒；若面板由 KWin DPMS 等外部组件关闭，守护进程也会识别为“已熄屏”并在触摸/按键时回写背光；
- 从不触发系统 suspend/hibernate（所谓“睡眠/息屏”在本机就是关背光）；
- 霍尔合盖：读 `EV_SW / SW_LID`（code 0，val 1 合盖 / 0 开盖）。合盖时熄屏 + 熄键盘背光 + `runuser -u ygf ... qdbus org.kde.screensaver /ScreenSaver Lock`，期间忽略普通输入；开盖恢复原来的亮度（屏幕默认 500，键盘 50）；
- 日志：`/tmp/pwrkey-lid.log`、`/tmp/pwrkey-lock.log`。

### 屏幕键盘：KWin + Maliit（当前方案）
- `start-plasma` 用 `kwin_wayland --inputmethod /usr/bin/maliit-keyboard` 把 Maliit（`maliit-keyboard 2.3.1`）作为 Wayland 系统输入法，预置 `en`、`zh-hans`（拼音）；
- 任务栏图标 → `run-kbd`，经 KWin `VirtualKeyboard` D-Bus 切换显隐；日志并入 `/tmp/plasma.log`；
- 点按重复字符（如 `8`→`88`）是触摸屏驱动触点碎片，由内核补丁 0042 修复（见 `../docs/STATUS.md` §2.9）。
- 旧 `touch-kbd.py`（uinput `MUYU-TouchKBD2`，socket `/run/user/1000/touch-kbd.sock`）已停用，仅作历史存档保留。

### muyu-logind-bridge.py（root 运行）
- 自实现 `org.freedesktop.login1` 的电源/会话方法（无 systemd）；
- `Session.TakeDevice(major, minor)` 打开 `/dev/dri/card0` 等设备并以 UnixFd 返回给 ygf 的 KWin（解决非 root 无法拿 DRM master 的问题），fd 约 1.5 秒后关闭。

## 安装后检查

1. `/sbin/muyu-init` 以 root 启动 `pwrkey-daemon.py`、`muyu-logind-bridge.py`、`muyu-kbd-auth`，并 `runuser -u ygf` 启动桌面；
2. `/usr/local/sbin/start-plasma` 拉起 `kwin_wayland --inputmethod /usr/bin/maliit-keyboard`、`plasmashell`、`kded5`、`muyu-kde-power-service.py`，随后 `muyu-lock-on-boot.py`；
3. `getent passwd ygf` 存在且属于 `sudo,input,audio,video,render` 组，密码与 root 相同；
4. 桌面会话环境：`XDG_RUNTIME_DIR=/run/user/1000`、`DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus`、`HOME=/home/ygf`。
