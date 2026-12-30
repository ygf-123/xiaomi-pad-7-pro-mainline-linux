### `ubuntu-sheng`、`archlinux-sheng`、`sheng-linux-build` 参考笔记

背景：用户给了 <https://github.com/code002-2>，要求看他的仓库/脚本，把对小米平板 7 Pro（muyu，SM8635）项目有参考价值的做法吸收进来。调研后结论如下。

#### 先说结论：不能照搬硬件相关部分

`code002-2` 的仓库主要面向**小米平板 6S Pro（sheng，SM8550）**：

- 内核是 `ianchb/sm8550-mainline`，DTB/固件/驱动全是 SM8550 的；
- rootfs 流程假定 **systemd**（`systemctl enable`、SDDM/GDM、debootstrap/apt 构建镜像）；
- 而我们的 muyu 是 **SM8635**，系统 PID 1 是自研的 `/sbin/muyu-init`，没有 systemd，rootfs 是设备上实跑后拉回的 overlay（`ubuntu/rootfs/`，59 个文件）。

所以 sheng 的内核、固件、传感器/键盘/笔驱动包都无法直接套用；有价值的是**工程方法**。

#### 已经吸收进本仓库的

| 来源（code002-2） | 吸收内容 | 本仓库落点 |
| --- | --- | --- |
| `ubuntu-sheng/.github/workflows/validate.yml` | 用 CI 做 bash -n、Python 语法、shellcheck、关键文件存在性等静态检查，弥补手边环境不方便本地跑整套检查的问题 | `ubuntu/tools/validate_repo.sh`（本地/CI 通用，额外加上 rootfs SHA256 清单、内核补丁 `git apply --numstat`、磁贴 AndroidManifest、boot 模板头/重打包自检）；配套 Actions 模板放在 `ubuntu/tools/validate.yml.example`，因当前 gh OAuth token 没有 workflow scope，推送 `.github/workflows/*.yml` 会被 GitHub 拒绝，需 `gh auth refresh -h github.com -s workflow` 后复制到 `.github/workflows/validate.yml` 即可启用 |
| `ubuntu-sheng/scripts/host/11-make-bootimg.sh` | 把 boot 镜像打包从一次性手工操作固化成脚本 | `ubuntu/tools/make_bootimg.py`：因我们的镜像是 **Android boot v4 头**（`header_size=1584`，4096 页对齐），AOSP `mkbootimg` 的 v0 参数不适用；改为复用 `boot_kbd2.img` 前 4096 字节头、仅更新 offset 8 的 `kernel_size`，并带 `--check` / `--self-test`（拆分再重打包与模板逐字节比对） |
| `ubuntu-sheng/.github/workflows/rootfs.yml` | 参数、编排（YAML）、具体步骤（脚本）分离；`upload_artifacts` 合并测试/发布流程避免重复 workflow | 本仓库暂不重建 rootfs，只借鉴文档/脚本组织方式；后续若加打包流程按此拆分 |
| `ubuntu-sheng/scripts/in-chroot/15-nosnap.sh` | Ubuntu 的 Release 通常没有 Archive 字段，用 `Pin: version *` 比依赖 release 匹配更稳 | `ubuntu/rootfs/etc/apt/preferences.d/no-snapd` 已从 `Pin: release *` 改为 `Pin: version *`（仍保留 `Pin-Priority: -1`，并纳入校验脚本第 7 项） |

#### 看过但这轮不适用的

- **`15-nosnap.sh` / `30-device-packages.sh` / `40-system-config.sh` 中的 systemd、SDDM/GDM、网络与用户配置**：muyu 无 systemd，由 `muyu-init` + `start-plasma` + `muyu-logind-bridge.py` 自行拉起，不能直接 `systemctl enable`。
- **传感器链路**（`adsprpcd-sensorspd.service`、`libssc` 的 QRTR 重试补丁、`wait_for_qmi_service.patch`、`iio-sensor-proxy`）：思路可参考（自动旋转、亮度传感器），但那是 SM8550 的 SSC/ADSP 固件与 QMI 服务名；muyu 要做得先确认 SM8635 的 ADSP/SSC 固件和 QRTR 设备节点，不能盲装。
- **`archlinux-sheng` 的 `xiaomi-sheng-keyboard-helper`、`xiaomi-pen-status`、`xiaomi-charger-mode`、`xiaomi-mipps-auth` 等 PKGBUILD**：都是包装上游 `ianchb/*` 项目的打包脚本，源码/载荷构建时再下载。它们依赖 libssc + sheng 传感器/devauth，并做「折角状态 + 麦克风静音灯」；和 muyu 的键盘（`nanosic-wn8030` / `switch-table-hall` / `muyu-pen-charger-lite.py`）功能主题相近，可作为**回装原装键盘和笔之后的参考方向**，但当前不能直接安装。
- **`sheng-linux-build` 的 rootfs 构建脚本（`sheng-rootfs_build.sh` 等）和 `Steamos-xiaomi-sheng`、`Droidspaces-rootfs-KDE-builder`**：面向 sheng 的 debootstrap/SteamOS/容器构建，和 muyu 的「Slot B 实机 rootfs + overlay」路线不同。
- **`sm8750-video-accel`（Qualcomm Iris VA-API）、`uperf-linux`、`Armadaos`、`libra-linux-6.1`（Pad 8 Pro）等**：平台不同（SM8750/SM8250 等），不适用。

#### 后续可选借鉴点（未实施，需实机验证）

1. **键盘折角 / 手写笔状态指示**：参考 `xiaomi-sheng-keyboard-helper` 与 `xiaomi-pen-status` 的思路，等原装悬浮键盘和笔回装后，确认 muyu 上对应的 IIO/input 节点，再决定是否补一个小守护脚本。
2. **亮度/旋转传感器**：若后续要自动亮度/旋转，先检查 muyu 的 `iio:device*`、`/dev/adsprpc-smd` 与固件是否就绪；参考 `ubuntu-sheng` 的 `adsprpcd` 启动排序与 `libssc` QRTR 重试思路，不要直接抄 SM8550 的 unit。
3. **boot 打包进一步脚本化**：如果以后要完整重建 boot（不只换 Image/dtb，还要改 cmdline 或 dtbo），可在 `make_bootimg.py` 的基础上再加设备树/DTBO 校验，但仍必须保留现有 v4 头格式（详见 `ubuntu/kernel/README.md`）。