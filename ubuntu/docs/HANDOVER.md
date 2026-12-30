# 交接手册（给下一位接手的 AI / 开发者）

> 阅读顺序：先看 [`STATUS.md`](STATUS.md) 了解现状，本文件只讲**怎么上手操作**。

## 1. 连接设备

| 通道 | 方法 | 说明 |
| --- | --- | --- |
| USB NCM + SSH | `ssh root@172.16.42.1`（或 `ssh ygf@172.16.42.1`），密码见设备本地设置（不在仓库公开） | 平板用 USB 连电脑且内核 gadget 正常时出现；Windows 侧本机地址 `172.16.42.3`。现在如果没有 `172.16.42.x` 网卡，说明平板没插着或 USB gadget 没起 |
| 串口 | Windows `COM3`（设备端 `/dev/ttyGS0`，115200 8N1，DTR=true） | 内核早期日志、initramfs 阶段的唯一入口；无需登录直接 root shell |
| ADB / Fastboot | `platform-tools/adb.exe`、`fastboot.exe` | 平板在 HyperOS（Slot A，需开 USB 调试）或 fastboot 模式下使用；`adb reboot bootloader` |
| 手机/局域网 SSH | `ssh ygf@<平板IP>`，密码见设备本地设置（不在仓库公开） | 平板连 WiFi 后 `hostname -I` 查 IP；家庭 WiFi 已存于 NetworkManager（`autoconnect=yes`），新内核重启后已自动连上（SSID 与局域网 IP 不在仓库公开） |

- 桌面用户：`ygf`（uid 1000，家目录 `/home/ygf`，会话总线 `unix:path=/run/user/1000/bus`，运行时目录 `/run/user/1000`）。
- root 仍负责硬件守护进程（电源、logind 桥、键盘认证、音频、蓝牙等）。
- **root 不能直接访问 ygf 的会话总线**（会被 D-Bus 拒绝），必须 `runuser -u ygf -- env DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus qdbus ...`。

## 2. 可靠重启 / 恢复

```bash
sync; echo b > /proc/sysrq-trigger    # 可靠重启（systemd 下 /sbin/reboot 正常；该命令始终可用）
```

- 重启后若长时间停在开机动画/回到 HyperOS：可能回退到 Slot A。验证：`adb shell getprop ro.boot.slot_suffix` 应为 `_b`；否则 `adb reboot bootloader` → `fastboot getvar current-slot` → `fastboot --set-active=b` → `fastboot reboot`。
- 救急引导：`fastboot boot deploy/boot/boot_ir.img`（旧内核，能进 root shell，用于修文件）。
- 不要写 `/dev/sde11`（`boot_a`）；不要动 GPT/分区。

## 3. 设备上的关键文件

