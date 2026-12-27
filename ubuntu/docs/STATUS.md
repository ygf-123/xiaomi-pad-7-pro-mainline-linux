# 当前修复状况（截至 2026-12-28）

设备：小米平板 7 Pro（`muyu`，SM8635 / Snapdragon 8s Gen 3），HyperOS 4.0.4.0（Android 17，内核 6.1.157）在 **Slot A**，本仓库的 Linux 在 **Slot B**。Bootloader 已解锁，Slot A 原厂系统与分区表全程未改动。

## 1. 磁盘 / 启动布局

| 项目 | 值 |
| --- | --- |
| 内核分区 | `boot_b = /dev/sde39`（写入 `boot_kbd2.img`） |
| 根文件系统 | `/dev/sda33`，GPT `PARTNAME=linux`，ext4，约 220 GiB |
| 原厂 | Slot A 全部保留（`boot_a = /dev/sde11` **严禁写入**） |
| 启动链 | bootloader → `boot_b` 的 Android boot v4 镜像（内核 7.4-rc3 + 内嵌 initramfs + DTB）→ initramfs `/init` 找 `PARTNAME=linux` → `chroot` 执行 `/sbin/muyu-init` |
| 无 systemd | PID 1 是 initramfs 的 `/bin/sh /init`，根文件系统里 `systemd` 被禁用（`/sbin/init` 软链已删），所有服务由 `/sbin/muyu-init` 直接拉起 |
| 维护通道 | USB NCM 网卡：平板 `172.16.42.1`（电脑侧 `172.16.42.3`），SSH 端口 22；串口 `/dev/ttyGS0` 映射到 Windows `COM3`，115200，直接 root shell |

## 2. 已完成并实测的修复

### 2.1 原装磁吸悬浮键盘 + 触控板（核心修复）

- **现象**：键盘装上后无任何按键/触控板输入；内核日志显示状态 `0x43`（原厂代码判定为 Pogo/TRX 异常），MiAuth 认证流程走不下去。
- **根因**（驱动 `drivers/hid/hid-nanosic-wn8030.c`）：
  1. I2C 一次读取 68 字节是**多个子包聚合帧**，旧驱动只解析第一个子包，且写死 `buf[0] == 0x57`（实际应 `buf[0] & 0x7f == 0x57`）；
  2. vendor 子包（`0x22/0x23`）及变长尾部（`0x24/0x26`）未处理，vendor 命令在中断上下文里同步等待；
  3. 没有主动初始化序列（上电、写蓝牙 MAC、查 MCU 状态/版本、触控板/背光使能）；
  4. MiAuth AfterU 状态机缺失：`0x31 Init 响应` / `0x32 Step3 响应` / `0x24 认证请求` 未分发，`/dev/nanosic_auth` 离线 token 没被读取回写 Step5。
- **修复**（见 `ubuntu/kernel/hid-nanosic-wn8030.c` 与 `0041-*.patch`）：
  - 遍历 68B 聚合帧所有子包：`0x05` 键盘 9B、`0x06` Consumer 3B、`0x19` 触控板 21B、`0x22/0x23` vendor、`0x24/0x26` 变长尾部；
  - vendor 子包进 16 格环形队列由 workqueue 处理，IRQ 不再阻塞；
  - 新增 66B 写命令统一入口 `wn8030_write66()` + `w_mutex` 串行化；
  - 主动初始化：`0x25` 电源、`0x52` 写 BT MAC（`<键盘MAC>`）、`0xa1` MCU 状态、`0x01` 版本、`0x21/0x23` 触控板/背光，12 s 周期保活；
  - MiAuth：`0x31` → chooseKey/getChallenge → 回 Step3 → 唤醒 `/dev/nanosic_auth` 读方取离线 token → 独立 work 发 Step5（3 s 超时），token 由 `/usr/local/bin/xiaomi_devauth`（`devauth.mbn` 离线计算）提供；
  - 清理刷屏日志（`vendor type`、`kb key` 降为 `dev_dbg`，全零尾包静默退出）。
