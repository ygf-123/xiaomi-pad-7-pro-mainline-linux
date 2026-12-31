# 当前修复状况（截至 2026-12-30）

设备：小米平板 7 Pro（`muyu`，SM8635 / Snapdragon 8s Gen 3），HyperOS 4.0.4.0（Android 17，内核 6.1.157）在 **Slot A**，本仓库的 Linux（Ubuntu 24.04.5 LTS + KDE Plasma 5.27 Wayland）在 **Slot B**。Bootloader 已解锁，Slot A 原厂系统与分区表全程未改动。

## 1. 磁盘 / 启动布局

| 项目 | 值 |
| --- | --- |
| 内核分区 | `boot_b = /dev/sde39`（现为 2026-12-28 晚稳定内核 `#21`：`/root/kernel-build/boot_stable_21.img`，含 0042/0043/0044；回滚镜像 `/root/kernel-build/boot_touchfix.img`（`#5`）保留未动；`boot_a` 从不触碰） |
| 根文件系统 | `/dev/sda33`，GPT `PARTNAME=linux`，ext4，约 220 GiB |
| 原厂 | Slot A 全部保留（`boot_a = /dev/sde11` **严禁写入**） |
| 启动链 | bootloader → `boot_b` Android boot v4（内核 7.4-rc3 + 内嵌 initramfs + DTB）→ initramfs `/init` 找 `PARTNAME=linux` → `exec switch_root` 执行 `/sbin/init`（systemd 255 PID 1，默认 `graphical.target`）；`boot_a`（HyperOS）未动 |
| PID 1 | **systemd**（2026-12-30 起，§2.14）：`/sbin/init -> /usr/lib/systemd/systemd`，服务由 `etc/systemd/system/` 下 `muyu-*` 等单元拉起；旧 `/sbin/muyu-init` 保留作回滚路径（删 `/sbin/init` 并 `chmod 644 /usr/lib/systemd/systemd` 即退回） |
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
  - 主动初始化：`0x25` 电源、`0x52` 写 BT MAC（键盘 MAC 不在仓库公开）、`0xa1` MCU 状态、`0x01` 版本、`0x21/0x23` 触控板/背光，12 s 周期保活；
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

- 新增用户 `ygf`（uid 1000，密码见设备本地设置，组：`sudo,adm,cdrom,dip,plugdev,audio,video,input,render,netdev`）；root 密码同为设备本地设置。
- 桌面会话整体从 root 迁移到 `ygf`（`/home/ygf`，`/run/user/1000`，会话总线 `unix:path=/run/user/1000/bus`）：
  - `/usr/local/bin/start-desktop` → `runuser -u ygf -- /usr/local/sbin/switch-desktop`；
  - 根因：`kwin_wayland` 需要 DRM master，而 `/dev/dri/card0` root:root 600；最终由 root 运行的 `/usr/local/sbin/muyu-logind-bridge.py` 实现 logind `Session.TakeDevice`，把 `/dev/dri/card0` fd 交给 KWin（`libseat`/`seatd` 路线试过不行）；
  - udev 规则 `99-muyu-drm.rules`（card0/renderD128 → group video 660）、`99-muyu-uinput.rules`（uinput 0666）、`/dev/input/event*` 归 `input` 组 660；
  - `Xwayland` 显示号不固定（出现过 `:2`），`start-plasma`、`run-kbd`、`muyu-kbd-auto.py` 均已改为动态读取 `/tmp/.X11-unix/X*` 最大编号。
- 开机锁屏：`muyu-lock-on-boot.py` 在 plasmashell 起来后轮询 `org.kde.screensaver /ScreenSaver GetActive`，调 `Lock()` 并二次确认 `true`（120 s 窗口）；日志 `/tmp/muyu-lock-on-boot.log`（成功打印 `boot lock OK`）。调试开关：`/etc/muyu/no-boot-lock`（正常使用不要创建）。
- `/etc/pam.d/common-auth` 去掉 `pam_unix.so nullok`，`/etc/pam.d/kde` 引入 common-*，保证锁屏/解锁必须输密码。曾用 uinput 虚拟键盘验证输入密码+回车可解锁。

### 2.6 桌面体验

- 系统语言中文（`LANG=zh_CN.UTF-8`），fcitx5 已装并自启，配置在 `/home/ygf/.config/fcitx5/`。
- 240% 缩放（`kscreen-doctor -j` 确认 `DSI-1` `"scale": 2.4`）；任务栏厚度 `thickness=42`，启动器含 Dolphin/Konsole/Kate/屏幕键盘。
- 开始菜单收藏了关机/重启/睡眠（`muyu-power-action.sh` + `.desktop`）；`muyu-logind-bridge.py` 补齐 `CanPowerOff/CanReboot/CanSuspend/CanShutdown`、`PowerOff/Reboot/Suspend/Hibernate/Inhibit` 等接口。
- 修复系统设置「键盘布局」报错（缺 Qt QML 模块）：安装 `qml-module-qt-labs-platform`。

### 2.7 软件源、Chrome、apt 与 snapd

- 已装 Google Chrome 稳定版 `159.0.8154.112-1`（arm64），源 `/etc/apt/sources.list.d/google-chrome.sources`。
- 平板 apt 已改为**华为云 `ubuntu-ports` 直连**（`/etc/apt/sources.list.d/ubuntu.sources`），不再依赖电脑端 `172.16.42.3:3129` 代理；旧的 `99proxy` 已失效并从 rootfs 清单移除，apt 代理配置已禁用。
- Ubuntu 源使用阿里云 `mirrors.aliyun.com/ubuntu-ports`（TUNA 会 403）。
- `/etc/apt/preferences.d/no-snapd` 把 `snapd/snap-confine/squashfuse` 的 Pin-Priority 设为 -1，`apt-get -s upgrade` 确认不会拉入 snapd。
- 在 `ygf` 下实测 `echo muyu | sudo -S apt update` 成功。

### 2.8 仓库同步（2026-12-28）

- 设备端最终文件已从平板拉取到 [`../rootfs/`](../rootfs/)，按真实路径镜像并附 `SHA256SUMS`（现 **59 个文件**，校验全部通过）。
- 第一轮（12-27/12-28 上午）同步 53 个基础文件；第二轮（12-28 晚，修完 Maliit 键盘与触摸屏后）按 SHA256 逐文件比对设备，刷新了 14 个已变化的文件：`sbin/muyu-init`、`usr/local/bin/{muyu-net,muyu-reboot-android-gui,muyu-timesync,pwrkey-daemon.py,run-kbd,touch-kbd.py}`、`usr/local/sbin/{muyu-audio-server,muyu-bt-start,muyu-kbd-auto.py,muyu-plasma-postsetup,muyu-power-action.sh,start-plasma,switch-desktop}`；并补入设备上存在但前轮漏收的 6 个文件：`usr/local/sbin/{muyu-wifi-watchdog.py,muyu-kde-power-service.py}`、`usr/local/bin/{run-phosh,weston-run}`、`usr/share/applications/{muyu-phosh.desktop,muyu-weston.desktop}`。
- 未入库：WiFi 凭据/配置（含明文 PSK）、`/lib/firmware/devauth.mbn` 等原厂固件、`/home/ygf/.config` 桌面配置、二进制 `muyu-fprintd` / `switch-slot`、以及 62 MB 的 `boot_touchfix.img`（设备端 `/root/kernel-build/`，SHA256 见 §2.9）。

### 2.9 触摸屏单次按压被拆成多次触点（屏幕键盘重复字符，内核补丁 0042）

- **现象**：Maliit 屏幕键盘点 `8` 出 `88`；系统对话框/输入框偶发单字母双写；用屏幕键盘输 WiFi 密码实际变成 16 个 8，导致家庭 WiFi 一直认证失败（此时用 `nmcli device wifi connect "<SSID>" password "<密码>"` 直接连是成功的，说明 `ath12k/wcn7850` 驱动与密码都没问题）。
- **证据**：`evtest /dev/input/event2`（Novatek NT36532 Touchscreen，X 0..3199 / Y 0..2135）显示单次按压被拆成 2~3 个触点周期：按下 `TRACKING_ID=0` → 约 16 ms 后 `TRACKING_ID=-1` → 约 8 ms 后新 `TRACKING_ID` 再按下；`/tmp/plasma.log` 同时出现 `TouchPointPressed without previous release event` 和多次 `sendCommitString "8"`。
- **根因**：`drivers/input/touchscreen/novatek-nt36532-spi.c` 把“偶发 1~2 帧热图信号低于阈值”的空白帧直接当成抬手，释放全部触点。真实手指抬起之前只有一两帧抖动，而 Maliit 对每次按下提交一个字符。
- **修复**：新增 `NVT_BLANK_HOLD = 2`，在 `struct nvt_ts_data` 保存上一帧有效触点（`last_pos[]`、`last_count`）与连续空白帧数 `blank_cnt`。有效帧保存并清零；空白帧在 `was_touching && blank_cnt < NVT_BLANK_HOLD` 时按上次触点重发并保持按下，连续空白超过 2 帧才真正释放（抬手只多等约 25 ms）。改后原地备份 `.bak-pretouchfix`，补丁正本 `kernel/patches/0042-Input-novatek-nt36532-spi-hold-contacts-across-brief-blank-frames.patch`。
- **编译坑**：重启后平板 RTC 回到 1971 年，源码 mtime 看似“未来”，`make` 会直接跳过；先 `date -s "2026-12-28 06:12:00"`（连网时可用 `muyu-timesync`）并 `touch` 源文件后增量编译，得到 `7.4.0-muyu-slim #5 ... Mon Dec 28 06:12:07 CST 2026`。
- **镜像**：`/root/kernel-build/boot_touchfix.img`，62,140,416 B，SHA256 `9d19072779ac54d2351272df6214fcf6b9be19e2bbdf2518fc25c1a34ad96e68`；复用 `boot_kbd2.img` 前 4096 字节头（`header_size=1584` 不能动），只改 offset 8/12，已写入 `/dev/sde39`（`boot_b`）并回读校验。`boot_kbd2.img` 留作备份。重启后 `uname -a` 显示 `#5`，说明新内核已在 Slot B 生效。
- **验证方法**：屏幕键盘依次点 `8` 只出现一个 `8`；`evtest /dev/input/event2` 中一次触摸只对应一个 tracking id；用屏幕键盘输密码能一次连上已保存的 WiFi。

### 2.10 HyperOS 侧与双系统切换（Slot A）

- HyperOS 4.0.4.0 已用 **Magisk 31.1** root（`/data/adb/switch-slot` 仍可用）；旧的 **KernelSU Next** app/管理器已卸载，不要同时装两套 root。
- 控制中心磁贴：`dualboot/muyu-linux-tile`（包名 `com.muyu.ubuntutile`，`versionCode` 4 / `versionName` 2.2）显示名已改为「切换Linux」，点击写入 misc 切到 Slot B 后重启进 Ubuntu；Ubuntu 侧用 `muyu-reboot-android-gui` / `boot-android` 切回 Slot A。Android 端若磁贴消失，可在控制中心编辑页重新添加「切换Linux」。
- GitHub 仓库 `ygf-123/xiaomi-pad-7-pro-mainline-linux` 的 `dualboot/muyu-linux-tile/AndroidManifest.xml` 已同步该改名。

### 2.11 熄屏点屏唤醒 / 物理键盘抑制 / 候选词放大 / 托盘图标（2026-12-28 晚）

- **熄屏点屏不亮的根因**：`start-plasma` 写的 `/home/ygf/.config/powermanagementprofilesrc` 里 PowerDevil `idleTime=60`，到点发 DPMS off 把 `/sys/class/backlight/*/bl_power` 置为 `4`（`FB_BLANK_POWERDOWN`）；DRM panel `unprepare` 触发 `novatek-nt36532-spi.c` 的 `drm_panel_follower` 回调 `nvt_nt36532_do_suspend()` → `disable_irq(spi->irq)`，触摸屏不再上报任何事件，`pwrkey-daemon` 收不到唤醒输入；而 `pwrkey-daemon` 只写 `brightness`、不恢复 `bl_power`，形成死锁。
- **修复**：`start-plasma` 中 `powermanagementprofilesrc` 三档 `idleTime=0`（PowerDevil DPMS 彻底关闭，熄屏唯一由 `pwrkey-daemon` 只写 brightness=0 完成，panel 保持 prepared、触摸 IRQ 常开）；`pwrkey-daemon.py` 新增 `restore_dpms_on()`，启动和 `unblank_all()` 时把 `bl_power` 复位为 0。运行中要生效需重启 PowerDevil（`start-plasma` 下次启动自动读新配置）。
- **物理键盘已连接仍弹屏幕键盘**：`start-plasma` 移除 `KWIN_IM_SHOW_ALWAYS=1`；新增 `/usr/local/sbin/muyu-vkbd-guard.py`，检测 `/proc/bus/input/devices` 中真实键盘（`Xiaomi Keyboard` / 蓝牙键盘），存在时把 KWin `VirtualKeyboard.active` 置 false 禁止自动弹出，无物理键盘时置 true 恢复自动弹出。`run-kbd` 手动弹出时写 600s 宽限戳 `/run/user/1000/vkbd-manual-until`。**2026-12-30 彻底修复**（见 §2.16）：旧版把 `get_visible()==true` 也当作"用户要用键盘"而停止抑制，且以 ygf 运行时仍调 `runuser -u ygf`（非 root 被拒）导致 D-Bus 读写静默失败；现仅尊重手动宽限，且按 euid 直连会话总线，并改由 `muyu-vkbd-guard.service` 托管。
- **中文候选词太小**：新增 `/usr/local/sbin/muyu-maliit-fixes.sh`（start-plasma 每次启动幂等执行），把 Maliit `Keyboard.qml` 的 `wordRibbon` 高度从 `0.5*keyHeight` 提到 `0.95*keyHeight`、`WordRibbon.qml` 的 `font.pixelSize` 边距从 `4*top_margin` 降到 `2*top_margin`，原文件备份 `.orig-muyu`；同时修补 Plasma `manage-inputmethod.qml` 的 idle 状态为 `ActiveStatus`，恢复右下角托盘的键盘图标（旧版布局），`shownItems` 也补入了 `org.kde.plasma.manage-inputmethod` 与 `org.kde.kscreen`。

## 2.12 真睡眠（`s2idle`）、触摸唤醒补丁 0043/0044 与睡眠守护钩子（2026-12-28 深夜）

- **默认睡眠类型**：`muyu-init` 在开机时写 `s2idle` 到 `/sys/power/mem_sleep`。不默认用 `deep`（PSCI）的原因：`deep` 虽能进硬件深睡，但 WiFi/PCIe L2 链路抖动、remoteproc/rpmsg 重连等会在 3–7 秒提前叫醒，且恢复时键盘 MiAuth/remoteproc 报错较多；`s2idle` 下恢复干净。
- **内核补丁**（源码树 `/root/kernel-build/linux-7.4`，仓库 `kernel/patches/`）：
  - `0042`：空白帧保持触点（防重复按下）。
  - `0043`：`novatek-nt36532-spi` 在 probe 调 `device_init_wakeup`（`power/wakeup` 默认 enabled）；挂起时取消 `init_work`、释放触点、下发原厂命令 `0xBF,0x1E,...,0x05` + `0x13`（LPWG 模式）或 `0x11`（深睡，当 `power/wakeup=disabled`），`enable_irq_wake` 后靠 `irq_pm` 解掩（不手动 `enable_irq`）；`.suspend_late` 沿 `parent_data` 链清 TLMM+GICv3 pending；面板 `nt36532_unprepare` 不再拉 reset（`vddio` always-on）。唤醒后 `init_work` 重下 TDDI 固件并写 `{0x7B,0x02}` 恢复笔扫描。
  - `0044`：`hci_qca` 的 `qca_suspend` 遇到 `-ETIMEDOUT` 时打印告警并返回 0，不再中止整机 `s2idle`。