| 设备路径 | 作用 | 本仓库对应 |
| --- | --- | --- |
| `/sbin/muyu-init` | 启动总入口：挂载/权限/启动硬件守护/起桌面 | `rootfs/sbin/muyu-init` ✅ 实机最终版 |
| `/usr/local/bin/start-desktop` | `runuser -u ygf -- /usr/local/sbin/switch-desktop "$DESKTOP"` | `rootfs/usr/local/bin/start-desktop` ✅ |
| `/usr/local/sbin/switch-desktop` | 桌面环境切换/会话总线/Xwayland | `rootfs/usr/local/sbin/switch-desktop` ✅ |
| `/usr/local/sbin/start-plasma` | 拉起 `kwin_wayland --inputmethod /usr/bin/maliit-keyboard`（屏幕键盘）、plasmashell、kded5、kde-power-service、开机锁屏、`muyu-pen-ui.py`、`muyu-tray-order.py`、执行 `muyu-tray-dnd.sh` 安装托盘拖拽 QML 补丁，并显式加载 kded `statusnotifierwatcher` 模块（QQ 等 SNI 托盘图标必需）；写 `kscreenlockerrc` 为 `Autolock=false / LockOnResume=true / Timeout=0`；不再起 fcitx5 | `rootfs/usr/local/sbin/start-plasma` ✅ |
| `/home/ygf/.config/kdedrc` | `[Module] statusnotifierwatcher=true`，与 `start-plasma` 双保险保证 `org.kde.StatusNotifierWatcher` 开机存在 | `rootfs/home/ygf/.config/kdedrc` ✅ |
| `/usr/local/bin/pwrkey-daemon.py` | 空闲 60s/电源键/合盖关背光（只写 brightness，禁 PowerDevil DPMS 以保持触摸 IRQ 在线）、唤醒时复位 `bl_power=0` 与键盘背光；黑屏持续达到 `~/.config/muyu-power.conf` 的 `auto_suspend_minutes`（默认 5 分钟，0 禁用，上限 240）后自动 `systemctl suspend` 进真 `s2idle`；`lock_on_suspend=true` 时睡前先调 KDE 锁屏（唤醒落在锁屏界面）；睡前先调 KDE 锁屏并轮询 `GetActive=true` 后才 `suspend`，同时写 `/run/muyu-fake-sleep-bl` 供 `muyu-sleep-hooks post` 恢复背光；`/run/muyu-auto-suspend-sec`（秒）与 `/run/muyu-no-auto-suspend` 临时覆盖仍优先 | `rootfs/usr/local/bin/pwrkey-daemon.py` ✅ |
| `/usr/local/bin/muyu-power-settings.py` + `~/.config/muyu-power.conf` | 应用菜单「睡眠设置」（`/usr/share/applications/muyu-power-settings.desktop`）：设置熄屏后多少分钟自动睡眠（0=不自动睡眠）与「进入睡眠前自动锁屏」开关；改动即时写入 `~/.config/muyu-power.conf`，daemon 每轮读取立即生效（KDE 电源管理页自动挂起被禁用，故提供此独立设置窗口，见 STATUS §2.20） | `rootfs/usr/local/bin/muyu-power-settings.py`、`rootfs/usr/share/applications/muyu-power-settings.desktop`、`rootfs/home/ygf/.config/muyu-power.conf` ✅ |
| `/usr/local/sbin/muyu-vkbd-guard.py` + `muyu-vkbd-guard.service` | 检测物理键盘，存在时强制 KWin `VirtualKeyboard.active=false`（含收起已弹出键盘）；仅 `run-kbd` 手动弹出留 600s 宽限；按 euid 直连会话总线，systemd `User=ygf` 托管 | `rootfs/usr/local/sbin/muyu-vkbd-guard.py`、`rootfs/etc/systemd/system/muyu-vkbd-guard.service` ✅ |
| `/usr/local/share/muyu/tray-dnd/*` + `/usr/local/sbin/muyu-tray-dnd.sh` + `/usr/local/bin/muyu-tray-order.py` | 托盘拖拽自定义：拖动排序、拖出面板即隐藏、从隐藏弹窗拖出即显示（Plasma 5.27 QML 改造 + 127.0.0.1:38765 顺序持久化服务，存 `~/.config/muyu-tray-order.json`）；详见 `STATUS.md` §2.21 | `rootfs/usr/local/share/muyu/tray-dnd/`、`rootfs/usr/local/sbin/muyu-tray-dnd.sh`、`rootfs/usr/local/bin/muyu-tray-order.py` ✅ |
| `/usr/local/sbin/muyu-maliit-fixes.sh` | 幂等放大 Maliit 中文候选栏，并隐藏剪贴板/输入法/通知/设备 4 个托盘 applet 的 QML status（省面板空间，备份 `.orig-muyu`）；start-plasma 每次启动执行 | `rootfs/usr/local/sbin/muyu-maliit-fixes.sh` ✅ |
| `/usr/local/bin/touch-kbd.py` | 旧自研 uinput 屏幕键盘 v2（**已停用**，仅存档） | `rootfs/usr/local/bin/touch-kbd.py` ✅ |
| `/usr/local/bin/run-kbd` | 任务栏键盘图标：通过 KWin `VirtualKeyboard` D-Bus 切换 Maliit 显隐 | `rootfs/usr/local/bin/run-kbd` ✅ |
| `/usr/local/sbin/muyu-kbd-auto.py` | 旧自研键盘保活（**已停用**，仅存档） | `rootfs/usr/local/sbin/muyu-kbd-auto.py` ✅ |
| `/usr/local/sbin/muyu-wifi-watchdog.py` | wpa_supplicant + busybox udhcpc 的 WiFi 兜底守护（当前未运行，备用） | `rootfs/usr/local/sbin/muyu-wifi-watchdog.py` ✅ |
| `/usr/local/sbin/muyu-kde-power-service.py` | 补齐 `org.kde.Shutdown`，让开始菜单关机/重启生效 | `rootfs/usr/local/sbin/muyu-kde-power-service.py` ✅ |
| `/usr/local/sbin/muyu-lock-on-boot.py` | 开机锁屏 | `rootfs/usr/local/sbin/muyu-lock-on-boot.py` ✅ |
| `/usr/local/sbin/muyu-logind-bridge.py` | logind 兼容桥 | `rootfs/usr/local/sbin/muyu-logind-bridge.py` ✅ |
| `/usr/local/sbin/muyu-power-action.sh` | 关机/重启/关背光假睡眠（当前仅供手动调用；不再作为 `systemd-suspend.service` 的 ExecStart） | `rootfs/usr/local/sbin/muyu-power-action.sh` ✅ |
| `/etc/systemd/system/muyu-*.service` 等 | systemd PID 1 全部单元（含 `muyu-resume.service`）、logind 按键忽略、`systemd-suspend.service.d/90-muyu-hooks.conf`、PAM seat0 会话与用户级音频屏蔽 | `rootfs/etc/systemd/`、`rootfs/etc/pam.d/runuser`、`rootfs/etc/security/pam_env_muyu.conf`、`rootfs/home/ygf/.config/systemd/user/` ✅ |
| `/usr/local/sbin/muyu-sleep-hooks.sh` | 真 `s2idle` 睡前干净卸载蓝牙 UART（`flock` 串行保护）、醒后同步补光并重绑恢复蓝牙/笔桥、异常时重置 `dwc3-qcom` 保住 `172.16.42.1` SSH；`post` 由独立 `muyu-resume.service` 执行 | `rootfs/usr/local/sbin/muyu-sleep-hooks.sh` ✅ |
| `/usr/local/sbin/muyu-plasma-postsetup` | 托盘/缩放等后处理 | `rootfs/usr/local/sbin/muyu-plasma-postsetup` ✅ |
| `/usr/local/bin/xiaomi_devauth` + `/usr/local/sbin/muyu-kbd-auth` | MiAuth 离线 token 计算与看门狗 | `rootfs/usr/local/bin/`、`rootfs/usr/local/sbin/` ✅（另需 `/lib/firmware/devauth.mbn`） |
| `/etc/muyu/no-boot-lock` | 临时关闭开机锁屏（调试） | 运行期开关，非持久文件 |
| 其余 40 余个辅助脚本与 `/etc` 配置 | 网络/蓝牙/音频/红外/启动器/udev/apt/pam | `ubuntu/rootfs/`（完整对照见 `system/README.md`） |
| `/root/kernel-build/linux-7.4/` | 内核源码树（已打 0001–0042、0043 触摸唤醒/低功耗、0044 `hci_qca` 超时不中止睡眠补丁） | `kernel/patches/`（0043、0044 与 #21 实机源码逐字节一致，`git apply --check` 通过） |
| `/root/kernel-build/boot_stable_21.img` | **当前刷入**的 boot 镜像（`7.4.0-muyu-slim #21`，含 0042/0043/0044，SHA256 `99e0446b…e5867`，62,205,952 B）；`boot_touchfix.img`（`#5`）留作回滚 | 镜像已刷入 `boot_b=/dev/sde39` 并回读 sha256 一致；仓库 `images/boot_stable_21.img` |
| `/root/kernel-build/boot_kbd2.img` | 上一版 boot 镜像（含 0041、无 0042，作回退备份） | `images/boot_kbd2.img` |

