[Русская версия](README.ru.md)

# AK820 Light

Unofficial backlight control utility for the AJAZZ AK820 V1 wired keyboard (single-colour ice-blue version, 黑爵AK820 冰蓝版).

![AK820 Light window](screenshot.png)

## It is not a driver

AK820 Light is a regular user-mode application: one Python script with a Tkinter window. It talks to the keyboard through the standard HID driver built into Windows, using the system libraries `hid.dll` and `setupapi.dll` via `ctypes`. Nothing is installed into the system and no administrator rights are needed.

## Supported hardware

- AJAZZ AK820 V1, wired, USB VID:PID `1A2C:9605`, SEMICO chip.
- Tested with keyboard firmware 1.16 on Windows 11.
- Not for the AK820 Pro or the RGB versions: they have not been tested.

VID `1A2C` belongs to the chip vendor and is shared by other keyboards, so VID:PID alone is not enough. The app uses an HID interface only if all of these match:

- the device path contains `vid_1a2c&pid_9605`;
- the top-level collection has usage page `0xFF01` and usage `0x0001`;
- the feature report length is 8 bytes (report ID included).

On the AK820 V1 this is the vendor interface `MI_01`. The interface number itself is not checked; the usage and report length checks are what select it. Detection only reads from the keyboard (the firmware version).

## Features

- 19 effects: Static, Breathing, Rotation, Wave, Flow, Shimmer, Raindrops, Echo on press, Flash on press, Trails, Ripple on press, Bloom, Running fire, Vortex, Snake, Stars, River, Diagonal, Sine wave.
- Brightness: 4 steps. Speed: 5 steps. Static has no speed setting, so the speed slider is greyed out for it.
- On/off switch. Picking an effect also turns the backlight on. Brightness and speed changed while the backlight is off are applied when it is turned on.
- Keyboard shortcuts button: opens a small window that lists the keyboard's own Fn shortcuts (the same list is in the Keyboard shortcuts section below).
- Tray icon in the notification area: a left click opens the window; the right-click menu has Open AK820 Light, Turn backlight off / Turn backlight on and Exit. The icon's tooltip shows the current effect.
- Single instance: launching the app again does not open a second window, it restores the running one (also from the notification area) and brings it to the front.
- Settings are saved to `%APPDATA%\AK820Light\settings.json`. The keyboard keeps its own lighting settings, even when unplugged, and does not report them, so the app does not read the current effect from the keyboard. The app sends nothing at startup or when the keyboard is reconnected: it sends only the changes you make in its window or tray menu. A change that could not be sent (for example, while the keyboard was unplugged) is sent when the keyboard is back; the app notices the keyboard being plugged in or unplugged right away, through Windows device notifications. The window shows the settings last set in the app, not changes made with Fn keys.
- First launch defaults: Wave, brightness 4, speed 4.

## Usage