- **触摸点屏唤醒结论（已实测，勿再走弯路）**：
  - `0x13`（LPWG）在不做小米专有 THP 协同的情况下，本固件只静默不出手势中断：空闲 IRQ 归零、绝不自醒，但手指点屏也不产生 IRQ（内核 `#14` 计数实测增量为 0）。
  - `op_mode=2`（`0x04=0` + `0x19=1` + `0x01=2`）在**亮屏**时静止 0 IRQ、触摸即恢复中断，但在**关屏/挂起**后即便跳过 `enter_sleep_mode` 并在 `display_off` 后下发并排空帧，仍约 1–3 秒周期发 IRQ 自醒（IRQ 216 每轮 +11，`pm_wakeup_irq=216`）。
  - 因此现阶段真睡眠靠**电源键（IRQ 145，`Triggering wakeup from IRQ 145` 已实测）或 RTC 闹钟（IRQ 144，`rtcwake -m mem` 实测睡满 15s 准时醒）**唤醒；`pwrkey-daemon` 的“背光关但面板不挂起”摸屏即亮路径不受影响。
- **睡眠前后守护钩子** `/usr/local/sbin/muyu-sleep-hooks.sh`（借鉴 `yym108/xiaomi-pad-7-pro-mainline-linux` 的 `muyu-resume-watchdog.sh` 改写；2026-12-30 起重新挂回 `systemd-suspend.service.d/90-muyu-hooks.conf` 的 `ExecStartPre`/`ExecStartPost`，`post` 由独立 one-shot 单元 `muyu-resume.service` 在独立 cgroup 中同步执行，避免被 `systemd-suspend.service` 结束时清理子进程）：
  - `pre`：先 `flock` 互斥（等待上一轮 post 完全结束），停焦点笔桥，`bluetoothctl power off` 成功后解绑 `888000.serial`（从根上避免 `qca_suspend -110` 和 IBS 超时；若 power off 超时则不强解绑，交给 `0044` 兜底）。
  - `post`：先同步从 `/run/muyu-fake-sleep-bl` 恢复背光（防止电源键唤醒事件被内核消耗导致黑屏），再 `flock -n` 串行执行——重绑 `888000.serial`（绝不在 post 解绑）、等 `hci0` 注册后 `bluetoothctl power on`（必要时 `hciconfig up`）、重启 `focus_pen_ble.py`；若 USB gadget `g1` 存在而 UDC 非 `configured`，重置 `dwc3-qcom` 并重挂 UDC、恢复 `usb0 172.16.42.1/24`，保住 SSH 生命线。
- **yym108 仓库对照结论**：`ygf-123` 内核基础补丁 `0001`–`0040` 与 `yym108` 同源（共享提交 `de876fa`），触控/焦点笔/磁吸充/DP AltMode 驱动已在用，不需重搬。`yym108` 同样未完成点屏 LPWG 唤醒与 USB-C OTG Host；其 `focus_pen_ble.py` 原生 L2CAP ATT 直连方案（句柄 `0x2E`/`0x2A` 写 `pen_ble_state`）已是我们当前 `/usr/local/bin/focus_pen_ble.py` 的核心实现。`0043` 生成的内核为 62,205,952 B，`boot_stable_21.img`（`#21`）SHA256 `99e0446b1740f84895a9140a858f3061582c125a1e207de79003389fe26e5867`。

## 2.13 Hermes Agent 安装与国内镜像、开机自启（2026-12-28）

- 安装于普通用户 `ygf` 下：代码目录 `/home/ygf/.hermes/hermes-agent`，命令入口 `/home/ygf/.local/bin/hermes`。
- 国内加速：git 走 `gh-proxy` 前缀加速 GitHub，PyPI 走阿里云镜像，npm 走 npmmirror，后续更新也可直接走镜像。
- 非 systemd 开机自启：`/usr/local/sbin/muyu-hermes-autostart.sh`（启动网关并保活）由 `/usr/local/sbin/start-plasma` 调用，随 Plasma 启动拉起。
- 电源管理/系统时间：系统默认睡眠已改为 `s2idle`（`/sbin/muyu-init` 设置 `mem_sleep`）；开始菜单睡眠与 Hermes/其它后台任务互不冲突（睡眠前停焦点笔桥与蓝牙 UART，唤醒自动恢复）。

## 2.14 完整 systemd PID 1 迁移（2026-12-30）

- **实现方式（无需重编内核）**：`/root/kernel-build/initramfs_root/init` 本就预留 systemd 分支 `[ -x /mnt/newroot/usr/lib/systemd/systemd ] || [ -L /mnt/newroot/sbin/init ]` → `exec /sbin/switch_root /mnt/newroot /sbin/init`。只需 `chmod 755 /usr/lib/systemd/systemd` 并建 `/sbin/init -> /usr/lib/systemd/systemd`，重启后 PID 1 即为 systemd；内核与 `boot_b` 镜像未改（`boot_stable_21.img` 仍是 `#21`）。
- **回滚**：`rm -f /sbin/init && chmod 644 /usr/lib/systemd/systemd` 后重启，initramfs 自动退回旧 `chroot ... /sbin/muyu-init` 分支；必要时 HyperOS 侧「切换Linux」磁贴 / `fastboot --set-active=a` 仍可用。
- **单元清单**（均在 `ubuntu/rootfs/etc/systemd/system/`，`systemd-analyze verify default.target` 通过、冷启动 `systemctl --failed` 为 0）：
  - 自带服务：`dbus`、`systemd-logind`、`systemd-udevd` + `systemd-udev-trigger`、`NetworkManager`、`ssh.socket`、`bluetooth`；`systemd-timesyncd` 已 mask（PMIC RTC 不可写，改用 HTTP Date 对时）；`seatd` 与 `getty@tty1` 已禁用。
  - 自定义服务：`muyu-early-setup`（权限/shadow 组/uevent replay，替换 `muyu-init` 前段）、`muyu-timesync`、`muyu-net`、`muyu-udhcpd`（保住 usb0 `172.16.42.3` DHCP 租约）、`pwrkey-daemon`、`setup-audio`、`muyu-audio-server`、`muyu-pen-charger-lite`、`focus-pen-ble`、`muyu-kbd-auth`、`muyu-ir-spi`、`muyu-hermes-autostart`、`muyu-desktop`。
- **关键适配**：
  - `/etc/pam.d/runuser` 增加 `pam_env.so conffile=/etc/security/pam_env_muyu.conf`（注入 `XDG_SEAT=seat0`/`XDG_VTNR=1`/`XDG_SESSION_TYPE=wayland`/`XDG_SESSION_CLASS=user`）+ `pam_systemd.so`，真实 logind 为 ygf 建立 `Seat=seat0, Type=wayland, Active=yes` 会话，KWin 才能通过 `TakeDevice` 打开 `/dev/dri/card0`。`start-plasma` 在 `/run/systemd/system` 存在时改用真实 `XDG_SESSION_ID`、不启动旧的 `muyu-logind-bridge.py`；非 systemd 时仍保留旧路径以便回滚。
  - `user@1000.service` 自带的 `pipewire` / `pipewire-pulse` / `wireplumber` 已按用户级 mask（`/home/ygf/.config/systemd/user/` 下的 `/dev/null` 符号链接，Windows 侧不入库校验，仅文档记录），避免与自定义 `muyu-audio-server`（`wireplumber-alsa-only.conf`）抢 socket；实测单一 PipeWire 栈与 `alsa_output.platform-sound.HiFi__hw_XiaomiPad7Pro_0__sink` 正常。
  - `/etc/systemd/logind.conf.d/99-muyu.conf` 把 Power/Suspend/Hibernate/Lid 键全设 `ignore`，由 `pwrkey-daemon` 接管。2026-12-30 按用户选择（假睡眠待机耗电偏高）撤掉 `systemd-suspend.service.d/override.conf` 与 hibernate override（备份在 `/root/sleep-config-backup-20261230/`），恢复默认 `/usr/lib/systemd/systemd-sleep suspend`，即 `systemctl suspend` / KDE 菜单睡眠为**真 `s2idle`**（按电源键唤醒）；`pwrkey-daemon` 的空闲/合盖关背光仍是摸屏即亮。详见 §2.15。
- **冷启动实测**：PID 1 `systemd`，0 failed units，`graphical.target` active，KWin+Plasma+音频+蓝牙+触摸 IRQ+`usb0 172.16.42.1`+北京时间均正常，Hermes 等后台服务已由 systemd 管理。

## 2.15 切回真 s2idle 降低待机耗电（2026-12-30）

- **原因**：关背光假睡眠不进内核挂起，面板/SoC/DDR/无线全带电，用户反馈待机耗电偏高；权衡后选择真 `s2idle`（接受按电源键唤醒、放弃摸屏唤醒）。
- **配置**：删除两个假睡眠 override；新增 `systemd-suspend.service.d/90-muyu-hooks.conf`（`ExecStartPre=/usr/local/sbin/muyu-sleep-hooks.sh pre`，`ExecStartPost=/usr/bin/systemctl --no-block start muyu-resume.service`）与 `muyu-resume.service`（`Type=oneshot`，同步执行 `muyu-sleep-hooks.sh post`）。`post` 分支去掉 `setsid nohup ... &` 后台包装——原先后台进程处于 `systemd-suspend.service` 同一 cgroup，unit 结束时被 systemd 清理，导致唤醒后蓝牙 UART 未重绑；改由独立单元执行后不再被杀。
- **实机验收**：`systemctl --no-block suspend` → 用户按电源键唤醒；`/sys/kernel/debug/suspend_stats` `success: 1, fail: 0`，`journalctl -u systemd-suspend.service` 显示 `01:15:24 Performing sleep` → `01:15:41 System returned from sleep`；唤醒后背光恢复 `500`/`bl_power=0`、`usb0 172.16.42.1` 在、`focus_pen_ble.py` 在跑、`systemctl --failed` 为 0。首次测试暴露蓝牙未恢复后修复钩子并单独 `systemctl start muyu-resume.service` 验证：`hci0 UP RUNNING`、`888000.serial` 已绑定、`/run/muyu-bt-unbound` 已清除。
- **回滚假睡眠（摸屏即亮）**：恢复 `/root/sleep-config-backup-20261230/` 中的两个 `override.conf` 到 `/etc/systemd/system/systemd-{suspend,hibernate}.service.d/`，删掉 `90-muyu-hooks.conf` 并 `systemctl daemon-reload`。

## 2.16 物理键盘抑制与 Windows 式托盘修正（2026-12-30 夜间）

- **物理键盘仍弹触摸键盘（已修复并实测）**：
  - 根因一：守卫里 `elif manual_grace() or get_visible(): want = active`，任何意外弹出的 Maliit 都会被当成"用户主动要键盘"，使 `active` 永久保持 true；
  - 根因二：`qdbus()` 无条件经 `/usr/sbin/runuser -u ygf` 调用，而 `runuser` 拒绝非 root 调用者（`runuser: 非 root 用户不能使用`），所以以 ygf 运行的守卫 D-Bus 读写全静默失败；
  - 修复：仅 `manual_grace()` 可覆盖物理键盘抑制；按 `os.geteuid()` 决定直连会话总线还是 `runuser -u ygf`；新增 `muyu-vkbd-guard.service`（`User=ygf`，`Restart=always`）托管，`start-plasma` 检测到该 unit active 时不再重复拉起。
  - 实测（uinput 模拟 `Xiaomi Keyboard` 插拔）：插入 → `active=true→false`、`visible=false`，日志 `phys_kbd=True vkbd_active=False`；拔出 → `active` 恢复 true，`phys_kbd=False vkbd_active=True`。
- **托盘图标（Windows 式）**：`org.kde.plasma.systemtray` + `org.kde.plasma.private.systemtray`（隐藏区）+ `org.kde.StatusNotifierHost` 本就是原生 Windows 式托盘（右侧箭头展开/收起隐藏图标，支持拖入拖出）。此前 `shownItems` 漏了 `org.kde.plasma.networkmanagement`（WiFi）、`hiddenItems` 为空导致无收纳项与箭头、面板被压到 34px。现改为 `shownItems=battery,networkmanagement,volume,bluetooth,notifications`，`hiddenItems=manage-inputmethod,kscreen,clipboard,devicenotifier,keyboardlayout`，`thickness=42`，并把 `start-plasma` 重启桌面时设置的面板高度 `68` 同步改为 `42`。
- **QQ 登录后托盘图标不显示（根因与修复，2026-12-30 夜间）**：真正根因不是面板布局，而是会话总线上**没有 `org.kde.StatusNotifierWatcher`**——`kded5` 仅自动加载了 `desktopnotifier`，`statusnotifierwatcher.so` 虽存在但缺少 kded 自动加载元数据，导致所有 SNI 客户端（QQ 等）都注册不到托盘。`qdbus org.kde.kded5 /kded loadModule statusnotifierwatcher` 后 Watcher 上线（`IsStatusNotifierHostRegistered=true`），重启 QQ 即注册 `:1.346/StatusNotifierItem`（`Status=Active`、`Category=ApplicationStatus`），截图确认右下角出现 QQ 企鹅图标以及电池/WiFi/蓝牙/声音与隐藏区箭头。持久化两处：`/home/ygf/.config/kdedrc` 写 `[Module] statusnotifierwatcher=true`，`start-plasma` 在 plasmashell 启动后轮询调用 `loadModule statusnotifierwatcher`（幂等，防重启后失效）。QQ 消息来时 `Status` 变 `NeedsAttention` 触发图标闪烁（SNI 标准行为，待实际消息验证）。
- **托盘占空间过大 / 时间日期移至最右（2026-12-30 夜间）**：
  - Plasma 5.27 的 `org.kde.plasma.private.systemtray` **不支持像 Windows 那样在面板上拖动图标重排或拖入隐藏区**（`main.qml` 的 `DnD.DropArea` 仅接收外部拖入的 plasmoid 服务名，`tasksGrid` 用 `SortFilterModel` 固定展示 `ActiveStatus` 项）。自定义原先只能靠托盘配置页的「显示/隐藏/自动/禁用」下拉与 `shownItems`/`hiddenItems`（2026-12-30 深夜已通过 QML 改造实现拖拽排序/隐藏/显示，见 §2.21）。
  - 时间日期移到最右：面板 `[Containments][2][General] AppletOrder` 由 `3;4;7;8;5` 改为 `3;4;8;5;7`（clock 置于 systemtray 之后），截图确认 `1:46 / 2026/12/30` 在最右端。
  - 精简常显图标：Plasma 5.27 会把 `clipboard`、`notifications`、`devicenotifier` 等 applet 强制重建，且只要 `status=Active` 就无视 `shownItems`/`hiddenItems` 顶到面板上（`muyu-maliit-fixes.sh` 原来还强制输入法图标 `ActiveStatus`）。最终由 `muyu-maliit-fixes.sh` 开机幂等地将这 4 个 applet 的 QML `status` 改为 `HiddenStatus`（带 `// muyu: hide from panel to save space` 标记，备份 `.orig-muyu`），同时 `shownItems` 只留 battery/networkmanagement/volume/bluetooth、`iconSpacing=1`、`scaleIconsToFit=false`。实测右下角从 9 个图标减至 **QQ、电池、蓝牙、WiFi、声音 + 隐藏箭头**，任务栏空间明显释放；左侧「屏幕键盘」按钮与 `run-kbd` 仍可正常唤起 Maliit。

