"""
AK820 Light — простая панель управления подсветкой клавиатуры AJAZZ AK820 V1
(проводная, ледяная голубая, «黑爵AK820 冰蓝版», USB 1A2C:9605, чип SEMICO).

Что умеет:
  * 19 режимов подсветки из прошивки клавиатуры;
  * яркость (4 ступени) и скорость (5 ступеней);
  * быстрое выкл/вкл: переключатель в окне или меню значка в трее;
  * справка по сочетаниям Fn, которые работают в самой клавиатуре.

Клавиатура сама помнит настройки подсветки, даже после отключения, но не сообщает их:
отчёт №7 при чтении отдаёт только версию прошивки. Поэтому программа сама ничего не шлёт —
ни при запуске, ни при подключении клавиатуры, — а отправляет только то, что изменили
в её окне или в меню значка. Окно показывает настройки, заданные в программе последними.

Протокол взят из официального драйвера AJAZZ «AK820 有线_白光&冰蓝光» V1.0
(DeviceDriver.exe 1.0.3.4). Все команды — feature-отчёт №7 по 8 байт на
интерфейсе MI_01 (HID usage page 0xFF01):
  режим:   07 FF FF <режим-1> <байт яркости> <скорость-1> 00 00
Отдельной команды «выключить» у этой модели нет. Выключение — это текущий режим
с байтом яркости 0: прошивка гасит подсветку (проверено на прошивке 1.16).

Запуск: двойной щелчок по файлу (нужен Python 3 для Windows, сторонние пакеты не нужны).
Крестик прячет окно в трей (область уведомлений), выход — через меню значка.
Работает только одна копия: повторный запуск не открывает второе окно, а показывает уже открытое.
Настройки сохраняются в %APPDATA%\\AK820Light\\settings.json.
"""

import ctypes
import ctypes.wintypes as wt
import json
import math
import os
import threading
import time
import tkinter as tk

APP = "AK820 Light"
ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ak820_light.ico")
SETTINGS = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "AK820Light", "settings.json")
DEFAULTS = {"power": True, "mode": 5, "brightness": 4, "speed": 4}  # заводские значения клавиатуры

# Режимы из конфигурации клавиатуры (KB-K102): номер, название, использует ли скорость.
# Названия — по тому, что реально показывает клавиатура (прошивка 1.16): режимы 4 и 9
# в прошивке не такие, как подписаны в официальном драйвере.
MODES = [
    (1, "Static", False),
    (3, "Breathing", True),
    (4, "Rotation", True),
    (5, "Wave", True),
    (6, "Flow", True),
    (7, "Shimmer", True),
    (8, "Raindrops", True),
    (9, "Echo on press", True),
    (10, "Flash on press", True),
    (11, "Trails", True),
    (12, "Ripple on press", True),
    (13, "Bloom", True),
    (14, "Running fire", True),
    (15, "Vortex", True),
    (16, "Snake", True),
    (17, "Stars", True),
    (18, "River", True),
    (19, "Diagonal", True),
    (20, "Sine wave", True),
]
MODE_NAMES = {m: n for m, n, _ in MODES}
USES_SPEED = {m: sp for m, _, sp in MODES}
LEVELS = 5         # ступени скорости
BRIGHT_LEVELS = 4  # ступени яркости
# Ступень яркости (1..4) уходит в команду байтом как есть. Байт 0 гасит подсветку,
# поэтому он нужен только для выключения; байт 5 светит так же, как 4 (прошивка 1.16).

# Сочетания Fn из инструкции к клавиатуре: их выполняет сама клавиатура, программа их не видит.
SHORTCUTS = [
    ("Fn + X", "Backlight off / on"),
    ("Fn + \\", "Next light effect"),
    ("Fn + ↑", "Brightness up"),
    ("Fn + ↓", "Brightness down"),
    ("Fn + =", "Speed up"),
    ("Fn + −", "Speed down"),
    ("Fn + ←", "Effect direction"),
    ("Fn + →", "Backlight colour (multicolour versions)"),
    ("Fn + Space (hold 3–5 s)", "Restore factory settings"),
]
SHORTCUTS_NOTE = ("These work on the keyboard itself, without the app. The app can't see changes made "
                  "with Fn keys: its window shows the settings last set here.")

BG, FG, MUTED, FAINT = "#14181d", "#e3e8ed", "#7c8693", "#3e4651"
WARN, OK = "#e0a84a", "#4fd39a"
TRACK, OFF_PILL = "#29303a", "#2f3640"
ICE_HEX = "#5ccbf7"


def rgb_hex(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(c * 255)))) for c in rgb)


def hex_rgb(hx):
    return tuple(int(hx[i:i + 2], 16) / 255 for i in (1, 3, 5))


def mix(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


# ---------------------------------------------------------------- сглаженная отрисовка
# Холст Tk рисует круги и скругления без сглаживания, «лесенкой». Поэтому всё круглое
# рисуется в картинки: для каждого пикселя считается, какая его доля закрыта фигурой.

def _rrect_cover(px, py, x0, y0, x1, y1, r):
    hw, hh = (x1 - x0) / 2, (y1 - y0) / 2
    qx = abs(px - (x0 + hw)) - (hw - r)
    qy = abs(py - (y0 + hh)) - (hh - r)
    d = math.hypot(max(qx, 0.0), max(qy, 0.0)) + min(max(qx, qy), 0.0) - r
    return 0.0 if d >= 0.5 else 1.0 if d <= -0.5 else 0.5 - d


def aa_image(w, h, bg, shapes):
    """Картинка w x h на фоне bg; shapes — скруглённые прямоугольники (x0, y0, x1, y1, радиус, цвет)."""
    bgc = hex_rgb(bg)
    buf = [[bgc] * w for _ in range(h)]
    for x0, y0, x1, y1, r, col in shapes:
        c = hex_rgb(col)
        for y in range(max(0, int(y0) - 1), min(h, int(math.ceil(y1)) + 1)):
            row, py = buf[y], y + 0.5
            for x in range(max(0, int(x0) - 1), min(w, int(math.ceil(x1)) + 1)):
                a = _rrect_cover(x + 0.5, py, x0, y0, x1, y1, r)
                if a >= 1.0:
                    row[x] = c
                elif a > 0.0:
                    row[x] = mix(row[x], c, a)
    img = tk.PhotoImage(width=w, height=h)
    img.put(" ".join("{" + " ".join(rgb_hex(c) for c in row) + "}" for row in buf))
    return img


def pick_font(*names):
    import tkinter.font as tkfont
    have = set(tkfont.families())
    return next((n for n in names if n in have), "Segoe UI")


# ---------------------------------------------------------------- настройки

def load_settings():
    s = dict(DEFAULTS)
    try:
        with open(SETTINGS, encoding="utf-8-sig") as f:  # -sig: файл мог сохранить редактор с BOM
            data = json.load(f)
    except (OSError, ValueError, RecursionError):
        data = {}
    if isinstance(data, dict):  # в файле может оказаться что угодно: null, число, список
        for k, v in DEFAULTS.items():
            if k in data and type(data[k]) is type(v):  # точное сравнение: bool — подкласс int
                s[k] = data[k]
    if s["mode"] not in MODE_NAMES:
        s["mode"] = DEFAULTS["mode"]
    s["brightness"] = min(max(s["brightness"], 1), BRIGHT_LEVELS)
    s["speed"] = min(max(s["speed"], 1), LEVELS)
    return s


def save_settings(s):
    os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
    tmp = SETTINGS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=2)
    os.replace(tmp, SETTINGS)


