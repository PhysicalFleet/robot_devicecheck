# Copyright 2026 The Robot Devicecheck Authors
# SPDX-License-Identifier: Apache-2.0
import json
import os
import subprocess
import sys

from fakesys import FakeSys, realsense, servo_board, webcam
from robot_devicecheck import diagnose, report, system, udev, usb
from robot_devicecheck.cli import gather

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(fs, **ctx_extra):
    devs, ctx = gather(fs.root, read_log=False)
    ctx.update(ctx_extra)
    return devs, diagnose.diagnose(devs, ctx), ctx


def titles(fs_, level=None):
    return [f['title'] for f in fs_ if level is None or f['level'] == level]


def robot(tmp_path, **kw):
    fs = FakeSys(tmp_path, **kw)
    servo_board(fs)
    webcam(fs)
    realsense(fs)
    return fs


def test_reads_the_tree(tmp_path):
    devs, f, ctx = run(robot(tmp_path))
    by = {d['path']: d for d in devs}
    assert ctx['board'] == 'Raspberry Pi 5 Model B Rev 1.0'
    assert by['1-1']['label'] == 'CH343 USB serial (Feetech / Waveshare servo board)'
    assert by['1-1']['kind'] == 'serial' and by['1-1']['nodes'] == ['/dev/ttyACM0']
    assert by['3-1']['kind'] == 'camera' and by['3-1']['label'] == 'HD USB Camera'
    assert by['3-1']['nodes'] == ['/dev/media0', '/dev/video0', '/dev/video1']
    assert by['2-1']['label'] == 'Intel RealSense Depth Camera 435i'
    assert by['2-1']['kind'] == 'depth camera'
    assert by['2-1']['interfaces'][0]['driver'] == 'uvcvideo'
    assert by['usb1']['kind'] == 'hub' and by['1-1']['parent'] == 'usb1'
    assert titles(f, 'problem') == [] and titles(f, 'warning') == []


def test_depth_camera_on_usb2_through_the_cable(tmp_path):
    fs = FakeSys(tmp_path)
    realsense(fs, port='1-2', speed='480')
    _, f, _ = run(fs)
    (p,) = [x for x in f if x['level'] == 'problem']
    assert p['title'] == ('Intel RealSense Depth Camera 435i runs at USB 2 speed (480 Mb/s), '
                          'not USB 3')
    assert 'cable or connector' in p['detail']


def test_depth_camera_in_a_usb2_only_port(tmp_path):
    fs = FakeSys(tmp_path, usb3_peers=False)
    realsense(fs, port='1-2', speed='480')
    _, f, _ = run(fs)
    assert 'plugged into a USB 2 port' in f[0]['detail']


def test_two_cameras_on_one_usb2_bus(tmp_path):
    fs = FakeSys(tmp_path)
    webcam(fs, port='3-1', nodes=('video0', 'video1'))
    webcam(fs, port='3-2', nodes=('video2', 'video3'), product='Arducam USB Camera')
    _, f, _ = run(fs)
    assert '2 cameras share one USB 2 bus (480 Mb/s)' in titles(f, 'warning')


def test_identical_adapters_without_serials(tmp_path):
    fs = FakeSys(tmp_path)
    for port, node in (('1-1', 'ttyUSB0'), ('1-2', 'ttyUSB1')):
        fs.add(port, '1a86', '7523', speed='12', version='1.10', product='USB Serial',
               ifaces=[('ff', 'ch341', [node + '/tty/' + node])])
    devs, f, _ = run(fs)
    assert '2 identical CH340 USB serial without unique serial numbers' in titles(f, 'warning')
    text, made = udev.rules([d for d in devs if d['kind'] != 'hub'], hostname='robot')
    assert 'KERNELS=="1-1"' in text and 'KERNELS=="1-2"' in text
    assert [m[0] for m in made] == ['/dev/robot/serial_ch340', '/dev/robot/serial_ch340_2']


def test_udev_rules_by_serial(tmp_path):
    devs, _, _ = run(robot(tmp_path))
    text, made = udev.rules([d for d in devs if d['kind'] != 'hub'], hostname='robot')
    assert ('SUBSYSTEM=="tty", ATTRS{idVendor}=="1a86", ATTRS{idProduct}=="55d3", '
            'ATTRS{serial}=="58FA083324", SYMLINK+="robot/servo_bus", MODE="0660", '
            'GROUP="dialout"') in text
    assert 'SUBSYSTEM=="video4linux"' in text and 'SYMLINK+="robot/camera_hd"' in text or \
        any(m[0].startswith('/dev/robot/camera_') for m in made)
    assert 'serial number 233722071234 in its SDK' in text
    assert [m[2] for m in made] == ['/dev/ttyACM0', '/dev/video0']