## 2.17 分级睡眠：黑屏 5 分钟后自动进真 s2idle（2026-12-30）

- **原因**：§2.15 虽把 `systemctl suspend`/KDE 菜单睡眠切回真 `s2idle`，但空闲/合盖仍只由 `pwrkey-daemon` 关背光，从不自动挂起；KDE PowerDevil `AutoSuspendAction=0`。日常熄屏时 SoC/DDR/触摸/QQ/Hermes/30 个 systemd 服务全带电，CPU 仍在 0.48–2.8 GHz，用户反馈比安卓耗电明显。
- **实现**：`/usr/local/bin/pwrkey-daemon.py` 增加 `AUTO_SUSPEND_SEC=300`（备份 `.bak-20261230-autosuspend`）。黑屏且无输入达到阈值后调用 `systemctl --no-block suspend` 进真 `s2idle`；重试间隔 ≥60s，由 `muyu-resume.service` 在唤醒后恢复背光，daemon 检测到背光恢复即重置 `off`/`blank_since`，避免二次挂起。可用 `/run/muyu-auto-suspend-sec`（整数秒，0 禁用）临时调阈值，或建 `/run/muyu-no-auto-suspend` 临时禁止自动睡眠。
- **效果**：短时拿起仍摸屏即亮（前 5 分钟假睡眠），久置无操作自动真睡省电；久置后需按电源键唤醒。合盖（`lid_closed`）不触发自动真睡，避免保护壳/键盘盖霍尔 latch 误判。
- **实机验收**：测试阈值 15s → `/tmp/pwrkey-autosuspend.log` 记录 `triggered after 15s blank`，`journalctl -u systemd-suspend.service` 显示 `13:12:17 Performing sleep` → `13:12:56 System returned from sleep`，`suspend_stats success: 1, fail: 0`；唤醒后背光 `500`/`bl_power=0`、`usb0 172.16.42.1`、蓝牙 `Powered: yes`、`focus_pen_ble.py` 在跑、0 failed units。阈值已恢复默认 300s。

## 2.18 焦点笔吸附自动连接 + 反充 bug 修复（2026-12-30）

- **反充误关 bug**：`muyu-pen-charger-lite.py` 把系统上报的 `pen_soc=255`（电量未知/未读到）直接写进状态并参与 `pen_soc >= 100` 判断，吸附 15 秒后误判「100% 充满」写 `reverse_chg_mode=0` 关掉 Qi TX，导致笔吸上了却没充起来、也没电发 BLE 广播。修复：仅 `0 <= pen_soc <= 100` 视为有效电量，否则置 `-1`，且 100% 切断条件限 `0 <= pen_soc <= 100`（备份 `.bak-20261230-soc255`）。修复后实测吸附：`reverse_chg_mode=1`、`pen_soc=98~100`、`tx_vout=6283mV`、`tx_iout=243mA`（约 1.5W），取下/吸附边沿正常。
- **吸附自动连接守护**：新增 `/usr/local/bin/muyu-pen-auto-connect.py` + `muyu-pen-auto-connect.service`（enabled）。监听 `pen_hall3` 的 1→0 吸附边沿与 `pen_place_err` 归零边沿：若已有 `/etc/muyu/pen_mac` 则立即 `systemctl restart focus-pen-ble.service` 重建 L2CAP ATT 压感/侧键连接；若没有 MAC 则启动 20s BLE LE 扫描，按名称（含 `Xiaomi Focus Pen`/`P81c`/`小米焦点`/`触控笔` 等）发现笔并写入 `/etc/muyu/pen_mac` 后重启桥。取下时刻意保持 BLE 连接，保证拿起即写。写 `/run/muyu-pen-connect-now` 可手动触发一次扫描。`focus_pen_ble.py` 同步扩充中文名称匹配（备份 `.bak-20261230-autoconnect`）。
- **已闭环（MAC 已取得）**：Linux 侧主动 BLE 扫描收不到广播，但 Android/HyperOS 侧有现成配对记录：`adb shell "su -c 'grep -i -A8 \"Focus\" /data/misc/bluedroid/bt_config.conf'"` 得到笔的 BLE MAC（`Name = Xiaomi Focus Pen`，`DevType=2` LE），已写入设备本地 `/etc/muyu/pen_mac`（不入库，SHA256SUMS 不含该文件）。实测：`focus-pen-ble` 启动后 `bluetoothctl info` 显示 `Connected: yes`，日志 `connected to <笔MAC> (native L2CAP ATT)`；`bluetoothctl disconnect` 后触发 `/run/muyu-pen-connect-now`，auto-connect 日志 `manual: reconnect saved MAC <笔MAC>`，2 秒内恢复连接，`pen_ble_state` 写入 `0 0 0` 空闲状态。笔尖压感/侧键真实数值仍需用户实际书写/按键复测。
- **安卓侧参考**：`adb shell dumpsys bluetooth_manager` 里地址被脱敏为 `XX:XX:XX:XX:5E:74`，完整 MAC 需 root 读 `/data/misc/bluedroid/bt_config.conf`（HyperOS 17，Magisk `su` 可用）。切系统：`adb reboot bootloader` → `fastboot set_active b` → `fastboot reboot` 约 30s 回 Linux（SSH 172.16.42.1）。

## 2.19 焦点笔吸附弹窗 + 隐藏托盘电量图标（2026-12-30）

- **吸附弹窗**：`/usr/local/bin/muyu-pen-popup.py`（GTK3，以 ygf 运行）在屏幕顶部居中显示 320x92 圆角白色卡片：笔图标 + 「小米焦点笔」+ 电量百分比（如 `98%`，未知时 `--`）+ 状态文字（`正在充电` 绿色 / `已充满` / `未在充电`），3.2 秒自动关闭。由 `muyu-pen-ui.py` 监听 `/run/muyu-pen-charger.json` 的 `attached` 上升沿触发（等 `pen_soc` 有效最多 2.5s，边沿吸附时默认按「正在充电」显示）；手动触发 `touch /run/user/1000/muyu-pen-popup-now`。
- **顶部/无边框/不占任务栏**：KWin 5.27 规则 `/home/ygf/.config/kwinrulesrc` 新增 `[penpopup]`：按 `wmclass=muyu-pen-popup`（Exact）+ `title=muyu-pen-popup` 匹配，强制 `noborder/above/skiptaskbar/skippager/skipswitcher/acceptfocus=false`、`position=506,14`（逻辑屏 1333x890，x 居中）、`positionrule=2`。修改后 `qdbus org.kde.KWin /KWin reconfigure` 生效。
- **隐藏托盘电量图标**：`/usr/local/bin/muyu-pen-ui.py` 常驻（start-plasma 自启，ygf）：轮询 charger.json，注册 `org.kde.StatusNotifierItem`（`org.kde.muyu.PenTray`，`Status=Passive` 进隐藏区）显示 64x64 电池图标：白描边 + 电量填充（充电绿 / 非充电蓝 / <20% 红）+ 白色数字百分比，ToolTip「小米焦点笔 · 98% · 正在充电」；左键点击图标弹一次当前电量弹窗。注意 SNI `IconPixmap` 需 **大端 ARGB（A,R,G,B）** 字节序，KDE 端 `ntohl` 后按 `QImage::Format_ARGB32` 解析（小端 BGRA 会显示成错色方块）；面板为深色，图标用浅色描边/白字。
- **验证**：`qdbus org.kde.StatusNotifierWatcher /StatusNotifierWatcher ... RegisteredStatusNotifierItems` 返回 `org.kde.muyu.PenTray/StatusNotifierItem`；Active 测试截屏确认电池图标渲染正确，切回 Passive 后托盘主区不再显示（仅隐藏区箭头内）；真实吸附日志 `13:47:33 attach edge detected` → `13:47:34 popup soc=91 charging=True`、`13:48:34 popup soc=99 charging=True`，截屏确认顶部小卡片外观。仓库同步 `muyu-pen-ui.py`、`muyu-pen-popup.py`、`kwinrulesrc`、`start-plasma`，SHA256SUMS 96 项校验通过。

## 2.20 可配置的自动睡眠时间 + 睡眠前自动锁屏（2026-12-30）

- **背景**：KDE「系统设置 → 电源管理」里自动挂起被禁用（`powermanagementprofilesrc` 的 `AutoSuspendAction=0`、DPMS `idleTime=0`，§2.11），页面不提供「熄屏后多久睡眠」；之前的 300s 阈值写死在 `pwrkey-daemon.py` 且临时覆盖文件在 `/run`，重启即失效。
- **持久配置**：`/home/ygf/.config/muyu-power.conf`（ygf 所有）：
  ```
  auto_suspend_minutes=5   # 熄屏后多少分钟进入 s2idle，0=不自动睡眠，上限 240
  lock_on_suspend=true     # 进入睡眠前是否自动锁屏
  ```
  `pwrkey-daemon.py` 每轮循环读取，改动即时生效（配置变化会在 `/tmp/pwrkey-autosuspend.log` 记 `config auto_suspend=Ns lock_on_suspend=0/1`）；`/run/muyu-auto-suspend-sec`（秒级）与 `/run/muyu-no-auto-suspend` 仍优先，供测试/临时禁用。
- **设置窗口**：`/usr/local/bin/muyu-power-settings.py`（GTK3，KDE Wayland 下可用）+ 应用菜单入口 `/usr/share/applications/muyu-power-settings.desktop`（「睡眠设置」，设置分类；开始菜单搜索「睡眠」也能找到）。界面：熄屏后分钟数用**大号 − / + 按钮**（`Gtk.Button`，不再用 `Gtk.SpinButton`，避免触摸长按连发/数值与保存值不同步）+ 快捷档位 `5/10/15/30/60 分钟` 与 `不睡眠`（0=不自动睡眠）、说明与当前值提示、`进入睡眠前自动锁屏` 复选框；状态以 `self.minutes` 单一来源同步显示、提示与配置；改动即时写入配置并提示「已保存，立即生效」；若存在 `/run/muyu-auto-suspend-sec` 覆盖会在界面显示黄色提醒。
- **睡前锁屏（2026-12-30 深夜修正）**：自动挂起触发时若 `lock_on_suspend=true`，先调用 `lock_session()`（`runuser -u ygf -- qdbus org.kde.screensaver /ScreenSaver Lock`，记录 `/tmp/pwrkey-lock.log`），随后 `wait_screen_locked(5s)` 轮询 `org.kde.screensaver /ScreenSaver GetActive` 直至返回 `true` 再 `systemctl --no-block suspend`（原先固定 sleep 0.8s 会在锁屏界面还没起来时就挂起，唤醒后可能黑屏/锁屏没生效）；`/run/muyu-fake-sleep-bl` 写入当前亮度供唤醒脚本恢复背光。另 `start-plasma` 写入的 `kscreenlockerrc` 改为 `LockOnResume=true`（KDE 原生「恢复时锁定」）。
- **验收**：控件信号（spin 7/0、复选关/开）→ 配置写入/还原正确、提示文字更新、daemon 日志立即跟随（`lock_on_suspend` 0↔1、`auto_suspend` 60s/300s）；自然熄屏 + `/run/muyu-auto-suspend-sec=10` 测试：22:02:36 `/tmp/pwrkey-autosuspend.log` 记录 `triggered after 10s blank lock=1`，`journalctl` 见 `runuser ... session opened for user ygf`（锁屏 D-Bus 调用）；随后系统进入 s2idle（`usb0` SSH 断开）。**后续实测（22:25，15s 阈值）**：日志 `22:25:29 triggered after 15s blank lock=1 locked=1`、`22:25:28 lock rc=0`、`/run/muyu-fake-sleep-bl=500`；22:26:30 按电源键唤醒后 `PM: suspend exit`、`muyu-resume.service` 完成、背光恢复 `brightness=500/bl_power=0`、`qdbus org.kde.screensaver /ScreenSaver GetActive` 返回 `true` 且 `kscreenlocker_greet --immediateLock` 在运行（停在锁屏，需密码解锁）。**踩坑记录**：22:02 那次唤醒后黑屏，是因为旧逻辑挂起前屏幕已被 blank 到 0 且没写亮度恢复文件，用户长按电源键触发硬件复位重启（日志中止、开机时间重置、`/run` `/tmp` 清空），不是睡眠本身崩溃；本轮已修复。之前 `/run/muyu-auto-suspend-sec` 测试残留已删。
- **同步**：仓库新增 `muyu-power-settings.py`、`muyu-power-settings.desktop`、`muyu-power.conf`，更新 `pwrkey-daemon.py`；`SHA256SUMS` 107 项校验通过（并把上一轮未入账的托盘 DnD 待部署文件一并纳入清单）。

## 2.21 托盘拖拽自定义（Windows 式：排序/拖入隐藏/拖出）+ 显示桌面移到最右（2026-12-30 深夜）

- **需求**：像 Windows 一样拖动右下角托盘图标自定义顺序、拖出面板即收进隐藏区、从隐藏弹窗拖出即回到托盘；并把右下角最左边的「显示桌面」方块移到最右。
- **实现（Plasma 5.27 原生不支持，改 QML + 辅助守护）**：
  - `/usr/local/share/muyu/tray-dnd/`（由 `muyu-tray-dnd.sh` 幂等覆盖安装到 `/usr/share/plasma/plasmoids/org.kde.plasma.private.systemtray/contents/ui/`，原文件备份 `*.orig-muyu-tray`）：`main.qml` 新增 `Instantiator` 镜像 `nativeInterface.systemTrayModel` 每个 item（含 `trayMirrorById`、`trayVisibleList`/`trayHiddenList` 两个有序 `ListModel`、`syncTrayList` 增量同步、按 `shown/hidden` 顺序排序）；`HiddenItemsView.qml` 用有序模型；`items/AbstractItem.qml` 长按/移动超 12px 进入拖拽、松手提交，`MouseArea` 提高 `z:1` 使它盖在 plasmoid 子控件上层（否则电池/音量等 plasmoid 的点击被内部 MouseArea 吃掉），点击/滚轮/右键仍走原代理信号转发；`items/ItemLoader.qml` 接受镜像对象；`items/StatusNotifierItem.qml` 把原大写角色改成小写镜像属性（`model.Service/Id/Title/Icon/...` → `model.service/notifierId/notifierTitle/icon/iconName/...`，QML 不允许大写属性名）；`TrayDragGhost.qml` 拖动浮标 + 「松手隐藏到托盘」/「松手移到托盘显示」提示。
  - `/usr/local/bin/muyu-tray-order.py`：本机 `127.0.0.1:38765` HTTP 小服务，`GET/POST /order` 读写 `/home/ygf/.config/muyu-tray-order.json`（Plasma 5.27 QML 写 `Plasmoid.configuration.shownItems` 只改内存不落盘，所以用外部文件持久化）；`start-plasma` 里随桌面自启。
  - **踩坑**：① QML 属性不能大写开头，需给委托改用小写角色；② `AbstractItem.qml` 原第 18-19 行 `hiddenTasks.cellHeight` 在 main.qml 作用域未定义（隐藏区才会定义），改用 `root.hiddenLayout` 并判空；③ tabletMode 下 autoSize 的 `itemSize` 原依赖 `root.width`，而 `root.width` 又来自 `mainLayout.implicitWidth`→`cellWidth`→`itemSize`，初始化宽度 0 时会把托盘锁成小圆点（偶发），改为只用面板厚度 `gridThickness / rowsOrColumns` 计算后稳定；④ `beginTrayDrag` 原用 `item.isActive`（AbstractItem 无此属性）导致 mode 恒为 hidden，改为 `item.inVisibleLayout ? "visible" : "hidden"`。
