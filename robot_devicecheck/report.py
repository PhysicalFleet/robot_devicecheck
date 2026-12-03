# Copyright 2026 The Robot Devicecheck Authors
# SPDX-License-Identifier: Apache-2.0
"""Render results for the terminal, Markdown or JSON."""

import json
import os
import re
import sys

from .diagnose import INFO, OK, PROBLEM, WARN

ICONS = {PROBLEM: '✖', WARN: '▲', INFO: '●', OK: '✔'}
COLORS = {PROBLEM: '31', WARN: '33', INFO: '36', OK: '32', 'dim': '2', 'bold': '1'}
SHORT_SPEED = {'1.5': '1.5M', '12': '12M', '480': '480M', '5000': '5G', '10000': '10G',
               '20000': '20G'}


def _color(enabled):
    def c(text, style):
        return '\033[%sm%s\033[0m' % (COLORS[style], text) if enabled else text
    return c


def use_color(stream=sys.stdout):
    return stream.isatty() and not os.environ.get('NO_COLOR') and os.environ.get('TERM') != 'dumb'


def compact_nodes(nodes):
    """['/dev/video0', '/dev/video1', '/dev/video2'] -> '/dev/video0-2'."""
    groups = {}
    for n in nodes:
        m = re.match(r'^(.*?)(\d+)$', n)
        if m:
            groups.setdefault(m.group(1), []).append(int(m.group(2)))
        else:
            groups.setdefault(n, [])
    out = []
    for prefix, nums in groups.items():
        if not nums:
            out.append(prefix)
            continue
        nums.sort()
        runs, start = [], nums[0]
        for a, b in zip(nums, nums[1:] + [None]):
            if b != a + 1:
                runs.append(str(start) if start == a else '%d-%d' % (start, a))
                start = b
        out.append(prefix + ','.join(runs))
    return ' '.join(out)


def _nodes_label(d, ctx):
    shown = [n for n in d['nodes'] if not n.startswith(('/dev/media', '/dev/hidraw'))] or \
        d['nodes']
    txt = compact_nodes(shown)
    users = sorted({'%s' % name for n in d['nodes']
                    for _pid, name in (ctx.get('open_by') or {}).get(n, [])})
    if users:
        txt += '  (in use: %s)' % ', '.join(users)
    return txt


def text(devs, findings, ctx, color=False, verbose=False):
    c = _color(color)
    real = [d for d in devs if d['kind'] != 'hub']
    lines = [c('USB devices', 'bold') + c('  ·  %s%s  ·  %d device%s' % (
        ctx.get('hostname', ''), ('  ·  ' + ctx['board']) if ctx.get('board') else '',
        len(real), '' if len(real) == 1 else 's'), 'dim'), '']
    shown = devs if verbose else real
    if shown:
        rows = [(d['path'], SHORT_SPEED.get(d.get('speed'), d.get('speed') or '?'),
                 d['kind'], d['label'], _nodes_label(d, ctx)) for d in shown]
        w = [max(len(h), *(len(r[i]) for r in rows)) for i, h in enumerate(
            ('PORT', 'SPEED', 'KIND', 'DEVICE', 'NODES'))]
        w[3] = min(w[3], 56)
        lines.append(c('%-*s  %-*s  %-*s  %-*s  %s' % (w[0], 'PORT', w[1], 'SPEED', w[2],
                                                       'KIND', w[3], 'DEVICE', 'NODES'), 'dim'))
        for r in rows:
            label = r[3] if len(r[3]) <= w[3] else r[3][:w[3] - 1] + '…'
            lines.append(('%-*s  %-*s  %-*s  %-*s  %s' % (w[0], r[0], w[1], r[1], w[2], r[2],
                                                          w[3], label, r[4])).rstrip())
        lines.append('')
    if verbose:
        links = ctx.get('links') or {}
        for d in real:
            for n in d['nodes']:
                for link in links.get(n, []):
                    lines.append(c('  %s -> %s' % (link, n), 'dim'))
        lines.append('')
    if findings:
        lines.append(c('FINDINGS', 'bold'))
        for f in findings:
            lines.append(c(ICONS[f['level']], f['level']) + ' ' + f['title'])
            if f['detail']:
                lines.append('    ' + f['detail'])
            if f['fix']:
                lines.append('    ' + c('fix: ', 'dim') + f['fix'])
    if not any(f['level'] in (PROBLEM, WARN) for f in findings):
        lines.append(c('✔ Every device runs at full speed, no USB errors or power problems '
                       'since boot.', OK) if ctx.get('events') and real else
                     c('✔ No problems found.', OK))
    return '\n'.join(lines) + '\n'


def markdown(devs, findings, ctx):
    real = [d for d in devs if d['kind'] != 'hub']
    out = ['**USB devices** on `%s`%s' % (ctx.get('hostname', ''),
                                          (' (%s)' % ctx['board']) if ctx.get('board') else ''),
           '', '| Port | Speed | Kind | Device | Nodes |', '|---|---|---|---|---|']
    for d in real:
        out.append('| %s | %s | %s | %s | `%s` |' % (
            d['path'], SHORT_SPEED.get(d.get('speed'), d.get('speed') or '?'), d['kind'],
            d['label'], compact_nodes(d['nodes'])))
    out.append('')
    for f in findings:
        out.append('- %s **%s**%s%s' % (ICONS[f['level']], f['title'],
                                        ('<br>' + f['detail']) if f['detail'] else '',
                                        ('<br>fix: `%s`' % f['fix']) if f['fix'] else ''))
    out.append('')
    out.append('<sub>Checked with [robot-devicecheck](https://github.com/PhysicalFleet/'
               'robot_devicecheck)</sub>')
    return '\n'.join(out)


def as_json(devs, findings, ctx):
    return json.dumps({'machine': {k: ctx.get(k) for k in ('hostname', 'board', 'throttled',
                                                            'log_source')},
                       'devices': devs, 'findings': findings,
                       'usb_events': ctx.get('events')}, indent=2, default=str)
