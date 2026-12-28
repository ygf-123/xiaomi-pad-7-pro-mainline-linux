# 交接手册（给下一位接手的 AI / 开发者）

> 阅读顺序：先看 [`STATUS.md`](STATUS.md) 了解现状，本文件只讲**怎么上手操作**。

## 1. 连接设备

| 通道 | 方法 | 说明 |
| --- | --- | --- |
| USB NCM + SSH | `ssh root@172.16.42.1`（或 `ssh ygf@172.16.42.1`），密码已脱敏 | 平板用 USB 连电脑且内核 gadget 正常时出现；Windows 侧本机地址 `172.16.42.3`。现在如果没有 `172.16.42.x` 网卡，说明平板没插着或 USB gadget 没起 |
| 串口 | Windows `COM3`（设备端 `/dev/ttyGS0`，115200 8N1，DTR=true） | 内核早期日志、initramfs 阶段的唯一入口；无需登录直接 root shell |
| ADB / Fastboot | `platform-tools/adb.exe`、`fastboot.exe` | 平板在 HyperOS（Slot A，需开 USB 调试）或 fastboot 模式下使用；`adb reboot bootloader` |
| 手机/局域网 SSH | `ssh ygf@<平板IP>`，密码已脱敏 | 平板连 WiFi 后 `hostname -I` 查 IP；`<家庭WiFi>` 已存于 NetworkManager（`autoconnect=yes`），新内核重启后已自动连上（`<平板局域网IP>`） |

- 桌面用户：`ygf`（uid 1000，家目录 `/home/ygf`，会话总线 `unix:path=/run/user/1000/bus`，运行时目录 `/run/user/1000`）。
- root 仍负责硬件守护进程（电源、logind 桥、键盘认证、音频、蓝牙等）。
- **root 不能直接访问 ygf 的会话总线**（会被 D-Bus 拒绝），必须 `runuser -u ygf -- env DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus qdbus ...`。

## 2. 可靠重启 / 恢复

```bash
sync; echo b > /proc/sysrq-trigger    # 可靠重启（无 systemd 时 /sbin/reboot 是 systemctl 软链，不可靠）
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
| `/usr/local/sbin/start-plasma` | 拉起 `kwin_wayland --inputmethod /usr/bin/maliit-keyboard`（屏幕键盘）、plasmashell、kded5、kde-power-service、开机锁屏；不再起 fcitx5 | `rootfs/usr/local/sbin/start-plasma` ✅ |
| `/usr/local/bin/pwrkey-daemon.py` | 空闲/电源键/合盖关背光、检测面板被外部 DPMS 关闭并允许触摸唤醒、键盘背光；从不 suspend | `rootfs/usr/local/bin/pwrkey-daemon.py` ✅ |
| `/usr/local/bin/touch-kbd.py` | 旧自研 uinput 屏幕键盘 v2（**已停用**，仅存档） | `rootfs/usr/local/bin/touch-kbd.py` ✅ |
| `/usr/local/bin/run-kbd` | 任务栏键盘图标：通过 KWin `VirtualKeyboard` D-Bus 切换 Maliit 显隐 | `rootfs/usr/local/bin/run-kbd` ✅ |
| `/usr/local/sbin/muyu-kbd-auto.py` | 旧自研键盘保活（**已停用**，仅存档） | `rootfs/usr/local/sbin/muyu-kbd-auto.py` ✅ |
| `/usr/local/sbin/muyu-wifi-watchdog.py` | wpa_supplicant + busybox udhcpc 的 WiFi 兜底守护（当前未运行，备用） | `rootfs/usr/local/sbin/muyu-wifi-watchdog.py` ✅ |
| `/usr/local/sbin/muyu-kde-power-service.py` | 补齐 `org.kde.Shutdown`，让开始菜单关机/重启生效 | `rootfs/usr/local/sbin/muyu-kde-power-service.py` ✅ |
| `/usr/local/sbin/muyu-lock-on-boot.py` | 开机锁屏 | `rootfs/usr/local/sbin/muyu-lock-on-boot.py` ✅ |
| `/usr/local/sbin/muyu-logind-bridge.py` | logind 兼容桥 | `rootfs/usr/local/sbin/muyu-logind-bridge.py` ✅ |
| `/usr/local/sbin/muyu-power-action.sh` | 关机/重启/睡眠 | `rootfs/usr/local/sbin/muyu-power-action.sh` ✅ |
| `/usr/local/sbin/muyu-plasma-postsetup` | 托盘/缩放等后处理 | `rootfs/usr/local/sbin/muyu-plasma-postsetup` ✅ |
| `/usr/local/bin/xiaomi_devauth` + `/usr/local/sbin/muyu-kbd-auth` | MiAuth 离线 token 计算与看门狗 | `rootfs/usr/local/bin/`、`rootfs/usr/local/sbin/` ✅（另需 `/lib/firmware/devauth.mbn`） |
| `/etc/muyu/no-boot-lock` | 临时关闭开机锁屏（调试） | 运行期开关，非持久文件 |
| 其余 40 余个辅助脚本与 `/etc` 配置 | 网络/蓝牙/音频/红外/启动器/udev/apt/pam | `ubuntu/rootfs/`（完整对照见 `system/README.md`） |
| `/root/kernel-build/linux-7.4/` | 内核源码树（已打 0001–0042 补丁；`novatek-nt36532-spi.c.bak-pretouchfix` 为 0042 前备份） | 根 `kernel/patches/`（含 `0042-...patch`） |
| `/root/kernel-build/boot_touchfix.img` | **当前刷入**的 boot 镜像（`7.4.0-muyu-slim #5`，含 0042，SHA256 `9d190727…e68`，62 MB 未入库） | 说明见 `kernel/README.md` |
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
- **触摸屏**：`Novatek NT36532 Touchscreen`（`/dev/input/event2`，X 0..3199 / Y 0..2135）。先 `evtest /dev/input/event2` 看一次按压是否只产生一个 `ABS_MT_TRACKING_ID` 周期；若又出现“按下 16 ms 松开再按”的碎片，说明 0042 补丁没生效（查 `uname -a` 是否 `#5`、是否刷错分区）。DPMS 关屏时该设备不上报事件，唤醒由 `pwrkey-daemon.py` 写回背光。
- 截屏：`runuser -u ygf -- env XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus python3 /tmp/shot.py /tmp/x.png`。
- 会话总线若坏：先 `ps -eo user,pid,args | grep 'dbus-daemon --session'` 应只有 1 个属于 ygf 的进程，多的话清 `/run/user/1000/bus*` 后重启桌面。
- 缩放：`runuser -u ygf -- env XDG_RUNTIME_DIR=/run/user/1000 QT_QPA_PLATFORM=wayland kscreen-doctor -j`；改配置前备份 `/home/ygf/.config`。

