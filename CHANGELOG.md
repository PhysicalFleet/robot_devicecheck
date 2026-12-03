# Changelog

## 0.1.0 (2026-12-03)

- First release.
- Lists every USB device with its negotiated speed, kind (servo boards, serial adapters, microcontrollers, flight controllers, depth cameras, webcams, lidars, GNSS, gamepads, accelerators), device nodes, stable links and the programs that have them open.
- Findings with fixes: USB 3 devices running at USB 2 speed (and whether the port, a hub or the cable is the cause), several cameras on one USB 2 bus, disconnects and cable errors since boot, devices that disappeared, under-voltage and over-current, Raspberry Pi 4/5 USB power budget, missing permissions, identical adapters whose names swap, USB bandwidth errors.
- `udev`: rules for stable `/dev/robot/<name>` links, by serial number or by USB port.
- `watch`: devices connecting, disconnecting and re-enumerating, live.
- No runtime dependencies; Python 3.8+ on Linux (basic listing on macOS).
