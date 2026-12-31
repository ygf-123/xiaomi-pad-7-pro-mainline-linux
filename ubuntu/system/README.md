# 用户态文件（Rootfs Overlay）说明

运行环境：**Ubuntu 24.04.5 LTS (noble) arm64 + KDE Plasma 5.27 Wayland**，**systemd PID 1**（2026-12-30 起；旧无 systemd 启动脚本 `/sbin/muyu-init` 保留作回滚）。桌面会话用户 `ygf`（uid 1000，运行时目录 `/run/user/1000`，会话总线 `unix:path=/run/user/1000/bus`），root 负责硬件守护（由 systemd 单元管理）。

**2026-12-31 已与设备实机逐文件比对并同步**，按设备真实路径镜像在 [`../rootfs/`](../rootfs/)，共 **146 个文件**（`SHA256SUMS` 校验通过，自身除外；设备本地 `/etc/muyu/pen_mac` 与面容解锁录入数据 `/var/lib/muyu-face/` 不入库）。

```
rootfs/
├── SHA256SUMS                      # 146 项校验值（与设备一致）
├── sbin/muyu-init                  # 旧无 systemd 启动入口（仅回滚用）
├── etc/systemd/system/             # 17 个 muyu-* 单元 + systemd-suspend.service.d/90-muyu-hooks.conf
├── etc/systemd/logind.conf.d/99-muyu.conf
├── etc/tmpfiles.d/muyu.conf
├── etc/pam.d/{kde,runuser} + etc/security/pam_env_muyu.conf
├── etc/udev/rules.d/               # drm / uinput / ssc-sensors / xiaomi-focus-pen
├── etc/NetworkManager/conf.d/      # WiFi DNS 与 usb0 忽略规则
├── etc/apt/                        # 源配置（no-snapd、Chrome 源、代理探测）
├── etc/{dbus-1,udhcpc,muyu}/       # logind 桥授权、udhcpc 脚本、默认桌面/笔 MAC 等
├── etc/{hostname,udhcpd.conf}
├── home/ygf/.config/               # kdedrc / kwinrulesrc / muyu-power.conf / muyu-pen-keys.conf / plasma appletsrc
├── usr/local/bin/                  # 29 个：电源、焦点笔、笔键映射、屏幕键盘、启动器、MiAuth token、键盘看门狗、面容解锁设置等
├── usr/local/lib/muyu-face/        # 2 个：面容解锁核心库 core.py + 自动确认 confirm.py
├── usr/local/sbin/                 # 28 个：桌面会话、睡眠钩子、托盘补丁、systemd 辅助脚本、面容解锁 CLI/PAM 钩子等
├── usr/local/share/muyu-audio/     # ALSA 拓扑片段
├── usr/local/share/muyu/tray-dnd/  # 托盘拖拽排序 QML 补丁（7 个文件）
└── usr/share/applications/         # 13 个 muyu-*.desktop
```

## 安装方法

对已有 Ubuntu 根文件系统（`images/ubuntu-muyu-rootfs.tar.gz` 解包后或运行中的系统）：

```bash
cp -a ubuntu/rootfs/. /            # 保留权限位；覆盖 /sbin/muyu-init 等
systemctl daemon-reload            # 设备上执行，重载单元
# 需要时重算校验： cd / && sha256sum -c /path/to/rootfs/SHA256SUMS
```

> `rootfs/` 里的文件权限位就是设备上的真实权限（脚本 755，配置 644）。`xiaomi_devauth` 是 aarch64 ELF，运行时还需要固件 `/lib/firmware/devauth.mbn`（来自原厂固件备份，不在本仓库）。

## 全部文件对照表

### systemd 单元（`etc/systemd/system/`）

