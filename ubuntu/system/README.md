# 用户态脚本说明

所有脚本运行环境：Ubuntu 24.04 arm64，**无 systemd**（PID 1 是 initramfs 的 `/bin/sh /init`，随后 chroot 执行 `/sbin/muyu-init`）。
桌面会话用户 `ygf`（uid 1000），运行时目录 `/run/user/1000`，会话总线 `unix:path=/run/user/1000/bus`。root 负责硬件守护。

## 文件对应关系

| 仓库文件 | 设备路径 | 状态 |
| --- | --- | --- |
| `pwrkey-daemon.py` | `/usr/local/bin/pwrkey-daemon.py` | ✅ 最终版（2026-12-28 05:34 同步，root 运行） |
| `touch-kbd.py` | `/usr/local/bin/touch-kbd.py` | ✅ 最终版 v2（2026-12-28 05:40 同步，ygf 运行） |
| `run-kbd` | `/usr/local/bin/run-kbd` | ♻️ 按部署行为重建（socket `user-toggle` + 动态 `DISPLAY`） |
| `muyu-kbd-auto.py` | `/usr/local/sbin/muyu-kbd-auto.py` | ♻️ 由任务栏版 + 迁移补丁重建 |
| `muyu-lock-on-boot.py` | `/usr/local/sbin/muyu-lock-on-boot.py` | ♻️ 由初版 + 迁移补丁重建（ygf 总线 + `no-boot-lock` 开关） |
| `muyu-logind-bridge.py` | `/usr/local/sbin/muyu-logind-bridge.py` | ✅ root 运行的 logind 兼容服务（`TakeDevice` 给 KWin 发 DRM fd） |
| `muyu-power-action.sh` | `/usr/local/sbin/muyu-power-action.sh` | ✅ 关机/重启/睡眠 |
| `desktop/muyu-touch-kbd.desktop` | `/usr/share/applications/muyu-touch-kbd.desktop` | ✅ 任务栏屏幕键盘图标 |
| `udev/99-muyu-uinput.rules` | `/etc/udev/rules.d/` | ✅ `/dev/uinput` 0666 |
| `udev/99-muyu-drm.rules` | `/etc/udev/rules.d/` | ✅ `card0`/`renderD128` → video 组 660 |
| `apt/99proxy` | `/etc/apt/apt.conf.d/` | ✅ 指向电脑代理 172.16.42.3:3129 |
| `apt/99-no-snapd` | `/etc/apt/preferences.d/` | ✅ 屏蔽 snapd |
| `apt/google-chrome.sources` | `/etc/apt/sources.list.d/` | ✅ Chrome 官方 arm64 源 |
| `pam/kde` | `/etc/pam.d/kde` | ✅ 走 common-* |
| `pam/common-auth.NOTES` | `/etc/pam.d/common-auth` | 说明：必须去掉 `pam_unix.so nullok` |

> ⚠️ **未包含在仓库里的设备端最终脚本**（平板离线时无法同步，下次连上请从设备拉回）：
> `/sbin/muyu-init`、`/usr/local/bin/start-desktop`、`/usr/local/sbin/switch-desktop`、`/usr/local/sbin/start-plasma`、`/usr/local/sbin/muyu-plasma-postsetup`、`/etc/muyu/*`、`/home/ygf/.config/plasma-org.kde.plasma.desktop-appletsrc`（任务栏/缩放/收藏配置）。
> 其中 `switch-desktop` / `start-plasma` / `muyu-init` 的迁移改动记录在 `../tools/apply_ygf_migration.py`、`fix_ygf_final.py`、`fix_ygf_bus_display.py`、`fix_bus_once.py`、`fix_drm_ygf.sh` 中。

## 关键行为说明

### pwrkey-daemon.py（root 运行）
- 监听所有 `/dev/input/event*`；60 秒无输入 → 屏幕背光（`/sys/class/backlight/*/brightness`）与键盘背光（`/sys/class/leds/nanosic::kbd_backlight/brightness`）写 0；
- 电源键（`KEY_POWER`）切换熄屏/亮屏；任意键/触摸/鼠标唤醒；
- 霍尔合盖：读 `EV_SW / SW_LID`（code 0，val 1 合盖 / 0 开盖）。合盖时熄屏 + 熄键盘背光 + `runuser -u ygf ... qdbus org.kde.screensaver /ScreenSaver Lock`，期间忽略普通输入；开盖恢复原来的亮度（屏幕默认 500，键盘 50）；
- 日志：`/tmp/pwrkey-lid.log`、`/tmp/pwrkey-lock.log`。

### touch-kbd.py（ygf 运行）
- GTK4 + XWayland 窗口 + uinput（`MUYU-TouchKBD2`）虚拟键盘；同时读真实触摸屏 event 做命中；
- 4 行大按键 + 中文标点条 + `123/ABC` 分页 + `中/英` 切换 + 退格长按连发；
- unix socket `/run/user/1000/touch-kbd.sock` 命令：`status`、`user-toggle`、`user-show`、`user-hide`、`hide`/`show`（由 `run-kbd` 任务栏图标调用 `user-toggle`）；
- 坐标表写入 `/tmp/touch-kbd-buttons.json`，日志 `/tmp/touch-kbd.log`。

### muyu-logind-bridge.py（root 运行）
- 自实现 `org.freedesktop.login1` 的电源/会话方法（无 systemd）；
- `Session.TakeDevice(major, minor)` 打开 `/dev/dri/card0` 等设备并以 UnixFd 返回给 ygf 的 KWin（解决非 root 无法拿 DRM master 的问题），fd 约 1.5 秒后关闭。

## 部署建议

刷完 `images/ubuntu-muyu-rootfs.tar.gz` 后，把上表文件按对应路径放好并 `chmod 755`（脚本）/ `644`（配置），确保：
1. `/sbin/muyu-init` 里以 root 启动 `pwrkey-daemon.py`、`muyu-logind-bridge.py`，并 `runuser -u ygf` 启动桌面；
2. `/usr/local/sbin/start-plasma` 在 plasmashell 启动后拉起 `muyu-kbd-auto.py`、`muyu-lock-on-boot.py`；
3. 桌面会话环境变量：`XDG_RUNTIME_DIR=/run/user/1000`、`DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus`、`HOME=/home/ygf`。
