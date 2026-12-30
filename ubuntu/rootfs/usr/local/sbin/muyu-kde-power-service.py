#!/usr/bin/env python3
"""Minimal org.kde.Shutdown service for muyu non-systemd KDE session.

Plasma's leave menu calls org.kde.Shutdown.logoutAndShutdown / logoutAndReboot.
The stock /usr/bin/plasma-shutdown tries to talk to ksmserver (not running in
this custom session), so nothing happens.  This helper forwards the request to
the system logind bridge (muyu-logind-bridge.py) which runs the root action.
"""
import sys, time
import dbus, dbus.service
import dbus.mainloop.glib
from gi.repository import GLib

def log(msg):
    try:
        with open('/tmp/muyu-kde-power-service.log', 'a') as f:
            f.write(time.strftime('%F %T ') + msg + '\n')
    except Exception:
        pass

def system_call(method):
    try:
        bus = dbus.SystemBus()
        obj = bus.get_object('org.freedesktop.login1', '/org/freedesktop/login1')
        iface = dbus.Interface(obj, 'org.freedesktop.login1.Manager')
        getattr(iface, method)()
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
        log('locked screen')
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

if __name__ == '__main__':
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    name = dbus.service.BusName('org.kde.Shutdown', bus)
    svc = ShutdownService(bus)
    log('service started')
    GLib.MainLoop().run()