| 单元 | 作用 |
| --- | --- |
| `muyu-early-setup.service` | 开机早期权限/shadow 组/uevent replay（替代旧 `muyu-init` 前段） |
| `muyu-timesync.service` | 开机恢复时间戳并用 HTTP Date 校准（RTC 不可写） |
| `muyu-net.service` + `muyu-udhcpd.service` | WiFi/NM/dhcp 初始化；`usb0` 172.16.42.1/24 及 DHCP 租约（SSH 生命线） |
| `pwrkey-daemon.service` | 电源/熄屏/合盖/自动睡眠/睡前锁屏守护（见下） |
| `setup-audio.service` + `muyu-audio-server.service` | ALSA 拓扑与 AudioReach/PipeWire 音频栈 |
| `muyu-pen-charger-lite.service` | 焦点笔磁吸 Qi 反充管理 |
| `focus-pen-ble.service` | 焦点笔 BLE L2CAP ATT 压感/侧键桥接 |
| `muyu-pen-auto-connect.service` | 吸附自动重连/扫描焦点笔（`pen_hall3` 边沿） |
| `muyu-pen-keys.service` | 焦点笔三个侧键 → 可配置键盘/鼠标动作（uinput 虚拟键盘/鼠标，读 `~/.config/muyu-pen-keys.conf`） |
| `muyu-kbd-auth.service` | MiAuth 守护：等 `/dev/nanosic_auth` + `/dev/tee0` 后重启 `xiaomi_devauth` |
| `muyu-kbd-watchdog.service` | 磁吸键盘挂死看门狗：WN8030 固件挂死（吸上键盘不出 HID）时自动 unbind/bind i2c 驱动重建芯片（复位 + 重载固件），并重启 `muyu-kbd-auth` 换绑新设备节点（见 `STATUS.md` §2.27） |
| `muyu-ir-spi.service` | 红外 SPI 准备（未验证） |
| `muyu-hermes-autostart.service` | Hermes Agent 网关自启保活 |
| `muyu-vkbd-guard.service` | 物理键盘存在时抑制 Maliit 自动弹出（`User=ygf`，`Restart=always`） |
| `muyu-desktop.service` | 启动桌面会话（`start-desktop` → `switch-desktop` → `start-plasma`） |
| `muyu-resume.service` | `Type=oneshot`，唤醒后同步执行 `muyu-sleep-hooks.sh post` |
| `systemd-suspend.service.d/90-muyu-hooks.conf` | 挂起前 `ExecStartPre=muyu-sleep-hooks.sh pre`，挂起后 `ExecStartPost=systemctl --no-block start muyu-resume.service` |
| `logind.conf.d/99-muyu.conf` | Power/Suspend/Hibernate/Lid 键全 `ignore`，交给 `pwrkey-daemon` |

### `usr/local/bin`

| 文件 | 作用 |
| --- | --- |
| `pwrkey-daemon.py` | 60s 空闲熄屏（只写背光，摸屏/按键即亮）；电源键切换；合盖锁屏；键盘背光联动；黑屏达 `muyu-power.conf` 的 `auto_suspend_minutes` 后自动 `systemctl suspend` 进真 `s2idle`，`lock_on_suspend=true` 时先调 KDE 锁屏并等真实 greeter + `LockedHint=yes` + settle 3s 才挂起；用 `setpriv` 调会话总线（避免 `runuser` 新建 logind 会话导致 KWin 丢 DRM master 黑屏）；写 `/run/muyu-fake-sleep-bl` 供唤醒恢复背光 |
| `muyu-power-settings.py` | 应用菜单「睡眠设置」：熄屏后自动睡眠分钟数 + 睡前自动锁屏开关，读写 `~/.config/muyu-power.conf` |
| `muyu-face-setup` | 应用菜单「面容解锁」：GTK3 暗色界面，前置摄像头实时灰度预览 + 人脸框，录入人脸（写 `/var/lib/muyu-face/samples/` 并训练 `model.yml`）、测试比对、开关当前配置（`config.json`：threshold/gain/exposure/rotation 等） |
| `focus_pen_ble.py` | 焦点笔 BLE L2CAP ATT 桥接（压感/侧键，`/etc/muyu/pen_mac` 保存 MAC） |
| `muyu-pen-auto-connect.py` | 吸附边沿触发重连或 BLE 扫描写 MAC，重启 `focus-pen-ble` |
| `muyu-pen-charger-lite.py` | 磁吸 Qi 反充守护（修复 `pen_soc=255` 误关；写 `/run/muyu-pen-charger.json`） |
| `muyu-pen-ui.py` `muyu-pen-popup.py` | 托盘电量图标（SNI Passive）+ 顶部吸附充电弹窗（GTK3） |
| `muyu-pen-keys.py` | 只读监听 `event3` 的 `BTN_STYLUS/2/3`，按配置经 uinput 转发动作（不 grab，绘图软件原始笔键保留；默认 PageUp/PageDown/Esc） |
| `muyu-pen-keys-settings.py` | 应用菜单「笔键设置」：三个下拉框自定义侧键动作，选择即写 `~/.config/muyu-pen-keys.conf` 并立即生效 |
| `muyu-tray-order.py` | 托盘顺序持久化服务（`127.0.0.1:38765/order` → `~/.config/muyu-tray-order.json`） |
| `run-kbd` | 任务栏屏幕键盘图标：KWin `VirtualKeyboard` D-Bus 切换 Maliit 显隐（手动弹出写 600s 宽限） |
| `start-desktop` | `runuser -u ygf -- /usr/local/sbin/switch-desktop "$DESKTOP"` |
| `muyu-net` `wifi-connect` | WiFi/NM/dhcp/resolv 初始化与命令行连 WiFi |
| `muyu-timesync` | 时间同步（`/var/lib/muyu-time` + HTTP Date） |
| `muyu-ir` | 红外发射控制（consumer IR） |
| `muyu-reboot-android-gui` `boot-android` | 切回 Slot A 重启进入 HyperOS |
| `run-phosh` `weston-run` | 备用 Phosh / Weston 桌面入口（当前默认 KDE） |
| `run-browser` `run-edit` `run-files` | 桌面启动器包装（Chrome / 编辑器 / 文件管理器） |
| `xiaomi_devauth` | MiAuth 离线 token 计算（aarch64 ELF，经 `/dev/nanosic_auth` 对接内核；需 `/lib/firmware/devauth.mbn`） |
| `touch-kbd.py` | 旧自研 uinput 屏幕键盘（**已停用**，仅存档） |