- **验证（uinput 虚拟指针 `/dev/uinput`，物理坐标=逻辑×2.4）**：托盘内把音量拖到最左 → JSON `shown` 更新且面板顺序变化；把 WiFi 向上拖出面板 → 进 `hidden` 且面板消失；点 `^` 打开隐藏弹窗把「网络」拖出弹窗 → 回到 `shown` 末尾、弹窗自动收起；`http://127.0.0.1:38765/order` 返回 200；重启 plasmashell 后顺序保持（连续重启 3 次图标尺寸稳定）。最终用户可见顺序恢复 `电池 → 蓝牙 → WiFi → 音量`，隐藏区 `通知 / 小米焦点笔 / 显示器配置`。
- **显示桌面移到最右**：`/home/ygf/.config/plasma-org.kde.plasma.desktop-appletsrc` 面板 `AppletOrder=3;4;5;7;8`（原 `3;4;8;5;7`），即 kickoff、icontasks、systemtray、digitalclock、showdesktop；该文件已同步回仓库。
- **同步**：`SHA256SUMS` 107 项校验通过（设备本地 `pen_mac` 不入库）（含全部 tray-dnd 文件、`muyu-tray-dnd.sh`、`muyu-tray-order.py`、`start-plasma`、`pwrkey-daemon.py`、appletsrc）。

## 2.22 睡眠锁屏竞态修复：唤醒后「桌面点不动 / 触摸失效」（2026-12-30 22:40）

- **现象**：22:26 按电源键从 s2idle 唤醒后，屏幕显示桌面但不是正常可用的锁屏，触摸完全无反应（用户在桌面点不动，系统 `org.kde.screensaver /ScreenSaver GetActive=true`、`kscreenlocker_greet --immediateLock` 仍在运行）。
- **定位**：`/tmp/plasma.log` 出现 70 次 `kwin_core: Detected a touch move that never has been down, discarding` + 2 次 `Detected a touch that never started`。对照 KWin 5.27.11 源码（`src/wayland/seat_interface.cpp:1079/1119`）：`notifyTouchDown()` 在 `!focusedTouchSurface()` 时直接 return（`globalTouch.ids` 无记录），随后的 motion/up 就报这两条；锁屏态下 `LockScreenFilter`（`src/input.cpp`）仅在 `touchSurfaceAllowed()` 为真时转发触摸，而 `focusedTouchSurface` 来自 `findToplevel()` —— 锁屏时只接受 `isLockScreen() && readyForPainting()` 的窗口。即：锁屏窗口未就绪 → 触摸全部丢失、屏幕停留在下层桌面/壁纸。
- **根因**：`pwrkey-daemon.py` 自动挂起前 `lock_session()` + `wait_screen_locked()` 只等 `GetActive=true`（KSldApp 进入 `AcquiringLock` 就立即返回 true，此时 greeter 进程可能还没启动/首帧未呈现），再 `sleep 0.3` 就冻结系统。22:25 那次 0.3s 后即进入 s2idle，`kscreenlocker_greet` 在启动中途被冻结，唤醒后锁屏表面一直未就绪。不是「锁屏本身不工作」，是锁屏与挂起之间的竞态。
- **修复**：`pwrkey-daemon.py` 新增 `_greeter_pid()` 与 `wait_lock_screen_shown(proc_timeout=8.0, settle=2.5)`：`GetActive=true` 后再等 `kscreenlocker_greet` 进程出现，并在此基础上再 settle 2.5s 才写 `/run/muyu-fake-sleep-bl` 并 `systemctl --no-block suspend`；日志追加 `greeter=1/0`（`/tmp/pwrkey-autosuspend.log`、`/tmp/pwrkey-lock.log`）。去掉原来的 `sleep 0.3`。
- **本次处置**：坏掉的会话无法软解锁（`SetActive false` 返回 false；`Lock` 无效），先杀 `kscreenlocker_greet` 后 kwin/plasmashell 也随之退出（整个用户会话结束），改用 `systemctl restart muyu-desktop.service`（内部 `switch-desktop kde` → `start-plasma`）拉起重启全新会话即恢复（**以后同类故障直接 `systemctl restart muyu-desktop`，不要单独 kill greeter**）；重启前清掉残留 `/run/user/1000/wayland-0*`、`/tmp/.X11-unix/X0`、`/tmp/.X0-lock`。新会话启动后 `muyu-lock-on-boot.py` 正常锁屏，用户输入密码解锁成功（`GetActive=false`）；触摸屏设备状态干净（`BTN_TOUCH=0`）。
- **同步**：`pwrkey-daemon.py` 已部署并 `systemctl restart pwrkey-daemon.service`，日志 `config auto_suspend=300s lock_on_suspend=1`；测试阈值 `/run/muyu-auto-suspend-sec=15` 待复测后删除。
- **对照验证（23:03–23:08，先锁屏约 50s 再睡）**：手动 `Lock` → 等锁屏稳定 → `systemctl suspend`（RTC 无关，`23:04:01` 进 `s2idle`、`23:04:48` 唤醒）。唤醒后：虚拟键盘注入触发 PAM 校验、虚拟指针可移动光标；用户手指触摸 7 次全部在 `/dev/input/event2` 正常上报（`BTN_TOUCH 1/0`、`ABS_MT_TRACKING_ID`、`ABS_MT_POSITION_X/Y`，每次 0.11–0.36s），`maliit` 虚拟键盘弹出、`GetActive=false` 已解锁，`/tmp/plasma.log` 0 条触摸告警。→ **锁屏稳定后再睡，唤醒后触摸/键盘/解锁链路全程正常**；问题确认集中在「锁屏刚发起几秒内就冻结」的竞态。
- **23:12 加强修复**：复查旧日志发现 22:42/22:52 两次 `greeter pid=17012 up after 0.0s` 是误判——旧 `_greeter_pid()` 用 cmdline 子串扫描，把含 `kscreenlocker_greet` 字样的远程 ssh/pgrep 命令也当成了 greeter（所以那两次其实仍只等了 ~3s，等于没等）。改为：① `_greeter_pid()` 按 `/proc/<pid>/exe` 指向 `.../libexec/kscreenlocker_greet` 精确识别；② 新增 `_kwin_session_id()`（读 `kwin_wayland` 的 `XDG_SESSION_ID`）与 `_locked_hint_true()`（`loginctl show-session <id> -p LockedHint == no`→`yes`，对应 `KSldApp::lockScreenShown()`，即 KWin `LockScreenPresentationWatcher` 在锁屏窗口首帧 `framePresented` 或 1s 兜底计时后触发）；③ `wait_lock_screen_shown(total_timeout=15.0, hint_wait=6.0, settle=3.0)`：等 greeter 真实进程 + `LockedHint=yes`（最多等 6s），之后再 settle 3s；日志输出 `lock_wait: greeter pid=... at Xs lockedhint=yes@Ys settle=3.0s total=Zs`。已部署重启并重新设 `/run/muyu-auto-suspend-sec=15` 待复测（临时文件 `/etc/muyu/no-boot-lock` 暂留，验完删除）。

## 2.23 真正根因：守护脚本用 `runuser` 调会话总线 → 新建 logind 会话 → KWin 丢失 DRM master（2026-12-30 23:20）

- **症状**：按 15s 阈值复测后屏幕全黑；充电提示音正常；`GetActive=true`、`kscreenlocker_greet` 存活；`/tmp/plasma.log` 出现 `kwin_wayland_drm: Setting dpms mode failed!`；`/sys/class/drm/card0-DSI-1/dpms=Off`、`enabled=disabled`、`/sys/kernel/debug/dri/0/crtc-0/status` 为 `crtc:106 width:0 height:0`；让 KWin 截屏（`ScreenShot2`）24s 超时（合成器不再出帧）。
- **定位过程**：打开 `/sys/module/drm/parameters/debug=0x1f` 后 `kscreen-doctor --dpms on`，dmesg 显示 `comm="kwin_wayland" ... DRM_IOCTL_MODE_ATOMIC ... ret=-13`（`-EACCES`）。对照内核源码：7.4 内核 `DRM_IOCTL_MODE_ATOMIC` 已带 `DRM_MASTER` 标志（`drivers/gpu/drm/drm_ioctl.c`），非 master 直接 `-EACCES`。查看 `/sys/kernel/debug/dri/0/clients`：故障时 `systemd-logind master=n`、`kwin_wayland master=n`（没人持 master）；正常会话里 `systemd-logind master=y`（其打开的 drm_file 经 SCM_RIGHTS 共享给 KWin 使用）。
- **根因**：`pwrkey-daemon.py::_screensaver_dbus()` 用 `runuser -u ygf -- ... qdbus org.kde.screensaver`，`runuser` 走 PAM → `pam_systemd` 在 seat0 新建一个 ygf 的 logind 会话（journal 可见：`New session c12/c13` 对应 23:15:57/58 的 `Lock`+`GetActive` 两次调用；`c14/c15` 对应 23:22:52；更早 `c4/c5`(22:25)、`c7/c8`(22:42)、`c9/c10`(22:52) 一一对应历次自动睡眠）。新会话成为 seat0 活动会话 → KWin 的会话 `c11/c16` 被置为 `Active=no State=closing`，logind 在设备停用时对共享 DRM fd 调用 `drmDropMaster` → KWin 失去 master → 之后所有原子提交（包括把 DPMS 从 Off 打开、以及正常合成翻页）全部 `-EACCES` → 合成器冻结在最后一帧/黑屏。锁屏界面因此永远等不到首帧（`readyForPainting()` 为假），`LockScreenFilter` 丢弃全部触摸并刷 `Detected a touch move that never has been down` —— §2.22 看到的"锁屏竞态"其实是这一 master 丢失的**后果**；23:03 手动对照（用 ssh 环境下的 runuser，带 `XDG_SESSION_ID` 不新建会话）刚好没触发 master 丢失，所以正常。
- **修复**：`_screensaver_dbus()` 改用 `setpriv --reuid=1000 --regid=1000 --clear-groups --bounding-set=-all /usr/bin/env HOME=/home/ygf USER=ygf LOGNAME=ygf XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus qdbus ...`（只 `setresuid`，不经 PAM，不新建 logind 会话）。已验证：调用 `GetActive` 成功且 `journalctl` 无新 ygf 会话。`wait_screen_locked`/`wait_lock_screen_shown` 的等待逻辑保留。
- **验证（23:29:32 阈值 15s + RTC 50s 唤醒自测）**：写背光 0 模拟息屏 → `23:29:51` 触发（`lock_wait: greeter pid=30335 ... settle=3.01s`）→ `23:29:53` 进 s2idle → `23:30:24` RTC 唤醒。唤醒后：`backlight=500/bl_power=0`、`dpms=On`、`crtc:106 width:3200 height:2136`、`logind master=y`、未出现任何 `dpms mode failed`、无触摸告警、无新增 ygf 会话；移动虚拟指针时 `crtc-0/status` 帧计数 `7→207`（73fps）证明显卡合成正常；`novatek: NT36532 ready`、触摸 IRQ 约 120 次/秒正常；`GetActive=true`、`kscreenlocker_greet` 正常。另有对比：单独写 `brightness=0` 不会改变 DPMS（仍 `dpms=On`、crtc 活跃），所以息屏路径本身没问题。
- **真实解锁确认（23:30–23:33）**：RTC 自测唤醒后（锁屏界面），用户用手实际碰屏并解锁成功：`GetActive=false`、`kscreenlocker_greet` 退出、`LockedHint=no`、`clients` 中 `systemd-logind master=y`；KWin `ScreenShot2` 截图正常（桌面壁纸/图标/面板/时钟 23:33 完整出帧），`crtc:106 width:3200 height:2136`、`backlight=500/bl_power=0`。
- **临时项清理**：`/run/muyu-auto-suspend-sec`（15s）与 `/run/muyu-no-auto-suspend` 已删，恢复 `muyu-power.conf` 的 5 分钟；`/etc/muyu/no-boot-lock` 已在用户确认解锁成功后删除（开机锁屏恢复启用）。设备上 `pwrkey-daemon.py` 与仓库 `SHA256SUMS` 一致（`f3276ef6…`）。测试日志副本 `/tmp/plasma-black-2320.log`。

### 2.24 睡眠设置界面触摸 bug 修复（2026-12-31）

- **现象**：用户反馈「睡眠设置」调不了。日志 `/tmp/pwrkey-autosuspend.log` 显示 00:25:16–00:25:19 三秒内数值被连续改写 20 余次（240→780→480→720 反复），最终配置停在 11 分钟，而界面数字显示 12、「当前」提示仍是 11，三者不一致；旧界面用的 `Gtk.SpinButton`（`set_editable(False)`/`set_can_focus(False)`）在触摸屏上按钮过小、按住会高速连发，无法精确落到目标分钟数。
- **修复**：`muyu-power-settings.py` 重写交互层——去掉 `SpinButton`，改成大号 `−` / `+` 按钮（`min-width:56px; min-height:44px; font-size:24px`）+ 快捷档位 `5/10/15/30/60 分钟` / `不睡眠`；数值、提示、保存统一由 `self.minutes` 驱动，每次改动先刷新 UI 再写 `~/.config/muyu-power.conf`，避免显示与配置脱节。
- **验证**：部署 `/usr/local/bin/muyu-power-settings.py`（sha256 `6951780c…`）后 `uinject.py` 虚拟指针点击 `+` → 12、点「30 分钟」→ 30，`pwrkey-daemon` 日志 `config auto_suspend=1800s` 立即生效；KWin 截图确认界面显示 30、提示与配置一致。备份 `/tmp/muyu-power-settings.py.bak-20261231-002652`。

### 2.25 焦点笔三个侧键映射工具（2026-12-31）

- **现象**：用户反馈焦点笔（Xiaomi Focus Pen）三个按键「按了什么反应都没有」。
- **定位**：`evtest /dev/input/event3` + `focus-pen-ble` 日志实测：BLE 通知 `0x4e`/`0x4b`/`0x6e` → `pen_ble_state` → 驱动上报 `BTN_STYLUS`/`BTN_STYLUS2`/`BTN_STYLUS3`（上/中/第三键各 10/15/7 次按下全部到达内核），链路本身正常；原因是 KWin 5.27 只把 tablet tool button 事件转给 Krita 等绘图应用，桌面无默认动作；且 NT36532 驱动只在笔悬停（stylus frame）时上报侧键。另发现睡眠后 BLE 桥有时未自动重连（BlueZ 中无笔、`pen_ble_state=0 0 0`），吸附或按笔键唤醒后 `focus-pen-ble` 自动重连即恢复。
- **实现**：
  - `/usr/local/bin/muyu-pen-keys.py` + `/etc/systemd/system/muyu-pen-keys.service`（root，enabled）：只读监听 `Novatek NT36532 Stylus`（不 grab，保留绘图软件原始笔键），把三个侧键按 `/home/ygf/.config/muyu-pen-keys.conf` 映射为 uinput 虚拟键盘/鼠标动作（22 种：无操作、PageUp/PageDown/Esc/Home/End/Space/Backspace/Enter、音量±/静音、播放暂停、截图 Print、Meta 启动器、Meta+L 锁屏、Alt+Tab、Alt+←/→、鼠标左/中/右键）；每次按键事件重新读配置，改完立即生效。
  - `/usr/local/bin/muyu-pen-keys-settings.py` + `/usr/share/applications/muyu-pen-keys-settings.desktop`：应用菜单「设置 → 笔键设置」，GTK3 下拉框（触摸友好，风格同睡眠设置），选择即写配置并提示已保存。
  - 默认映射：上键 `pageup`、中键 `pagedown`、第三键 `esc`。