# ---------------------------------------------------------------- функции Windows
# Функции DLL объявляются через _api с типами: без них ctypes считает результат int и обрезает 64-битные дескрипторы.

def _api(name, protos, use_last_error=False):
    """Своя копия DLL (общий ctypes.windll не трогаем) с типами функций: {имя: (restype, *argtypes)}."""
    dll = ctypes.WinDLL(name, use_last_error=use_last_error)
    for fn, (res, *args) in protos.items():
        f = getattr(dll, fn)
        f.restype, f.argtypes = res, args
    return dll


def kernel32(use_last_error=False):
    P = ctypes.c_void_p
    return _api("kernel32", {
        "CreateFileW": (P, wt.LPCWSTR, wt.DWORD, wt.DWORD, P, wt.DWORD, wt.DWORD, P),
        "CloseHandle": (wt.BOOL, P),
        "CreateMutexW": (wt.HANDLE, P, wt.BOOL, wt.LPCWSTR),
        "GetModuleHandleW": (wt.HMODULE, wt.LPCWSTR),
        "GetCurrentProcess": (wt.HANDLE,),
        "SetProcessWorkingSetSize": (wt.BOOL, wt.HANDLE, ctypes.c_size_t, ctypes.c_size_t),
    }, use_last_error)


# ---------------------------------------------------------------- клавиатура (HID)

GENERIC_RW = 0x80000000 | 0x40000000
SHARE_RW = 0x1 | 0x2
OPEN_EXISTING = 3
INVALID_HANDLE = ctypes.c_void_p(-1).value
HIDP_STATUS_SUCCESS = 0x00110000


class _GUID(ctypes.Structure):
    _fields_ = [("d1", wt.DWORD), ("d2", wt.WORD), ("d3", wt.WORD), ("d4", ctypes.c_ubyte * 8)]


class _IFACE(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("guid", _GUID), ("flags", wt.DWORD), ("reserved", ctypes.c_void_p)]


class _CAPS(ctypes.Structure):
    _fields_ = [("Usage", wt.USHORT), ("UsagePage", wt.USHORT), ("InputLen", wt.USHORT),
                ("OutputLen", wt.USHORT), ("FeatureLen", wt.USHORT), ("rest", wt.USHORT * 27)]


class AK820Device:
    """AJAZZ AK820 V1, проводная. Служебный интерфейс: MI_01, usage page 0xFF01, usage 1, отчёт №7 (8 байт)."""

    VID, PID, USAGE_PAGE, USAGE, REPORT_ID, REPORT_LEN = 0x1A2C, 0x9605, 0xFF01, 0x0001, 0x07, 8

    def __init__(self):
        self.path = None
        self.firmware = None
        P, D, G = ctypes.c_void_p, wt.DWORD, ctypes.POINTER(_GUID)
        # Функции HidD_* возвращают однобайтовый BOOLEAN, HidP_GetCaps — код NTSTATUS.
        self.hid = _api("hid", {
            "HidD_GetHidGuid": (None, G),
            "HidD_GetFeature": (wt.BOOLEAN, P, P, wt.ULONG),
            "HidD_SetFeature": (wt.BOOLEAN, P, P, wt.ULONG),
            "HidD_GetPreparsedData": (wt.BOOLEAN, P, ctypes.POINTER(P)),
            "HidD_FreePreparsedData": (wt.BOOLEAN, P),
            "HidP_GetCaps": (ctypes.c_long, P, ctypes.POINTER(_CAPS)),
        })
        self.sa = _api("setupapi", {
            "SetupDiGetClassDevsW": (P, G, wt.LPCWSTR, wt.HWND, D),
            "SetupDiEnumDeviceInterfaces": (wt.BOOL, P, P, G, D, ctypes.POINTER(_IFACE)),
            "SetupDiGetDeviceInterfaceDetailW": (wt.BOOL, P, ctypes.POINTER(_IFACE), P, D, ctypes.POINTER(D), P),
            "SetupDiDestroyDeviceInfoList": (wt.BOOL, P),
        })
        self.k32 = kernel32()

    def _paths(self):
        guid = _GUID()
        self.hid.HidD_GetHidGuid(ctypes.byref(guid))
        info = self.sa.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, 0x12)  # PRESENT | DEVICEINTERFACE
        if not info or info == INVALID_HANDLE:
            return []
        paths, i = [], 0
        try:
            while True:
                iface = _IFACE(cbSize=ctypes.sizeof(_IFACE))
                if not self.sa.SetupDiEnumDeviceInterfaces(info, None, ctypes.byref(guid), i, ctypes.byref(iface)):
                    break
                i += 1
                need = wt.DWORD()
                self.sa.SetupDiGetDeviceInterfaceDetailW(info, ctypes.byref(iface), None, 0, ctypes.byref(need), None)
                if need.value < 8:
                    continue
                buf = ctypes.create_string_buffer(need.value)
                ctypes.cast(buf, ctypes.POINTER(wt.DWORD))[0] = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
                if self.sa.SetupDiGetDeviceInterfaceDetailW(info, ctypes.byref(iface), buf, need, None, None):
                    paths.append(ctypes.wstring_at(ctypes.addressof(buf) + 4))
        finally:
            self.sa.SetupDiDestroyDeviceInfoList(info)
        return paths

    def _open(self, path):
        h = self.k32.CreateFileW(path, GENERIC_RW, SHARE_RW, None, OPEN_EXISTING, 0, None)
        return None if h in (None, INVALID_HANDLE) else h

    def detect(self):
        """Найти служебный интерфейс клавиатуры и прочитать версию прошивки (только чтение)."""
        target = f"vid_{self.VID:04x}&pid_{self.PID:04x}"
        for path in self._paths():
            if target not in path.lower():
                continue
            h = self._open(path)
            if h is None:
                continue
            try:
                pp = ctypes.c_void_p()
                if not self.hid.HidD_GetPreparsedData(h, ctypes.byref(pp)):
                    continue
                caps = _CAPS()
                status = self.hid.HidP_GetCaps(pp, ctypes.byref(caps))
                self.hid.HidD_FreePreparsedData(pp)
                # VID 1A2C принадлежит производителю чипа и встречается у других клавиатур,
                # поэтому интерфейс сверяется полностью: usage page, usage и длина feature-отчёта.
                want = (self.USAGE_PAGE, self.USAGE, self.REPORT_LEN)
                if status != HIDP_STATUS_SUCCESS or (caps.UsagePage, caps.Usage, caps.FeatureLen) != want:
                    continue
                buf = (ctypes.c_ubyte * self.REPORT_LEN)(self.REPORT_ID)
                ok = self.hid.HidD_GetFeature(h, buf, self.REPORT_LEN)
                self.path = path
                self.firmware = f"{buf[1]}.{buf[2]:02x}" if ok else None
                return True
            finally:
                self.k32.CloseHandle(h)
        self.path = self.firmware = None
        return False

    def send_report(self, payload):
        """Записать feature-отчёт №7: ровно 7 байт данных после номера отчёта."""
        if not self.path or len(payload) != self.REPORT_LEN - 1:
            return False
        h = self._open(self.path)
        if h is None:
            return False
        try:
            buf = (ctypes.c_ubyte * self.REPORT_LEN)(self.REPORT_ID, *payload)
            return bool(self.hid.HidD_SetFeature(h, buf, self.REPORT_LEN))
        finally:
            self.k32.CloseHandle(h)

    def set_mode(self, mode, bright_byte, speed):
        # Режим и скорость: значения с 1, в пакет уходят с 0. Старшая половина байта
        # скорости — номер цвета, у одноцветной модели он всегда 0.
        # Яркость передаётся байтом как есть: 0 — подсветка погашена (проверено на прошивке 1.16).
        return self.send_report(bytes([0xFF, 0xFF, mode - 1, bright_byte, speed - 1, 0, 0]))

    def apply(self, state):
        # Выключение — текущий режим с яркостью 0: подсветка гаснет и остаётся тёмной без повторных команд.
        return self.set_mode(state["mode"], state["brightness"] if state["power"] else 0, state["speed"])


