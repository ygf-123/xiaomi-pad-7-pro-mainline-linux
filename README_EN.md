# Xiaomi Pad 7 Pro (`muyu` / SM8635) Mainline Linux 7.4 + Ubuntu 24.04 (KDE Plasma 5.27) Dual-Boot

**English** | [简体中文](README.md)

> This repository documents the **actual configuration of this Xiaomi Pad 7 Pro** (`muyu`, Qualcomm Snapdragon 8s Gen 3 / **SM8635** `cliffs`):
> **Slot A keeps the stock HyperOS 4.0.4.0** untouched, while **Slot B runs mainline Linux `7.4.0-rc3` + Ubuntu 24.04.5 LTS (noble) arm64 + KDE Plasma 5.27 Wayland**, with one-tap switching between the two systems.
>
> The earlier Arch Linux ARM + KDE Plasma 6 setup has been superseded by the Ubuntu 24.04 build and is kept only as an archive ([docs/README_EN_ARCH_LEGACY.md](docs/README_EN_ARCH_LEGACY.md)).

---

## 📌 Current Device Configuration

| Item | Value |
| --- | --- |
| Device | Xiaomi Pad 7 Pro (`muyu`, SM8635 / Snapdragon 8s Gen 3) |
| Stock system (Slot A) | **HyperOS 4.0.4.0 (Android 17, kernel 6.1.157)**, rooted with Magisk 31.1, partitions untouched, kept as fallback |
| Linux system (Slot B) | **Ubuntu 24.04.5 LTS (noble) arm64** + **KDE Plasma 5.27 Wayland** (user `ygf`, systemd PID 1) |
| Linux kernel | Mainline **Linux 7.4.0-rc3** (`muyu-slim` config, patches 0001–0044); current `boot_b` is `boot_stable_21.img` (`#21`, includes 0042/0043/0044) |
| Boot chain | bootloader → `boot_b` (Android boot v4: kernel + DTB + initramfs) → initramfs `/init` → find `PARTNAME=linux` → `switch_root` → systemd |
| Root filesystem | `/dev/sda33`, GPT `PARTNAME=linux`, ext4, ~220 GiB |
| Switching | HyperOS Quick Settings tile **"切换Linux"** (`com.muyu.ubuntutile`) reboots into Ubuntu; Ubuntu desktop **"切换回 Android"** reboots back to HyperOS |
| Maintenance link | USB NCM `172.16.42.1` (SSH 22), serial `/dev/ttyGS0` (Windows COM3, 115200) |
| Test account | `ygf` / root (default password not published here — see local device notes; trusted environments only, change it for daily use) |

> The currently flashed boot image `boot_stable_21.img` (62,205,952 B, SHA256 `99e0446b1740f84895a9140a858f3061582c125a1e207de79003389fe26e5867`) is now included in `ubuntu/images/` (also kept on the tablet at `/root/kernel-build/`). `boot_kbd2.img` is the older backup (includes 0041 keyboard fix, without 0042).

---

## 📊 Driver / Hardware Support (verified on Ubuntu 24.04)

### ✅ Working / complete