## 6. apt / Chrome

- 电脑端必须运行 `python tools/apt_proxy2.py`（监听 `0.0.0.0:3129`，支持 CONNECT）；平板 `/etc/apt/apt.conf.d/99proxy` 指向 `http://172.16.42.3:3129`。
- 若 WireGuard/NCM 网卡地址变化，同步改 `99proxy` 里的 `172.16.42.3`。
- 升级：`sudo apt update && sudo apt upgrade`（Chrome 也走官方源）。
- 不要装 `snapd`：已 pin 为 -1。

## 7. 建议的下一步（按价值排序）

1. ~~补齐仓库缺失的最终集成脚本~~ ✅ **已完成（2026-12-28）**：设备端文件已实机拉取到 `ubuntu/rootfs/`（59 个，含 `SHA256SUMS`，逐文件校验一致）。
2. ~~WiFi 连接~~ ✅ `ath12k` + NetworkManager 正常；上一轮已确认新内核重启后自动连上 `<家庭WiFi>`。可选：把 `muyu-wifi-watchdog.py` 接进 `muyu-init` 作为兜底，并做断网重连压测。
3. ~~触摸屏重复输入~~ ✅ 0042 补丁 + `boot_touchfix.img` 已刷入生效；可在真实使用中继续观察是否还有其它触控抖动。
4. **原装键盘/触控板 + 手写笔复测**：键盘回装后按 §3 验证 `Xiaomi Keyboard`/`Xiaomi Touchpad` 与 MiAuth 日志；手写笔（`muyu-pen-charger-lite.py` 仅处理充电）输入链路待修。
5. **真正的睡眠/休眠**：当前只有熄屏；若需要零待机耗电，需验证 `suspend`（`/sys/power/state mem`）可稳定唤醒，hibernate 另需 swap + `resume=` + 重建 boot 镜像。
6. **红外 / 指纹**：红外用户态未验证；指纹涉及 RPMB，未经确认不碰。
7. **稳定性**：长时间播放/编译/反复合盖、开关屏测试；重点观察 `pwrkey-daemon`、`muyu-logind-bridge`、会话总线与 WiFi 保活。