- **验证**：虚拟指针在「笔键设置」里把上键改为「音量 +」→ 配置写入 `key1=volup`；用后端 uinput 发送音量键，`wpctl` 音量 0.40 → 0.45；恢复默认配置后服务 active、uinput 设备 `muyu pen keys kbd/mouse` 正常创建。真实笔按键映射效果待用户确认。
- **同步**：仓库 rootfs 新增 5 个文件（`usr/local/bin/muyu-pen-keys.py`、`usr/local/bin/muyu-pen-keys-settings.py`、`etc/systemd/system/muyu-pen-keys.service`、`usr/share/applications/muyu-pen-keys-settings.desktop`、`home/ygf/.config/muyu-pen-keys.conf`），`SHA256SUMS` 112 项校验通过。

### 2.26 焦点笔充电状态误报 + 吸附弹窗丢失修复（2026-12-31）

- **现象**：用户反馈「焦点触控笔的弹窗没了；没有吸附的时候也显示正在充电」。
- **定位**：
  - `muyu-pen-charger-lite.py` 在写 `reverse_chg_mode=0` 后立刻回读该 sysfs 属性作为 `charging`，PMIC GLINK 属性读写异步，回读仍是旧值 1 → 状态文件每秒出现一次 `charging=true` 脉冲（`/tmp/muyu-pen-ui.log` 01:21–01:41 反复 `state soc=-1 charging=True` → `soc=86 charging=False`），托盘/弹窗随之误显「正在充电」。
  - `muyu-pen-ui.py::show_popup()` 在 `charging=False && done=False` 时强制改为 `charging=True`（注释「attach edge: charging is about to start」），导致未充电时弹窗也写「正在充电」。
  - 弹窗只在 `pen_hall3` 由 1→0（磁吸检测）时触发；实测把笔放到线圈上时硬件会自动拉起 `reverse_chg_mode=1` 并读到 `pen_soc=85→87`（确实在充电），但 `pen_hall3` 仍为 1，daemon 反而每秒写 0 关掉 TX，弹窗也永不触发。
  - `muyu-pen-ui.py` 此前是手动启动的（`PPID=1`，无 autostart 项），重启后不会自动运行。
- **修复**：
  - 重写 `muyu-pen-charger-lite.py` 状态机：写 `reverse_chg_mode` 后本地缓存期望值，不再用回读值判断充电；`charging` 仅当 TX 开启且存在真实笔证据（`pen_hall3==0`、有效 `pen_soc`、`tx_vout>1000` 或 `reverse_chg_state∈{0,1,3,4}`）时为真；不再与硬件自动拉起的 TX 对抗（仅当连续 3 个循环无笔证据才关 TX）；保留满电 15s 断电、自动/强制模式与 `127.0.0.1:18731` 状态接口。
  - `muyu-pen-ui.py`：新增 `charging` 上升沿触发弹窗（即使 `pen_hall3` 未触发也能弹）；弹窗显示真实充电状态（去掉强制 `charging=True`）；`attached` 上升沿在已充电时不重复弹；等待有效 `pen_soc`（最长 3s）；托盘/弹窗标题统一为「焦点触控笔」。
  - 新增 `home/ygf/.config/autostart/muyu-pen-ui.desktop`，登录 Plasma 自动启动状态 UI。
- **验证**：部署后写 `reverse_chg_mode=1` 模拟笔放上线圈：状态 87%→91%→100% 连续上升，UI 日志 `01:47:45 charging edge detected` → `01:47:46 popup soc=87 charging=True`，KWin 截图顶部弹窗显示「焦点触控笔 87% 正在充电」；笔移开后 `charging=false` 稳定无跳变；`muyu-pen-ui.log` 不再出现 `charging=True` 脉冲。
- **同步**：仓库更新 `muyu-pen-charger-lite.py`、`muyu-pen-ui.py`、`muyu-pen-popup.py`（标题），新增 autostart 文件，rootfs 共 113 个文件。

### 2.27 磁吸键盘挂死看门狗（2026-12-31）

- **现象**：用户反馈「吸上键盘又失灵了」。检查发现 `/proc/bus/input/devices` 中完全没有 `Xiaomi Keyboard`/`Xiaomi Touchpad`，`nanosic_wn8030` 驱动虽绑定（i2c `1-004c`）但最后一次 `kb status st=0x00`（视为未吸附），芯片固件挂死、不再上报吸附状态，重新吸附也不出 HID 设备。
- **定位**：WN8030 MCU 在挂起/唤醒或吸附状态切换后偶发固件挂死；驱动 `resume` 的快速复位不足以恢复，必须走完整 probe（复位 GPIO + 重载 `MCU_Upgrade.bin` RAM 固件 + 初始化序列）才行。实测 `unbind`/`bind` i2c 驱动即可完整重建：重绑后立即上报 `kb status st=0x23`（吸附）并注册键盘/触摸板。
- **修复**：新增 `muyu-kbd-watchdog.service`（root，enabled）+ `/usr/local/bin/muyu-kbd-watchdog.sh`：每 30s 检查 `Xiaomi Keyboard` HID 是否存在；缺失时按状态决定重绑（芯片报吸附但无 HID → 60s 内快速重绑；芯片报未吸附或无消息 → 冷却 600s 后重绑，防止键盘真取下时反复复位）；每次重绑后 `systemctl try-restart muyu-kbd-auth`（devauth 持有的是被删除的旧 `/dev/nanosic_auth` 句柄，必须重启换新）。
- **验证**：手动 unbind 模拟故障 → 看门狗约 70s 内自动重绑，`kb status st=0x23`、键盘/触摸板 HID 恢复、devauth 已换绑新设备节点（11:09:43 rebinding → 11:09:52 recovered）。
- **同步**：仓库新增 `usr/local/bin/muyu-kbd-watchdog.sh`、`etc/systemd/system/muyu-kbd-watchdog.service`，rootfs 共 115 个文件。

### 2.28 物理键盘中文输入 + 触控板点按 + 托盘重叠 + USB 主机模式（2026-12-31）

- **中文输入（fcitx5）**：之前会话为了保住 Maliit 屏幕键盘，在 `start-plasma` 里 unset 了 `QT_IM_MODULE/GTK_IM_MODULE/XMODIFIERS`，应用不挂输入法，物理键盘无法输中文；fcitx5 虽装好且有 autostart 项但从未运行。本次改为：`start-plasma` 导出 fcitx IM 变量（KWin/锁屏仍剥离），会话内拉起 `fcitx5`，新增 `~/.config/environment.d/10-fcitx-im.conf` + `~/.config/autostart/muyu-fcitx5.desktop`；fcitx5 profile 默认输入法设为 `pinyin`（原 `DefaultIM=keyboard-us`），`config` 开 `PreeditEnabledByDefault=True`（内联预编辑），`ShareInputState=All`。实测 kate 中注入 `nihao` 出候选词窗口（1.你好…），空格上屏「你好」；托盘出现 fcitx5 键盘图标（输入法状态）。**代价**：QT/GTK 应用改用 fcitx 输入上下文后不再绑定 Wayland text-input，Maliit 屏幕键盘无法向这些应用提交文本（屏幕键盘还会弹出但打不进字）。
- **触控板点按**：`kwinrc` 增加 `[Libinput][Devices][Xiaomi Touchpad] TapToClick/TapAndDrag/TapDragDrag=true`（Plasma Wayland 由 KWin 管输入设备，kwinrc 是正确位置；KWin 在设备 add 时读取，重绑一次生效）。
- **托盘图标重叠**：笔电量图标（SNI `org.kde.muyu.PenTray`）与另一图标叠画，为多次杀进程后 plasmashell 托盘模型残留；重启 plasmashell 后恢复（未复现则无需处理，复现可重启面板）。
- **USB Type-C 主机模式**：`/sys/class/typec/port0` data_role 固定 device、`/sys/bus/usb` 为空 → 设备树 `usb@a600000` 写死 `dr_mode="peripheral"`，dwc3 只注册了 UDC（gadget），主机栈从未初始化。修复：从 `boot_stable_21.img` payload 提取 DTB（Image 后 + payload 末尾两份），`dtc` 反编译改 `dr_mode="otg"` + `usb-role-switch` + `role-switch-default-mode="peripheral"` 后重编译，两处 DTB 原位替换，用 `ubuntu/tools/make_bootimg.py` 重打包为 `ubuntu/images/boot_host1.img`（sha256 `b277801b3036cbbc343f28dfa75f62abcf77eca632b5156646eddc82224a19ea`）。刷入后预期出现 `/sys/class/usb_role_switch/`，可手动/由 typec 栈切 host；**实际刷入 boot_b 后设备启动循环回退安卓，见 §2.29，该镜像已从仓库移除**。

### 2.29 boot_host1.img 刷入事故与恢复（2026-12-31）

- **现象**：`dd` 刷入 `boot_host1.img` 到 boot_b（sde39）并重启后，设备启动循环数次后自动回退到 Slot A HyperOS（疑似 bootloader/ab 层的启动失败兜底）。
- **恢复**：用户进 fastboot（关机 → 按住音量减 → 插 USB），`fastboot flash boot_b boot_stable_21.img` + `set_active b` + `reboot`；恢复后回读校验 boot_b 前 62205952 字节 sha256 与 `boot_stable_21.img` 一致（`99e0446b…`），Ubuntu 正常启动，全部服务（pen-charger-lite / kbd-watchdog / kbd-auth / focus-pen-ble / fcitx5）正常拉起。
- **事故原因（已查明，见 §2.30）**：本内核把 DTB 内嵌在内核 Image 数据段（`__muyu_dtb_start`），上一节把体积变大 69 字节的 DTB 原位写入，导致其后所有内核数据错位，内核必崩。教训仍然有效：**改过内核/DTB 的 boot 镜像先 `fastboot boot <img>` 内存引导验证，确认能进系统后再刷写**（本机 `fastboot boot` 确实运行新镜像，已多次验证）。
- **仓库处理**：`boot_host1.img` 已从仓库移除（本地保留 `tmp/boot_host1.img.BOOTLOOP-DO-NOT-FLASH` 供分析），`.gitignore` 收回例外；USB 主机方案最终实现见 §2.30。

### 2.30 USB Type-C 主机模式（U 盘识别）完成（2026-12-31）

- **结论**：`ubuntu/images/boot_usbhost_27.img`（sha256 前 16 位 `33b0e69fec615b88`，内核 `#27`）已刷入 boot_b 并实测：插入 U 盘约 1s 内自动切主机并枚举（`xhci-hcd` + `usb-storage`），exFAT 分区可挂载读取（约 17 MB/s）；拔掉 U 盘插回电脑线后自动回到设备模式，USB 网络 gadget 自动重新绑定（`172.16.42.1` 不变），整圈约 20s。
- **根因链（三层，缺一不可）**：
  1. 设备树 `usb@a600000` 写死 `dr_mode="peripheral"`，且没有把 dwc3 的角色切换接到 Type-C 连接器 → 改 `dr_mode="otg"` + `usb-role-switch` + `role-switch-default-mode="peripheral"`，并在 `pmic-glink/connector@0` 与 USB 节点之间增加 OF graph `port@0`/`port` 互连（内核补丁 `0045`）。接上以后 `typec` 驱动在检测到对端为设备时自动把角色切到 host。
  2. 仅改设备树无效：内核配置 `CONFIG_USB_DWC3_GADGET=y`（无 HOST/DUAL_ROLE）时 `dwc3_get_dr_mode()` 直接强制 peripheral（日志 `Configuration mismatch. dr_mode forced to gadget`），`usb-role-switch` 判定永远走不到 → `kernel/muyu_slim.config` 改为 `CONFIG_USB_DWC3_DUAL_ROLE=y`。硬件本身支持双角色（`GHWPARAMS0` 模式位 = DRD）。
  3. 瘦身内核没有 exFAT（`CONFIG_EXFAT_FS` 未开），U 盘主分区挂不上 → 内置 `CONFIG_EXFAT_FS=y`。NTFS 走用户态 `ntfs-3g`。
- **内核内嵌 DTB 的要点（本平台特有，补丁 0005/0040）**：内核用 `setup.c` 里 `.incbin` 嵌入的 DTB 作为基础构造实时 DT，只从引导程序 FDT 继承内存表；**镜像末尾那份 DTB 内核不读**。构建系统不跟踪 `.incbin` 依赖——只改 DTS 后必须 `touch arch/arm64/kernel/setup.c` 再编译，否则内核里仍是旧 DTB。
- **验证方式**：全程先用 `fastboot boot <img>` 内存引导验证（不落盘），通过后才 `fastboot flash boot_b`；写入后回读 boot_b 前 62336811 字节 sha256 与镜像一致。kexec 在本平台不可用（加载成功但 `kexec -e` 后直接复位回普通启动）。
- **工具坑**：平板上的 `dtc 1.7.0` 反编译时会把 `vreg_l15b_3p3` 的 `regulator-min-microvolt = <0x00324b00>` 输出成字符串 `"\02K"`，回编译即损坏（曾导致一次黑屏）；如需反编译改 DTB，务必先修正该行并做“反编译→编译”字节级往返校验。
- **产物**：`kernel/patches/0045-*.patch`、`kernel/muyu_slim.config`（DWC3 DUAL_ROLE + EXFAT）、`ubuntu/images/boot_usbhost_27.img`；平板上源码树 `/root/kernel-build/linux-7.4` 已含同样改动，备份在 `/root/kernel-build/*.bak-usbhost` 与 `/root/kernel-build/usbhost/`。
- **未做**：拔出 U 盘时若仍在读写，依赖用户安全弹出；桌面自动挂载弹窗未专门验证（udisks2 可正常挂载）。

### 2.31 文件管理器打不开 U 盘（polkit 授权修复，2026-12-31）

- **现象**：Dolphin 点「主文件夹 / 可移动设备 ygf」报错「访问'ygf'时发生错误，系统返回信息：无法为此操作请求身份验证。Polikit 身份验证系统不可用。: Not authorized to perform operation」，内容区「加载已取消」；USB 主机模式与 exFAT 挂载本身正常（root 下 `udisksctl mount` 可挂载并读取）。
- **根因**：`switch-desktop` 用 `runuser` 拉起 `start-plasma`，会话 leader（PID 988）退出后 logind 把会话标为 `State=closing`（`Active=yes`），polkit 因此按非活跃会话处理，`org.freedesktop.udisks2.filesystem-mount`（默认 `allow_active=yes`）退化为需要管理员认证；而 `start-plasma` 直接启动 KWin，绕过了 KDE 正常 autostart，`polkit-kde-authentication-agent-1` 没有运行，认证直接失败。
- **修复**：
  1. 新增 `ubuntu/rootfs/etc/polkit-1/rules.d/50-muyu-udisks.rules`：允许 `ygf` 执行 `org.freedesktop.udisks2.filesystem-mount`（只放开可移动设备挂载，不放开 `filesystem-mount-system` 等内部盘动作），`systemctl restart polkit` 生效。
  2. `start-plasma` 增加 `polkit-kde-authentication-agent-1` 拉起块（在会话 cgroup 内运行，polkit 才认为 caller 与 subject 同用户；注意进程名被截断为 15 字符，检测需用 `pgrep -f` 完整路径）。
