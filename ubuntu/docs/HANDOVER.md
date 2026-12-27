# 交接手册（给下一位接手的 AI / 开发者）

> 阅读顺序：先看 [`STATUS.md`](STATUS.md) 了解现状，本文件只讲**怎么上手操作**。

## 1. 连接设备

| 通道 | 方法 | 说明 |
| --- | --- | --- |
| USB NCM + SSH | `ssh root@172.16.42.1`（或 `ssh ygf@172.16.42.1`），密码已脱敏 | 平板用 USB 连电脑且内核 gadget 正常时出现；Windows 侧本机地址 `172.16.42.3`。现在如果没有 `172.16.42.x` 网卡，说明平板没插着或 USB gadget 没起 |
| 串口 | Windows `COM3`（设备端 `/dev/ttyGS0`，115200 8N1，DTR=true） | 内核早期日志、initramfs 阶段的唯一入口；无需登录直接 root shell |
| ADB / Fastboot | `platform-tools/adb.exe`、`fastboot.exe` | 平板在 HyperOS（Slot A，需开 USB 调试）或 fastboot 模式下使用；`adb reboot bootloader` |
| 手机/局域网 SSH | `ssh ygf@<平板IP>`，密码已脱敏 | 平板连 WiFi/热点后 `hostname -I` 查 IP；目前 WiFi 不会自动重连 |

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
| `/usr/local/sbin/start-plasma` | 拉起 kwin_wayland、plasmashell、kded5、fcitx5、kbd 守护、开机锁屏 | `rootfs/usr/local/sbin/start-plasma` ✅ |
| `/usr/local/bin/pwrkey-daemon.py` | 空闲关屏/合盖/键盘背光 | `rootfs/usr/local/bin/pwrkey-daemon.py` ✅ |
| `/usr/local/bin/touch-kbd.py` | 屏幕键盘 v2 | `rootfs/usr/local/bin/touch-kbd.py` ✅ |
| `/usr/local/bin/run-kbd` | 任务栏切换键盘 | `rootfs/usr/local/bin/run-kbd` ✅ |
| `/usr/local/sbin/muyu-kbd-auto.py` | 键盘保活 | `rootfs/usr/local/sbin/muyu-kbd-auto.py` ✅ |
| `/usr/local/sbin/muyu-lock-on-boot.py` | 开机锁屏 | `rootfs/usr/local/sbin/muyu-lock-on-boot.py` ✅ |
| `/usr/local/sbin/muyu-logind-bridge.py` | logind 兼容桥 | `rootfs/usr/local/sbin/muyu-logind-bridge.py` ✅ |
| `/usr/local/sbin/muyu-power-action.sh` | 关机/重启/睡眠 | `rootfs/usr/local/sbin/muyu-power-action.sh` ✅ |
| `/usr/local/sbin/muyu-plasma-postsetup` | 托盘/缩放等后处理 | `rootfs/usr/local/sbin/muyu-plasma-postsetup` ✅ |
| `/usr/local/bin/xiaomi_devauth` + `/usr/local/sbin/muyu-kbd-auth` | MiAuth 离线 token 计算与看门狗 | `rootfs/usr/local/bin/`、`rootfs/usr/local/sbin/` ✅（另需 `/lib/firmware/devauth.mbn`） |
| `/etc/muyu/no-boot-lock` | 临时关闭开机锁屏（调试） | 运行期开关，非持久文件 |
| 其余 40 余个辅助脚本与 `/etc` 配置 | 网络/蓝牙/音频/红外/启动器/udev/apt/pam | `ubuntu/rootfs/`（完整对照见 `system/README.md`） |
| `/root/kernel-build/linux-7.4/` | 内核源码树（已打 0001–0041 补丁） | `kernel/` |
| `/root/kernel-build/boot_kbd2.img` | 当前刷入的 boot 镜像 | `images/boot_kbd2.img` |

## 4. 重编内核 / 重打 boot 镜像（重要）

1. **时钟坑**：平板 RTC 可能回退，源码 mtime 变“未来”会导致 `make` 认为无需重编（镜像 hash 不变）。
   ```bash
   date -s "$(curl -sI http://mirrors.aliyun.com | grep -i '^date:' | cut -d' ' -f2-)"  # 或手工设时间
   rm -f drivers/hid/hid-nanosic-wn8030.o drivers/hid/built-in.a vmlinux.o arch/arm64/boot/Image
   make ARCH=arm64 ... Image -j$(nproc)     # 用源码树现有 .config
   # 确认输出里出现 CC drivers/hid/hid-nanosic-wn8030.o，并比较新 Image 的 sha256
   ```