| Subsystem | Hardware / driver | Notes |
| --- | --- | --- |
| SoC / clocks / bus | SM8635 (GCC, RPMh, TLMM, IOMMU, UFS deep sleep `spm_lvl=5`) | 3-cluster passive thermal throttling, `zstd` ZRAM, memory map inherited from bootloader FDT (8G/12G/16G SKUs) |
| Display | 3200×2136 @ 120Hz dual DSI DSC 1.1, dual KTZ8866 backlight | Auto-detects Tianma / CSOT panels; KDE desktop at 240% scale |
| GPU | Adreno 735 (Mesa Freedreno) | Smooth KDE Plasma 5.27 Wayland rendering |
| Touchscreen | Novatek NT36532 (SPI TDDI) | Patch 0042 fixes fragmented contacts (no double characters); 0043 supports s2idle suspend/resume; IRQ ~120/s |
| Magnetic keyboard & touchpad | Nanosic WN8030 + WN8012 | Patch 0041: multi-subpacket parsing, MiAuth state machine, active init; full keys, multitouch pad, 100-level backlight, lid-close blank, resume reconnect (re-test with keyboard attached) |
| Focus Pen (P81c) | NT36532 THP + BLE L2CAP ATT | Pressure/side-button bridge (`focus_pen_ble.py`, 8191-level pressure verified), magnetic Qi reverse charging (fixed `pen_soc=255` false cutoff), auto-reconnect on attach (pen BLE MAC is device-local, not published here), top charging popup + hidden-tray battery icon; three side buttons customizable via Pen Button Settings (default PageUp / PageDown / Esc, forwarded through uinput; volume/screenshot/lock/mouse buttons etc.) |
| Wi-Fi / Bluetooth | WCN7850 (`ath12k` + `hci_qca`) | Patch 0044 prevents `qca_suspend` timeout from aborting suspend; `muyu-sleep-hooks.sh` unbinds UART before sleep and rebinds/restarts Bluetooth and pen bridge after resume |
| Audio speakers | 4× AW88261 + AudioReach | `QUINARY_MI2S_RX`, PipeWire + WirePlumber + UCM2, `muyu-audio-server` |
| Power management | `pwrkey-daemon.py` + `muyu-power-settings.py` | 60s idle blank (touch/key wakes); after `auto_suspend_minutes` (default 5) enters real `s2idle`, locking first and waiting for real greeter + `LockedHint=yes` + 3s settle; uses `setpriv` (not `runuser`) to avoid creating a new logind session that would drop KWin's DRM master (black screen bug); suspend hooks protect Bluetooth/pen/USB; KDE menu Sleep and `systemctl suspend` also use `s2idle` |
| On-screen keyboard | KWin `--inputmethod` + Maliit 2.3.1 | English/digits/backspace work, `en` + `zh-hans` configured; taskbar `run-kbd` toggles; auto-suppressed when a physical keyboard is attached (`muyu-vkbd-guard`) |
| USB-C / debug | QMP PHY + WCD9395 USBSS | USB NCM network (SSH lifeline), `ttyGS0` serial; `usb0` restored by resume hook |
| Desktop | KDE Plasma 5.27 + customizations | Chinese UI, power menu entries + sleep settings, Windows-style system tray (SNI + drag-to-reorder/hide via `muyu-tray-dnd`), clock at far right, QQ tray icon works (`statusnotifierwatcher`) |
| Dual-boot | Slot A ↔ Slot B | HyperOS 4.0.4.0 with Magisk 31.1 + "切换Linux" tile; Ubuntu `muyu-reboot-android-gui` / `boot-android` |
| System | systemd PID 1 + custom services | Cold boot: 0 failed units; apt via Aliyun/Huawei mirrors, Chrome repo, snapd pinned off; `muyu-timesync` restores clock |

### ⚠️ Partial / unverified

| Item | Status |
| --- | --- |
| Chinese pinyin candidates (Maliit) | `zh-hans` configured and candidate bar enlarged; not fully verified in daily typing |
| Built-in microphone | WCD9395 `AMIC1 + AMIC3` + AudioReach path brought up (loopback signal on Arch); not auditioned on Ubuntu |
| Rear 50MP / front 32MP cameras | Mainline CAMSS / OV32D40 / S5KJN1 support merged (color output verified on Arch); `libcamera` userspace not installed/verified on Ubuntu |
| Video decode/encode | Iris VPU 3.3 VA-API kernel support present (4K60 decode verified on Arch); not verified on Ubuntu |
| IR blaster | Kernel/DTS and `muyu-ir` exist; not re-tested in this round |
| Tablet mode (360° folded keyboard) | `SW_TABLET_MODE` wired in DTS, logged only, no anti-touch logic yet |
| Wake on touch (LPWG) | Firmware modes `0x13` / `op_mode=2` unusable; real sleep wakes via **power key** or RTC; the blank-backlight stage still wakes on touch |
| `kscreen-doctor` stability | Occasional crash / needs `QT_QPA_PLATFORM=wayland`; back up config before changing scale |
| Long-term stability | Short-term / daily multi-round verification only, no stress test yet |

### ⏳ Not adapted / ⛔ Do not touch

| Item | Status |
| --- | --- |
| Side fingerprint (FPC + QTEE `fpcmuy`) | ⛔ **Do not touch**: requires UFS RPMB / KeyMint HAT, risks breaking Slot A HyperOS `/data` decryption (`KM_ERROR_INVALID_KEY_BLOB`) and conflicts between dual systems |
| Haptic motor | ⏳ Not adapted |
| Hibernate | ⏳ Disabled (only `s2idle` suspend) |

---

## 📁 Repository Layout