- **验证**：`pkcheck --action-id org.freedesktop.udisks2.filesystem-mount --process $(pgrep -x dolphin)` 返回 0；以 ygf 执行 `udisksctl mount -b /dev/sdg1` 成功挂载 `/media/ygf/ygf`（exfat，uid/gid=1000）；重启 Dolphin 并打开 U 盘目录截图确认 7 个文件夹、19 个文件正常显示，无报错。认证代理日志为 `Listener online` / `Authentication agent result: true`。

### 2.32 Dolphin 显示修复（提示、存储设备列表、黑底黑字，2026-12-31）

- **「无法进入文件夹 /root」**：手工以 `setpriv` 重启 Dolphin 时沿用了 root 的 `LOGNAME=root`、`PWD=/root`，KDE「主文件夹」据此解析成 `/root`（ygf 无权访问）。用 `env -i` 重建干净会话环境（`HOME=USER=LOGNAME=ygf`、`PWD=/home/ygf`、`XDG_SESSION_ID=c3` 等）后消失；`start-plasma` 本身已导出正确的 `LOGNAME=ygf`，正常桌面启动不受影响。
- **侧栏「存储设备」列出十几个未知分区**（`persist`/`rescue`/`modem_a`/`dsp`/`LOGS`/`metadata` 等）：都是内部 UFS（`/dev/sda`–`sdf`，`ID_PATH=platform-1d84000.ufshc*`）上的 Android 系统分区。新增 `etc/udev/rules.d/99-muyu-hide-internal-ufs.rules` 给这些块设备设 `UDISKS_IGNORE=1`，只隐藏展示，不影响挂载；USB 设备（`ID_BUS=usb`）仍正常显示。
- **U 盘目录黑底黑字看不清**：`~/.config/kdeglobals` 里的 `[Colors:*]` 是残缺的深色青蓝配色（`[Colors:View]` 为空），而 `ColorScheme=BreezeLight`，导致 Dolphin 内容区用深色背景配默认深色文字。用 `/usr/share/color-schemes/BreezeLight.colors` 恢复完整的 `[Colors:*]`/`[ColorEffects:*]` 段（备份 `kdeglobals.bak-dark-20261231`），并把修复后的 `kdeglobals` 纳入 rootfs。
- **验证**：截图确认 Dolphin 无错误提示、侧栏「存储设备」清空且只留「可移动设备 ygf」、U 盘内容浅底深字清晰可读（7 个文件夹、19 个文件）。

### 2.33 主文件夹指向 /root 的持久化书签修复（2026-12-31）

- **现象**：Dolphin 侧栏「主文件夹 / 桌面」点击后进不去 `/root`，用户担心桌面、下载与已装软件都在 root 下。
- **根因**：会话、`plasmashell`、`dolphin` 实际都是 `ygf`（`HOME=/home/ygf`），桌面图标在 `/home/ygf/Desktop`（含 QQ）、下载在 `/home/ygf/Downloads`、微信/QQ/Chrome 装在 `/opt/{wechat,QQ,google}`，均未丢失。但早期在 root 环境下运行 KDE 生成的 `/root/.local/share/user-places.xbel` 覆盖了 `ygf` 的同名文件（两者 mtime 与大小完全一致：`2026-12-27 05:22:20.459085613 +0800`、2785 字节），把系统书签 `Home`/`Desktop` 写成了 `file:///root` 与 `file:///root/Desktop`。
- **修复**：
  1. 备份 `/home/ygf/.local/share/user-places.xbel` 为 `.bak-root-20261231`，仅把两处系统书签改为 `file:///home/ygf` 与 `file:///home/ygf/Desktop`（同步修正 `.bak`）。
  2. 新增 `/home/ygf/.config/user-dirs.dirs` 明确 XDG 目录指向 `$HOME/...`，防止后续再漂移。
  3. 两个文件纳入 `ubuntu/rootfs/home/ygf/`，避免重刷后回退；以带 `LANG=zh_CN.UTF-8` 的干净 ygf 环境重启 Dolphin。
- **验证**：`xdg-user-dir DESKTOP/DOWNLOAD/DOCUMENTS` 分别返回 `/home/ygf/Desktop`、`/home/ygf/Downloads`、`/home/ygf/Documents`；截图确认「主文件夹」显示 Desktop、Downloads、finance-kb、Pictures、work 等，中文界面正常。

### 2.34 物理键盘触控板自定义手势与设置界面（2026-12-31）

- **硬件事实**：`Xiaomi Touchpad`（`0018:15D9:00A1`，WN8030 HID 报告 ID 0x19）支持 8 个 MT slot（报告内 4 指集合，92×54 mm），但只上报一个 `BTN_LEFT`，libinput 报 `kernel bug: missing right button, assuming it is a clickpad`，KWin 原生配置无法做多指点击/自定义手势。
- **实现**：新增 `usr/local/bin/muyu-touchpad.py`，用 `EVIOCGRAB` 独占 `/dev/input/eventN("Xiaomi Touchpad")`（无需 udev 规则，进程退出即自动把设备还给 KWin），自己解析 MT 帧并通过 `/dev/uinput` 输出虚拟鼠标 + 键盘。支持单指轻点/双击/长按、2/3/4 指轻点、物理按下 clickfinger（1 左/2 右/3 中）、单指指针移动与按压拖拽、双指滚动或按方向动作、3/4 指上下左右滑动；可绑定鼠标左/右/中键、双击、快捷键与组合键。配置 `/home/ygf/.config/muyu-touchpad.conf` 每次手势与每 2 秒重读，即时生效。
- **默认映射**：单指轻点=左键、双指轻点=右键、三指轻点=中键、单指长按=右键、物理按压=跟手指数、双指滑动=滚动（自然滚动）、三指上/下/左/右=应用启动器/切换窗口/后退/前进。单指双击默认「无操作」以保证单击零延迟；启用双击后单击会延迟约 260 ms 区分双击。指针速度见 §2.35（线性无加速，默认 `0.28`）。
- **设置界面**：新增 `usr/local/bin/muyu-touchpad-settings.py`（GTK3，点击/滑动/灵敏度三页，触屏友好）与 `usr/share/applications/muyu-touchpad-settings.desktop`（应用菜单「触控板设置」）、`home/ygf/Desktop/触控板设置.desktop`；提供指针速度、滚动速度、轻点容差、滑动距离、双击间隔、长按时间、自然滚动与「恢复默认」。
- **服务与联动**：`etc/systemd/system/muyu-touchpad.service`（enable + Restart=always）；`muyu-kbd-watchdog.sh` rebind 后 `try-restart muyu-touchpad.service`；守护进程同时自动感知 event 设备变化。
- **验证**：10 项合成 evdev 帧单元测试全部通过（单/双/三指轻点、单指移动、双指滚动、三指上滑、双指物理按压、方向解析）；服务 active 且成功 grab `event6`，`libinput` 识别虚拟鼠标为 pointer；配置热重载日志确认；三页设置界面与桌面快捷方式截图确认。真实手指手感待用户实机复核。

### 2.35 指针手感线性化 + 活跃 logind 会话修复（2026-12-31）

- **手感根因**：实测 libinput 1.25 的 `adaptive` 曲线（12 ms 事件间隔）对小位移为 1.0×，≥16 px/事件时放大到 2.0×，导致慢移发黏、快移甩飞；再加上原先每帧 ±80 count 截断，指针忽快忽慢。libinput 1.25 还不支持 `LIBINPUT_ACCEL_PROFILE` udev 属性。
- **线性化**：1) 通过 KWin DBus 把虚拟鼠标 `/org/kde/KWin/InputDevice/eventN` 的 `pointerAccelerationProfileFlat` 设为 `true`（muyu-touchpad.py 启动时重试、每 20 s 复查，KWin 重启后自动恢复）；2) 按物理尺寸标定：触控板 3047u/33u/mm × 2031u/37u/mm = 92.3×54.9 mm，屏幕 1333×890 逻辑像素 / 约 236.6×157.9 mm = 5.635 px/mm；1:1 映射对应 `0.1708 px/unit`，默认取 `pointer_speed=0.28`（约 1.64× 物理，整块触控板滑过约 64% 屏宽），Y 轴 `×0.9` 修正 33/37 分辨率比；单帧上限放宽到 ±160。设置页滑块改为 0.10–2.00、步长 0.02，标签注明「线性，无加速」。
- **会话/输入稳定性（事故修复）**：调试期间 `udevadm trigger --action=change` 抹掉了 logind 的 `ID_SEAT=seat0` 与活跃会话，KWin 丢失全部输入设备（`devicesSysNames` 为空）且无法打开 DRM。新增：
  - `etc/udev/rules.d/72-muyu-seat0.rules`：固定 `ID_SEAT=seat0` 并给 `event*` 加 `seat` 标签（单席位平板）。
  - `usr/local/sbin/muyu-logind-session.py` + `etc/systemd/system/muyu-logind-session.service`：派生 ygf 领导进程并持有 `CreateSession` fifo，维持 seat0 上一个 `State=active` 的 wayland 会话（`/run/muyu-active-session` 保存会话 ID）。
  - `usr/local/sbin/start-plasma`：优先采用 `/run/muyu-active-session` 作为 `XDG_SESSION_ID`，保证 KWin 能 `TakeDevice()`。
  - `usr/local/sbin/muyu-start-polkit-agent.sh`：把 polkit 认证代理放进活跃会话 cgroup，避免 `User of caller and user of subject differs` 导致 UDisks2 授权失败。
- **验证**：`pointerAccelerationProfileFlat=b true`、`pointerAccelerationProfileAdaptive=b false`；`devicesSysNames` 恢复 12 个设备；`State=active` 会话与 polkit 认证代理注册成功；指针速度 0.28、10 项手势单元测试全通过；桌面、设置界面与图标截图确认。

### 2.36 触控板指针跳位 + 点「重启」卡死两分钟（2026-12-31）

- **现象**：用户反馈物理键盘触控板「要跳位」，想点开始菜单「重启」试试，结果桌面卡住、也没有重启。
- **卡死根因**：Kickoff 的重启/关机/注销按钮调用 `org.kde.LogoutPrompt`，该名字由 D-Bus 激活 `ksmserver-logout-greeter`；本会话不是标准 Plasma 会话，greeter 起来后既拿不到 bus name 也不退出，D-Bus 激活等满 120 s 超时（`Failed to activate service 'org.kde.LogoutPrompt': timed out`），期间 plasmashell 被同步调用阻塞，表现为整机卡死。日志 `Activating service name='org.kde.LogoutPrompt' requested by ... plasmashell` 与 120 s 周期完全对应。
- **没重启根因**：`org.kde.Shutdown` 的自定义实现 `muyu-kde-power-service.py` 调 `org.freedesktop.login1.Manager.Reboot()` 时没带 `(b)` 参数，抛 `TypeError('More items found in D-Bus signature than in Python arguments')`（`/tmp/muyu-kde-power-service.log` 15:39:37），动作被吞掉。真实 systemd-logind 的 `Reboot`/`PowerOff` 签名是 `(b)`，`CanReboot=yes` 无需 polkit 质询。
- **修复**：
  - `usr/local/sbin/muyu-kde-power-service.py` 改为同时持有 `org.kde.Shutdown` 与 `org.kde.LogoutPrompt` 两个名字，实现 `/LogoutPrompt` 的 `promptLogout`/`promptShutDown`/`promptReboot`（锁屏 / PowerOff / Reboot），`system_call` 统一传 `dbus.Boolean(False)`；`promptLogout` 优先 `org.kde.screensaver`，回退 `loginctl lock-session`。BusName/服务对象保持强引用，避免被 GC 后立即释放名字。
  - `usr/share/dbus-1/services/org.kde.LogoutPrompt.service` 与 `org.kde.Shutdown.service` 都指向该 helper（纳入 rootfs，刷机不回退）；两个名字常驻，点击时不再需要 D-Bus 激活，自然不再有 120 s 等待。
- **跳位根因**：`TouchpadState.last_pointer` 只在上一次移动/按压时更新，抬手后 `clear_slots()` 没重置；新手指落在触控板另一处时，第一帧 `dx = 新质心 − 旧质心` 直接乘速度输出（上限 ±160 px），指针瞬间跳位。另外只有 TRACKING_ID、尚未上报坐标的 slot 会被算进质心（拉到 0,0），以及超过阈值前不更新基线导致的「补跳」。
- **跳位修复**：`n_fingers()`/`centroid()` 只统计已同时拿到 X/Y 的 slot；每次新接触和抬手都重置 `last_pointer`/`last_centroid`/`ptr_acc`，新接触首帧只建基线不输出；`move_pointer(allow_emit=...)` 每帧更新基线但仅在超过轻点阈值后输出，且丢弃单帧 >400 ABS 单位（约 12 mm）的异常位移；swipe 模式下手指数量变化造成的质心突跳同样丢弃。`pointer_speed=0.28`、flat 加速曲线不变。
- **验证**：原有 10 项手势单元测试全通过；新增 7 项跳位回归测试（异地新接触、未定位 slot、异常大帧、手指数量变化等）全通过；`muyu-touchpad.service` 重启后重新 grab `event6` 且 `KWin pointer accel profile -> flat (event12)`；`org.kde.LogoutPrompt`/`org.kde.Shutdown` 均由 helper 持有并可用 `busctl introspect` 看到全部方法；桌面截图正常、`systemctl --failed` 为 0。重启动作未实机触发（避免打断用户），但 `CanReboot=yes` 且 `(b)` 参数调用形式已验证。

### 2.37 睡眠/唤醒后屏幕半死不活（触摸/屏幕键盘/托盘全失效）根因与硬保证（2026-12-31）

- **现象**：从睡眠或长时间息屏唤醒后，锁屏密码框点不动、屏幕键盘（Maliit）不起、开始菜单文字发灰看不清、托盘电量图标消失；`ssh` 进去系统仍在跑（`kwin_wayland`/`plasmashell` 都活着，D-Bus `Ping` 也通），但画面不再更新。
- **根因（§2.11 的老问题复活，这次带实测证据）**：面板被置为 `FB_BLANK_POWERDOWN`（`/sys/class/backlight/ktz8866-backlight/bl_power=4`，同时 `card0-DSI-1/dpms=Off`）。DRM panel `unprepare` 触发 `novatek-nt36532-spi` 的 `drm_panel_follower` 回调，`disable_irq(spi->irq)` —— **触摸屏彻底不再上报事件**，于是"摸屏唤醒"永远不会被触发；而 `pwrkey-daemon` 只写 `brightness`，即便写了也因为在 `bl_power=4` 期间写亮度会再次 latch 成 powerdown，形成死锁。实测现场：`bl=0 bl_power=4 dpms=Off`，注入 uinput 鼠标也无 `fps`；写入 `bl_power=0` + `kscreen-doctor --dpms on` 后 `dpms=On`、`fps` 恢复。
- **修复（硬保证，不依赖"谁来关的"）**：
  - `usr/local/bin/pwrkey-daemon.py`
    - 写顺序改为 **先亮度、最后 `bl_power=0`**；`blank_all()`/`unblank_all()` 都保证面板始终 prepared，息屏只降亮度、不断电，触摸 IRQ 始终活着。
    - 主循环每 tick 检查 `bl_power`：一旦有人写成 `4`，立即改回 `0`（不再等输入，因为等待输入在触摸 IRQ 死后不可能发生）。
    - 每 3 s 检查连接器 `dpms`：若不是息屏态却为 `Off`，用 `setpriv`（**不要** `runuser`，会新建 logind 会话抢 DRM master）跑 `kscreen-doctor --dpms on` 并记日志。
    - 空闲熄屏阈值 `IDLE_SEC` 60 s → **180 s**，减少"看着看着就黑"的误判。
  - `usr/local/sbin/muyu-sleep-hooks.sh` `post`：恢复顺序改成亮度 → `bl_power=0` → 若 `dpms=Off` 则补一次 `kscreen-doctor --dpms on`。