- **验证**：认证日志 `xm_auth_s3t1 ret=0` → `sent auth step5 token, ret=0`；键盘状态从 `0x43` 变 `0x23`（`b18=0x00`，原厂 `parseKeyboardStatus` 正常连接判定）；`Xiaomi Keyboard`（15D9:00A3）与 `Xiaomi Touchpad`（15D9:00A1，hid-multitouch）注册成功并有真实按键/多点轨迹事件。
- **产物**：`boot_kbd2.img`，已刷入 `/dev/sde39` 并校验 SHA256。

### 2.2 boot 镜像打包事故与正确做法（务必记住）

- 曾经刷入的 `boot_kbd1.img` 前 4096 字节全零（`ANDROID!` 头丢失），bootloader 无法引导 Slot B 并**自动回退到 Slot A HyperOS**。
- 原因：打包脚本把 Android boot v4 的 offset `44`（cmdline 区）误当 `header_size`（实际在 **offset 20 = 1584**），算出 0 长度头。
- 正确做法：取一个能正常启动的 boot 镜像（如 `boot_ir.img`）前 4096 字节作头，仅更新 offset `8` = `len(Image + dtb)`、offset `12` 置 0，然后拼接 payload 并 4096 字节对齐。详见 `kernel/README.md`。

### 2.3 屏幕触摸键盘（自研，重写为 v2）

- 方案决策：Maliit Keyboard 在本环境（KWin Wayland + 无 systemd 会话）服务能起但注册不了输入法、弹不出窗口；Squeekboard 依赖 Wayland input-method 协议、noble 无包需编译，风险高。最终**保留 uinput 注入方案**（对 X11/Wayland 应用都能输入），把 `touch-kbd.py` 重写为 v2：
  - 4 行大按键（每行最多 10 键，约 97×72 逻辑像素，较旧版宽 ~40%、高 ~55%）；
  - 顶部中文常用标点条 `，。！？：；（）`；
  - `123` / `ABC` 独立数字符号页；
  - `中/英` 切换并显示当前状态；
  - 退格 `⌫` 长按 0.45 s 后 95 ms 连发（按住 1.3 s 实测产生 8 次退格）；
  - **无「收起」键**：由任务栏键盘图标（`muyu-touch-kbd.desktop` → `run-kbd`）经 unix socket `/run/user/1000/touch-kbd.sock` 发 `user-toggle` 切换显示/隐藏。
- 修复的两个坑：Xlib 窗口对象重复包装导致 `x11_root_geom` 坐标错误 → 按键命中失败；手指静止时 evdev 不再产生事件 → 长按检测必须靠 `select` 超时轮询（0.1 s）。
- `muyu-kbd-auto.py` 改为纯保活（只确保进程常驻并初始隐藏），不再按焦点自动弹/收，避免和任务栏手动开关打架。

### 2.4 电源管理、关屏、合盖与键盘背光

原系统无 systemd，PowerDevil 在 Wayland 下 `isActionSupported("DPMS") = false`（UPower 1.90 移除旧属性），所以自研 `/usr/local/bin/pwrkey-daemon.py`：

- **60 秒无输入关屏**：监听全部 `/dev/input/event*`，无活动 60 s 把两个屏幕背光写 0；任意键/触摸/鼠标输入恢复；
- **电源键**：按一下切熄屏/亮屏；
- **合盖（霍尔）**：真实合盖触发 `EV_SW / SW_LID`（code=0，val=1 合盖 / 0 开盖）；合盖立即熄屏 + 调 KDE 锁屏（`runuser -u ygf -- qdbus ... Lock`，记录 `/tmp/pwrkey-lock.log`），期间忽略普通输入唤醒；开盖恢复亮度；
- **键盘背光联动**：键盘背光是独立 LED 节点 `/sys/class/leds/nanosic::kbd_backlight`（0–100，默认 50），已纳入同一熄屏逻辑——**合盖 / 空闲熄屏 / 电源键熄屏时同时写 0**，唤醒恢复原值（屏幕默认 500、键盘 50）；
- 设备树里另有 `switch-table-hall`（`SW_TABLET_MODE`，code=1，对应键盘 360° 反折），目前只记录日志不当作合盖，避免误判。

### 2.5 开机强制密码锁屏与账号

