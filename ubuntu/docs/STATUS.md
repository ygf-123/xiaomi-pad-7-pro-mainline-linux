# 当前修复状况（截至 2026-12-28）

设备：小米平板 7 Pro（`muyu`，SM8635 / Snapdragon 8s Gen 3），HyperOS 4.0.4.0（Android 17，内核 6.1.157）在 **Slot A**，本仓库的 Linux 在 **Slot B**。Bootloader 已解锁，Slot A 原厂系统与分区表全程未改动。

## 1. 磁盘 / 启动布局

| 项目 | 值 |
| --- | --- |
| 内核分区 | `boot_b = /dev/sde39`（现写入 `boot_touchfix.img`，含 0042；旧 `boot_kbd2.img` 为备份） |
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

### 2.3 屏幕触摸键盘（现用 KWin + Maliit 系统输入法）

- **当前方案**：`start-plasma` 以 `kwin_wayland --drm --socket wayland-0 --xwayland --inputmethod /usr/bin/maliit-keyboard` 启动 KWin，Maliit（`maliit-keyboard 2.3.1`）作为 Wayland 系统输入法（text-input 协议）随输入框自动弹出。已预置 `en` 与 `zh-hans`（拼音）并关闭自动大写（`gsettings org.maliit.keyboard.maliit`）。
- **不再启动 fcitx5**：fcitx5 的 Qt/GTK 输入法模块会让应用绕过 Wayland 输入法，Maliit 不会弹出；旧版“Maliit 在本环境不可用”的结论就是 fcitx 冲突造成的。
- **任务栏切换**：键盘图标 `.desktop` 调用 `/usr/local/bin/run-kbd`：读 KWin `org.kde.KWin /VirtualKeyboard` 的 `visible`；显示时置 `active=false` 收起，隐藏时调用 `forceActivate` 弹出。
- **旧自研键盘已停用**：`touch-kbd.py`（uinput 注入，v2 四行大按键）与 `muyu-kbd-auto.py` 不再由 `start-plasma` 拉起，文件仅作历史存档留在 `rootfs/`。`run-kbd` 也已从“连 `/run/user/1000/touch-kbd.sock`”改成 KWin D-Bus 版本。
- **遗留问题**：点 `8` 出现两个 `8` 并非 Maliit 本身，而是触摸屏驱动触点碎片；已由内核补丁 **0042** 修复，见 §2.9。

### 2.4 电源管理、关屏、合盖与键盘背光

原系统无 systemd，PowerDevil 在 Wayland 下 `isActionSupported("DPMS") = false`（UPower 1.90 移除旧属性），所以自研 `/usr/local/bin/pwrkey-daemon.py`：

- **60 秒无输入关屏**：监听全部 `/dev/input/event*`，无活动 60 s 把两个屏幕背光写 0；任意键/触摸/鼠标输入恢复；
- **电源键**：按一下切熄屏/亮屏；
- **合盖（霍尔）**：真实合盖触发 `EV_SW / SW_LID`（code=0，val=1 合盖 / 0 开盖）；合盖立即熄屏 + 调 KDE 锁屏（`runuser -u ygf -- qdbus ... Lock`，记录 `/tmp/pwrkey-lock.log`），期间忽略普通输入唤醒；开盖恢复亮度；
- **键盘背光联动**：键盘背光是独立 LED 节点 `/sys/class/leds/nanosic::kbd_backlight`（0–100，默认 50），已纳入同一熄屏逻辑——**合盖 / 空闲熄屏 / 电源键熄屏时同时写 0**，唤醒恢复原值（屏幕默认 500、键盘 50）；
- 设备树里另有 `switch-table-hall`（`SW_TABLET_MODE`，code=1，对应键盘 360° 反折），目前只记录日志不当作合盖，避免误判。
- **息屏不是睡眠**：`pwrkey-daemon.py` 只写背光，从不触发 suspend/hibernate；另外当它检测到面板被其他组件关闭（如 KWin DPMS off）时也视为“已熄屏”，之后任何触摸/按键/电源键都会回写背光并清 latch，所以点屏幕即可亮屏、不必再按电源键（DPMS 关闭期间触摸屏驱动本身不会上报触摸事件，唤醒靠 pwrkey-daemon 重新点亮）。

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