## 4. 重编内核 / 重打 boot 镜像（重要）

1. **时钟坑**：平板每次重启 RTC 都会回到 1971 年，源码 mtime 变“未来”会导致 `make` 认为无需重编（镜像 hash 不变）。编译 0042 前就是靠 `date -s "2026-12-28 06:12:00"` + `touch` 源文件才触发重编。
   ```bash
   date -s "$(curl -sI http://mirrors.aliyun.com | grep -i '^date:' | cut -d' ' -f2-)"  # 或手工设时间
   rm -f drivers/hid/hid-nanosic-wn8030.o drivers/hid/built-in.a vmlinux.o arch/arm64/boot/Image
   make ARCH=arm64 ... Image -j$(nproc)     # 用源码树现有 .config
   # 确认输出里出现 CC drivers/hid/hid-nanosic-wn8030.o，并比较新 Image 的 sha256
   ```
2. **打 boot 镜像（Android boot v4）**：
   - 不能改偏移 20 处的 `header_size`（=1584）。
   - 正确做法：取一个能正常启动的镜像（`boot_kbd2.img` 或 `boot_ir.img`）的**前 4096 字节**作头；把 offset `8`（`kernel_size`）改为 `len(Image + dtb)`；offset `12`（`ramdisk_size`）置 0；后面拼接 `Image` + `dtb`，总长按 4096 字节对齐补零。（0042 的 `boot_touchfix.img` 即复用 `boot_kbd2.img` 的头；注意别用更早的 `orig_boot_hdr.bin`，那份头 `header_size=0`，会打出全零头导致回退 Slot A。）
   - 检查：`xxd -l 32 boot_new.img` 前 8 字节是 `ANDROID!`，且 `python3 -c "print(int.from_bytes(open('boot_new.img','rb').read(4)[8:12]...` 头非零。