# ---------------------------------------------------------------- значок в трее

TRAY_CLASS = "AK820Light.Tray"  # класс скрытого окна: по нему повторный запуск находит первую копию
WM_NULL, WM_CLOSE, WM_LBUTTONUP, WM_RBUTTONUP = 0x0000, 0x0010, 0x0202, 0x0205
WM_TRAY, WM_SHOW, WM_TIP, WM_STOP = 0x8001, 0x8002, 0x8003, 0x8004  # WM_APP+1..4, свои сообщения окна
NIM_ADD, NIM_MODIFY, NIM_DELETE, NIF_MESSAGE, NIF_ICON, NIF_TIP = 0, 1, 2, 0x1, 0x2, 0x4
MF_STRING, MF_SEPARATOR, TPM_RIGHTBUTTON, TPM_NONOTIFY, TPM_RETURNCMD = 0x0, 0x800, 0x2, 0x80, 0x100
IMAGE_ICON, LR_LOADFROMFILE, SM_CXSMICON, SM_CYSMICON, IDI_APPLICATION = 1, 0x10, 49, 50, 32512
WM_DEVICECHANGE, DBT_DEVICEARRIVAL, DBT_DEVICEREMOVECOMPLETE = 0x0219, 0x8000, 0x8004
DBT_DEVTYP_DEVICEINTERFACE, DEVICE_NOTIFY_WINDOW_HANDLE = 5, 0
# {4D1E55B2-F16F-11CF-88CB-001111000030}: класс интерфейсов HID, тот же, что отдаёт HidD_GetHidGuid
GUID_DEVINTERFACE_HID = _GUID(0x4D1E55B2, 0xF16F, 0x11CF, (ctypes.c_ubyte * 8)(*bytes.fromhex("88CB001111000030")))

WNDPROC = ctypes.WINFUNCTYPE(wt.LPARAM, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)  # LRESULT размером с LPARAM


class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                ("hCursor", wt.HCURSOR), ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR),
                ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HICON)]


class _NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("hWnd", wt.HWND), ("uID", wt.UINT), ("uFlags", wt.UINT),
                ("uCallbackMessage", wt.UINT), ("hIcon", wt.HICON), ("szTip", wt.WCHAR * 128),
                ("dwState", wt.DWORD), ("dwStateMask", wt.DWORD), ("szInfo", wt.WCHAR * 256),
                ("uVersion", wt.UINT), ("szInfoTitle", wt.WCHAR * 64), ("dwInfoFlags", wt.DWORD),
                ("guidItem", _GUID), ("hBalloonIcon", wt.HICON)]


class _DEV_BROADCAST_DEVICEINTERFACE_W(ctypes.Structure):
    _fields_ = [("dbcc_size", wt.DWORD), ("dbcc_devicetype", wt.DWORD), ("dbcc_reserved", wt.DWORD),
                ("dbcc_classguid", _GUID), ("dbcc_name", wt.WCHAR * 1)]