- **验证**（设备实测）：① 按键唤醒 → `bl=500 bl_power=0 dpms=On`；② 手动把 `bl_power` 写成 `4` → 2 s 内自动回到 `0`、`dpms=On`（日志 `connector Off while active -> forcing DPMS on`）；③ `kscreen-doctor --dpms off` → 3 s 内被拉回 `On`；④ 唤醒后 `Novatek NT36532 Touchscreen` 在 KWin 中 `enabled=true`、`ID_SEAT=seat0`，12 个输入设备齐全，`/sys/kernel/debug/dri/0/crtc-0/status` 有 `fps>0`；⑤ 亮度设为 900（`dpms=On`），桌面恢复可见。
- **遗留**：KWin `ScreenShot2.CaptureActiveScreen` 在本会话偶发 25 s 超时（`Compositor active=true`、`kscreen-doctor` 正常），暂不影响使用；诊断优先看 `bl_power`/`dpms`/`fps` 三项，别再靠截图判断"画面是否冻结"。

### 2.38 应用启动器（Kickoff）黑底黑字：主题与配色方案错配（2026-12-31）

- **现象**：应用启动器里文字几乎看不见（"应用启动器上面的字都是黑色的"）——侧栏分类名（常用程序/办公/工具…）、应用名（系统设置/Dolphin 文件管理器/Konsole 命令行…）、搜索框提示全是深色，压在半透明深色弹窗上。
- **根因**：`~/.config/kdeglobals` 写着 `[General] ColorScheme=BreezeDark`，但文件里**内联**的 `[Colors:Button]`/`[Colors:View]`/`[Colors:Window]` 等分组还是 BreezeLight 的值（`ForegroundNormal=35,38,41`、`BackgroundNormal=255,255,255`）。`KColorScheme` 优先读内联分组、并不回读 `/usr/share/color-schemes/*.colors`，于是「Plasma 主题（面板 + 弹窗背景）＝ 深色」和「文字配色 ＝ 浅色方案的深字」互相打架。同一处错配还让 Konsole 工具栏、窗口标题栏是浅色而面板是深色。
- **为什么弹窗口是深色**：本机 `plasma-framework` 只带 `breeze-dark`/`breeze-light` 的 3 个文件（`colors`/`metadata.json`/`plasmarc`），没有 `widgets`/`dialogs`/`icons` 等 SVG；Kickoff 的 `dialogs/background` 等元素回退到 `default` 主题（深色）。所以**配色方案必须是深色**，否则必然「深色底 + 深字」。源里没有 `plasma-theme-breeze`（`apt-cache policy` 查不到），不要指望装包解决。
- **修复**：
  - `home/ygf/.config/kdeglobals`：保留 `[$Version]`/`[General]`/`[Icons]`/`[KDE]`/`[KFileDialog Settings]`/`[WM]`，把整段颜色组替换为 `/usr/share/color-schemes/BreezeDark.colors` 的真实值（`ForegroundNormal=252,252,252`、`Window BackgroundNormal=42,46,50` 等），并去掉 `.colors` 尾部带 `Name[xx]` 的元数据块。
  - 新增 `home/ygf/.config/plasmarc`：`colorScheme=BreezeDark` + `theme=breeze-dark`（此前该文件只存在于设备本地、不在 rootfs，刷机后就丢主题名）。
- **验证**（实机截图 + 像素亮度比，WCAG 对比度）：侧栏「常用程序」1.3 → **9.2**、侧栏「办公」→ **11.3**、应用名「系统设置」3.0 → **12.1**、搜索框 1.3 → **8.5**、底栏「应用程序/关机」→ **13.8**，全部远超 AA 4.5:1；启动器弹窗背景实测混合比例 alpha≈0.82（约八成不透明）。
- **踩坑记录（别再试）**：把 `theme=` 换成 `default` 会让 plasmashell 起不来（黑屏、服务 `inactive (dead)`）；往主题 `plasmarc` 或用户 `plasmarc` 写 `[AdaptiveTransparency] enabled=false` 对 Kickoff 弹窗无效果；`kwinrc` 的 `blurEnabled=false` 是刻意的（省 GPU），关掉毛玻璃后半透明弹窗就像一层灰纱，属预期观感，不是 bug。重启 plasmashell 用 `pkill -f /usr/bin/plasmashell` 后 `systemctl --user start plasma-plasmashell`，**若第一次 start 没起来（服务还在 deactivating）等几秒再 start 一次**。

### 2.39 托盘电池不显示百分比：applet 编号漂移把 showPercentage 挂到了别的插件上（2026-12-31）

- **现象**：系统托盘电池图标只有图形、没有「14%」这种百分比文字（"电池托盘图标没有显示多少电量"）；UPower 本身正常（`/org/freedesktop/UPower/devices/battery_qcom_battmgr_bat` 报 `charging`，能量 3.96/28.28 Wh ≈ 14%）。
- **根因**：`[Containments][N][Applets][M]` 里的 **applet id 不稳定**。重启托盘/重启 plasmashell 后编号会漂移：本次 `[Containments][6][Applets][23]` 的 `plugin=` 变成了 `org.kde.plasma.keyboardlayout`，真正的电池成了 `[Applets][26]`，而 `showPercentage=true` 还留在 id 23 的 `[Configuration][General]` 里。托盘设置里的「显示百分比」是**按 applet id 存**的，所以界面上看着是开着的，实际电池那个 applet 上没有这个键，就不画文字。仓库里旧快照还带着一个坏条目（`[Applets][26]` 只有 `[Configuration] PreloadWeight=42`、没有 `plugin=` 行），也是同一类漂移残留。
- **修复（实机）**：删掉 `[Applets][23][Configuration][General] showPercentage=true`，写进 `[Applets][26][Configuration][General] showPercentage=true`，重启 plasmashell 后托盘显示 **14%**（截图核对，与 UPower 一致）。
- **防复发**：
  - 新增 `usr/local/sbin/muyu-tray-battery-pct.py`：读 `~/.config/plasma-org.kde.plasma.desktop-appletsrc`，找出所有 `plugin=org.kde.plasma.battery` 的 applet，确保其 `[Configuration][General]` 里有 `showPercentage=true`——**缺才补**（已有显式 `false` 则尊重用户选择），`[Configuration][General]` 缺失时会新建该分节，输出保持 Plasma 的「每节一个空行」风格；**幂等**，已正确时打印 no-op 直接退出；**plasmashell 在跑时自动跳过**（它在退出时会重写整份配置，写了也白写），可加 `--force`；任何异常都 exit 0，绝不挡登录。
  - `usr/local/sbin/start-plasma`：在拉起 `kded5`/`plasmashell` 之前调用该脚本（仅当 plasmashell 未运行时），日志 `/tmp/muyu-tray-battery-pct.log`。
  - 把实机 `home/ygf/.config/plasma-org.kde.plasma.desktop-appletsrc` 同步进 rootfs：每个 `[Applets][N]` 都有 `plugin=` 行，电池为 id 26 且带 `showPercentage=true`，同时带上当前桌面布局/壁纸（EveningGlow）/托盘显示与隐藏项（`shownItems` 含 `Fcitx`、`hiddenItems` 含 `org.kde.plasma.bluetooth`）。
- **附带确认（"掉线"真相）**：排查中途平板整个失联（USB 网卡消失、WiFi 不通），实际是**正常重启**而非崩溃：`journalctl -b -1` 有 `systemd-reboot.service`/`reboot.target`，`org.kde.LogoutPrompt` 由 plasmashell 在 19:02:15 调起（当时启动器开着，多半误点了底部「重启」）。顺带验证 §2.36 生效：重启 5 秒完成，不再卡 120 秒。重启后 `uptime` 只有几分钟，SSH 重新插 USB 即恢复（`root@172.16.42.1`），但 `/tmp` 被清空，`cap2.py`/`tap.py`/`inject.py` 需要重新 scp。
- **踩坑**：`pkill -f "/usr/bin/plasmashell"` 会把自己那条 ssh 远端 shell 一起杀掉（命令行里含同样字符串），表现为后续命令不执行、输出空白 → 改用 `systemctl --user restart plasma-plasmashell`，服务停在 `deactivating` 时等 4–8 秒再 `start` 一次。

### 2.40 托盘图标改成白色 + 清掉开机脚本把主题重置回浅色的坑（2026-12-31）

- **需求/现象**：用户要求「把托盘图标改成白色」。切换前截屏可见托盘里的 Wi‑Fi、键盘布局图标是**深灰**（`#232629`），压在深色面板上几乎看不见；音量图标看着偏白只是因为它来自另一组资源。启动器、桌面图标不受影响（彩色图标主题 `breeze` 自带）。
- **根因**：`~/.config/kdeglobals` 里 `[Icons] Theme=breeze`（浅色图标主题）。Breeze 的符号图标 SVG 内嵌 `.ColorScheme-Text{color:#232629}`，`breeze-dark` 才是 `#eff0f1`（近白）；两者文件结构一致，`breeze-dark` 的 `index.theme` 写着 `Inherits=breeze,hicolor`，缺的图标会回退到 `breeze`，所以切过去不会丢图标。
- **隐藏的第二个坑**：开机后 `switch-desktop` 会跑 `/usr/local/sbin/muyu-plasma-postsetup`，它第 73/75/80 行硬编码强行写回 `kdeglobals [Icons] Theme=breeze`、`[General] ColorScheme=BreezeLight`，并执行 `plasma-apply-colorscheme BreezeLight`——**每次启动都把主题名和图标主题重置成浅色**。本次重启（19:02）后 `[General] ColorScheme=BreezeLight` 正是它写的（`/tmp/plasma-postsetup.log` 有 `19:02:07 start` … `19:02:10 postsetup done`）。当时内联 `[Colors:*]` 仍是深色，所以 §2.38 的启动器可读性没立刻复发；但这是一个**随时会咬人的不一致**：KDE 设置里显示浅色方案，只要有人再触发一次「应用配色方案」，内联颜色组就会被刷成浅色 → 启动器黑底黑字回归。
- **修复**：
  - 实机：`[Icons] Theme=breeze-dark`；再 `plasma-apply-colorscheme BreezeDark` 把 `ColorScheme` 修正回深色（顺带把 `[WM]` 的 `activeBackground` 等对齐 `BreezeDark.colors`：49,54,59 / 42,46,50 / 161,169,177）。
  - `usr/local/sbin/muyu-plasma-postsetup`：三处改为 `breeze-dark` / `BreezeDark`，并加注释写明**必须保持深色**（同时涉及 §2.38 弹窗背景回退深色、§2.40 托盘单体图标变白），避免以后再被改回浅色。
  - 仓库 `home/ygf/.config/kdeglobals` 同步为实机当前文件（KConfig 重排后的顺序 + LF）。
- **验证**：改 `[Icons]` 后**立即截图无变化**（托盘 `IconItem` 不监听图标主题变更），`systemctl --user restart plasma-plasmashell` 后截屏 Wi‑Fi/音量/键盘布局图标全变白；图标区亮度量化：`lum>150` 像素 194 → 309、`lum>200` 像素 114 → 175；随后 `plasma-apply-colorscheme BreezeDark` 与重启 plasmashell 后复测仍为白色。打开启动器截图确认：侧栏/应用名/搜索框白色可读、应用图标彩色正常、桌面图标正常（`breeze-dark` 回退 `breeze` 生效）。
- **踩坑**：只改 `kdeglobals [Icons]` 不重启 plasmashell 不生效；`plasma-apply-colorscheme --list` 不存在（`未知选项"list"`），直接给方案名即可；它会在 `[ColorEffects:Disabled]` 补空键 `ChangeSelectionColor=`/`Enable=` 属正常。

### 2.41 锁屏面容解锁（前置 OV32D40 + libcamera + LBPH + PAM）——替代指纹（2026-12-31）

- **背景**：侧边指纹不做（§3：需要 UFS RPMB/KeyMint，且会破坏双系统），用户改用**面容解锁**。最终形态：锁屏上按任意键或碰一下屏幕 → 前置摄像头扫脸（约 0.6–1.2 s）→ 通过即自动解锁；不通过/超时 3 s 后自动重试；密码输入始终可用兜底。
- **硬件与驱动事实**：
  - 前置 `ov32d40`（i2c `2-0010`，subdev `/dev/v4l-subdev28`，libcamera 相机 id 1，属性 Model=ov32d40 / Location=0 / Rotation=270）；后置 `s5kjn1`（Location=1 / Rotation=90）。
  - **v4l2 直连拉流直接 -EPIPE，必须走 libcamera**：`apt install python3-libcamera`（0.2.0）即可，`cam -c 2 --capture=1 --file=…` 单帧 0.256 s（`3264x1836 SBGGR10_CSI2P`，7 490 880 B，stride 4080）。
  - Python 绑定坑：模块在 `/usr/lib/aarch64-linux-gnu/python3.12/site-packages`，脚本里要手动 `sys.path.insert`；`CameraManager` 没有构造函数用 `.singleton()`；`cam.streams` 是 **set**；`Request.buffers` 是 `{Stream: FrameBuffer}`；`FrameBuffer.Plane` 只有 `fd/offset/length`，读帧要 `mmap.mmap(fd, length, MAP_SHARED, PROT_READ, offset=…)` + `np.frombuffer`；必须先 `cam.start()` 再 `create_request/queue_request`；`CameraConfiguration` 无 `transform`。连续取流实测 **29 fps**。
  - 传感器控件：`exposure` 4..2539（`frame_length-12`）、`analogue_gain` 288..15872，**必须 `v4l2-ctl --list-ctrls --all` 才看得到 exposure**（在 User Controls 下）。实测曝光 4→2500 亮度几乎不变、增益 7936→15872 明显变亮，故最终 `exposure=2535 gain=15872 avg=3`（`/var/lib/muyu-face/config.json`）。
- **处理链**（全程 numpy + OpenCV，`core.py`）：
  1. MIPI 10 bit 解包（5 字节 4 像素）→ 不解马赛克，Bayer 4×4 块均值降采样（`sum>>6`）→ **816×459 灰度**（`unpack 0.022 s + to_gray 0.029 s`）；
  2. 百分位 (1,99) 拉伸 + `CLAHE(2.0, 8×8)`；
  3. Haar `haarcascade_frontalface_default.xml` 检测，**4 个方向（0/90/180/270）各试一次**并记住命中的 rotation（下次先试，快路径）；`import numpy,cv2` 约 0.22 s，4 方向检测约 0.15 s；
  4. 裁 128×128（去掉 15% 边缘）+ `equalizeHist` → `LBPHFaceRecognizer_create(radius=1, neighbors=8, grid_x=8, grid_y=8)`。
