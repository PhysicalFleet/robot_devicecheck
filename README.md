# Robot Devicecheck

> Half of the "my robot is broken" problems I've chased turned out to be USB: a depth camera quietly running at USB 2 because of the cable, two cameras fighting over one bus, a servo board that reconnects every few minutes because the supply sags, `/dev/ttyACM0` and `/dev/ttyACM1` swapping after a reboot. None of it shows up as an error in your code. This tool looks at every USB device on the robot and tells you what is wrong, then gives each device a name that never changes.

**Check the USB devices of a robot: link speed, disconnects and cable errors since boot, under-voltage and power budget, permissions, and stable `/dev/robot/<name>` links.**

```text
$ robot-devicecheck
USB devices  ·  robot  ·  Raspberry Pi 5 Model B Rev 1.0  ·  4 devices

PORT  SPEED  KIND          DEVICE                                              NODES
1-1   480M   depth camera  Intel RealSense Depth Camera 435i                   /dev/video2-5
1-2   480M   camera        USB 2.0 Camera                                      /dev/video6-7
3-1   480M   camera        HD USB Camera                                       /dev/video0-1
3-2   12M    serial        CH343 USB serial (Feetech / Waveshare servo board)  /dev/ttyACM0

FINDINGS
✖ Under-voltage since boot
    The board's supply voltage dropped below what it needs. USB devices disconnect or reset,
    cameras drop frames, and SD cards can be corrupted. Motors or servos sharing the supply
    make it worse.
    fix: Use the official power supply (5 V 5 A for a Raspberry Pi 5, 5 V 3 A for a Pi 4) and
    power motors and USB hubs separately.
✖ Intel RealSense Depth Camera 435i runs at USB 2 speed (480 Mb/s), not USB 3
    The port is USB 3, so the cable or connector is limiting it: a USB 2 cable, a long passive
    extension, or a USB-C plug not fully seated (try flipping it). Depth cameras then fail at
    higher resolutions and frame rates or stream only some sensors.
    fix: Use a short USB 3 cable (the one that came with the device).
▲ 2 cameras share one USB 2 bus (480 Mb/s)
    Intel RealSense Depth Camera 435i, USB 2.0 Camera. Uncompressed video from two cameras can
    exceed it: the second one fails to start ("No space left on device") or drops frames.
    fix: Use MJPEG instead of YUYV, lower the resolution, or put the cameras on different
    controllers (USB 3 ports often have their own).
▲ HD USB Camera disconnected 4 times since boot
    Unplugged by hand, or a loose cable, a weak supply, or a device that crashes and resets.
    Every disconnect can renumber its /dev node.
    fix: Check the cable and connector; watch it live with: robot-devicecheck watch
```

## Try it in 30 seconds

No dependencies, no configuration, no root needed. Python 3.8+ on Linux (and a basic listing on macOS):

```bash
git clone https://github.com/PhysicalFleet/robot_devicecheck.git
cd robot_devicecheck
python3 -m robot_devicecheck
```

Or run it without cloning:

```bash
uvx --from git+https://github.com/PhysicalFleet/robot_devicecheck robot-devicecheck
```

Run it on the robot. With `sudo` (or as a member of the `adm` group) it also reads this boot's USB error history from the kernel log.

## What it finds

| Problem | What you see |
|---|---|
| **USB 3 device at USB 2 speed** | `Intel RealSense Depth Camera 435i runs at USB 2 speed`, and whether the port, a hub or the cable is the cause |
| **Too many cameras on one bus** | `2 cameras share one USB 2 bus (480 Mb/s)`: the reason for "No space left on device" when the second camera starts |
| **Unstable connections** | Devices that disconnected or re-enumerated since boot, descriptor errors (`error -71`, "Maybe the USB cable is bad"), devices that disappeared |
| **Power** | Under-voltage now or since boot (Raspberry Pi), USB over-current, more USB power declared than the board can give (Raspberry Pi 4 and 5) |
| **Permissions** | Device nodes your user cannot open, and the group to join (`dialout`, `video`) |
| **Names that change** | Identical serial adapters without serial numbers whose `/dev/ttyUSB*` names swap between boots |
| **Bandwidth** | Kernel messages about USB bandwidth running out |

