# Copyright 2026 The Robot Devicecheck Authors
# SPDX-License-Identifier: Apache-2.0
"""The machine around the USB tree: board, power, kernel log, permissions, open files."""

import os
import re
import stat
import subprocess
import sys


def board(root='/'):
    for p in ('proc/device-tree/model', 'sys/firmware/devicetree/base/model'):
        try:
            with open(os.path.join(root, p), 'rb') as f:
                return f.read().rstrip(b'\0').decode('utf-8', 'replace').strip()
        except OSError:
            continue
    try:
        with open(os.path.join(root, 'sys/class/dmi/id/product_name')) as f:
            return f.read().strip()
    except OSError:
        return None


def pi_psu_ma(root='/'):
    """Supply current a Raspberry Pi 5 negotiated (device tree chosen/power), or None."""
    try:
        with open(os.path.join(root, 'proc/device-tree/chosen/power/max_current'), 'rb') as f:
            raw = f.read()
        return int.from_bytes(raw[:4], 'big') if len(raw) >= 4 else None
    except OSError:
        return None


THROTTLE_BITS = {0: 'under-voltage now', 1: 'ARM frequency capped now', 2: 'throttled now',
                 3: 'soft temperature limit now', 16: 'under-voltage has occurred',
                 17: 'ARM frequency capping has occurred', 18: 'throttling has occurred',
                 19: 'soft temperature limit has occurred'}


def pi_throttled():
    """Raspberry Pi power/thermal flags since boot, or None when not a Pi."""
    try:
        out = subprocess.run(['vcgencmd', 'get_throttled'], capture_output=True, text=True,
                             timeout=3).stdout
        m = re.search(r'0x([0-9a-fA-F]+)', out)
        if m:
            v = int(m.group(1), 16)
            return {'value': v, 'flags': [n for b, n in THROTTLE_BITS.items() if v >> b & 1]}
    except (OSError, subprocess.SubprocessError):
        pass
    return None


# kernel messages about USB devices, keyed by what they mean
_DEVICE = [
    ('disconnect', re.compile(r'USB disconnect')),
    ('connect', re.compile(r'new (\S+)(?: \S+)? USB device')),
    ('cable', re.compile(r'[Mm]aybe the USB cable is bad')),
    ('enum_error', re.compile(r'device descriptor read|device not accepting address|'
                              r'unable to enumerate|[Dd]evice not responding|can\'t set config|'
                              r'error -71|error -110')),
    ('reset', re.compile(r'reset (\S+) USB device')),
]
_PORT = [
    ('overcurrent', re.compile(r'over-current')),
    ('cable', re.compile(r'[Mm]aybe the USB cable is bad|disabled by hub \(EMI\?\)')),
    ('enum_error', re.compile(r'unable to enumerate|[Cc]annot enable|attempt power cycle|'
                              r'cannot reset|cannot disable')),
]
_DEV_RX = re.compile(r'\busb (\d+-[\d.]+): (.*)')
_PORT_RX = re.compile(r'\busb (?:usb(\d+)|(\d+-[\d.]+))-port(\d+): (.*)')
_GLOBAL = [
    ('bandwidth', re.compile(r'Not enough bandwidth|No bandwidth|bandwidth for new device')),
    ('undervoltage', re.compile(r'[Uu]nder-?voltage detected|[Uu]ndervoltage')),
]
_UVC = re.compile(r'uvcvideo (\d+-[\d.]+):\S*: (.*(?:[Ff]ailed|error|non-zero).*)')


def kernel_log():
    """(lines, source) for this boot's kernel log, or ([], reason) when not readable."""
    attempts = [['journalctl', '-k', '-b', '--no-pager', '-o', 'short-monotonic', '-q'],
                ['dmesg']]
    reason = 'no kernel log available'
    for cmd in attempts:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            continue
        lines = r.stdout.splitlines()
        if r.returncode == 0 and len(lines) > 5:
            return lines, cmd[0]
        if 'ermission' in r.stderr or 'not seeing messages' in r.stderr or r.returncode:
            reason = 'the kernel log is not readable by this user'
    return [], reason


