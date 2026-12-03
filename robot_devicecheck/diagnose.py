# Copyright 2026 The Robot Devicecheck Authors
# SPDX-License-Identifier: Apache-2.0
"""Findings about the USB devices of a robot, each with a fix."""

import sys

from .known import classify, HEAVY
from .usb import chain, speed_mbps, SPEEDS, usb_major

PROBLEM, WARN, INFO, OK = 'problem', 'warning', 'info', 'ok'
RANK = {PROBLEM: 0, WARN: 1, INFO: 2, OK: 3}


def _f(level, title, detail='', fix=''):
    return {'level': level, 'title': title, 'detail': detail, 'fix': fix}


def enrich(devs):
    for d in devs:
        d['label'], d['kind'] = classify(d)
    return devs


def _speed(d):
    return SPEEDS.get(d.get('speed'), (d.get('speed') or '?') + ' Mb/s')


def diagnose(devs, ctx):
    """ctx: board, throttled, events, log_source, links, open_by, access"""
    out = []
    add = out.append
    by_path = {d['path']: d for d in devs}
    real = [d for d in devs if d['kind'] != 'hub']
    board = ctx.get('board') or ''

    # --- power -------------------------------------------------------------
    th = ctx.get('throttled')
    under = th and th['value'] & 0x10001
    ev = ctx.get('events') or {'by_path': {}, 'global': {}, 'samples': {}}
    if under or ev['global'].get('undervoltage'):
        add(_f(PROBLEM, 'Under-voltage %s' % ('right now' if th and th['value'] & 1 else
                                              'since boot'),
               'The board\'s supply voltage dropped below what it needs. USB devices '
               'disconnect or reset, cameras drop frames, and SD cards can be corrupted. Motors '
               'or servos sharing the supply make it worse.',
               'Use the official power supply (5 V 5 A for a Raspberry Pi 5, 5 V 3 A for a Pi '
               '4) and power motors and USB hubs separately.'))
    if ev['global'].get('overcurrent'):
        add(_f(PROBLEM, 'A USB port reported over-current',
               ev['samples'].get('overcurrent', ''),
               'A device draws more than the port can give, or a short. Use a powered USB '
               'hub for motors controllers, cameras and drives.'))
    if 'Raspberry Pi' in board:
        psu = ctx.get('pi_psu_ma')                      # from the device tree (Pi 5)
        pi5 = 'Pi 5' in board
        big = ctx.get('pi5_usb_max_current') or (psu or 0) >= 5000
        lim = (1600 if big else 600) if pi5 else 1200 if 'Pi 4' in board else None
        total = sum(d['max_power_ma'] for d in real)
        # external hubs may bring their own power; the Pi 4's on-board VL805 hub does not
        ext_hub = any(d['kind'] == 'hub' and not d.get('root_hub') and
                      (d['vid'], d['pid']) != ('2109', '3431') for d in devs)
        if lim and total > lim and not ext_hub:
            sure = not pi5 or big or psu is not None
            add(_f(WARN if sure else INFO,
                   'USB devices declare up to %d mA; this Raspberry Pi %s gives %d mA in total'
                   % (total, '5' if pi5 else '4', lim) + ('' if sure else
                                                          ' (with a supply below 5 A)'),
                   'Declared maximums, not measured, but devices that draw more than the board '
                   'can give brown out or disconnect under load.' + (
                       ' A Raspberry Pi 5 limits USB to 600 mA in total unless it runs from a '
                       '5 A supply.' if pi5 and not big else ''),
                   'Use a powered USB hub' + (' or the official 5 A supply'
                                              if pi5 and not big else '') + '.'))

    # --- link speed --------------------------------------------------------------------
    for d in real:
        if usb_major(d.get('usb_version')) >= 3.0 and 0 < speed_mbps(d.get('speed')) <= 480:
            hubs = chain(d, by_path)
            slow_hub = next((h for h in hubs if not h.get('root_hub') and
                             0 < speed_mbps(h.get('speed')) <= 480), None)
            if slow_hub and not d.get('port_usb3'):
                why = 'It sits behind %s, which is a USB 2 hub.' % slow_hub['label']
                fix = 'Connect it directly or through a USB 3 hub.'
            elif d.get('port_usb3') is False:
                why = 'It is plugged into a USB 2 port.'
                fix = 'Move it to a USB 3 port (blue, or marked SS).'
            elif d.get('port_usb3'):
                why = ('The port is USB 3, so the cable or connector is limiting it: a USB 2 '
                       'cable, a long passive extension, or a USB-C plug not fully seated '
                       '(try flipping it).')
                fix = 'Use a short USB 3 cable (the one that came with the device).'
            else:
                why = 'A USB 2 port, a USB 2 cable or extension, or a loose USB-C plug.'
                fix = 'Use a USB 3 port (blue, or marked SS) and a short USB 3 cable.'
            level = PROBLEM if d['kind'] in HEAVY else WARN
            add(_f(level, '%s runs at USB 2 speed (480 Mb/s), not USB %s' % (
                d['label'], d['usb_version'].split('.')[0]),
                why + (' Depth cameras then fail at higher resolutions and frame rates or '
                       'stream only some sensors.' if d['kind'] == 'depth camera' else
                       ' It works, but slower.'), fix))

    # --- several streams on one USB 2 bus ----------------------------------------------
    usb2_cams = {}
    for d in real:
        if d['kind'] in HEAVY and 0 < speed_mbps(d.get('speed')) <= 480:
            hubs = chain(d, by_path)
            key = hubs[-1]['path'] if hubs else 'bus%d' % d['bus']
            usb2_cams.setdefault(key, []).append(d)
    for cams in usb2_cams.values():
        if len(cams) >= 2:
            add(_f(WARN, '%d cameras share one USB 2 bus (480 Mb/s)' % len(cams),
                   '%s. Uncompressed video from two cameras can exceed it: the second one '
                   'fails to start ("No space left on device") or drops frames.' % ', '.join(
                       c['label'] for c in cams),
                   'Use MJPEG instead of YUYV, lower the resolution, or put the cameras on '
                   'different controllers (USB 3 ports often have their own).'))
    if ev['global'].get('bandwidth'):
        add(_f(WARN, 'The kernel ran out of USB bandwidth',
               ev['samples'].get('bandwidth', ''),
               'Lower camera resolution or frame rate, use MJPEG, or spread devices across '
               'ports.'))

    # --- unstable connections ---------------------------------------------------------
    for path, kinds in sorted(ev['by_path'].items()):
        d = by_path.get(path)
        drops = kinds.get('disconnect', 0)
        errs = kinds.get('enum_error', 0) + kinds.get('cable', 0)
        resets = kinds.get('reset', 0)
        uvc = kinds.get('uvc', 0)
        sample = (ev.get('path_samples') or {}).get(path, '')
        if d is None:
            if errs:
                add(_f(WARN, 'A device on USB port %s failed to connect (%d error%s)' % (
                    path, errs, '' if errs == 1 else 's'), sample,
                    'Usually the cable or the connector: replace the cable, avoid long '
                    'extensions and unpowered hubs.'))
            elif drops >= 1 and kinds.get('connect', 0) >= 1:
                add(_f(WARN, 'A device on USB port %s disconnected %d time%s and is gone now' % (
                    path, drops, '' if drops == 1 else 's'), '', ''))
            continue
        if d['kind'] == 'hub' and not (errs or drops):
            continue
        if drops >= 2 or (drops and d['kind'] != 'hub'):
            add(_f(WARN if drops < 5 else PROBLEM,
                   '%s disconnected %d time%s since boot' % (d['label'], drops,
                                                            '' if drops == 1 else 's'),
                   'Unplugged by hand, or a loose cable, a weak supply, or a device that '
                   'crashes and resets. Every disconnect can renumber its /dev node.',
                   'Check the cable and connector; watch it live with: robot-devicecheck '
                   'watch'))
        if errs:
            add(_f(WARN, 'USB errors on %s (%d)' % (d['label'], errs), sample,
                   'Usually the cable: replace it, avoid long extensions and unpowered hubs.'))
        if resets >= 3:
            add(_f(INFO, '%s was reset %d times' % (d['label'], resets), '', ''))
        if uvc >= 3:
            add(_f(WARN, 'Camera errors on %s (%d)' % (d['label'], uvc), sample, ''))

    # --- access ----------------------------------------------------------------------
    access = ctx.get('access') or {}
    denied = {}
    for d in real:
        for n in d['nodes']:
            ok, group = access.get(n, (None, None))
            if ok is False:
                denied.setdefault(group, []).append(n)
    for group, nodes in denied.items():
        add(_f(PROBLEM, 'No permission to use %s' % ', '.join(nodes[:4]),
               'They belong to the %s group, and this user is not in it.' % group,
               'sudo usermod -aG %s $USER   (then log out and back in)' % group))

    # --- names that change ----------------------------------------------------------
    serials = [d for d in real if any(n.startswith(('/dev/ttyACM', '/dev/ttyUSB'))
                                      for n in d['nodes'])]
    twins = {}
    for d in serials:
        twins.setdefault((d['vid'], d['pid']), []).append(d)
    for ds in twins.values():
        if len(ds) > 1 and len({d.get('serial') or '' for d in ds}) < len(ds):
            add(_f(WARN, '%d identical %s without unique serial numbers' % (len(ds),
                                                                          ds[0]['label']),
                   'Their /dev/tty names depend on which one the kernel finds first and can '
                   'swap after a reboot or replug (%s).' % ', '.join(
                       '%s on port %s' % (d['nodes'][0], d['path']) for d in ds),
                   'Name them by USB port: robot-devicecheck udev'))
    links = ctx.get('links') or {}
    if len(serials) >= 2 and sys.platform.startswith('linux'):
        add(_f(INFO, '%d serial devices: give them names that never change' % len(serials),
               'ttyACM/ttyUSB numbers follow the order devices appear in. %s' % (
                   'Stable links already exist in /dev/serial/by-id.' if any(
                       links.get(n) for d in serials for n in d['nodes']) else ''),
               'robot-devicecheck udev   (writes a rules file for /dev/robot/<name>)'))

    if not real:
        add(_f(INFO, 'No USB devices connected (only hubs)', '', ''))
    if not ctx.get('events') and ctx.get('log_source') and sys.platform.startswith('linux'):
        add(_f(INFO, 'USB error history not checked: %s' % ctx['log_source'],
               'Disconnects, cable errors and under-voltage are read from the kernel log.',
               'Run with sudo, or add yourself to the adm group.'))
    return sorted(out, key=lambda f: RANK[f['level']])