### `usr/local/sbin`

| 文件 | 作用 |
| --- | --- |
| `switch-desktop` | 启动桌面会话前准备（ygf 环境、单会话总线、清理残留 socket、选 Xwayland 显示号） |
| `start-plasma` | 拉起 `kwin_wayland --inputmethod /usr/bin/maliit-keyboard`、plasmashell、kded5、kde-power-service、`muyu-pen-ui.py`、`muyu-tray-order.py`、`muyu-tray-dnd.sh`、`muyu-maliit-fixes.sh`、`muyu-lock-on-boot.py`，显式加载 kded `statusnotifierwatcher`；写 `kscreenlockerrc`（`Autolock=false / LockOnResume=true / Timeout=0`）；不再启动 fcitx5 |
| `muyu-plasma-postsetup` | 240% 缩放、主题、任务栏等 Plasma 配置下发 |
| `muyu-logind-bridge.py` | 旧无 systemd 时的 `org.freedesktop.login1` 兼容桥（systemd 下不再启动，回滚用） |
| `muyu-kde-power-service.py` | 实现 `org.kde.Shutdown`（开始菜单关机/重启） |
| `muyu-lock-on-boot.py` | 开机后等 KDE screensaver 就绪并 `Lock()`（`/etc/muyu/no-boot-lock` 可临时禁用） |
| `muyu-face` `muyu-face-auth` | 面容解锁 CLI（`preview`/`enroll`/`auth [-v] [--pam]`/`status`/`self-test`）与 `pam_exec` 钩子（扫脸通过即 PAM_SUCCESS 放行，否则返回非 0 交回密码校验；成功时后台 `confirm.py` 替用户按掉锁屏的 Unlock 按钮）。详见 `STATUS.md` §2.41 |
| `muyu-vkbd-guard.py` | 物理键盘检测与 KWin `VirtualKeyboard.active` 抑制 |
| `muyu-maliit-fixes.sh` | 幂等放大 Maliit 中文候选栏；隐藏 4 个托盘 applet 的 QML status 省空间 |
| `muyu-sleep-hooks.sh` | 睡眠前后钩子：`pre` 停笔桥/关蓝牙/解绑 `888000.serial`；`post` 恢复背光、重绑 UART、蓝牙 power on、重启笔桥、恢复 `usb0` |
| `muyu-tray-dnd.sh` | 幂等覆盖安装 `usr/local/share/muyu/tray-dnd/` 的 QML 补丁（原文件备份 `.orig-muyu-tray`） |
| `muyu-early-setup.sh` `muyu-net-systemd.sh` `muyu-hermes-autostart.sh` | systemd 迁移后的早期设置/网络/Hermes 启动辅助脚本 |
| `muyu-wifi-watchdog.py` | wpa_supplicant + udhcpc WiFi 兜底（当前未运行，备用） |
| `muyu-kbd-auto.py` | 旧自研键盘保活（**已停用**，仅存档） |
| `muyu-kbd-auth` | MiAuth token 看门狗 |
| `muyu-power-action.sh` | 开始菜单 关机/重启/睡眠 动作实现 |
| `muyu-audio-server` `setup-audio` | AudioReach/Q6APM 音频服务与 ALSA 配置 |
| `muyu-bt-start` `muyu-bt-resume.py` | 蓝牙固件加载与恢复 |
| `poweroff` `reboot` | 安全落盘关机/重启，并记录 `/var/lib/muyu-time` |

### `usr/local/lib/muyu-face`