```text
.
├── README.md                         # Chinese README (current Ubuntu 24.04 setup)
├── README_EN.md                      # This file
├── LICENSE                           # GPL-2.0
├── kernel/
│   └── patches/                      # Mainline 7.4-rc3 patches 0001–0040 + 0042 touch + 0043 touch wakeup + 0044 hci_qca suspend
├── ubuntu/                           # ★ Active Ubuntu 24.04 build (main maintenance area)
│   ├── docs/
│   │   ├── STATUS.md                 # Full status: root causes, verification, open items
│   │   └── HANDOVER.md               # Handover manual: connect/debug/rebuild/pitfalls
│   ├── kernel/
│   │   ├── hid-nanosic-wn8030.c      # Fixed keyboard/touchpad driver
│   │   ├── 0041-HID-nanosic-wn8030-fix-multipacket-miauth-init.patch
│   │   └── README.md                 # 0041/0042 notes and boot image packaging
│   ├── rootfs/                       # Device rootfs overlay (real paths, 112 files, SHA256SUMS; device-local `pen_mac` excluded)
│   ├── system/README.md              # Overlay file list and behavior
│   ├── images/
│   │   ├── boot_stable_21.img        # Current boot_b image (#21, includes 0042/0043/0044)
│   │   ├── boot_kbd2.img             # Older boot image (0041 keyboard fix, no 0042)
│   │   └── ubuntu-muyu-rootfs.tar.gz # Ubuntu 24.04.5 base + adaptation scripts
│   └── tools/                        # Flash/backup/migration scripts; validate_repo.sh self-check, make_bootimg.py boot packer
├── dualboot/                         # A/B switch tools and HyperOS tile source (muyu-linux-tile)
├── rootfs/                           # Archive: previous Arch Linux ARM + KDE Plasma 6 customization
├── docs/                             # Archive: previous Arch install/troubleshooting docs
└── userspace/                        # Archive: fingerprint fprintd experiments
```

---

## 🛠️ Quick Start

- **Status**: read [`ubuntu/docs/STATUS.md`](ubuntu/docs/STATUS.md) first (as of 2026-12-30, §2.1–§2.23 fixes and open items).
- **Handover**: read [`ubuntu/docs/HANDOVER.md`](ubuntu/docs/HANDOVER.md) (SSH/serial, restart/recovery, kernel build, boot packaging pitfalls).
- **Userspace files**: [`ubuntu/system/README.md`](ubuntu/system/README.md).
- **Kernel drivers**: [`ubuntu/kernel/README.md`](ubuntu/kernel/README.md).
- **Legacy Arch setup**: [`docs/README_EN_ARCH_LEGACY.md`](docs/README_EN_ARCH_LEGACY.md) (archived, unmaintained).

### Red lines

1. **Never write `/dev/sde11` (`boot_a`), never modify GPT/partitions, never touch Slot A**; if Slot B fails to boot, `fastboot --set-active=b` switches back.
2. **Never touch RPMB or fingerprint enrollment/TA writes.**
3. Back up boot-critical scripts (`cp -a x x.bak-time`) and validate with `bash -n` / `python3 -m py_compile` before rebooting.
4. Test SSH login is for trusted USB NCM / home LAN only; set your own password (see local device notes).

---

## 🙏 Credits

- **[map220v](https://github.com/map220v)** — `hid-nanosic-wn8030` driver and `sheng_devauth` QTEE authentication.
- **[radxa-pkg/qcom-va-driver](https://github.com/radxa-pkg/qcom-va-driver)** — Qualcomm Iris VPU userspace VA-API and kernel HFI/V4L2 references.
- **[UniXNU/UniXNU-sheng](https://github.com/UniXNU/UniXNU-sheng)** & **[ianchb/sm8550-mainline](https://github.com/ianchb/sm8550-mainline)** — Nanosic WN8030 backlight (`0x23`) and Consumer Control references.
- **[sonicepro/Linux-xiaomi-sheng](https://github.com/sonicepro/Linux-xiaomi-sheng)** — Xiaomi Pad 6S Pro Linux packaging and `devauth` integration.
- **yym108** — sleep hook and `focus_pen_ble.py` native L2CAP ATT reference.
- **Junjie Cao** — upstream `panel-novatek-nt36532.c` framework reference.
- **Qualcomm & Linux mainline community** — SM8635/SM8650 drivers, `qcomtee`, `ath12k`, Freedreno/Mesa, AudioReach.
- **Ubuntu & KDE** — ARM64 desktop ecosystem.

---

## 📜 License

- Root [`LICENSE`](LICENSE): **GNU General Public License v2.0**.
- Kernel patches follow their original file licenses (drivers GPL-2.0-only, DTS BSD-3-Clause, dt-bindings GPL-2.0-only OR BSD-2-Clause).
- Userspace scripts, tools and QML patches are **GPL-2.0-or-later** unless noted otherwise.
