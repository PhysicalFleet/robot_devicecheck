# Copyright 2026 The Robot Devicecheck Authors
# SPDX-License-Identifier: Apache-2.0
"""Command line: check (default), udev, watch."""

import argparse
import socket
import subprocess
import sys
import time

from . import __version__, diagnose, report, system, udev, usb


def _fix_streams():
    for stream in (sys.stdout, sys.stderr):
        try:
            '✔▲·…'.encode(stream.encoding or 'ascii')
        except (UnicodeEncodeError, LookupError):
            try:
                stream.reconfigure(errors='replace')
            except AttributeError:
                pass


def gather(root='/', read_log=True):
    devs = diagnose.enrich(usb.devices(root))
    nodes = [n for d in devs for n in d['nodes']]
    ctx = {'hostname': socket.gethostname(), 'board': system.board(root),
           'links': system.stable_links(root), 'pi_psu_ma': system.pi_psu_ma(root),
           'open_by': system.open_by(nodes),
           'access': {n: system.node_access(n) for n in nodes} if root == '/' else {}}
    if root == '/' and sys.platform.startswith('linux'):
        ctx['throttled'] = system.pi_throttled()
        if read_log:
            lines, src = system.kernel_log()
            ctx['log_source'] = src
            if lines:
                ctx['events'] = system.usb_events(lines)
        if ctx['board'] and 'Pi 5' in ctx['board']:
            try:
                out = subprocess.run(['vcgencmd', 'get_config', 'usb_max_current_enable'],
                                     capture_output=True, text=True, timeout=3).stdout
                ctx['pi5_usb_max_current'] = out.strip().endswith('=1')
            except (OSError, subprocess.SubprocessError):
                pass
    return devs, ctx


def cmd_check(args):
    devs, ctx = gather(read_log=not args.no_log)
    findings = diagnose.diagnose(devs, ctx)
    if args.json:
        print(report.as_json(devs, findings, ctx))
    elif args.markdown:
        print(report.markdown(devs, findings, ctx))
    else:
        sys.stdout.write(report.text(devs, findings, ctx, color=report.use_color(),
                                     verbose=args.verbose))
    if args.fail_on_problem and any(f['level'] == 'problem' for f in findings):
        return 1
    return 0


def cmd_udev(args):
    if not sys.platform.startswith('linux'):
        print('udev rules are for Linux; run this on the robot.')
        return 2
    devs, _ctx = gather(read_log=False)
    text, made = udev.rules([d for d in devs if d['kind'] != 'hub'])
    if args.output:
        with open(args.output, 'w') as f:
            f.write(text)
        sys.stderr.write('Wrote %s with %d name%s:\n' % (args.output, len(made),
                                                         '' if len(made) == 1 else 's'))
        for link, label, node in made:
            sys.stderr.write('  %-32s %s (now %s)\n' % (link, label, node))
        sys.stderr.write('Install: sudo cp %s /etc/udev/rules.d/ && sudo udevadm control '
                         '--reload && sudo udevadm trigger\n' % args.output)
    else:
        sys.stdout.write(text)
    return 0


def cmd_watch(args):
    print('Watching USB devices. Wiggle cables, replug, start your cameras... Ctrl-C to stop.')
    devs, _ = gather(read_log=False)
    seen = {d['path']: d for d in devs}
    for d in devs:
        if d['kind'] != 'hub':
            print('  %-8s %-6s %s' % (d['path'], report.SHORT_SPEED.get(d['speed'], d['speed']),
                                      d['label']))
    print('')
    try:
        while True:
            time.sleep(args.interval)
            now = {d['path']: d for d in diagnose.enrich(usb.devices())}
            stamp = time.strftime('%H:%M:%S')
            for p in sorted(set(seen) - set(now)):
                print('%s  ✖ gone      %-8s %s' % (stamp, p, seen[p]['label']))
            for p in sorted(set(now) - set(seen)):
                d = now[p]
                print('%s  ✔ connected %-8s %s  %s  %s' % (
                    stamp, p, d['label'], report.SHORT_SPEED.get(d['speed'], d['speed']),
                    report.compact_nodes(d['nodes'])))
            for p in sorted(set(now) & set(seen)):
                if now[p]['speed'] != seen[p]['speed'] or now[p]['devnum'] != seen[p]['devnum']:
                    print('%s  ● re-enumerated %-8s %s  now %s' % (
                        stamp, p, now[p]['label'],
                        report.SHORT_SPEED.get(now[p]['speed'], now[p]['speed'])))
            sys.stdout.flush()
            seen = now
    except KeyboardInterrupt:
        return 0


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog='robot-devicecheck',
        description='Check the USB devices of a robot: what is connected, at what speed, '
                    'USB errors and power problems since boot, and stable device names.')
    ap.add_argument('--version', action='version', version='robot-devicecheck ' + __version__)
    sub = ap.add_subparsers(dest='cmd')
    pc = sub.add_parser('check', help='list devices and findings (default)')
    pc.add_argument('-v', '--verbose', action='store_true', help='also show hubs and links')
    pc.add_argument('--json', action='store_true')
    pc.add_argument('--markdown', action='store_true')
    pc.add_argument('--no-log', action='store_true', help='do not read the kernel log')
    pc.add_argument('--fail-on-problem', action='store_true')
    pu = sub.add_parser('udev', help='print udev rules for stable /dev/robot/<name> links')
    pu.add_argument('-o', '--output', metavar='FILE',
                    help='write to FILE (e.g. 99-robot-devices.rules)')
    pw = sub.add_parser('watch', help='show devices connecting and disconnecting, live')
    pw.add_argument('--interval', type=float, default=0.25)
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ('check', 'udev', 'watch', '-h', '--help', '--version'):
        argv.insert(0, 'check')
    args = ap.parse_args(argv)
    _fix_streams()
    return {'udev': cmd_udev, 'watch': cmd_watch}.get(args.cmd, cmd_check)(args)