- 新增用户 `ygf`（uid 1000，密码已脱敏，组：`sudo,adm,cdrom,dip,plugdev,audio,video,input,render,netdev`）；root 密码同为设备本地设置。
- 桌面会话整体从 root 迁移到 `ygf`（`/home/ygf`，`/run/user/1000`，会话总线 `unix:path=/run/user/1000/bus`）：
  - `/usr/local/bin/start-desktop` → `runuser -u ygf -- /usr/local/sbin/switch-desktop`；
  - 根因：`kwin_wayland` 需要 DRM master，而 `/dev/dri/card0` root:root 600；最终由 root 运行的 `/usr/local/sbin/muyu-logind-bridge.py` 实现 logind `Session.TakeDevice`，把 `/dev/dri/card0` fd 交给 KWin（`libseat`/`seatd` 路线试过不行）；
  - udev 规则 `99-muyu-drm.rules`（card0/renderD128 → group video 660）、`99-muyu-uinput.rules`（uinput 0666）、`/dev/input/event*` 归 `input` 组 660；
  - `Xwayland` 显示号不固定（出现过 `:2`），`start-plasma`、`run-kbd`、`muyu-kbd-auto.py` 均已改为动态读取 `/tmp/.X11-unix/X*` 最大编号。
- 开机锁屏：`muyu-lock-on-boot.py` 在 plasmashell 起来后轮询 `org.kde.screensaver /ScreenSaver GetActive`，调 `Lock()` 并二次确认 `true`（120 s 窗口）；日志 `/tmp/muyu-lock-on-boot.log`（成功打印 `boot lock OK`）。调试开关：`/etc/muyu/no-boot-lock`（正常使用不要创建）。
- `/etc/pam.d/common-auth` 去掉 `pam_unix.so nullok`，`/etc/pam.d/kde` 引入 common-*，保证锁屏/解锁必须输密码（已脱敏）。曾用 uinput 虚拟键盘验证 输入密码+回车可解锁。

### 2.6 桌面体验

- 系统语言中文（`LANG=zh_CN.UTF-8`），fcitx5 已装并自启，配置在 `/home/ygf/.config/fcitx5/`。
- 240% 缩放（`kscreen-doctor -j` 确认 `DSI-1` `"scale": 2.4`）；任务栏厚度 `thickness=42`，启动器含 Dolphin/Konsole/Kate/屏幕键盘。
- 开始菜单收藏了关机/重启/睡眠（`muyu-power-action.sh` + `.desktop`）；`muyu-logind-bridge.py` 补齐 `CanPowerOff/CanReboot/CanSuspend/CanShutdown`、`PowerOff/Reboot/Suspend/Hibernate/Inhibit` 等接口。
- 修复系统设置「键盘布局」报错（缺 Qt QML 模块）：安装 `qml-module-qt-labs-platform`。

### 2.7 软件源、Chrome、apt 与 snapd

- 已装 Google Chrome 稳定版 `159.0.8154.112-1`（arm64），源 `/etc/apt/sources.list.d/google-chrome.sources`。
- 平板 apt 走电脑端代理：`/etc/apt/apt.conf.d/99proxy` → `http://172.16.42.3:3129`（`tools/apt_proxy2.py`，支持 HTTPS CONNECT；旧 3128 版只支持 GET，无法拉 Chrome 的 HTTPS 源）。
- Ubuntu 源使用阿里云 `mirrors.aliyun.com/ubuntu-ports`（TUNA 会 403）。
- `/etc/apt/preferences.d/no-snapd` 把 `snapd/snap-confine/squashfuse` 的 Pin-Priority 设为 -1，`apt-get -s upgrade` 确认不会拉入 snapd。
- 在 `ygf` 下实测 `echo muyu | sudo -S apt update` 成功。

### 2.8 仓库同步（2026-12-28）

- 设备端最终文件（启动脚本、守护、启动器、udev/apt/pam/NM/dbus/udhcpc 配置及 `xiaomi_devauth`，共 53 个）已全部从平板拉取到 [`../rootfs/`](../rootfs/)，按真实路径镜像并附 `SHA256SUMS`；此前按行为重建的 `run-kbd`、`muyu-kbd-auto.py`、`muyu-lock-on-boot.py` 及旧版 `.desktop`/`pam.d/kde` 已替换为实机原版。
- 未入库：WiFi 凭据（含明文 PSK）、`/lib/firmware/devauth.mbn` 等原厂固件、`/home/ygf/.config` 桌面配置（随 `images/ubuntu-muyu-rootfs.tar.gz` 提供）。