1. Install Python 3 for Windows from [python.org](https://www.python.org/downloads/windows/). Tested with Python 3.14. Tkinter is included in the standard installer; no other packages are needed.
2. Download `ak820_light.pyw` and `ak820_light.ico` into one folder. The icon is used for the window and the tray icon; without it the app still works and uses a standard icon.
3. Double-click `ak820_light.pyw`.

Closing the window hides it to the notification area (next to the clock): the app keeps running, and a click on the icon brings the window back. To exit, right-click the tray icon and choose Exit. Windows 11 may hide a new icon under the "^" arrow next to the clock: drag it from there onto the taskbar to keep it always visible, or turn it on in Settings → Personalization → Taskbar → Other system tray icons.

Autostart (optional): press Win+R, enter `shell:startup` and put a shortcut to `ak820_light.pyw` into the folder that opens.

## Keyboard shortcuts

These shortcuts come from the keyboard's manual. The keyboard handles them itself, so they work without the app. The app's Keyboard shortcuts button shows the same list.

| Shortcut | Action |
|----------|--------|
| Fn + X | Backlight off / on |
| Fn + \ | Next light effect |
| Fn + ↑ | Brightness up |
| Fn + ↓ | Brightness down |
| Fn + = | Speed up |
| Fn + − | Speed down |
| Fn + ← | Effect direction |
| Fn + → | Backlight colour (multicolour versions) |
| Fn + Space (hold 3–5 s) | Restore factory settings |

The app can't see changes made with Fn keys: its window shows the settings last set in the app.

## Privacy and safety

- No network access. The script uses only the Python standard library (`ctypes`, `json`, `math`, `os`, `threading`, `time`, `tkinter`).
- No administrator rights.
- The only file it writes is its settings file. It is written to `settings.json.tmp` first and then renamed over `settings.json`.
- The app registers no global hotkeys and does not read keystrokes. The Fn shortcuts are handled by the keyboard itself.
- Only one command type is ever sent to the keyboard: the set-effect report described below. The effect must be one from the list, brightness is limited to 1–4 (0 is used only for "off"), speed to 1–5, and a report of any other length is refused. Apart from that, the app only reads the firmware version.

## Protocol

For developers who want to control this keyboard from other software.

All communication uses HID feature report ID 7, 8 bytes including the report ID, on the vendor interface (usage page `0xFF01`, usage `0x0001`). On Windows: `HidD_SetFeature` and `HidD_GetFeature` from `hid.dll`. The app opens the device for each command and closes it right after.

### Set effect

```
07 FF FF <mode-1> <brightness> <speed-1> 00 00
```

| Byte | Meaning |
|------|---------|
| 0 | `07`, report ID |
| 1–2 | `FF FF` |
| 3 | effect: mode number − 1 (see the table below) |
| 4 | brightness: `01`–`04`; `00` turns the backlight off |
| 5 | low nibble: speed − 1 (`0`–`4`); high nibble: colour index, always `0` on this single-colour model |
| 6–7 | `00 00` |

There is no separate "off" command. Off is the current effect with brightness byte `00`; the backlight goes dark and stays dark without repeating the command. Brightness byte `05` looks the same as `04` on firmware 1.16.

The app sends at most one command every 80 ms (changes made while a slider is being dragged are merged), as the official software does.

### Read firmware version

Read feature report 7 (`HidD_GetFeature` with byte 0 set to `07`). Bytes 1–2 hold the firmware version. The app formats it as `f"{buf[1]}.{buf[2]:02x}"`, so `01 16` becomes "1.16".

### Effects

| Mode | Byte 3 | Name | Uses speed |
|-----:|-------:|------|:----------:|
| 1 | `00` | Static | no |
| 3 | `02` | Breathing | yes |
| 4 | `03` | Rotation | yes |
| 5 | `04` | Wave | yes |
| 6 | `05` | Flow | yes |
| 7 | `06` | Shimmer | yes |
| 8 | `07` | Raindrops | yes |
| 9 | `08` | Echo on press | yes |
| 10 | `09` | Flash on press | yes |
| 11 | `0A` | Trails | yes |
| 12 | `0B` | Ripple on press | yes |
| 13 | `0C` | Bloom | yes |
| 14 | `0D` | Running fire | yes |
| 15 | `0E` | Vortex | yes |
| 16 | `0F` | Snake | yes |
| 17 | `10` | Stars | yes |
| 18 | `11` | River | yes |
| 19 | `12` | Diagonal | yes |
| 20 | `13` | Sine wave | yes |

Mode 2 (byte `01`) is not used by the app. The names for modes 4 and 9 follow what the keyboard actually shows on firmware 1.16, which differs from the labels in the official software.

### Source

The protocol was worked out from the official AJAZZ software "AK820 有线_白光&冰蓝光" V1.0 (DeviceDriver.exe 1.0.3.4), for interoperability only. No vendor code or files are included in this repository.

## Disclaimer

This is an unofficial project, not affiliated with or endorsed by AJAZZ. Trademarks belong to their respective owners. The software is provided as is; use it at your own risk.

## License

MIT, see [LICENSE](LICENSE).
