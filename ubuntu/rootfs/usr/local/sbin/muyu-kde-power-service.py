#!/usr/bin/env python3
"""Minimal org.kde.Shutdown / org.kde.LogoutPrompt services for muyu KDE session.

Plasma's leave menu calls org.kde.Shutdown.logoutAndShutdown / logoutAndReboot;
Kickoff's power buttons call org.kde.LogoutPrompt.promptReboot / promptShutDown /
promptLogout.  The stock plasma-shutdown / ksmserver-logout-greeter rely on a
normal Plasma session and hang (D-Bus activation timeout 120s) in this custom
session, which freezes plasmashell for two minutes.  Own both names in one
process, forward power actions to logind, and keep the D-Bus calls fast.
"""
import subprocess, time
import dbus, dbus.service
import dbus.mainloop.glib
from gi.repository import GLib

LOG = '/tmp/muyu-kde-power-service.log'


def log(msg):
    try:
        with open(LOG, 'a') as f:
            f.write(time.strftime('%F %T ') + msg + '\n')
    except Exception:
        pass


def system_call(method):
    try:
        bus = dbus.SystemBus()
        obj = bus.get_object('org.freedesktop.login1', '/org/freedesktop/login1')
        iface = dbus.Interface(obj, 'org.freedesktop.login1.Manager')
        # logind's PowerOff/Reboot take one boolean "ask_for_auth" argument;
        # calling with no arguments raises TypeError and nothing happens.
        getattr(iface, method)(dbus.Boolean(False))
        log('forwarded ' + method)
        return True
    except Exception as e:
        log('error forwarding %s: %r' % (method, e))
        return False


def lock_screen():
    try:
        bus = dbus.SessionBus()
        obj = bus.get_object('org.kde.screensaver', '/ScreenSaver')
        iface = dbus.Interface(obj, 'org.kde.screensaver')
        iface.Lock()
        log('locked screen via org.kde.screensaver')
        return
    except Exception as e:
        log('org.kde.screensaver lock unavailable: %r' % (e,))
    try:
        sid = open('/run/muyu-active-session').read().strip()
        subprocess.run(['loginctl', 'lock-session', sid], timeout=5,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log('locked screen via loginctl lock-session ' + sid)
    except Exception as e:
        log('lock error %r' % (e,))


class ShutdownService(dbus.service.Object):
    def __init__(self, bus):
        super().__init__(bus, '/Shutdown')

    @dbus.service.method('org.kde.Shutdown', in_signature='', out_signature='')
    def logout(self):
        log('logout requested')
        lock_screen()

    @dbus.service.method('org.kde.Shutdown', in_signature='', out_signature='')
    def logoutAndShutdown(self):
        log('logoutAndShutdown requested')
        system_call('PowerOff')

    @dbus.service.method('org.kde.Shutdown', in_signature='', out_signature='')
    def logoutAndReboot(self):
        log('logoutAndReboot requested')
        system_call('Reboot')


class LogoutPromptService(dbus.service.Object):
    """Kickoff's Reboot/Shutdown/Logout buttons call these methods."""

    def __init__(self, bus):
        super().__init__(bus, '/LogoutPrompt')

    @dbus.service.method('org.kde.LogoutPrompt', in_signature='', out_signature='')
    def promptLogout(self):
        log('promptLogout requested')
        lock_screen()

    @dbus.service.method('org.kde.LogoutPrompt', in_signature='', out_signature='')
    def promptShutDown(self):
        log('promptShutDown requested')
        system_call('PowerOff')

    @dbus.service.method('org.kde.LogoutPrompt', in_signature='', out_signature='')
    def promptReboot(self):
        log('promptReboot requested')
        system_call('Reboot')


if __name__ == '__main__':
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    # Keep strong references: BusName releases the name when it is collected.
    names = []
    objects = []
    for busname in ('org.kde.Shutdown', 'org.kde.LogoutPrompt'):
        try:
            names.append(dbus.service.BusName(busname, bus, do_not_queue=True))
            log('acquired ' + busname)
        except dbus.exceptions.NameExistsException:
            log('already owned ' + busname)
        except Exception as e:
            log('cannot own %s: %r' % (busname, e))
    objects.append(ShutdownService(bus))
    objects.append(LogoutPromptService(bus))
    log('service started')
    GLib.MainLoop().run()
