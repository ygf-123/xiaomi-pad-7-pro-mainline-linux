# 内核部分：Nanosic WN8030 磁吸键盘驱动修复 + Novatek NT36532 触摸屏防抖（0042）

## 文件

- `hid-nanosic-wn8030.c` — 修复后的完整驱动源码（对应主线上 `drivers/hid/hid-nanosic-wn8030.c`，基于本仓库 `0001`–`0040` 补丁后的状态）。
- `0041-HID-nanosic-wn8030-fix-multipacket-miauth-init.patch` — 相对「0001–0040 已应用」版本的增量补丁，共 +275 / -74 行。

## 怎么用

```bash
# 在已打 0001-0040 的主线 7.4-rc3 源码树中
git apply /path/to/0041-HID-nanosic-wn8030-fix-multipacket-miauth-init.patch
# 或者直接覆盖
cp hid-nanosic-wn8030.c drivers/hid/hid-nanosic-wn8030.c
```

然后重新编译内核 `Image`。

## 修复内容摘要

1. **多子包解析**：68 字节 I2C 聚合帧里可能有多个子包，遍历并分发：
   - `0x05` 键盘（9 B）、`0x06` Consumer（3 B）、`0x19` 触控板（21 B）
   - `0x22` / `0x23` vendor 子包、`0x24` / `0x26` 变长尾部
   - 帧头判定由 `buf[0] == 0x57` 改为 `(buf[0] & 0x7f) == 0x57`，`buf[2] == 0` 或全零尾包直接跳过。
2. **vendor 包队列化**：16 格环形队列 + workqueue，IRQ 上下文不再阻塞等待 MCU。
3. **统一写命令**：`wn8030_write66()` 走 `regmap_bulk_write(..., 0x5c, buf, 66)`，`w_mutex` 串行化。
4. **主动初始化**（探测/唤醒后）：`0x25` 电源、`0x52` 写 BT MAC（`<键盘MAC>`）、`0xa1` 读 MCU 状态、`0x01` 查版本、`0x21/0x23` 触控板/背光，外加 12 秒周期保活。
5. **MiAuth AfterU 状态机**（`handle_vendor()` 按 `p[4]` 分发）：
   - `0xa2` 状态上报；`0x31` Init 响应 → 发 Step3；`0x32` Step3 响应；`0x24` 认证请求 → 触发 token 工作
   - 独立 `auth_token_work`：唤醒 `/dev/nanosic_auth` 的读方（用户态 `/usr/local/bin/xiaomi_devauth` 用 `devauth.mbn` 离线算 token），收到后写 Step5，3 秒超时
6. **日志收敛**：`vendor type` / `kb key` 降为 `dev_dbg`，零填充帧静默。

## 验证标准（真机）

- 内核日志出现 `xm_auth_s3t1 ret=0` 与 `sent auth step5 token, ret=0`；
- 键盘状态上报 `st=0x23`、`b18=0x00`（原厂 `parseKeyboardStatus` 正常连接判定，`0x43` 为异常）；
- `/proc/bus/input/devices` 同时出现 `Xiaomi Keyboard`（15D9:00A3）与 `Xiaomi Touchpad`（15D9:00A1）；
- 按键/触控板在桌面有真实事件。

实测结果：以上全部通过；最终内核镜像见 `../images/boot_kbd2.img`，SHA256 `fc879058336a1efcd64cdf11435246df5f76707a29aceffb5213897afdca25bd`。

## 重新打包 boot 镜像的坑（必须看）

- 早期 `boot_kbd1.img` 前 4096 字节全零导致 bootloader 不认、自动回退 Slot A。
- 根因：Android boot v4 的 `header_size` 在 **offset 20**（本机 = 1584），不是 offset 44（那是 cmdline 起始区，值为 0）。
- 正确做法：复用正常镜像前 4096 字节头，只改：
  - offset `8`（4 字节小端）= `len(Image + dtb)`；
  - offset `12`（4 字节小端）= `0`（本方案无单独 ramdisk）；
  - 头之后直接跟 `Image` + `dtb`，文件总长按 4096 字节对齐补零。
- 刷入后校验：`fastboot getvar current-slot` 为 `b`；`uname -a` 显示新编译时间。


---

## 0042：Novatek NT36532 触摸屏——单次按压被拆成多次触点（屏幕键盘重复字符）

- **补丁正本**：仓库根 `kernel/patches/0042-Input-novatek-nt36532-spi-hold-contacts-across-brief-blank-frames.patch`
  （对应主线 `drivers/input/touchscreen/novatek-nt36532-spi.c`，基于 0001–0041 之后的状态，SHA256 `b7795ebce52eeea213d3aaf1c59fcfe2ffb68dda3d07a5e94319e99f64e0b384`，`git apply` 可干净应用）。
- **现象**：Ubuntu 桌面弹出 Maliit 屏幕键盘后，点一下 `8` 会打出 `88`；输 WiFi 密码 `<WiFi密码>` 实际提交成 16 个 `8`，导致密码错误连不上。输入框里也偶发单字母重复。
- **根因**：`evtest /dev/input/event2`（Novatek NT36532 Touchscreen）显示一次物理按压被上报成 2~3 个独立触点周期：
  `ABS_MT_TRACKING_ID=0` 按下 → 约 16 ms 后 `TRACKING_ID=-1` 松开 → 约 8 ms 后新 `TRACKING_ID` 再次按下。
  原因是热图解析偶发 1~2 帧信号低于检测阈值（`max_pos < 80` 或没有超过 `NVT_TOUCH_THRESH` 的局部极大值），旧驱动每帧空白都立即释放触点，下一帧又新建 tracking id。Maliit 对每次按下提交一个字符，于是出现重复。同时 KWin 日志可见 `TouchPointPressed without previous release event`。
- **修复**（`NVT_BLANK_HOLD = 2`）：在 `struct nvt_ts_data` 记录上一帧有效触点 `last_pos[NVT_MAX_TOUCHES]` / `last_count` 与连续空白帧计数 `blank_cnt`。
  - 解析到有效触点：保存 `last_pos/last_count`，`blank_cnt = 0`。
  - 空白帧（`max_pos < 80` 或 `!count`）：若 `was_touching && blank_cnt < NVT_BLANK_HOLD`，则按 `last_pos/last_count` 重发触点并返回（不释放）；连续空白超过 2 帧才走正常释放。真实抬手会持续多帧空白，所以释放只延迟约 25 ms。
- **编译/刷机**：平板重启后 RTC 回到 1971，源码 mtime 可能比当前时间“更新”导致 `make` 跳过编译；先 `date -s "2026-12-28 06:12:00"` 再 `touch` 源码并增量编译。生成的 boot 镜像 `boot_touchfix.img`（62,140,416 B，SHA256 `9d19072779ac54d2351272df6214fcf6b9be19e2bbdf2518fc25c1a34ad96e68`）沿用 `boot_kbd2.img` 的前 4096 字节头，仅改 offset 8/12，已写入 `/dev/sde39`（`boot_b`）。`uname -a` 为 `7.4.0-muyu-slim #5 ... Mon Dec 28 06:12:07 CST 2026`。
- **验证**：重启后在屏幕键盘点 `8` 只出现一个 `8`，连续输入 WiFi 密码可一次连上（详细步骤见 `docs/STATUS.md` §2.9）。