- **阈值标定实测**（`threshold=90.0`）：本人实时距离 **64.2–68.2（均值 66.5）**、AI 生成人脸冒充 130.3–132.3、训练样本自身 0.0；6 次录入训练（`samples=6`），模拟测试 111–120 px 宽人脸 + σ≤30 噪声仍可检出。
- **PAM 集成**：`kscreenlocker_greet` 的 PAM 服务名是 **`kde`**（journal 里 `pam_unix(kde:auth)`，不是 `kscreenlocker`）。`/etc/pam.d/kde` 首行加 `auth sufficient pam_exec.so quiet /usr/local/sbin/muyu-face-auth`，其余保持 `@include common-auth` 等——**不要用 requisite/required，也不要写进 common-auth**（否则会挡住密码登录/sshd）。`pam_exec` 会在命令末尾追加 PAM_TYPE（`auth`）位置参数，所以 CLI 的 `auth` 子命令用 `extra nargs="*"` 吞掉。钩子以 **ygf** 身份运行（root 预建的 644 日志会写不进去，表现为「钩子像没执行」）→ 日志固定 `/var/log/muyu-face.log`，并由 `etc/tmpfiles.d/muyu.conf` 建 0666（`z /dev/uinput 0666` 也是靠它，`confirm.py` 才能以 ygf 注入按键）。
- **锁屏 QML 行为（关键，别当成 bug）**——`/usr/share/plasma/look-and-feel/org.kde.breeze.desktop/contents/lockscreen/LockScreenUi.qml`：
  - `calledUnlock` 只在 `uiVisible` 变 true 时触发 `authenticator.tryUnlock()`，即**按任意键或触摸屏幕才开始扫脸**，锁屏静置不会开摄像头；
  - `onFailed` → `graceLockTimer`(3 s) 重启 → 再 `tryUnlock()`，即失败后**每 3 秒自动重试**；
  - `onSucceeded`：有密码提示符（`hadPrompt`）才 `Qt.quit()`；**无提示符成功时不退出，而是切到 `NoPasswordUnlock.qml`**（一个 "Unlock" 按钮，`onClicked: Qt.quit()`，回车/点击才真正退出）；
  - `kscreenlocker_greet --immediateLock --graceTime 5000`：**锁定后 5 秒内按回车会无密码直接解锁**，所以自动化测试必须等 ≥7 s 再注入按键。
- **自动补按回车（`confirm.py`）与踩坑**：`muyu-face-auth` 在 `auth ok` 后 `setsid /usr/bin/python3 /usr/local/lib/muyu-face/confirm.py … &` 后台补按一次回车替用户点掉 Unlock 按钮。**必须异步**：若同步阻塞在钩子里，`pam_exec` 还没把 PAM_SUCCESS 交回 kscreenlocker，QML 还没切到 `NoPasswordUnlock`，注入的回车全部打空（实测日志 `confirm press 1..3 greeter=1` 却不解锁）。`confirm.py` 每次注入前扫 `/proc` 确认 `kscreenlocker_greet` 还在，greeter 已退出（例如用户手动敲了密码）就完全不注入，避免回车落到桌面应用。
- **组件与文件**（均已同步进 `rootfs/`）：
  - `usr/local/lib/muyu-face/core.py`（采集/检测/识别/建档/校验，644）、`usr/local/lib/muyu-face/confirm.py`（补回车，755）；
  - `usr/local/sbin/muyu-face`（CLI：`preview` / `enroll` / `auth [-v] [--pam]` / `status` / `self-test --file`）、`usr/local/sbin/muyu-face-auth`（pam_exec 钩子，`LIBCAMERA_LOG_LEVELS='*:ERROR'` 压掉 libcamera WARN 噪声）；
  - `usr/local/bin/muyu-face-setup` + `usr/share/applications/muyu-face-setup.desktop`（应用菜单「面容解锁」：GTK3 暗色界面，实时灰度预览 + 绿框 + 录入 + 测试比对 + 阈值/增益/曝光/朝向存 `config.json`）；
  - `etc/pam.d/kde`（钩子行）、`etc/tmpfiles.d/muyu.conf`（日志 0666）；
  - 数据目录 `/var/lib/muyu-face/`：`config.json`（`{"avg":3,"enabled":true,"exposure":2535,"gain":15872,"min_face":64,"neighbors":5,"rotation":0,"samples":6,"scale":1.12,"threshold":90.0}`）、`model.yml`（LBPH，6 样本，955 KB）、`samples/face-00..05.png`（128×128）。设备本地 tuition 数据不入库（重新录入即可）。
- **验证**：
  - `/etc/pam.d/` 无关误建文件（曾误建 `pam.d/kscreenlocker`，已删）；`pamtester kde ygf authenticate/acct_mgmt/open_session/setcred` 全部成功；
  - 端到端（保留日志）连续 3 次：锁定 → 等 7 s → 注入一次回车（模拟按键）→ `pam-enter user=ygf service=kde type=auth` → `auth ok conf=69.3~72.9 tries=1 rotation=0` → `confirm done unlocked=0`（greeter 随即退出）→ `GetActive=false`、`kscreenlocker_greet` 进程数为 0。**一次按键即可完成扫脸+解锁**；
  - 失败回落：临时挪走 `model.yml` → 日志 `auth no-model (skip)`、屏幕保持锁定（`GetActive=true`），注入 `muyu` 密码 + 回车照常解锁；恢复 `model.yml` 后重测扫脸正常。
- **安全注意**：LBPH 是 2D 纹理匹配，**没有活体检测**，照片/屏幕/视频可骗过（阈值只挡陌生人，不挡照片）。当前定位是「方便 > 防照片」，只在锁屏用 `sufficient` 放行、密码兜底完好；对安全敏感场景请先在设置界面把「启用」关掉或直接删 `/var/lib/muyu-face/model.yml`。日志只记时间/conf/rotation，不留图像。
- **复测命令**（SSH root@172.16.42.1）：

```bash
muyu-face status                      # 配置 + 模型 + 最近一次结果
muyu-face self-test --file /tmp/x.png # 用现成图片走一遍检测/识别
tail -n 20 /var/log/muyu-face.log
# 触发一次完整锁屏回归（先确认 ygf 正对平板）
setpriv --reuid=1000 --regid=1000 --clear-groups \
  env HOME=/home/ygf XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus \
  qdbus org.freedesktop.ScreenSaver /ScreenSaver Lock
sleep 7; python3 /tmp/face_inject_keys.py ""    # 注入回车 = 「按任意键」，随后应自动解锁
```

## 3. 当前尚未完成 / 已知问题

| 项目 | 状态 | 说明 |
| --- | --- | --- |
| WiFi | ✅ 基本可用 | `ath12k/wcn7850` 正常，NetworkManager 管理 `wlp1s0`，家庭 WiFi 已保存且 `autoconnect=yes`；本轮新内核重启后已自动连上（SSID 与局域网 IP 不在仓库公开）。此前连不上是屏幕键盘重复输入把密码打成 16 个 8（见 §2.9）。设备上的 `muyu-wifi-watchdog.py`（wpa_supplicant+udhcpc 兜底）当前未运行，留作备用 |
| 触摸屏重复输入 | ✅ 已修复 | 内核补丁 0042（空白帧保持触点），`boot_touchfix.img` 已刷入 `/dev/sde39` 并重启生效（`uname -a` = `#5`）；见 §2.9 |
| 原装磁吸键盘 / 手写笔 | ✅ 吸附充电 + 自动连接 + 弹窗/托盘已闭环 | 键盘 0041 修复仍在镜像里，待带键盘复测；焦点笔磁吸检测与 Qi 反充已实测正常（§2.18），笔的 BLE MAC 已从安卓配对记录取得并写入设备本地 `/etc/muyu/pen_mac`（不入库），实测断开后触发吸附/手动事件 2s 内自动重连 L2CAP ATT；吸附弹窗 + 隐藏托盘电量图标见 §2.19；笔尖压感/侧键数值待用户实际书写复测 |
| 合盖事件细分 | ⚠️ 部分 | 已确认保护壳/键盘盖合盖触发 `SW_LID`（code=0）；键盘 360° 反折触发 `SW_TABLET_MODE`（code=1）只记日志，未做平板模式逻辑 |
| 息屏 / 睡眠 / 休眠 | ✅ 分级睡眠（摸屏即亮 + 久置真睡，时长/锁屏可设置，唤醒亮屏并锁屏） | `pwrkey-daemon` 空闲 180s/合盖只写背光（`brightness=0`），摸屏/按键即亮；**面板始终 prepared（`bl_power=0`）**，并在主循环里每 tick 强制撤销他人写入的 `bl_power=4`、每 3s 把被关掉的连接器拉回 `dpms=On`（§2.37：`FB_BLANK_POWERDOWN` 会让 NT36532 `disable_irq`，触摸从此不再上报，是"唤醒后点不动/屏幕键盘不起/托盘不刷新"的根因）；持续黑屏达到 `~/.config/muyu-power.conf` 的 `auto_suspend_minutes`（默认 5 分钟，0=不自动睡眠）后自动 `systemctl suspend` 进真 `s2idle`（按电源键唤醒），睡前按 `lock_on_suspend` 调 KDE 锁屏并确认 `GetActive=true`、真实 `kscreenlocker_greet` 进程已启动且 `loginctl` `LockedHint=yes` 后再 settle 3s 才挂起（§2.22），调会话总线用 `setpriv` 而非 `runuser`（§2.23：否则新建 logind 会话会让 KWin 丢 DRM master，唤醒后黑屏/点不动）、保存亮度供唤醒恢复（§2.20/§2.22）；设置入口为应用菜单「睡眠设置」（`muyu-power-settings.py`）。开始菜单睡眠与 `systemctl suspend` 同样走真 `s2idle`；睡眠前后由 `muyu-sleep-hooks.sh`/`muyu-resume.service` 保护蓝牙/笔桥/USB 网络。hibernate 未启用 |
| 侧边指纹 | ⛔ 不碰 | GitHub 已有 `yym108`（`userspace/muyu-fprintd`）与 `zeroHYH`（`device/fingerprint/`）两套同型号实现，均需访问 UFS RPMB / KeyMint 签发 Gatekeeper HAT；`zeroHYH` 实测会致 Slot A HyperOS 报 `-33 (KM_ERROR_INVALID_KEY_BLOB)` 无法解密 `/data`，且两系统指纹互斥、无法共存。保留 HyperOS 兜底，不做指纹；**已改用面容解锁（§2.41）** |
| 锁屏面容解锁 | ✅ 已完成（2D，无活体） | 前置 OV32D40 走 libcamera + 4 方向 Haar + LBPH（threshold 90，本人 64–68 / 冒充 130+）→ `auth sufficient pam_exec` 挂进 `/etc/pam.d/kde`；锁屏按任意键/触屏即扫脸并自动解锁，失败 3 s 重试，密码兜底。设置入口：应用菜单「面容解锁」（`muyu-face-setup`，录入/预览/测试）。**照片/屏幕可骗过**，见 §2.41 |
| 红外遥控 | ⚠️/❌ 未验证 | 内核/DTS 原有 IR 补丁、用户态有 `muyu-ir`，但本轮未复测；不影响日常 |
| 屏幕键盘 | ✅ 英数可用 / ⚠️ 中文 | 已改用 KWin `--inputmethod` + Maliit（`en`,`zh-hans` 拼音）；英数、退格等正常，拼音中文候选尚未充分验证（见 §2.3） |
| `kscreen-doctor` 稳定性 | ⚠️ | 曾在 ygf 会话下出现 `malloc_consolidate()` 崩溃/需 `QT_QPA_PLATFORM=wayland`；设置里改缩放前先备份配置 |
| 首次开机时间/时钟 | ✅ 已修复 | `/usr/local/bin/muyu-timesync`（挂入 `muyu-init`）开机先从 `/var/lib/muyu-time` 恢复时间戳再用 HTTP Date 校准，多次内核重启后北京时间正确，Chrome 证书报错/`q.qq.com` 白屏随之恢复 |
| 长时间稳定性 | ⚠️ | 仅短时验证，未做高负载/频繁休眠压力测试 |
| USB Type-C 主机模式（U 盘） | ✅ 已完成 | `boot_usbhost_27.img` 已刷入 boot_b：插 U 盘自动切主机并供电、exFAT 可读，插回电脑线自动恢复 USB 网络；内核补丁 0045 + 配置 DWC3 DUAL_ROLE + EXFAT，见 §2.30。回退镜像 `boot_stable_21.img`（无主机模式） |
| 物理键盘触控板手势 | ✅ 已完成 | `muyu-touchpad.service` 接管触控板，单击/双击/多指点击/滚动/三指四指滑动全部可自定义；指针跳位与点「重启」卡死已修复，见 §2.34 / §2.36。桌面「触控板设置」与系统设置菜单均可打开 |
| 外观 / 配色方案 | ✅ 已统一为 Breeze Dark | `plasmarc` 与 `kdeglobals` 都指向 BreezeDark，且 `kdeglobals` 内联 `[Colors:*]` 与 `BreezeDark.colors` 完全一致——**改配色方案必须同时改内联颜色组**，否则启动器/弹窗会「深色底 + 深字」看不见（§2.38）。本机只有 `breeze-dark` 的颜色定义、没有 SVG，弹窗背景回退 `default` 主题 |
| 系统托盘图标颜色 | ✅ 已改白色 | `kdeglobals [Icons] Theme=breeze-dark`（`breeze` 的符号图标是 `#232629` 深灰，暗色面板上看不见）；`muyu-plasma-postsetup` 曾每次开机硬编码写回 `breeze`/`BreezeLight`，已一并改为 `breeze-dark`/`BreezeDark`（§2.40） |
| 托盘电池百分比 | ✅ 已修复 + 开机自愈 | 电池 applet 的 `showPercentage=true` 会因 applet id 漂移挂到别的插件上（§2.39），已把实机配置同步进 rootfs，并由 `muyu-tray-battery-pct.py` 在 plasmashell 启动前每次幂等校正 |

## 4. 安全与边界（给接手者的红线）

1. **绝不写 `/dev/sde11`（`boot_a`）、不改分区表/GPT、不动 Slot A 内容**；万一 Slot B 引导失败，fastboot `--set-active=b` 可切回，极端情况可 `fastboot boot` 一个可用镜像。
2. **不碰 RPMB、不尝试指纹录入/TA 写操作**，避免不可逆改动安全分区。
3. 当前 SSH 允许 `root`/`ygf` 密码登录，默认口令较弱（仓库不公开，建议立即改用强密码）；仅建议在受信任 USB NCM 或家庭内网使用，长期使用请改密码或禁用密码登录只留密钥。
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
# 注意：诊断统一用 setpriv（runuser/su 会新建 logind 会话，可能让 KWin 丢 DRM master）
setpriv --reuid=1000 --regid=1000 --clear-groups \
  env XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus \
  qdbus org.kde.screensaver /ScreenSaver GetActive
# 面容解锁（§2.41）
muyu-face status
tail -n 20 /var/log/muyu-face.log
pamtester kde ygf authenticate     # 交互式：直接敲回车即可，看是否走扫脸放行
# 屏幕键盘（KWin + Maliit）：visible 应为 true/false，键盘图标点击即切换
setpriv --reuid=1000 --regid=1000 --clear-groups \
  env XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus \
  qdbus org.kde.KWin /VirtualKeyboard org.freedesktop.DBus.Properties.Get org.kde.kwin.VirtualKeyboard visible
ps -eo args | grep -E '[m]aliit-keyboard|[k]win_wayland'
# 触摸屏（0042 后一次按压应只有一个 tracking id 周期）
evtest /dev/input/event2
# WiFi
nmcli -t -f NAME,TYPE,DEVICE,ACTIVE connection show --active
hostname -I
# 缩放
setpriv --reuid=1000 --regid=1000 --clear-groups env XDG_RUNTIME_DIR=/run/user/1000 \
  DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus WAYLAND_DISPLAY=wayland-0 \
  QT_QPA_PLATFORM=wayland kscreen-doctor -j | grep -i scale
# 电源/合盖日志
tail -n 20 /tmp/pwrkey-lid.log /tmp/pwrkey-lock.log /tmp/muyu-lock-on-boot.log
```
