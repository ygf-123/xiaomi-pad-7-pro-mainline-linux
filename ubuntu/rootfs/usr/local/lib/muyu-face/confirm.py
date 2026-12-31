#!/usr/bin/env python3
"""面容认证通过后，替用户按下锁屏上的「Unlock」。

KDE Plasma 5.27 的锁屏 QML（LockScreenUi.qml）在「没有密码提示符」的情况
下认证成功并不会直接退出 greeter，而是切到 NoPasswordUnlock.qml —— 一个
Unlock 按钮，等用户再按一次回车或点一下。为了让「按一下键/碰一下屏幕
→ 扫脸 → 解锁」一次完成，这里在确认 kscreenlocker_greet 仍在运行时，
用 uinput 注入回车把这一步补掉。

安全约束：
  * greeter 已退出（例如用户手动敲了密码并提交）时直接返回，绝不注入，
    避免回车落到解锁后的桌面应用里；
  * 每次注入前都重新检查 greeter 是否还活着，按钮第一下没吃上才补按，
    最多 3 次，解锁后立即停手；
  * /dev/uinput 不可用时静默跳过，不影响 PAM 结果。
"""
import fcntl
import os
import struct
import time

UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_DEV_SETUP = 0x405C5503
UI_DEV_CREATE = 0x5501
EV_KEY = 1
EV_SYN = 0
KEY_ENTER = 28


def greeter_alive():
    """扫 /proc 找 kscreenlocker_greet，不依赖 pgrep。"""
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open("/proc/%s/cmdline" % name, "rb") as f:
                cmd = f.read()
        except OSError:
            continue
        if b"kscreenlocker_greet" in cmd:
            return True
    return False


def main():
    if not greeter_alive():
        print("confirm skip (no greeter)")
        return 0
    # 等 QML 切到 NoPasswordUnlock 页面、焦点落到 Unlock 按钮
    time.sleep(0.5)
    try:
        fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
    except OSError:
        print("confirm skip (no uinput)")
        return 0
    try:
        fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
        fcntl.ioctl(fd, UI_SET_EVBIT, EV_SYN)
        fcntl.ioctl(fd, UI_SET_KEYBIT, KEY_ENTER)
        setup = struct.pack("HHHH80sI", 0x03, 0x1d6b, 0x0104, 1,
                            b"MUYU-FaceConfirm", 0)
        fcntl.ioctl(fd, UI_DEV_SETUP, setup)
        fcntl.ioctl(fd, UI_DEV_CREATE)
        # 等 udev/KWin/libinput 把这个虚拟键盘接进输入链
        time.sleep(0.7)

        def emit(value):
            os.write(fd, struct.pack("qqHHI", 0, 0, EV_KEY, KEY_ENTER, value))
            os.write(fd, struct.pack("qqHHI", 0, 0, EV_SYN, 0, 0))

        for i in range(3):
            if not greeter_alive():
                break
            emit(1)
            time.sleep(0.06)
            emit(0)
            time.sleep(0.45)
            print("confirm press %d greeter=%s" % (i + 1, int(greeter_alive())))
    finally:
        os.close(fd)
    print("confirm done unlocked=%d" % (0 if greeter_alive() else 1))
    return 0


if __name__ == "__main__":
    main()
