# Copyright 2026 The Robot Devicecheck Authors
# SPDX-License-Identifier: Apache-2.0
"""
The USB tree as the kernel sees it.

Linux: read from sysfs (pass `root` to read a copy of /sys, which the tests do).
macOS: read from ioreg.
"""

import os
import re
import subprocess
import sys

NODE_RE = re.compile(r'^(ttyACM\d+|ttyUSB\d+|video\d+|media\d+|js\d+|hidraw\d+|card\d+|'
                     r'sd[a-z]+|nvme\d+n\d+)$')
CLASS_NAMES = {0x01: 'audio', 0x02: 'communications', 0x03: 'HID', 0x06: 'image',
               0x07: 'printer', 0x08: 'storage', 0x09: 'hub', 0x0a: 'CDC data',
               0x0e: 'video', 0x0f: 'healthcare', 0x10: 'audio/video', 0xe0: 'wireless',
               0xef: 'misc', 0xfe: 'application', 0xff: 'vendor specific'}
SPEEDS = {'1.5': 'low speed (1.5 Mb/s)', '12': 'full speed (12 Mb/s)',
          '480': 'high speed (480 Mb/s)', '5000': 'SuperSpeed (5 Gb/s)',
          '10000': 'SuperSpeed+ (10 Gb/s)', '20000': 'SuperSpeed+ (20 Gb/s)'}


def _read(path, default=None):
    try:
        with open(path, 'rb') as f:
            return f.read().decode('utf-8', 'replace').strip()
    except OSError:
        return default


def _hex(path):
    v = _read(path)
    try:
        return int(v, 16) if v is not None else None
    except ValueError:
        return None


def _nodes(top_dir):
    """Device nodes under one USB interface directory (never a child device's)."""
    found = []
    for _top, dirs, _files in os.walk(top_dir, followlinks=False):
        for d in list(dirs):
            if NODE_RE.match(d):
                found.append(d)
            if d in ('subsystem', 'driver', 'port', 'firmware_node', 'power') or \
                    re.match(r'^\d+-[\d.]+(:[\d.]+)?$', d):
                dirs.remove(d)
    return sorted(set(found), key=_node_key)


def _node_key(n):
    return (re.sub(r'\d+$', '', n), int(re.search(r'(\d*)$', n).group(1) or 0))


def linux_devices(root='/'):
    """[{'path': '1-1.2', 'vid', 'pid', 'product', ...}] for every USB device, hubs included."""
    base = os.path.join(root, 'sys/bus/usb/devices')
    out = []
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return out
    for name in names:
        d = os.path.join(base, name)
        if ':' in name or not os.path.exists(os.path.join(d, 'idVendor')):
            continue
        dev = {
            'path': name,
            'bus': int(_read(os.path.join(d, 'busnum'), '0') or 0),
            'devnum': int(_read(os.path.join(d, 'devnum'), '0') or 0),
            'vid': (_read(os.path.join(d, 'idVendor')) or '').lower(),
            'pid': (_read(os.path.join(d, 'idProduct')) or '').lower(),
            'manufacturer': _read(os.path.join(d, 'manufacturer'), ''),
            'product': _read(os.path.join(d, 'product'), ''),
            'serial': _read(os.path.join(d, 'serial'), ''),
            'speed': _read(os.path.join(d, 'speed'), ''),
            'usb_version': (_read(os.path.join(d, 'version'), '') or '').strip(),
            'max_power_ma': int(re.sub(r'\D', '', _read(os.path.join(d, 'bMaxPower'), '0')
                                       or '0') or 0),
            'class': _hex(os.path.join(d, 'bDeviceClass')),
            'root_hub': name.startswith('usb'),
            'interfaces': [],
        }
        real = os.path.realpath(d)
        for entry in sorted(os.listdir(real)) if os.path.isdir(real) else []:
            if not entry.startswith(name.replace('usb', '') + ':') and not (
                    dev['root_hub'] and ':' in entry):
                continue
            idir = os.path.join(real, entry)
            drv = os.path.join(idir, 'driver')
            dev['interfaces'].append({
                'name': entry,
                'number': _hex(os.path.join(idir, 'bInterfaceNumber')),
                'class': _hex(os.path.join(idir, 'bInterfaceClass')),
                'subclass': _hex(os.path.join(idir, 'bInterfaceSubClass')),
                'driver': os.path.basename(os.path.realpath(drv)) if os.path.lexists(drv)
                else None,
                'nodes': ['/dev/' + n for n in _nodes(idir)] if not dev['root_hub'] else [],
            })
        dev['nodes'] = sorted({n for i in dev['interfaces'] for n in i['nodes']},
                              key=_node_key)
        dev['parent'] = _parent(name)
        dev['port_usb3'] = _port_has_usb3(base, name)
        out.append(dev)
    return out