def usb_events(lines):
    """
    {'by_path': {path: {kind: count}}, 'global': {kind: count}, 'samples': {kind: line},
     'path_samples': {path: line}}. Port messages are filed under the device path that
    port would give (usb1-port2 -> 1-2, 1-1-port3 -> 1-1.3).
    """
    by_path, glob_, samples, path_samples = {}, {}, {}, {}

    def hit(kind, path, line):
        glob_[kind] = glob_.get(kind, 0) + 1
        samples.setdefault(kind, line)
        if path:
            by_path.setdefault(path, {}).setdefault(kind, 0)
            by_path[path][kind] += 1
            if kind not in ('connect', 'disconnect', 'reset'):
                path_samples.setdefault(path, line)

    for raw in lines:
        line = raw.strip()[-200:]
        m = _PORT_RX.search(raw)
        if m:
            path = '%s-%s' % (m.group(1), m.group(3)) if m.group(1) else \
                '%s.%s' % (m.group(2), m.group(3))
            for kind, rx in _PORT:
                if rx.search(m.group(4)):
                    hit(kind, path, line)
                    break
            continue
        m = _DEV_RX.search(raw)
        if m:
            for kind, rx in _DEVICE:
                if rx.search(m.group(2)):
                    hit(kind, m.group(1), line)
                    break
            continue
        m = _UVC.search(raw)
        if m:
            hit('uvc', m.group(1), line)
            continue
        for kind, rx in _GLOBAL:
            if rx.search(raw):
                hit(kind, None, line)
                break
    return {'by_path': by_path, 'global': glob_, 'samples': samples,
            'path_samples': path_samples}


def open_by(nodes):
    """{node: [(pid, name)]} for device nodes held open by any process (Linux)."""
    out = {}
    if not sys.platform.startswith('linux') or not nodes:
        return out
    want = {}
    for n in nodes:
        try:
            want[os.path.realpath(n)] = n
        except OSError:
            pass
    me = os.getpid()
    for pid in os.listdir('/proc'):
        if not pid.isdigit() or int(pid) == me:
            continue
        try:
            fds = os.listdir('/proc/%s/fd' % pid)
        except OSError:
            continue
        hit = set()
        for fd in fds:
            try:
                t = os.readlink('/proc/%s/fd/%s' % (pid, fd))
            except OSError:
                continue
            if t in want:
                hit.add(want[t])
        if hit:
            try:
                with open('/proc/%s/comm' % pid) as f:
                    name = f.read().strip()
            except OSError:
                name = '?'
            for n in hit:
                out.setdefault(n, []).append((int(pid), name))
    return out


def node_access(node):
    """(readable_and_writable, group name) for a device node."""
    try:
        st = os.stat(node)
    except OSError:
        return None, None
    try:
        import grp
        group = grp.getgrgid(st.st_gid).gr_name
    except (ImportError, KeyError):
        group = str(st.st_gid)
    ok = os.access(node, os.R_OK | os.W_OK)
    if not stat.S_ISCHR(st.st_mode):
        ok = os.access(node, os.R_OK)
    return ok, group


def stable_links(root='/'):
    """{'/dev/ttyACM0': ['/dev/serial/by-id/...'], '/dev/video0': ['/dev/v4l/by-id/...']}."""
    out = {}
    for d in ('dev/serial/by-id', 'dev/serial/by-path', 'dev/v4l/by-id', 'dev/v4l/by-path'):
        full = os.path.join(root, d)
        try:
            names = os.listdir(full)
        except OSError:
            continue
        for n in sorted(names):
            link = os.path.join(full, n)
            try:
                target = os.path.normpath(os.path.join(full, os.readlink(link)))
            except OSError:
                continue
            target = '/' + os.path.relpath(target, root) if root != '/' else target
            out.setdefault(target, []).append('/' + os.path.relpath(link, root)
                                              if root != '/' else link)
    return out