Each device is identified from its USB IDs, its own name and its USB class: servo boards, serial adapters (CH340/CH343, FTDI, CP210x), U2D2, microcontrollers (Arduino, ESP32, Teensy, RP2040, STM32), flight controllers, ODrive, RealSense, ZED, OAK, Orbbec, webcams, lidars, GNSS receivers, gamepads, SpaceMouse and Coral. Next to each one: its device nodes and which program has them open.

## Stable names with udev

```bash
robot-devicecheck udev -o 99-robot-devices.rules
sudo cp 99-robot-devices.rules /etc/udev/rules.d/
sudo udevadm control --reload && sudo udevadm trigger
```

```text
# CH343 USB serial (Feetech / Waveshare servo board)  (now /dev/ttyACM0, matched by serial number 58FA083324)
SUBSYSTEM=="tty", ATTRS{idVendor}=="1a86", ATTRS{idProduct}=="55d3", ATTRS{serial}=="58FA083324", SYMLINK+="robot/servo_bus", MODE="0660", GROUP="dialout"

# HD USB Camera  (now /dev/video0, matched by USB port 3-1 (no unique serial number: the name follows the port))
SUBSYSTEM=="video4linux", ATTRS{idVendor}=="32e4", ATTRS{idProduct}=="9230", KERNELS=="3-1", ATTR{index}=="0", SYMLINK+="robot/camera_hd", MODE="0660", GROUP="video"
```

Then use `/dev/robot/servo_bus` and `/dev/robot/camera_hd` in your launch files and configs instead of `/dev/ttyACM0` and `/dev/video0`. Devices with a unique serial number are matched by it, so they keep their name on any port; devices without one are matched by the USB port they are plugged into. For cameras, the rule points at the capture node. Rename the links in the file as you like. It only prints the rules: installing them is up to you.

## Watch connections live

```bash
robot-devicecheck watch
```

```text
09:41:07  ✖ gone      3-1      HD USB Camera
09:41:08  ✔ connected 3-1      HD USB Camera  480M  /dev/video0-1 /dev/media0
```

Wiggle cables, start your camera driver, drive the robot over a bump: every disconnect and reconnect is printed with its time.

## Options

```bash
robot-devicecheck -v                  # also show hubs and the /dev/serial/by-id links
robot-devicecheck --markdown          # paste into an issue or chat
robot-devicecheck --json              # for scripts
robot-devicecheck --no-log            # skip the kernel log
robot-devicecheck --fail-on-problem   # exit 1 on a problem (provisioning, CI on hardware)
```

## How it works

Everything comes from what Linux already knows, read-only: the USB tree in `/sys/bus/usb/devices` (IDs, names, negotiated speed, the USB version each device supports, the port it is plugged into and whether that port has a USB 3 side, declared power, drivers and device nodes), `/dev/serial/by-id` and `/dev/v4l`, open files in `/proc`, the kernel log for this boot (`journalctl -k` or `dmesg`), and `vcgencmd` and the device tree on a Raspberry Pi. It never opens a device, changes a setting or writes a file unless you pass `-o`.

## Contributing

Issues and pull requests are welcome, especially devices it names wrongly (`--json` output helps). Run the tests with `python3 -m pytest`: they build small copies of `/sys` that look like a Raspberry Pi 5 with a robot's devices. The tool has no runtime dependencies; please keep it that way.

## License and maintainers

Apache-2.0. Developed and maintained by [PhysicalFleet](https://physicalfleet.io/).

PhysicalFleet builds infrastructure to deploy, monitor and update fleets of robots in production. Robot Devicecheck is our free, standalone tool for development: no account, nothing leaves your machine.

When you need more than one robot on your desk, [PhysicalFleet](https://physicalfleet.io/) is the complete platform for intelligent robots from development to production: teleoperation, fleet management, ROS and model monitoring, OTA updates and remote debugging. It has a free plan for prototyping on up to 3 devices.
