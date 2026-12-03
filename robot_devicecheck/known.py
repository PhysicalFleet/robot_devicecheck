# Copyright 2026 The Robot Devicecheck Authors
# SPDX-License-Identifier: Apache-2.0
"""
What a USB device is, from its IDs, its strings and its interfaces.

The table only holds IDs that identify a chip or a product family; everything else is
recognized from the device's own product string and USB class, so unknown devices are
still described correctly.
"""

import re

# (vid, pid or None) -> (name, kind)
TABLE = {
    ('1a86', '55d3'): ('CH343 USB serial (Feetech / Waveshare servo board)', 'serial'),
    ('1a86', '55d4'): ('CH9102 USB serial', 'serial'),
    ('1a86', '7523'): ('CH340 USB serial', 'serial'),
    ('1a86', '7522'): ('CH340K USB serial', 'serial'),
    ('0403', '6001'): ('FTDI FT232R USB serial', 'serial'),
    ('0403', '6010'): ('FTDI FT2232 USB serial', 'serial'),
    ('0403', '6014'): ('FTDI FT232H USB serial', 'serial'),
    ('0403', '6015'): ('FTDI FT230X USB serial', 'serial'),
    ('10c4', 'ea60'): ('Silicon Labs CP210x USB serial', 'serial'),
    ('067b', '2303'): ('Prolific PL2303 USB serial', 'serial'),
    ('0483', '5740'): ('STM32 virtual COM port', 'microcontroller'),
    ('2341', None): ('Arduino', 'microcontroller'),
    ('2a03', None): ('Arduino', 'microcontroller'),
    ('16c0', '0483'): ('Teensy', 'microcontroller'),
    ('303a', None): ('Espressif ESP32', 'microcontroller'),
    ('2e8a', None): ('Raspberry Pi RP2040 / RP2350', 'microcontroller'),
    ('26ac', None): ('PX4 / 3D Robotics flight controller', 'flight controller'),
    ('2dae', None): ('CubePilot flight controller', 'flight controller'),
    ('1209', '5740'): ('ArduPilot flight controller', 'flight controller'),
    ('1209', '0d32'): ('ODrive motor controller', 'motor controller'),
    ('8086', None): ('Intel', None),
    ('2b03', None): ('Stereolabs ZED camera', 'depth camera'),
    ('03e7', None): ('Luxonis OAK / Intel Movidius', 'depth camera'),
    ('2bc5', None): ('Orbbec depth camera', 'depth camera'),
    ('15d1', None): ('Hokuyo lidar', 'lidar'),
    ('1546', None): ('u-blox GNSS receiver', 'GNSS'),
    ('045e', '028e'): ('Xbox 360 controller', 'gamepad'),
    ('045e', '02ea'): ('Xbox One controller', 'gamepad'),
    ('045e', '0b12'): ('Xbox Series controller', 'gamepad'),
    ('054c', '05c4'): ('DualShock 4 controller', 'gamepad'),
    ('054c', '09cc'): ('DualShock 4 controller', 'gamepad'),
    ('054c', '0ce6'): ('DualSense controller', 'gamepad'),
    ('057e', '2009'): ('Switch Pro controller', 'gamepad'),
    ('256f', None): ('3Dconnexion SpaceMouse', 'input'),
    ('1a6e', '089a'): ('Coral Edge TPU (not initialised)', 'accelerator'),
    ('18d1', '9302'): ('Coral Edge TPU', 'accelerator'),
}

# devices that need a lot of USB bandwidth when streaming
HEAVY = ('depth camera', 'camera')


def classify(dev):
    """Return (name, kind) for a device dict from usb.devices()."""
    vid, pid = dev.get('vid', ''), dev.get('pid', '')
    name, kind = TABLE.get((vid, pid)) or TABLE.get((vid, None)) or (None, None)
    product = (dev.get('product') or '').strip()
    maker = (dev.get('manufacturer') or '').strip()
    classes = {i.get('class') for i in dev.get('interfaces', [])} | {dev.get('class')}
    drivers = {i.get('driver') for i in dev.get('interfaces', [])}
    text = ('%s %s' % (maker, product)).lower()
    if dev.get('root_hub') or 0x09 in classes and not (classes - {0x09, None}):
        return (product or 'USB hub'), 'hub'
    if 'realsense' in text:
        return product.replace('Intel(R) ', 'Intel ').replace('(TM)', ''), 'depth camera'
    if re.search(r'\bzed\b|oak-?d|orbbec|astra|femto|gemini', text) and kind is None:
        kind = 'depth camera'
    if re.search(r'u2d2', text):
        return 'ROBOTIS U2D2 (Dynamixel)', 'serial'
    if re.search(r'openrb|opencr', text):
        return product, 'microcontroller'
    if re.search(r'lidar|rplidar|slamtec|ldrobot|hokuyo|livox|unitree l', text):
        kind = 'lidar'
    if kind is None:
        if 0x0e in classes or 'uvcvideo' in drivers:
            kind = 'camera'
        elif drivers & {'cdc_acm', 'ch341', 'ch343', 'cp210x', 'ftdi_sio', 'pl2303',
                        'usbserial'} or any(n.startswith(('/dev/ttyACM', '/dev/ttyUSB'))
                                            for n in dev.get('nodes', [])):
            kind = 'serial'
        elif 0x08 in classes:
            kind = 'storage'
        elif 0x01 in classes:
            kind = 'audio'
        elif 0x03 in classes:
            kind = 'input'
        elif 0xe0 in classes:
            kind = 'wireless'
        else:
            kind = 'other'
    if product and (name is None or kind in ('depth camera', 'camera', 'lidar') or
                    name in ('Intel', 'Arduino')):
        label = product
        if maker and maker.lower() not in product.lower() and len(maker) < 30 and \
                not re.match(r'^(generic|unknown|usb|default)', maker.lower()) and \
                not re.search(r'camera|webcam|usb|\bhd\b', maker.lower()):
            label = '%s %s' % (maker, product)
        if name and name not in ('Intel',) and kind in ('serial', 'microcontroller'):
            label = '%s (%s)' % (name, product)
        return label, kind
    return name or product or 'USB device %s:%s' % (vid, pid), kind
