# MUYU Ubuntu 切换磁贴（com.muyu.ubuntutile）

HyperOS 控制中心快捷磁贴：点击后以 root 执行 `/data/adb/switch-slot b`，写入 misc 槽位并重启进入 Ubuntu（Slot B）。

## 已部署构建

- APK：`MuyuSwitchTile.apk`（已签名，可直接安装）
- 包名：`com.muyu.ubuntutile`
- 版本：`versionName 2.2` / `versionCode 4`
- 应用/磁贴显示名：`切换Linux`
- SHA256：`9ad1173d1cf5ddfdfb9cec4db18368a79c82c0f020a73c03258556acce08fff6`
- 构建时间：2026-12-28

## 安装与使用

1. 将 `MuyuSwitchTile.apk` 安装到 HyperOS（可 `adb install -r MuyuSwitchTile.apk`，或在平板上直接打开安装）。
2. 确保 HyperOS 已通过 Magisk root，且 `/data/adb/switch-slot` 存在并具有可执行权限。
3. 首次使用时按提示授予该应用 Root 权限。
4. 下拉控制中心 → 编辑磁贴 → 添加「切换Linux」。
5. 点击磁贴后平板会切到 Slot B 并重启进入 Ubuntu；Ubuntu 侧可用 `muyu-reboot-android-gui` 或 `boot-android` 切回 HyperOS。

> 该 APK 使用本机测试签名（与已部署版本一致）；如需覆盖安装升级，请保留签名一致，否则先卸载旧版再安装。

## 源码

- `AndroidManifest.xml`
- `res/drawable/ic_qs_ubuntu.xml`
- `src/com/muyu/ubuntutile/*.java`