## 3. 当前尚未完成 / 已知问题

| 项目 | 状态 | 说明 |
| --- | --- | --- |
| WiFi 自动连接 | ❌ | `wlan0` 为 unmanaged/未保存配置，重启后需手动连；维护依赖 USB NCM。后续可配 `wpa_supplicant.conf`/NetworkManager |
| 合盖事件细分 | ⚠️ 部分 | 已确认保护壳/键盘盖合盖触发 `SW_LID`（code=0）；键盘 360° 反折触发 `SW_TABLET_MODE`（code=1）只记日志，未做平板模式逻辑 |
| 休眠 / 休眠（hibernate） | ❌ 未启用 | 只有 suspend（`/sys/power/state mem`）入口；hibernate 需 swap 分区 + `boot_b` cmdline 加 `resume=` 并重建 boot 镜像，未验证；suspend 有耗电 |
| 侧边指纹 | ⛔ 不碰 | 依赖 RPMB/安全芯片绑定，未经用户确认不改动指纹录入/TA，保留 HyperOS 兜底 |
| 红外遥控 | ❌ 未适配 | 内核/DTS 原有 IR 补丁，但用户态未接；不影响日常 |
| 屏幕键盘中文候选 | ⚠️ 基础可用 | 自研键盘通过 fcitx5 输出中文，但无候选词条 UI（需看 fcitx5 候选窗是否在键盘上方弹出） |
| `kscreen-doctor` 稳定性 | ⚠️ | 曾在 ygf 会话下出现 `malloc_consolidate()` 崩溃/需 `QT_QPA_PLATFORM=wayland`；设置里改缩放前先备份配置 |
| 首次开机时间/时钟 | ⚠️ | PMIC RTC 不支持写时间，靠 `muyu-timesync` 保存时间戳 + NTP/代理 HTTP Date 对时；断网重启可能时间偏 |
| 长时间稳定性 | ⚠️ | 仅短时验证，未做高负载/频繁休眠压力测试 |

## 4. 安全与边界（给接手者的红线）

1. **绝不写 `/dev/sde11`（`boot_a`）、不改分区表/GPT、不动 Slot A 内容**；万一 Slot B 引导失败，fastboot `--set-active=b` 可切回，极端情况可 `fastboot boot` 一个可用镜像。
2. **不碰 RPMB、不尝试指纹录入/TA 写操作**，避免不可逆改动安全分区。
3. 当前 SSH 允许 `root`/`ygf` 密码登录且密码已脱敏（弱口令）；仅建议在受信任 USB NCM 或家庭内网使用，长期使用请改密码或禁用密码登录只留密钥。
4. 根文件系统里的 `/sbin/muyu-init`、`/usr/local/sbin/*` 是启动关键路径，改前先 `cp -a x x.bak-时间`，改后用 `bash -n`/`python3 -m py_compile` 校验再重启。

## 5. 快速自检命令（SSH 到平板 root）

```bash
# 键盘/触控板
grep -E '^N: Name=' /proc/bus/input/devices | grep -iE 'Xiaomi Keyboard|Xiaomi Touchpad'
dmesg | grep -i nanosic | tail -n 20
# MiAuth
ps -eo args | grep -E '[x]iaomi_devauth|[m]uyu-kbd-auth'
# 背光
cat /sys/class/backlight/ktz8866-backlight/brightness
cat /sys/class/leds/nanosic::kbd_backlight/brightness
# 锁屏 / 桌面
runuser -u ygf -- env DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus \
  qdbus org.kde.screensaver /ScreenSaver GetActive
# 屏幕键盘
python3 -c 'import socket;s=socket.socket(socket.AF_UNIX);s.connect("/run/user/1000/touch-kbd.sock");s.send(b"status");print(s.recv(64))'
# 缩放
runuser -u ygf -- env XDG_RUNTIME_DIR=/run/user/1000 QT_QPA_PLATFORM=wayland kscreen-doctor -j | grep -i scale
# 电源/合盖日志
tail -n 20 /tmp/pwrkey-lid.log /tmp/pwrkey-lock.log /tmp/muyu-lock-on-boot.log
```