def user32():
    H, U, I, B, P = wt.HWND, wt.UINT, ctypes.c_int, wt.BOOL, ctypes.c_void_p
    return _api("user32", {
        "RegisterClassExW": (wt.ATOM, ctypes.POINTER(_WNDCLASSEXW)),
        "UnregisterClassW": (B, wt.LPCWSTR, wt.HINSTANCE),
        "CreateWindowExW": (H, wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, I, I, I, I, H, wt.HMENU, wt.HINSTANCE, P),
        "DestroyWindow": (B, H),
        "DefWindowProcW": (wt.LPARAM, H, U, wt.WPARAM, wt.LPARAM),
        "GetMessageW": (B, ctypes.POINTER(wt.MSG), H, U, U),
        "DispatchMessageW": (wt.LPARAM, ctypes.POINTER(wt.MSG)),
        "PostMessageW": (B, H, U, wt.WPARAM, wt.LPARAM),
        "PostQuitMessage": (None, I),
        "RegisterWindowMessageW": (U, wt.LPCWSTR),
        "GetSystemMetrics": (I, I),
        "LoadImageW": (wt.HANDLE, wt.HINSTANCE, wt.LPCWSTR, U, I, I, U),
        "LoadIconW": (wt.HICON, wt.HINSTANCE, P),
        "DestroyIcon": (B, wt.HICON),
        "CreatePopupMenu": (wt.HMENU,),
        "AppendMenuW": (B, wt.HMENU, U, ctypes.c_size_t, wt.LPCWSTR),
        "SetMenuDefaultItem": (B, wt.HMENU, U, U),
        "TrackPopupMenu": (B, wt.HMENU, U, I, I, I, H, P),
        "DestroyMenu": (B, wt.HMENU),
        "GetCursorPos": (B, ctypes.POINTER(wt.POINT)),
        "SetForegroundWindow": (B, H),
        "FindWindowW": (H, wt.LPCWSTR, wt.LPCWSTR),
        "GetWindowThreadProcessId": (wt.DWORD, H, ctypes.POINTER(wt.DWORD)),
        "AllowSetForegroundWindow": (B, wt.DWORD),
        "RegisterDeviceNotificationW": (P, wt.HANDLE, P, wt.DWORD),  # возвращает HDEVNOTIFY
        "UnregisterDeviceNotification": (B, P),
    })


class Tray(threading.Thread):
    """Значок в трее: свой поток со скрытым окном и циклом сообщений. Это же окно получает от Windows
    уведомления о подключении и отключении HID-устройств.

    Окну программы поток ничего не делает сам — будит Tk виртуальным событием, работу делает главный поток.
    """

    def __init__(self, root):
        super().__init__(daemon=True)
        self.root, self.tip, self.power = root, APP, True  # tip и power обновляет поток Tk
        self.hwnd = self.hicon = self.taskbar_created = self.devnotify = None
        self.shown = False  # значок сейчас в трее
        self.watching = False  # уведомления об устройствах приходят; пока нет, App ищет клавиатуру опросом
        self.u = user32()
        self.sh = _api("shell32", {"Shell_NotifyIconW": (wt.BOOL, wt.DWORD, ctypes.POINTER(_NOTIFYICONDATAW))})
        self.k32 = kernel32()
        self._proc = WNDPROC(self._wndproc)  # держим ссылку, пока живо окно, иначе обратный вызов освободится

    def run(self):
        u, inst = self.u, self.k32.GetModuleHandleW(None)
        self.taskbar_created = u.RegisterWindowMessageW("TaskbarCreated")  # Проводник (пере)запустился
        wc = _WNDCLASSEXW(cbSize=ctypes.sizeof(_WNDCLASSEXW), lpfnWndProc=self._proc, hInstance=inst,
                          lpszClassName=TRAY_CLASS)
        if u.RegisterClassExW(ctypes.byref(wc)):
            # обычное скрытое окно, а не message-only: только такие получают рассылку TaskbarCreated
            self.hwnd = u.CreateWindowExW(0, TRAY_CLASS, APP, 0, 0, 0, 0, 0, None, None, inst, None)
            if self.hwnd:
                flt = _DEV_BROADCAST_DEVICEINTERFACE_W(dbcc_size=ctypes.sizeof(_DEV_BROADCAST_DEVICEINTERFACE_W),
                                                      dbcc_devicetype=DBT_DEVTYP_DEVICEINTERFACE,
                                                      dbcc_classguid=GUID_DEVINTERFACE_HID)
                self.devnotify = u.RegisterDeviceNotificationW(self.hwnd, ctypes.byref(flt),
                                                               DEVICE_NOTIFY_WINDOW_HANDLE)
                # Сразу после подписки: события, пришедшие до цикла сообщений, не теряются, а ждут его.
                self.watching = bool(self.devnotify)
                own = u.LoadImageW(None, ICON, IMAGE_ICON, u.GetSystemMetrics(SM_CXSMICON),
                                   u.GetSystemMetrics(SM_CYSMICON), LR_LOADFROMFILE)
                self.hicon = own or u.LoadIconW(None, IDI_APPLICATION)  # нет файла — стандартный значок
                self._add()
                msg = wt.MSG()
                while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                    u.DispatchMessageW(ctypes.byref(msg))
                if own:
                    u.DestroyIcon(own)
            u.UnregisterClassW(TRAY_CLASS, inst)

    def _wndproc(self, hwnd, msg, wp, lp):
        try:  # исключение из обратного вызова ctypes только напечатал бы, а у pythonw печатать некуда
            if msg == WM_TRAY and lp == WM_LBUTTONUP or msg == WM_SHOW:
                self._fire("<<TrayShow>>")
            elif msg == WM_TRAY and lp == WM_RBUTTONUP:
                self._menu()
            elif msg == WM_TIP:
                self._notify(NIM_MODIFY)
            elif msg == self.taskbar_created:
                self._add()
            elif msg == WM_CLOSE:
                self._fire("<<TrayExit>>")  # окно закрывают извне: выходим как из меню, а не теряем значок
            elif msg == WM_DEVICECHANGE:
                # Появился или пропал HID-интерфейс: клавиатуру ищет поток Tk, здесь только будим его.
                # DBT_DEVNODES_CHANGED не берём: его шлют всем окнам при любом изменении любого устройства,
                # и о каком — не сказано; нужные события о HID и так приходят по подписке.
                if wp in (DBT_DEVICEARRIVAL, DBT_DEVICEREMOVECOMPLETE):
                    self._fire("<<DeviceChange>>")
                return 1  # TRUE: ни одно событие не отклоняем (BROADCAST_QUERY_DENY не возвращаем никогда)
            elif msg == WM_STOP:
                if self.devnotify:
                    self.u.UnregisterDeviceNotification(self.devnotify)
                    self.devnotify, self.watching = None, False
                self._notify(NIM_DELETE)
                self.u.DestroyWindow(hwnd)
                self.u.PostQuitMessage(0)
            else:
                return self.u.DefWindowProcW(hwnd, msg, wp, lp)
        except Exception:
            pass
        return 0

    def _fire(self, event):
        try:
            self.root.event_generate(event, when="tail")
        except (tk.TclError, RuntimeError):
            pass  # окно уже закрыто или главный цикл ещё не запущен

    def _notify(self, op):
        nid = _NOTIFYICONDATAW(cbSize=ctypes.sizeof(_NOTIFYICONDATAW), hWnd=self.hwnd, uID=1,
                               uFlags=NIF_MESSAGE | NIF_ICON | NIF_TIP, uCallbackMessage=WM_TRAY,
                               hIcon=self.hicon, szTip=self.tip[:127])
        return self.sh.Shell_NotifyIconW(op, ctypes.byref(nid))

    def _add(self):
        # NIM_ADD не проходит, если значок уже есть. При автозапуске трея может ещё не быть:
        # тогда значок добавится позже, по рассылке TaskbarCreated.
        self.shown = bool(self._notify(NIM_ADD) or self._notify(NIM_MODIFY))

    def _menu(self):
        u, m, pt = self.u, self.u.CreatePopupMenu(), wt.POINT()
        items = [(f"Open {APP}", "<<TrayShow>>"),
                 ("Turn backlight " + ("off" if self.power else "on"), "<<TrayToggle>>"),
                 (None, None), ("Exit", "<<TrayExit>>")]
        for i, (text, _) in enumerate(items, 1):
            u.AppendMenuW(m, MF_STRING if text else MF_SEPARATOR, i, text)
        u.SetMenuDefaultItem(m, 1, False)  # жирный пункт — то же, что щелчок левой кнопкой
        u.GetCursorPos(ctypes.byref(pt))
        # Документированный приём: без SetForegroundWindow меню не закрывается щелчком мимо него,
        # а WM_NULL после нужен, чтобы следующее меню открылось с первого раза.
        u.SetForegroundWindow(self.hwnd)
        cmd = u.TrackPopupMenu(m, TPM_RETURNCMD | TPM_RIGHTBUTTON | TPM_NONOTIFY, pt.x, pt.y, 0, self.hwnd, None)
        u.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        u.DestroyMenu(m)
        if cmd:
            self._fire(items[cmd - 1][1])

    def update(self, tip, power):
        """Из потока Tk: подсказка значка (как заголовок окна) и состояние подсветки для меню."""
        self.power = power
        if tip != self.tip:
            self.tip = tip
            if self.hwnd:
                self.u.PostMessageW(self.hwnd, WM_TIP, 0, 0)

    def close(self):
        """Из потока Tk при выходе. Значок убираем отсюда же и сразу: поток может как раз ждать Tk
        (event_generate из чужого потока ждёт главный цикл), а «призрак» в трее оставлять нельзя."""
        self.shown = False
        if self.hwnd:
            self._notify(NIM_DELETE)
            self.u.PostMessageW(self.hwnd, WM_STOP, 0, 0)
            self.join(1.0)


