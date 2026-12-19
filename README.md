[Русская версия](README.ru.md)

# AK820 Light

Unofficial backlight control for the AJAZZ AK820 V1 wired keyboard (single-colour ice blue, USB `1A2C:9605`).

![AK820 Light window](screenshot.png)

- 19 effects, brightness (4 steps), speed (5 steps), on/off.
- Tray icon: closing the window hides it to the tray; exit from the tray menu.
- List of the keyboard's Fn shortcuts.
- Not a driver: a single Python script using the built-in Windows HID driver. No admin rights, no network, no extra packages.

Tested on Windows 11 with firmware 1.16. The AK820 Pro and RGB versions have not been tested.

## Usage

1. Install [Python 3 for Windows](https://www.python.org/downloads/windows/).
2. Put `ak820_light.pyw` and `ak820_light.ico` in one folder.
3. Double-click `ak820_light.pyw`.

Autostart: press Win+R, enter `shell:startup` and put a shortcut to `ak820_light.pyw` there.

The keyboard remembers its settings but can't report them, so the window shows the settings last set in the app, not changes made with Fn keys.

## Keyboard shortcuts

| Shortcut | Action |
|----------|--------|
| Fn + X | Backlight off / on |
| Fn + \ | Next light effect |
| Fn + ↑ / ↓ | Brightness up / down |
| Fn + = / − | Speed up / down |
| Fn + ← | Effect direction |
| Fn + Space (hold 3–5 s) | Restore factory settings |

## Protocol

HID feature report 7, 8 bytes, on the vendor interface (usage page `0xFF01`, usage `0x0001`):

```
07 FF FF <mode-1> <brightness 1-4, 0 = off> <speed-1> 00 00
```

Reading report 7 returns the firmware version in bytes 1–2.

## License

MIT, see [LICENSE](LICENSE). Unofficial project, not affiliated with AJAZZ.