3. **刷入**：`fastboot flash boot_b boot_new.img`（或平板内 `dd if=boot_new.img of=/dev/sde39 bs=4096`），然后 `fastboot reboot` 或 sysrq 重启。验证：`uname -a` 的编译时间/版本变化，`sha256sum /dev/sde39`（要跳过头部非镜像部分则直接对比写入即可）。

## 5. 屏幕键盘 / 触摸屏 / 桌面调试要点

- **当前屏幕键盘是 KWin + Maliit**：`ps -eo args | grep -E '[m]aliit-keyboard|[k]win_wayland'`，应为 `kwin_wayland --drm --socket wayland-0 --xwayland --inputmethod /usr/bin/maliit-keyboard` 及 `/usr/bin/maliit-keyboard`。
  - 查显隐：`runuser -u ygf -- env DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus qdbus org.kde.KWin /VirtualKeyboard org.freedesktop.DBus.Properties.Get org.kde.kwin.VirtualKeyboard visible`
  - 切换：点任务栏键盘图标（`run-kbd`）或 `qdbus ... org.kde.kwin.VirtualKeyboard.forceActivate` / 置 `active false`。
  - Maliit 日志在 `/tmp/plasma.log`（由 KWin 拉起），可看到 `sendCommitString`。
  - 旧 `touch-kbd.py` socket（`/run/user/1000/touch-kbd.sock`）已不再使用；不要再启 fcitx5，否则 Maliit 不弹。
- **触摸屏**：`Novatek NT36532 Touchscreen`（`/dev/input/event2`，X 0..3199 / Y 0..2135）。先 `evtest /dev/input/event2` 看一次按压是否只产生一个 `ABS_MT_TRACKING_ID` 周期；若又出现“按下 16 ms 松开再按”的碎片，说明 0042 补丁没生效（查 `uname -a` 是否 `#5`、是否刷错分区）。**不要重新打开 PowerDevil DPMS**：`powermanagementprofilesrc` 必须 `idleTime=0`，否则 `bl_power=4` 会让 panel unprepare 并 `disable_irq`，触摸将无法唤醒；熄屏只由 `pwrkey-daemon.py` 写 `brightness=0`。
- 截屏：`runuser -u ygf -- env XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus python3 /tmp/shot.py /tmp/x.png`。
- 会话总线若坏：先 `ps -eo user,pid,args | grep 'dbus-daemon --session'` 应只有 1 个属于 ygf 的进程，多的话清 `/run/user/1000/bus*` 后重启桌面。
- 缩放：`runuser -u ygf -- env XDG_RUNTIME_DIR=/run/user/1000 QT_QPA_PLATFORM=wayland kscreen-doctor -j`；改配置前备份 `/home/ygf/.config`。

## 6. apt / Chrome

- 已改用**华为云 `ubuntu-ports` 直连**（`/etc/apt/sources.list.d/ubuntu.sources`），无需电脑端跑 `apt_proxy2.py`；旧 `99proxy` 已删除/禁用，仓库 rootfs 中也已移除。
- 升级：`sudo apt update && sudo apt upgrade`（Chrome 官方源在 `/etc/apt/sources.list.d/google-chrome.sources`）。
- 时间校准：`muyu-timesync` 开机自动恢复 + HTTP Date 对时，Chrome 证书报错不会再因 1971 年时间出现。
- 不要装 `snapd`：已 pin 为 -1。