2. **打 boot 镜像（Android boot v4）**：
   - 不能改偏移 20 处的 `header_size`（=1584）。
   - 正确做法：取一个能正常启动的镜像（`boot_ir.img`）的**前 4096 字节**作头；把 offset `8`（`kernel_size`）改为 `len(Image + dtb)`；offset `12`（`ramdisk_size`）置 0；后面拼接 `Image` + `dtb`，总长按 4096 字节对齐补零。
   - 检查：`xxd -l 32 boot_new.img` 前 8 字节是 `ANDROID!`，且 `python3 -c "print(int.from_bytes(open('boot_new.img','rb').read(4)[8:12]...` 头非零。
3. **刷入**：`fastboot flash boot_b boot_new.img`（或平板内 `dd if=boot_new.img of=/dev/sde39 bs=4096`），然后 `fastboot reboot` 或 sysrq 重启。验证：`uname -a` 的编译时间/版本变化，`sha256sum /dev/sde39`（要跳过头部非镜像部分则直接对比写入即可）。

## 5. 屏幕键盘 / 桌面调试要点

- 键盘切换：`python3 -c 'import socket;s=socket.socket(socket.AF_UNIX);s.connect("/run/user/1000/touch-kbd.sock");s.send(b"user-toggle");print(s.recv(64))'`（由 ygf 身份或 root 均可连 socket）；`status` 查询状态；按键坐标在 `/tmp/touch-kbd-buttons.json`。
- 触摸屏设备是 `Novatek NT36532 Touchscreen`（`/dev/input/event2`，X 0..3199 / Y 0..2135），键盘自身虚拟设备是 `MUYU-TouchKBD2`。模拟点击可向触摸屏 event 写 `ABS_MT_TRACKING_ID=0 → ABS_X/Y → BTN_TOUCH=1 → SYN_REPORT`。
- uinput 需要 `/dev/uinput` 可写（已 0666）。
- 截屏：`runuser -u ygf -- env XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus python3 /tmp/shot.py /tmp/x.png`。
- 会话总线若坏：先 `ps -eo user,pid,args | grep 'dbus-daemon --session'` 应只有 1 个属于 ygf 的进程，多的话清 `/run/user/1000/bus*` 后重启桌面。
- 缩放：`runuser -u ygf -- env XDG_RUNTIME_DIR=/run/user/1000 QT_QPA_PLATFORM=wayland kscreen-doctor -j`；改配置前备份 `/home/ygf/.config`。

## 6. apt / Chrome

- 电脑端必须运行 `python tools/apt_proxy2.py`（监听 `0.0.0.0:3129`，支持 CONNECT）；平板 `/etc/apt/apt.conf.d/99proxy` 指向 `http://172.16.42.3:3129`。
- 若 WireGuard/NCM 网卡地址变化，同步改 `99proxy` 里的 `172.16.42.3`。
- 升级：`sudo apt update && sudo apt upgrade`（Chrome 也走官方源）。
- 不要装 `snapd`：已 pin 为 -1。

## 7. 建议的下一步（按价值排序）

1. ~~补齐仓库缺失的最终集成脚本~~ ✅ **已完成（2026-12-28）**：53 个设备端文件已从平板实机拉取到 `ubuntu/rootfs/`（含 `SHA256SUMS`）。
2. **WiFi 自动连接**：配置 `/etc/wpa_supplicant/wpa_supplicant.conf` 或改用 NetworkManager，开机自动关联。
3. **休眠**：若需要真正零耗电，建 swap 文件/分区 + `boot_b` cmdline 加 `resume=`，并改 `pwrkey-daemon` 合盖走 `pm-suspend` 路径；先小步验证恢复。
4. **屏幕键盘中文候选**：确认 fcitx5 候选窗与自研键盘能同时显示；可考虑把候选词条读过来显示在键盘上方。
5. **稳定性**：长时间播放/编译/反复合盖、开关屏测试；重点观察 `pwrkey-daemon`、`muyu-logind-bridge`、会话总线。
