# Copyright 2026 The Robot Devicecheck Authors
# SPDX-License-Identifier: Apache-2.0
"""Build a small copy of /sys with USB devices, laid out like a Raspberry Pi 5."""

import os


def _w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text + '\n')


class FakeSys:
    """
    Root hubs like a Pi 5: usb1 (USB 2) + usb2 (USB 3) on one controller, usb3 + usb4 on
    the other. Every root port has a USB 3 peer, like the Pi's blue ports.
    """

    def __init__(self, root, usb3_peers=True, model='Raspberry Pi 5 Model B Rev 1.0'):
        self.root = str(root)
        self.devices = os.path.join(self.root, 'sys/devices/platform/xhci')
        self.bus = os.path.join(self.root, 'sys/bus/usb/devices')
        os.makedirs(self.bus, exist_ok=True)
        _w(os.path.join(self.root, 'proc/device-tree/model'), model)
        for n, speed in ((1, '480'), (2, '5000'), (3, '480'), (4, '5000')):
            self.add('usb%d' % n, '1d6b', '0002' if speed == '480' else '0003', speed=speed,
                     version='2.00' if speed == '480' else '3.00', cls='09',
                     product='xHCI Host Controller', ifaces=[('09', 'hub', [])])
            for port in (1, 2):
                pd = os.path.join(self._dir('usb%d' % n), '%d-0:1.0' % n,
                                  'usb%d-port%d' % (n, port))
                os.makedirs(pd, exist_ok=True)
                if usb3_peers:
                    os.symlink('../../usb%d/%d-0:1.0/usb%d-port%d' % (
                        n + 1 if n % 2 else n - 1, n + 1 if n % 2 else n - 1,
                        n + 1 if n % 2 else n - 1, port), os.path.join(pd, 'peer'))

    def _dir(self, name):
        if name.startswith('usb'):
            return os.path.join(self.devices, name)
        bus, port = name.split('-', 1)
        parts = port.split('.')
        path = os.path.join(self.devices, 'usb' + bus)
        for i in range(len(parts)):
            path = os.path.join(path, '%s-%s' % (bus, '.'.join(parts[:i + 1])))
        return path

    def add(self, name, vid, pid, speed='480', version='2.00', product='', manufacturer='',
            serial='', max_power='100mA', cls='00', ifaces=(), devnum=2):
        """ifaces: [(class hex, driver, [node paths relative to the interface dir])]"""
        d = self._dir(name)
        bus = name[3:] if name.startswith('usb') else name.split('-')[0]
        for k, v in (('idVendor', vid), ('idProduct', pid), ('speed', speed),
                     ('version', ' ' + version), ('bMaxPower', max_power),
                     ('bDeviceClass', cls), ('busnum', bus), ('devnum', str(devnum))):
            _w(os.path.join(d, k), v)
        for k, v in (('product', product), ('manufacturer', manufacturer), ('serial', serial)):
            if v:
                _w(os.path.join(d, k), v)
        prefix = name[3:] + '-0' if name.startswith('usb') else name
        for i, (icls, driver, nodes) in enumerate(ifaces):
            idir = os.path.join(d, '%s:1.%d' % (prefix, i))
            _w(os.path.join(idir, 'bInterfaceClass'), icls)
            _w(os.path.join(idir, 'bInterfaceNumber'), '%02x' % i)
            if driver:
                drv = os.path.join(self.root, 'sys/bus/usb/drivers', driver)
                os.makedirs(drv, exist_ok=True)
                os.symlink(drv, os.path.join(idir, 'driver'))
            for n in nodes:
                os.makedirs(os.path.join(idir, n), exist_ok=True)
        if cls == '09' and not name.startswith('usb'):
            for port in (1, 2, 3, 4):
                os.makedirs(os.path.join(d, name + ':1.0', '%s-port%d' % (name, port)),
                            exist_ok=True)
        link = os.path.join(self.bus, name)
        if not os.path.lexists(link):
            os.symlink(d, link)
        return self


def servo_board(fs, port='1-1', serial='58FA083324'):
    return fs.add(port, '1a86', '55d3', speed='12', version='1.10', product='USB Single Serial',
                  serial=serial, cls='02',
                  ifaces=[('02', 'cdc_acm', ['tty/ttyACM0']), ('0a', 'cdc_acm', [])])


def webcam(fs, port='3-1', nodes=('video0', 'video1'), product='HD USB Camera'):
    return fs.add(port, '32e4', '9230', speed='480', version='2.00', product=product,
                  manufacturer='HD USB Camera', cls='ef', max_power='500mA',
                  ifaces=[('0e', 'uvcvideo', ['video4linux/' + n for n in nodes] +
                           ['media0']), ('0e', 'uvcvideo', [])])


def realsense(fs, port='2-1', speed='5000'):
    return fs.add(port, '8086', '0b3a', speed=speed, version='3.20',
                  product='Intel(R) RealSense(TM) Depth Camera 435i',
                  manufacturer='Intel(R) RealSense(TM) Depth Camera 435i',
                  serial='233722071234', cls='ef', max_power='800mA' if speed == '5000'
                  else '500mA',
                  ifaces=[('0e', 'uvcvideo', ['video4linux/video2', 'video4linux/video3']),
                          ('0e', 'uvcvideo', []),
                          ('0e', 'uvcvideo', ['video4linux/video4', 'video4linux/video5'])])