| 文件 | 作用 |
| --- | --- |
| `core.py` | 面容解锁核心库：libcamera 0.2.0 Python 绑定取帧（前置 ov32d40，3264×1836 SBGGR10）→ Bayer 4×4 均值降采样灰度 → 拉伸+CLAHE → 4 方向 Haar 检测（自校准 rotation）→ 128×128 LBPH 识别；`enroll` 建档/训练、`verify` 校验（阈值 90）、`config.json` 读写、`/var/log/muyu-face.log` 记录 |
| `confirm.py` | 认证通过后替用户按一次回车点掉锁屏 `NoPasswordUnlock.qml` 的 Unlock 按钮（uinput 虚拟键盘，仅当 `kscreenlocker_greet` 仍在运行时注入，避免回车落到桌面） |

### 配置与其他

| 设备路径 | 作用 |
| --- | --- |
| `home/ygf/.config/kdedrc` | `[Module] statusnotifierwatcher=true`（QQ 等 SNI 托盘必需） |
| `home/ygf/.config/kwinrulesrc` | 焦点笔充电弹窗的顶部无边框规则（`[penpopup]`） |
| `home/ygf/.config/muyu-power.conf` | `auto_suspend_minutes=5`、`lock_on_suspend=true` |
| `home/ygf/.config/muyu-pen-keys.conf` | 焦点笔三键映射：`key1=pageup`、`key2=pagedown`、`key3=esc`（上/中/第三键） |
| `home/ygf/.config/plasma-org.kde.plasma.desktop-appletsrc` | 面板布局：`AppletOrder=3;4;5;7;8`（显示桌面最右）、托盘 `shownItems`/`hiddenItems`、thickness 42 |
| `etc/pam.d/runuser` + `etc/security/pam_env_muyu.conf` | 给 `runuser` 注入 `XDG_SEAT=seat0`/`XDG_VTNR=1`/`XDG_SESSION_TYPE=wayland` 等，让 logind 建立真实 Wayland 会话 |
| `etc/pam.d/kde` | 首行 `auth sufficient pam_exec.so quiet /usr/local/sbin/muyu-face-auth`（面容解锁，失败自动落到下面的密码校验），其余走 `common-*`（`common-auth` 须去掉 `pam_unix.so nullok` 禁止空密码）。**服务名是 `kde` 不是 `kscreenlocker`** |
| `etc/tmpfiles.d/muyu.conf` | `/dev/uinput` 0666（面容解锁补回车、焦点笔键映射需要）、`/var/log/muyu-face.log` 0666（钩子以 ygf 身份写日志） |
| `etc/udev/rules.d/99-muyu-drm.rules` | `card0`/`renderD128` → video 组 660 |
| `etc/udev/rules.d/99-muyu-uinput.rules` | `/dev/uinput` 0666 |
| `etc/udev/rules.d/81-muyu-ssc-sensors.rules` | 传感器 SSC 代理与加速度计安装矩阵 |
| `etc/udev/rules.d/99-xiaomi-focus-pen.rules` | 焦点笔设备权限 |
| `etc/dbus-1/system.d/muyu-logind-bridge.conf` | 允许 root 桥 own `org.freedesktop.login1`（回滚路径） |
| `etc/NetworkManager/conf.d/90-muyu-wifi.conf` `99-muyu-unmanaged.conf` | NM DNS 策略 + 忽略 `usb0`/`dummy0` |
| `etc/apt/preferences.d/no-snapd` `sources.list.d/google-chrome.sources` `apt/detect-proxy.sh` | 屏蔽 snapd、Chrome 源、代理探测（旧的 `99proxy` 已移除，平板直连国内镜像） |
| `etc/udhcpc/default.script` `etc/udhcpd.conf` | DHCP 客户端脚本与 `usb0` 服务端配置 |
| `etc/muyu/default-desktop` `phoc.ini` `wireplumber-alsa-only.conf` | 默认桌面 `kde`、Phosh 配置、WirePlumber 纯 ALSA 配置（焦点笔 MAC 文件 `/etc/muyu/pen_mac` 为设备本地生成，不入库） |
| `usr/share/applications/muyu-*.desktop` | 13 个启动器：终端/关机/重启/睡眠/键盘/Android/睡眠设置/笔键设置/面容解锁/touch-kbd/phosh/weston/触控板设置 |

## 未纳入 overlay 的设备端配置