def test_kernel_log_events(tmp_path):
    lines = [
        '[  12.1] usb 3-1: new high-speed USB device number 3 using xhci-hcd',
        '[ 300.2] usb 3-1: USB disconnect, device number 3',
        '[ 301.0] usb 3-1: new high-speed USB device number 4 using xhci-hcd',
        '[ 900.2] usb 3-1: USB disconnect, device number 4',
        '[ 901.0] usb 3-1: new high-speed USB device number 5 using xhci-hcd',
        '[ 950.0] usb 1-2: device descriptor read/64, error -71',
        '[ 951.0] usb 1-2: new full-speed USB device number 7 using xhci-hcd',
        '[ 952.0] usb 1-2: USB disconnect, device number 7',
        '[1000.0] hwmon hwmon2: Undervoltage detected!',
        '[1001.0] usb usb1-port1: over-current condition',
    ]
    ev = system.usb_events(lines)
    assert ev['by_path']['3-1'] == {'connect': 3, 'disconnect': 2}
    assert ev['global']['undervoltage'] == 1 and ev['global']['overcurrent'] == 1
    _, f, _ = run(robot(tmp_path), events=ev)
    t = titles(f)
    assert 'Under-voltage since boot' in titles(f, 'problem')
    assert 'A USB port reported over-current' in titles(f, 'problem')
    assert 'HD USB Camera disconnected 2 times since boot' in t
    assert 'A device on USB port 1-2 failed to connect (1 error)' in t


def test_pi_throttled_flags(tmp_path):
    _, f, _ = run(robot(tmp_path), throttled={'value': 0x50005, 'flags': []})
    assert 'Under-voltage right now' in titles(f, 'problem')


def test_pi5_usb_power_budget(tmp_path):
    fs = robot(tmp_path)
    fs.add('3-2', '0bda', '9210', speed='480', product='USB Storage', cls='00',
           max_power='896mA', ifaces=[('08', 'usb-storage', [])])
    _, f, _ = run(fs)          # supply unknown: a note
    assert 'USB devices declare up to 2296 mA; this Raspberry Pi 5 gives 600 mA in total ' \
        '(with a supply below 5 A)' in titles(f, 'info')
    _, f, _ = run(fs, pi_psu_ma=3000)
    assert 'USB devices declare up to 2296 mA; this Raspberry Pi 5 gives 600 mA in total' in \
        titles(f, 'warning')
    _, f, _ = run(fs, pi_psu_ma=5000)
    assert 'USB devices declare up to 2296 mA; this Raspberry Pi 5 gives 1600 mA in total' in \
        titles(f, 'warning')
    fs2 = FakeSys(tmp_path / 'b')
    servo_board(fs2)
    _, f, _ = run(fs2, pi_psu_ma=3000)
    assert not any(t.startswith('USB devices declare') for t in titles(f))


def test_permissions(tmp_path):
    _, f, _ = run(robot(tmp_path), access={'/dev/ttyACM0': (False, 'dialout')})
    (p,) = [x for x in f if x['title'].startswith('No permission')]
    assert p['fix'].startswith('sudo usermod -aG dialout')


def test_compact_nodes():
    assert report.compact_nodes(['/dev/video0', '/dev/video1', '/dev/video2', '/dev/video5']) \
        == '/dev/video0-2,5'


def test_reports_render(tmp_path):
    devs, f, ctx = run(robot(tmp_path))
    txt = report.text(devs, f, ctx)
    assert 'CH343 USB serial' in txt and '/dev/video0-1' in txt and 'depth camera' in txt
    assert '| 2-1 | 5G | depth camera |' in report.markdown(devs, f, ctx)
    assert json.loads(report.as_json(devs, f, ctx))['devices']


def test_port_peer_detection(tmp_path):
    fs = robot(tmp_path)
    by = {d['path']: d for d in usb.linux_devices(fs.root)}
    assert by['1-1']['port_usb3'] is True


def test_cli_runs_on_this_machine():
    out = subprocess.run([sys.executable, '-m', 'robot_devicecheck', '--json', '--no-log'],
                         cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert 'devices' in json.loads(out.stdout)


def test_port_level_cable_errors(tmp_path):
    lines = [
        '[  5.0] usb 1-1-port3: Cannot enable. Maybe the USB cable is bad?',
        '[  6.0] usb 1-1-port3: attempt power cycle',
        '[  7.0] usb usb3-port2: unable to enumerate USB device',
        '[  8.0] usb 2-1: device descriptor read/64, error -71',
    ]
    ev = system.usb_events(lines)
    assert ev['by_path']['1-1.3'] == {'cable': 1, 'enum_error': 1}
    assert ev['by_path']['3-2'] == {'enum_error': 1}
    _, f, _ = run(robot(tmp_path), events=ev)
    t = titles(f, 'warning')
    assert 'A device on USB port 1-1.3 failed to connect (2 errors)' in t
    assert 'A device on USB port 3-2 failed to connect (1 error)' in t
    (rs,) = [x for x in f if x['title'].startswith('USB errors on Intel RealSense')]
    assert 'error -71' in rs['detail']