- 设备端最终文件已从平板拉取到 [`../rootfs/`](../rootfs/)，按真实路径镜像并附 `SHA256SUMS`（现 **59 个文件**，校验全部通过）。
- 第一轮（12-27/12-28 上午）同步 53 个基础文件；第二轮（12-28 晚，修完 Maliit 键盘与触摸屏后）按 SHA256 逐文件比对设备，刷新了 14 个已变化的文件：`sbin/muyu-init`、`usr/local/bin/{muyu-net,muyu-reboot-android-gui,muyu-timesync,pwrkey-daemon.py,run-kbd,touch-kbd.py}`、`usr/local/sbin/{muyu-audio-server,muyu-bt-start,muyu-kbd-auto.py,muyu-plasma-postsetup,muyu-power-action.sh,start-plasma,switch-desktop}`；并补入设备上存在但前轮漏收的 6 个文件：`usr/local/sbin/{muyu-wifi-watchdog.py,muyu-kde-power-service.py}`、`usr/local/bin/{run-phosh,weston-run}`、`usr/share/applications/{muyu-phosh.desktop,muyu-weston.desktop}`。
- 未入库：WiFi 凭据/配置（含明文 PSK）、`/lib/firmware/devauth.mbn` 等原厂固件、`/home/ygf/.config` 桌面配置、二进制 `muyu-fprintd` / `switch-slot`、以及 62 MB 的 `boot_touchfix.img`（设备端 `/root/kernel-build/`，SHA256 见 §2.9）。

### 2.9 触摸屏单次按压被拆成多次触点（屏幕键盘重复字符，内核补丁 0042）

- **现象**：Maliit 屏幕键盘点 `8` 出 `88`；系统对话框/输入框偶发单字母双写；用屏幕键盘输 WiFi 密码 `<WiFi密码>` 实际变成 16 个 8，导致 `<家庭WiFi>` 一直认证失败（此时用 `nmcli device wifi connect "<家庭WiFi>" password "<WiFi密码>"` 直接连是成功的，说明 `ath12k/wcn7850` 驱动与密码都没问题）。
- **证据**：`evtest /dev/input/event2`（Novatek NT36532 Touchscreen，X 0..3199 / Y 0..2135）显示单次按压被拆成 2~3 个触点周期：按下 `TRACKING_ID=0` → 约 16 ms 后 `TRACKING_ID=-1` → 约 8 ms 后新 `TRACKING_ID` 再按下；`/tmp/plasma.log` 同时出现 `TouchPointPressed without previous release event` 和多次 `sendCommitString "8"`。
- **根因**：`drivers/input/touchscreen/novatek-nt36532-spi.c` 把“偶发 1~2 帧热图信号低于阈值”的空白帧直接当成抬手，释放全部触点。真实手指抬起之前只有一两帧抖动，而 Maliit 对每次按下提交一个字符。
- **修复**：新增 `NVT_BLANK_HOLD = 2`，在 `struct nvt_ts_data` 保存上一帧有效触点（`last_pos[]`、`last_count`）与连续空白帧数 `blank_cnt`。有效帧保存并清零；空白帧在 `was_touching && blank_cnt < NVT_BLANK_HOLD` 时按上次触点重发并保持按下，连续空白超过 2 帧才真正释放（抬手只多等约 25 ms）。改后原地备份 `.bak-pretouchfix`，补丁正本 `kernel/patches/0042-Input-novatek-nt36532-spi-hold-contacts-across-brief-blank-frames.patch`。
- **编译坑**：重启后平板 RTC 回到 1971 年，源码 mtime 看似“未来”，`make` 会直接跳过；先 `date -s "2026-12-28 06:12:00"`（连网时可用 `muyu-timesync`）并 `touch` 源文件后增量编译，得到 `7.4.0-muyu-slim #5 ... Mon Dec 28 06:12:07 CST 2026`。
- **镜像**：`/root/kernel-build/boot_touchfix.img`，62,140,416 B，SHA256 `9d19072779ac54d2351272df6214fcf6b9be19e2bbdf2518fc25c1a34ad96e68`；复用 `boot_kbd2.img` 前 4096 字节头（`header_size=1584` 不能动），只改 offset 8/12，已写入 `/dev/sde39`（`boot_b`）并回读校验。`boot_kbd2.img` 留作备份。重启后 `uname -a` 显示 `#5`，说明新内核已在 Slot B 生效。
- **验证方法**：屏幕键盘依次点 `8` 只出现一个 `8`；`evtest /dev/input/event2` 中一次触摸只对应一个 tracking id；用屏幕键盘输密码能一次连上 `<家庭WiFi>`。