def _port_has_usb3(base, name):
    """Does the port this device is plugged into have a USB 3 (SuperSpeed) side?"""
    if name.startswith('usb'):
        return None
    bus, port = name.split('-', 1)
    if '.' in port:
        parent, num = '%s-%s' % (bus, port.rsplit('.', 1)[0]), port.rsplit('.', 1)[1]
        port_dir = os.path.join(base, parent, parent + ':1.0', '%s-port%s' % (parent, num))
    else:
        port_dir = os.path.join(base, 'usb' + bus, bus + '-0:1.0', 'usb%s-port%s' % (bus, port))
    if not os.path.isdir(port_dir):
        return None
    return os.path.lexists(os.path.join(port_dir, 'peer'))


def _parent(name):
    """'1-1.2.3' -> '1-1.2', '1-1' -> 'usb1', 'usb1' -> None."""
    if name.startswith('usb'):
        return None
    bus, port = name.split('-', 1)
    return '%s-%s' % (bus, port.rsplit('.', 1)[0]) if '.' in port else 'usb' + bus


def mac_devices():
    try:
        text = subprocess.run(['ioreg', '-p', 'IOUSB', '-l', '-w', '0'], capture_output=True,
                              text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    out = []
    speeds = {0: '1.5', 1: '12', 2: '480', 3: '5000', 4: '10000', 5: '20000'}
    for block in re.split(r'\+-o ', text)[1:]:
        def get(key, conv=str, b=block):
            m = re.search(r'"%s" = (.+)' % re.escape(key), b)
            if not m:
                return None
            v = m.group(1).strip().strip('"')
            try:
                return conv(v)
            except ValueError:
                return None
        vid = get('idVendor', int)
        if vid is None:
            continue
        loc = get('locationID', int) or 0
        bcd = get('bcdUSB', int) or 0
        out.append({
            'path': '%08x' % loc, 'bus': loc >> 24, 'devnum': get('USB Address', int) or 0,
            'vid': '%04x' % vid, 'pid': '%04x' % (get('idProduct', int) or 0),
            'manufacturer': get('USB Vendor Name') or '', 'product': get('USB Product Name') or '',
            'serial': get('USB Serial Number') or '',
            'speed': speeds.get(get('Device Speed', int), ''),
            'usb_version': '%x.%02x' % (bcd >> 8, bcd & 0xff) if bcd else '',
            'max_power_ma': 0, 'class': get('bDeviceClass', int), 'root_hub': False,
            'interfaces': [], 'nodes': [], 'parent': None,
        })
    return out


def devices(root='/'):
    if sys.platform == 'darwin' and root == '/':
        return mac_devices()
    return linux_devices(root)


def usb_major(version):
    try:
        return float(version.split()[0])
    except (ValueError, IndexError, AttributeError):
        return 0.0


def speed_mbps(speed):
    try:
        return float(speed)
    except (TypeError, ValueError):
        return 0.0


def chain(dev, by_path):
    """Hubs between the device and the root, nearest first."""
    out = []
    p = dev.get('parent')
    while p and p in by_path:
        out.append(by_path[p])
        p = by_path[p].get('parent')
    return out