## 7. 建议的下一步（按价值排序）

1. ~~补齐仓库缺失的最终集成脚本~~ ✅ **已完成并持续同步（2026-12-30）**：设备端文件已拉取到 `ubuntu/rootfs/`（**112 个**，含 `SHA256SUMS`，逐文件校验一致；含 systemd 单元、睡眠钩子、焦点笔、托盘拖拽等新增文件；设备本地 `pen_mac` 不入库）。
2. ~~WiFi 连接~~ ✅ `ath12k` + NetworkManager 正常；上一轮已确认新内核重启后自动连上已保存的家庭 WiFi。可选：把 `muyu-wifi-watchdog.py` 接进 `muyu-init` 作为兜底，并做断网重连压测。
3. ~~触摸屏重复输入~~ ✅ 0042 补丁 + `boot_touchfix.img` 已刷入生效；可在真实使用中继续观察是否还有其它触控抖动。
4. **原装键盘/触控板 + 手写笔复测**：键盘 MiAuth 唤醒后可自愈；焦点笔充电由 `muyu-pen-charger-lite.py` 处理（`pen_soc` 真实路径 `/sys/bus/auxiliary/devices/pmic_glink.power-supply.0/`，已修 `pen_soc=255` 误判满电导致 15s 关 TX 的 bug，实测吸附 `tx_vout=6283mV`/`tx_iout=243mA`）；新增 `muyu-pen-auto-connect.py` + `muyu-pen-auto-connect.service` 监听 `pen_hall3` 吸附边沿，有 `/etc/muyu/pen_mac` 即自动重启 `focus-pen-ble.service` 重建 L2CAP ATT 压感/侧键桥（可取 `/run/muyu-pen-connect-now` 手动触发扫描）。Linux 侧主动 BLE 扫描收不到笔的广播，已改从安卓侧 `su -c grep Focus /data/misc/bluedroid/bt_config.conf` 取得笔的 BLE MAC 并写入设备本地 `/etc/muyu/pen_mac`（不入库），实测断开后触发吸附/手动事件 2s 内自动重连 L2CAP ATT，压感/侧键桥已建立（§2.18）；吸附时顶部小弹窗显示电量/正在充电、隐藏托盘电池图标见 `muyu-pen-ui.py` + `muyu-pen-popup.py` + `kwinrulesrc`（§2.19）；笔尖压感/侧键真实数值待用户实际书写复测。
5. **睡眠/休眠（2026-12-30 分级方案 + 可配置；唤醒黑屏与锁屏问题已修）**：`systemctl suspend` / 开始菜单睡眠走**真 `s2idle`**（最省电，**按电源键唤醒**，手指点屏唤醒受 THP 固件限制未通），睡眠前后由 `muyu-sleep-hooks.sh` + `muyu-resume.service` 恢复蓝牙/笔桥/USB 网络。空闲/合盖先由 `pwrkey-daemon` 只写背光（摸屏即亮），**持续黑屏达到「睡眠设置」里的分钟数（默认 5 分钟）无操作自动进真 `s2idle`**，并按开关在睡前自动锁屏；设置入口为开始菜单/设置分类里的「睡眠设置」（`muyu-power-settings.py`，写 `~/.config/muyu-power.conf`，0=不自动睡眠，即时生效），见 `STATUS.md` §2.20。临时禁止可建 `/run/muyu-no-auto-suspend`，秒级临时覆盖写 `/run/muyu-auto-suspend-sec`。hibernate 未启用；想退回纯假睡眠见 `STATUS.md` §2.15。唤醒后如遇黑屏/未锁屏，先看 §2.20 的「深夜修正」：daemon 挂起前会等 `org.kde.screensaver GetActive=true` 并写 `/run/muyu-fake-sleep-bl`，`kscreenlockerrc` 已设 `LockOnResume=true`；**切勿在唤醒瞬间反复长按电源键**（会触发 PMIC 硬件复位重启）。
6. **红外 / 指纹**：红外用户态未验证；指纹涉及 RPMB，未经确认不碰。
7. **稳定性**：长时间播放/编译/反复合盖、开关屏测试；重点观察 `pwrkey-daemon`、`muyu-logind-bridge`、会话总线与 WiFi 保活。