### 2.10 HyperOS 侧与双系统切换（Slot A）

- HyperOS 4.0.4.0 已用 **Magisk 31.1** root（`/data/adb/switch-slot` 仍可用）；旧的 **KernelSU Next** app/管理器已卸载，不要同时装两套 root。
- 控制中心磁贴：`dualboot/muyu-linux-tile`（包名 `com.muyu.ubuntutile`，`versionCode` 4 / `versionName` 2.2）显示名已改为「切换Linux」，点击写入 misc 切到 Slot B 后重启进 Ubuntu；Ubuntu 侧用 `muyu-reboot-android-gui` / `boot-android` 切回 Slot A。Android 端若磁贴消失，可在控制中心编辑页重新添加「切换Linux」。
- GitHub 仓库 `ygf-123/xiaomi-pad-7-pro-mainline-linux` 的 `dualboot/muyu-linux-tile/AndroidManifest.xml` 已同步该改名。

## 3. 当前尚未完成 / 已知问题

| 项目 | 状态 | 说明 |
| --- | --- | --- |
| WiFi | ✅ 基本可用 | `ath12k/wcn7850` 正常，NetworkManager 管理 `wlp1s0`，`<家庭WiFi>` 已保存且 `autoconnect=yes`；本轮新内核重启后已自动连上（`<平板局域网IP>`）。此前连不上是屏幕键盘重复输入把密码打成 16 个 8（见 §2.9）。设备上的 `muyu-wifi-watchdog.py`（wpa_supplicant+udhcpc 兜底）当前未运行，留作备用 |
| 触摸屏重复输入 | ✅ 已修复 | 内核补丁 0042（空白帧保持触点），`boot_touchfix.img` 已刷入 `/dev/sde39` 并重启生效（`uname -a` = `#5`）；见 §2.9 |
| 原装磁吸键盘 / 手写笔 | ⚠️ 待复测 | 本轮未带键盘，0041 键盘驱动修复仍在镜像里；回去装上键盘后按 §5 验证键盘/触控板，手写笔同样待测 |
| 合盖事件细分 | ⚠️ 部分 | 已确认保护壳/键盘盖合盖触发 `SW_LID`（code=0）；键盘 360° 反折触发 `SW_TABLET_MODE`（code=1）只记日志，未做平板模式逻辑 |
| 息屏 / 睡眠 / 休眠 | ⚠️ 仅息屏 | 当前“睡眠/息屏”都只是 60 秒空闲或按电源键后关背光（`pwrkey-daemon` 明确不触发 suspend），任意触摸/按键/电源键即亮屏；真正的系统 suspend（`/sys/power/state mem`）耗电且未稳定验证，hibernate 需 swap + `resume=` + 重建 boot 镜像，均未启用 |
| 侧边指纹 | ⛔ 不碰 | 依赖 RPMB/安全芯片绑定，未经用户确认不改动指纹录入/TA，保留 HyperOS 兜底 |
| 红外遥控 | ⚠️/❌ 未验证 | 内核/DTS 原有 IR 补丁、用户态有 `muyu-ir`，但本轮未复测；不影响日常 |
| 屏幕键盘 | ✅ 英数可用 / ⚠️ 中文 | 已改用 KWin `--inputmethod` + Maliit（`en`,`zh-hans` 拼音）；英数、退格等正常，拼音中文候选尚未充分验证（见 §2.3） |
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
# 屏幕键盘（KWin + Maliit）：visible 应为 true/false，键盘图标点击即切换
runuser -u ygf -- env DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus \
  qdbus org.kde.KWin /VirtualKeyboard org.freedesktop.DBus.Properties.Get org.kde.kwin.VirtualKeyboard visible
ps -eo args | grep -E '[m]aliit-keyboard|[k]win_wayland'
# 触摸屏（0042 后一次按压应只有一个 tracking id 周期）
evtest /dev/input/event2
# WiFi
nmcli -t -f NAME,TYPE,DEVICE,ACTIVE connection show --active
hostname -I
# 缩放
runuser -u ygf -- env XDG_RUNTIME_DIR=/run/user/1000 QT_QPA_PLATFORM=wayland kscreen-doctor -j | grep -i scale
# 电源/合盖日志
tail -n 20 /tmp/pwrkey-lid.log /tmp/pwrkey-lock.log /tmp/muyu-lock-on-boot.log
```