# ---------------------------------------------------------------- только одна копия программы

MUTEX_NAME = "Local\\AK820Light.SingleInstance"
ERROR_ACCESS_DENIED, ERROR_ALREADY_EXISTS = 5, 183
_instance_mutex = None  # держим открытым до выхода; Windows освободит его сама, даже при падении


def acquire_single_instance():
    """True — мы единственная копия. False — программа уже запущена."""
    global _instance_mutex
    k32 = kernel32(use_last_error=True)  # код ошибки сохраняется сразу после вызова, Python его не затрёт
    h = k32.CreateMutexW(None, False, MUTEX_NAME)
    err = ctypes.get_last_error()
    if not h:
        # мьютекс есть, но его создала копия, запущенная от администратора
        return err != ERROR_ACCESS_DENIED
    if err == ERROR_ALREADY_EXISTS:
        k32.CloseHandle(h)
        return False
    _instance_mutex = h
    return True


def activate_running_copy():
    """Показать окно уже запущенной копии, даже если оно спрятано в трей: окно покажет её же поток Tk."""
    u32 = user32()
    for _ in range(50):  # первая копия могла только что стартовать и ещё не создать окно
        hwnd = u32.FindWindowW(TRAY_CLASS, None)  # скрытое окно значка, оно есть всё время работы
        if hwnd:
            pid = wt.DWORD()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            u32.AllowSetForegroundWindow(pid.value)  # разрешаем той копии выйти на передний план
            return bool(u32.PostMessageW(hwnd, WM_SHOW, 0, 0))
        time.sleep(0.1)
    return False


class Slider(tk.Canvas):
    """Тонкая дорожка, заливка цветом подсветки и круглая ручка. Рисуется сглаженной картинкой."""

    def __init__(self, parent, lo, hi, value, command, width, k):
        self.h = int(round(22 * k))
        super().__init__(parent, width=width, height=self.h, bg=BG, highlightthickness=0, cursor="hand2")
        self.lo, self.hi, self.command, self.k = lo, hi, command, k
        self.value, self.color, self.w = value, ICE_HEX, width
        self.images = {}
        self.item = self.create_image(0, 0, anchor="nw")
        self.bind("<Button-1>", self._drag)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<Configure>", self._resize)
        self.redraw()

    def _span(self):
        r = self.h * 0.32
        return r + 1, self.w - r - 1

    def _resize(self, e):
        if e.width != self.w:
            self.w = e.width
            self.redraw()

    def sync(self, value, color):
        if (value, color) != (self.value, self.color):
            self.value, self.color = value, color
            self.redraw()

    def redraw(self):
        key = (self.w, self.value, self.color)
        img = self.images.get(key)
        if img is None:
            x0, x1 = self._span()
            y, th = self.h / 2, max(3.0, 3.5 * self.k)
            xv = x0 + (self.value - self.lo) / (self.hi - self.lo) * (x1 - x0)
            shapes = [(x0 - th / 2, y - th / 2, x1 + th / 2, y + th / 2, th / 2, TRACK)]
            steps = self.hi - self.lo
            d = th * 0.5  # деления-ступени справа от ручки
            for i in range(steps + 1):
                xt = x0 + i / steps * (x1 - x0)
                if xt > xv + d:
                    shapes.append((xt - d, y - d, xt + d, y + d, d, FAINT))
            shapes.append((x0 - th / 2, y - th / 2, xv + th / 2, y + th / 2, th / 2, self.color))
            kr = self.h * 0.32
            shapes.append((xv - kr, y - kr, xv + kr, y + kr, kr, "#ffffff"))
            img = self.images[key] = aa_image(self.w, self.h, BG, shapes)
        self.itemconfigure(self.item, image=img)

    def _drag(self, e):
        x0, x1 = self._span()
        frac = min(max((e.x - x0) / (x1 - x0), 0.0), 1.0)
        v = round(self.lo + frac * (self.hi - self.lo))
        if v != self.value:
            self.value = v
            self.redraw()
            self.command(v)