- **用户桌面其余配置**（任务栏、收藏菜单等）与完整 `/home/ygf/.config`：仅入库 4 个关键文件，其余随 `images/ubuntu-muyu-rootfs.tar.gz` 提供。
- **WiFi 凭据**：`/etc/NetworkManager/system-connections/*.nmconnection` 含明文 PSK，**故意不放进仓库**。
- **固件**：`/lib/firmware/devauth.mbn` 等来自原厂分区备份，不入库。
- `/etc/pam.d/common-auth`：请在 Ubuntu 默认文件上手工删除 `nullok`，不要直接用 overlay 覆盖整份 PAM 配置。
- **用户级 systemd mask**：`/home/ygf/.config/systemd/user/{pipewire,pipewire-pulse,wireplumber}.service -> /dev/null`，避免与 `muyu-audio-server` 抢 socket（仅文档记录，不入库）。

## 关键行为说明

### pwrkey-daemon.py（root，systemd 托管）
- 监听所有 `/dev/input/event*`；60 秒无输入 → 屏幕背光与键盘背光写 0；电源键切换熄屏/亮屏；任意键/触摸/鼠标唤醒；合盖 `SW_LID` 熄屏 + 调 KDE 锁屏并忽略普通输入；
- 黑屏达到 `muyu-power.conf` 的 `auto_suspend_minutes`（默认 5 分钟）后自动 `systemctl --no-block suspend` 进真 `s2idle`；睡前若 `lock_on_suspend=true`，先用 `setpriv` 以 ygf 身份调 `org.kde.screensaver /ScreenSaver Lock`，等真实 `kscreenlocker_greet` 进程 + `LockedHint=yes` + settle 3s 再挂起（见 `STATUS.md` §2.22/§2.23）；
- 唤醒后由 `muyu-resume.service` 恢复背光，daemon 检测到背光恢复即重置计时；日志 `/tmp/pwrkey-lid.log`、`/tmp/pwrkey-lock.log`、`/tmp/pwrkey-autosuspend.log`。

### 屏幕键盘：KWin + Maliit
- `start-plasma` 用 `kwin_wayland --inputmethod /usr/bin/maliit-keyboard` 把 Maliit（2.3.1）作为 Wayland 系统输入法，预置 `en`、`zh-hans`；
- 任务栏图标 → `run-kbd`，经 KWin `VirtualKeyboard` D-Bus 切换；接物理键盘时 `muyu-vkbd-guard` 自动抑制；
- 点按重复字符（`8`→`88`）由内核补丁 0042 修复（`STATUS.md` §2.9）。

### 焦点笔
- `focus-pen-ble.service` 常驻，用 `/etc/muyu/pen_mac` 直连；`muyu-pen-auto-connect` 监听 `pen_hall3` 吸附边沿重连或扫描；`muyu-pen-charger-lite` 管 Qi 反充并写状态 JSON（本地缓存 `reverse_chg_mode`，只在有真实笔证据时报告 `charging`，不与硬件自动 TX 对抗，见 `STATUS.md` §2.26）；`muyu-pen-ui.py`（`~/.config/autostart/muyu-pen-ui.desktop` 自启）显示托盘电池图标，在 `pen_hall3` 吸附或 `charging` 上升沿触发顶部弹窗（显示真实电量与充电状态）。
- 三个侧键（BLE `0x4e`/`0x4b`/`0x6e` → `BTN_STYLUS`/`BTN_STYLUS2`/`BTN_STYLUS3`）由 `muyu-pen-keys.service` 监听并按「笔键设置」的配置经 uinput 转发为键盘/鼠标动作（默认 PageUp/PageDown/Esc；可选音量、截图、锁屏、Alt+Tab、鼠标键等 22 种）；笔需悬停在屏幕上方 1～2 cm 时按侧键才上报。

### 睡眠钩子（`muyu-sleep-hooks.sh`）
- `pre`：`flock` 互斥，停笔桥，`bluetoothctl power off` 成功后解绑 `888000.serial`（避免 `qca_suspend -110`；超时则交给内核补丁 0044 兜底）；
- `post`（由 `muyu-resume.service` 在独立 cgroup 同步执行）：先从 `/run/muyu-fake-sleep-bl` 恢复背光，再重绑 UART、等 `hci0` 后 `bluetoothctl power on`、重启笔桥；若 USB gadget `g1` UDC 非 `configured` 则重置 `dwc3-qcom` 并恢复 `usb0 172.16.42.1/24`。

## 安装后检查

1. `systemctl --failed` 为 0；`systemctl status pwrkey-daemon muyu-desktop focus-pen-ble muyu-vkbd-guard` 正常；
2. `getent passwd ygf` 存在且属于 `sudo,input,audio,video,render` 组，密码与 root 相同；
3. 桌面会话环境：`XDG_RUNTIME_DIR=/run/user/1000`、`DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus`、`HOME=/home/ygf`；
4. `loginctl show-session <kwin 的 XDG_SESSION_ID> -p Active -p Type` 为 `yes` / `wayland`。