# ---------------------------------------------------------------- окно

# Поиск клавиатуры: через 300 мс после последнего события об устройствах; если после события
# интерфейс ещё не открылся — повторы через 1 и ещё 2 с; без уведомлений Windows — опрос раз в 3 с.
DEBOUNCE_MS, RETRY_MS, POLL_MS = 300, (1000, 2000), 3000
# Спрятанное окно отдаёт Windows рабочий набор (App._trim): через 600 мс после того, как окно спрятали,
# и после работы, сделанной в спрятанном окне (переключение из меню значка, поиск клавиатуры). Срок больше
# задержки сохранения настроек (500 мс), чтобы после переключения обрезка шла последней.
TRIM_MS = 600
HIDDEN = ("withdrawn", "iconic")  # состояния окна Tk: спрятано в трей или свёрнуто


class App:
    def __init__(self, root):
        self.root = root
        self.s = load_settings()
        self.dev = AK820Device()
        self.k = root.winfo_fpixels("1i") / 96.0
        self._save_job = None
        self._send_job = None        # запланированная отправка на клавиатуру
        self._detect_job = None      # запланированный поиск клавиатуры, он всегда один
        self._retries = []           # оставшиеся повторы поиска после события об устройствах
        self._pending = False        # есть неотправленные изменения
        self._trim_job = None        # запланированная обрезка рабочего набора, она всегда одна
        self.send_error = False
        self.shortcuts_win = None    # окно «Keyboard shortcuts», если открыто
        self.k32 = kernel32()

        root.title(APP)
        if os.path.exists(ICON):
            try:
                root.iconbitmap(default=ICON)
            except tk.TclError:
                pass
        root.configure(bg=BG)
        root.resizable(False, False)
        self.tray = Tray(root)  # поток запускается ниже, _refresh уже передаёт ему подсказку
        self._fonts()
        self._build()
        self._refresh()

        root.bind("<<TrayToggle>>", lambda e: self.toggle())
        root.bind("<<TrayShow>>", lambda e: self.show())
        root.bind("<<TrayExit>>", lambda e: self._quit())
        root.bind("<<DeviceChange>>", lambda e: self._device_changed())
        self.tray.start()

        root.bind_all("<ButtonRelease-1>", lambda e: root.focus_set(), add="+")
        root.protocol("WM_DELETE_WINDOW", self._hide)
        # Первый поиск — на первом же шаге главного цикла, ещё до отрисовки окна. Не здесь: пока цикл
        # не запущен, событие от потока значка ждёт его лишь секунду, а поиск бывает и дольше.
        self._detect_job = root.after(0, self._detect)

    def px(self, n):
        return int(round(n * self.k))

    # ---- оформление
    def _fonts(self):
        text = pick_font("Segoe UI Variable Text", "Segoe UI")
        semi = pick_font("Segoe UI Variable Text Semibold", "Segoe UI Semibold")
        disp = pick_font("Segoe UI Variable Display Semib", "Segoe UI Semibold")
        self.f_title = (disp, 18)
        self.f_body = (text, 10)
        self.f_head = (semi, 10)
        self.f_small = (text, 9)
        self.f_mode = (text, 10)
        self.f_mode_on = (semi, 10)

    def _label(self, parent, text="", fg=FG, font=None, **kw):
        return tk.Label(parent, text=text, bg=BG, fg=fg, font=font or self.f_body, bd=0, **kw)

    def _build(self):
        px = self.px
        W = px(560)
        outer = tk.Frame(self.root, bg=BG, padx=px(28), pady=px(22))
        outer.grid(sticky="nsew")
        outer.columnconfigure(0, weight=1)

        # --- заголовок и состояние клавиатуры
        head = tk.Frame(outer, bg=BG)
        head.grid(row=0, column=0, sticky="ew")
        head.columnconfigure(1, weight=1)
        self._label(head, "AK820", font=self.f_title).grid(row=0, column=0, sticky="w")
        line = tk.Frame(head, bg=BG)
        line.grid(row=0, column=1, sticky="e")
        self.dot = self._label(line, "●", fg=MUTED, font=self.f_small)
        self.dot.grid(row=0, column=0, padx=(0, px(6)))
        self.status = self._label(line, "Looking for the keyboard…", fg=MUTED, font=self.f_small)
        self.status.grid(row=0, column=1)
        self.note = self._label(outer, " ", fg=WARN, font=self.f_small, wraplength=W, justify="left")
        self.note.grid(row=1, column=0, sticky="w")

        # --- выкл/вкл
        pw = tk.Frame(outer, bg=BG)
        pw.grid(row=2, column=0, sticky="ew", pady=(px(6), 0))
        pw.columnconfigure(1, weight=1)
        self.sw_w, self.sw_h = px(46), px(26)
        self.sw_imgs = {}
        self.sw = tk.Canvas(pw, width=self.sw_w, height=self.sw_h, bg=BG, highlightthickness=0, cursor="hand2")
        self.sw_item = self.sw.create_image(0, 0, anchor="nw")
        self.sw.grid(row=0, column=0, padx=(0, px(12)))
        self.sw.bind("<Button-1>", lambda e: self.toggle())
        self.power_label = self._label(pw, font=self.f_head, cursor="hand2")
        self.power_label.grid(row=0, column=1, sticky="w")
        self.power_label.bind("<Button-1>", lambda e: self.toggle())
        link = self._label(pw, "Keyboard shortcuts", fg=MUTED, font=self.f_small, cursor="hand2")
        link.grid(row=0, column=2, sticky="e")
        link.bind("<Button-1>", lambda e: self.show_shortcuts())
        link.bind("<ButtonRelease-1>", lambda e: "break")  # иначе bind_all вернёт фокус сюда, из справки
        link.bind("<Enter>", lambda e: link.configure(fg=FG))
        link.bind("<Leave>", lambda e: link.configure(fg=MUTED))

        # --- яркость и скорость
        sl = tk.Frame(outer, bg=BG)
        sl.grid(row=3, column=0, sticky="ew", pady=(px(18), px(8)))
        gap = px(40)
        sl.columnconfigure(0, weight=1, uniform="sl")
        sl.columnconfigure(1, weight=1, uniform="sl")
        width = (W - gap) // 2
        self.bright_val, self.bright = self._slider_row(sl, 0, "Brightness", "brightness", BRIGHT_LEVELS,
                                                        self._on_bright, width, (0, gap // 2))
        self.speed_val, self.speed = self._slider_row(sl, 1, "Speed", "speed", LEVELS,
                                                      self._on_speed, width, (gap // 2, 0))
        self.speed_hint = self._label(sl, " ", fg=MUTED, font=self.f_small)
        self.speed_hint.grid(row=2, column=1, sticky="w", padx=(gap // 2, 0), pady=(px(2), 0))

        # --- режим
        self._label(outer, "Mode", font=self.f_head).grid(row=4, column=0, sticky="w", pady=(px(10), px(4)))
        grid = tk.Frame(outer, bg=BG)
        grid.grid(row=5, column=0, sticky="ew")
        self.mode_labels = {}
        cols = 5
        for i, (mid, name, _) in enumerate(MODES):
            lb = self._label(grid, name, fg=MUTED, font=self.f_mode, anchor="w", cursor="hand2",
                             padx=0, pady=px(4))
            lb.grid(row=i // cols, column=i % cols, sticky="ew")
            lb.bind("<Button-1>", lambda e, m=mid: self._pick_mode(m))
            lb.bind("<Enter>", lambda e, m=mid: self._hover_mode(m, True))
            lb.bind("<Leave>", lambda e, m=mid: self._hover_mode(m, False))
            self.mode_labels[mid] = lb
        for c in range(cols):
            grid.columnconfigure(c, weight=1, uniform="mode")

    def _slider_row(self, parent, col, title, key, hi, command, width, padx):
        px = self.px
        fr = tk.Frame(parent, bg=BG)
        fr.grid(row=0, column=col, sticky="ew", padx=padx)
        fr.columnconfigure(0, weight=1)
        self._label(fr, title).grid(row=0, column=0, sticky="w")
        val = self._label(fr, fg=MUTED, font=self.f_small)
        val.grid(row=0, column=1, sticky="e")
        s = Slider(parent, 1, hi, self.s[key], command, width, self.k)
        s.grid(row=1, column=col, sticky="ew", padx=padx, pady=(px(6), 0))
        return val, s

    def _pick_mode(self, mode):
        self.s["mode"] = mode
        self.s["power"] = True  # выбор режима заодно включает подсветку
        self._changed()

    def _hover_mode(self, mode, inside):
        if mode != self.s["mode"]:  # цвет выбранного режима наведение не трогает
            self.mode_labels[mode].configure(fg=FG if inside else MUTED)

    # ---- состояние
    def _refresh(self):
        s = self.s
        on = s["power"]
        self.bright.sync(s["brightness"], ICE_HEX if on else FAINT)
        self.speed.sync(s["speed"], ICE_HEX if on and USES_SPEED[s["mode"]] else FAINT)
        self.bright_val.configure(text=f"{s['brightness']} of {BRIGHT_LEVELS}")
        self.speed_val.configure(text=f"{s['speed']} of {LEVELS}")
        self.speed_hint.configure(text=" " if USES_SPEED[s["mode"]] else "This mode has no speed setting")
        for mid, lb in self.mode_labels.items():
            sel = mid == s["mode"]
            lb.configure(fg=(ICE_HEX if on else FG) if sel else MUTED, font=self.f_mode_on if sel else self.f_mode)
        self._draw_switch()
        self.power_label.configure(text="Backlight on" if on else "Backlight off")
        title = f"{APP} — {MODE_NAMES[s['mode']] if on else 'off'}"
        self.root.title(title)
        self.tray.update(title, on)  # подсказка значка в трее та же, что заголовок окна

    def _draw_switch(self):
        on, w, h = self.s["power"], self.sw_w, self.sw_h
        img = self.sw_imgs.get(on)
        if img is None:
            pad = self.px(3)
            kx = w - h / 2 if on else h / 2
            kr = h / 2 - pad
            img = self.sw_imgs[on] = aa_image(w, h, BG, [(0, 0, w, h, h / 2, ICE_HEX if on else OFF_PILL),
                                                        (kx - kr, h / 2 - kr, kx + kr, h / 2 + kr, kr, "#ffffff")])
        self.sw.itemconfigure(self.sw_item, image=img)

    def _changed(self, send=True):
        self._refresh()
        if send:
            self._pending = True
            self._send_soon()
        if self._save_job:
            self.root.after_cancel(self._save_job)
        self._save_job = self.root.after(500, self._save)

    def _save(self):
        self._save_job = None
        try:
            save_settings(self.s)
        except OSError:
            pass

    def toggle(self):
        self.s["power"] = not self.s["power"]
        self._changed()
        self._trim_soon()  # из меню значка, пока окно спрятано: перерисовка и отправка снова подгрузили страницы

    def _on_bright(self, v):
        if v != self.s["brightness"]:
            self.s["brightness"] = v
            self._changed(send=self.s["power"])

    def _on_speed(self, v):
        if v != self.s["speed"]:
            self.s["speed"] = v
            self._changed(send=self.s["power"])

    # ---- отправка на клавиатуру
    def _send_soon(self):
        if self._send_job is None:
            self._send_job = self.root.after_idle(self._flush)

    def _flush(self):
        """Отправляет накопленные изменения не чаще раза в 80 мс, как и официальный драйвер.

        Без клавиатуры изменение остаётся в _pending и уйдёт, когда _detect её найдёт."""
        self._send_job = None
        if self.dev.path and self._pending:
            self._pending = False
            self._report(self.dev.apply(self.s))
            # изменения за следующие 80 мс (пока тянут ползунок) уйдут одной командой;
            # если их не будет, таймер больше не заводится
            self._send_job = self.root.after(80, self._flush)

    def _report(self, ok):
        if self.send_error == (not ok):
            return
        self.send_error = not ok
        self.note.configure(text="Couldn't send the command to the keyboard. Unplug it and plug it back in." if not ok
                            else " ")

    # ---- справка по сочетаниям Fn
    def show_shortcuts(self):
        """Окно со списком сочетаний Fn. Оно одно: повторный щелчок по ссылке только поднимает его."""
        if self.shortcuts_win is not None:
            self.shortcuts_win.lift()
            self.shortcuts_win.focus_set()
            return
        px = self.px
        win = self.shortcuts_win = tk.Toplevel(self.root, bg=BG, padx=px(24), pady=px(20))
        win.withdraw()  # показываем, когда известен размер: сразу по центру главного окна
        win.title("Keyboard shortcuts")
        win.resizable(False, False)
        win.transient(self.root)
        for i, (keys, what) in enumerate(SHORTCUTS):
            self._label(win, keys, font=self.f_head).grid(row=i, column=0, sticky="w", padx=(0, px(28)),
                                                         pady=px(3))
            self._label(win, what).grid(row=i, column=1, sticky="w", pady=px(3))
        win.update_idletasks()  # ширина таблицы: по ней переносится примечание
        note = self._label(win, SHORTCUTS_NOTE, fg=MUTED, font=self.f_small, justify="left",
                           wraplength=win.winfo_reqwidth() - 2 * px(24))
        note.grid(row=len(SHORTCUTS), column=0, columnspan=2, sticky="w", pady=(px(14), 0))
        win.bind("<Escape>", lambda e: self._close_shortcuts())
        win.bind("<ButtonRelease-1>", lambda e: "break")  # фокус остаётся здесь, иначе Esc не сработает
        win.protocol("WM_DELETE_WINDOW", self._close_shortcuts)
        win.update_idletasks()
        r = self.root  # рамки у окон одинаковые, поэтому по центру ставим клиентские области
        x = r.winfo_x() + (r.winfo_width() - win.winfo_reqwidth()) // 2
        y = r.winfo_y() + (r.winfo_height() - win.winfo_reqheight()) // 2
        win.geometry(f"+{x}+{y}")
        win.deiconify()
        win.focus_set()

    def _close_shortcuts(self):
        if self.shortcuts_win is not None:
            self.shortcuts_win.destroy()
            self.shortcuts_win = None

    # ---- события
    def show(self):
        """Показать окно: щелчок по значку, пункт меню или повторный запуск программы.

        Разворачивает сам Tk. Внешний ShowWindow(SW_RESTORE) Tk не замечает: если окно было
        свёрнуто дольше пары секунд, оно разворачивается размером 0×0.
        """
        if self._trim_job:  # окно снова на экране: обрезку отменяем
            self.root.after_cancel(self._trim_job)
            self._trim_job = None
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def _hide(self):
        """Крестик прячет окно в трей. Если значка нет (трей недоступен), окно только сворачивается,
        чтобы до него всегда можно было добраться."""
        self._close_shortcuts()
        if self.tray.shown:
            self.root.withdraw()
        else:
            self.root.iconify()  # при сворачивании Windows рабочий набор сама не обрезает (проверено на Windows 11)
        self._trim_soon()

    def _trim_soon(self):
        """Обрезать рабочий набор через TRIM_MS, если окно спрятано; иначе ничего не делает.
        Новый вызов переносит срок, поэтому пачка событий даёт одну обрезку."""
        if self._trim_job:
            self.root.after_cancel(self._trim_job)
            self._trim_job = None
        if self.root.state() in HIDDEN:
            self._trim_job = self.root.after(TRIM_MS, self._trim)

    def _trim(self):
        """Убрать из рабочего набора всё, что можно: при нехватке памяти Windows сможет сразу отдать страницы другим.
        Это только обрезка рабочего набора: страницы возвращаются по первому обращению, выделенная память
        (commit) не меняется. Результат не проверяем: без обрезки программа работает так же."""
        self._trim_job = None
        if self.root.state() in HIDDEN:  # свёрнутое окно могли развернуть с панели задач, мимо show()
            minus_one = ctypes.c_size_t(-1)  # (SIZE_T)-1
            self.k32.SetProcessWorkingSetSize(self.k32.GetCurrentProcess(), minus_one, minus_one)

    def _device_changed(self):
        """Windows сообщила, что HID-устройство подключили или отключили. У клавиатуры несколько
        интерфейсов, и события идут пачкой: ищем один раз, когда пачка закончится."""
        self._retries = list(RETRY_MS)
        self._detect_later(DEBOUNCE_MS)

    def _detect_later(self, ms):
        if self._detect_job:
            self.root.after_cancel(self._detect_job)  # новый срок заменяет прежний
        self._detect_job = self.root.after(ms, self._detect)

    def _detect(self):
        self._detect_job = None
        # Подписку проверяем до поиска: всё, что случилось раньше неё, этот поиск и увидит.
        watching = self.tray.watching
        try:
            found = self.dev.detect()
        except OSError:
            found = False
        if found:
            fw = f", firmware {self.dev.firmware}" if self.dev.firmware else ""
            self.dot.configure(fg=OK)
            self.status.configure(text=f"Connected{fw}")
            # Само подключение ничего не отправляет: клавиатура помнит настройки сама, и их могли
            # поменять кнопками Fn. Досылается только то, что не дошло: изменение, сделанное без
            # клавиатуры, или команда, которую не удалось отправить.
            if self._pending or self.send_error:
                self._pending = True
                self._send_soon()
        else:
            self.dot.configure(fg=MUTED)
            self.status.configure(text="Keyboard not found. Check the cable")
        if self._retries and not (found and self.dev.firmware):
            # сразу после подключения интерфейс может ещё не открываться или не отвечать
            self._detect_later(self._retries.pop(0))
        else:
            self._retries = []
            if not watching:
                self._detect_later(POLL_MS)  # уведомлений об устройствах нет: опрос, как раньше
        if self._detect_job is None:
            # Поиск закончен (повторов и опроса нет). Если окно спрятано, страницы, которые он подгрузил,
            # снова отдаём. После каждого опроса не обрезаем: страницы всё равно вернутся через 3 с.
            self._trim_soon()

    def _quit(self):
        for job in (self._save_job, self._send_job, self._detect_job, self._trim_job):
            if job:
                self.root.after_cancel(job)
        self._save()
        if self._pending and self.dev.path:
            self.dev.apply(self.s)
        self.tray.close()
        self.root.destroy()


def main():
    if not acquire_single_instance():
        # вторая копия спорила бы с первой за подсветку — просто показываем уже открытое окно
        activate_running_copy()
        return
    try:
        _api("shcore", {"SetProcessDpiAwareness": (ctypes.c_long, ctypes.c_int)}).SetProcessDpiAwareness(1)
    except (AttributeError, OSError):  # нет shcore.dll или функции: работаем без учёта DPI
        pass
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
