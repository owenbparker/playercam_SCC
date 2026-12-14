"""The Rocket League account signed in on this PC, so a player doesn't have
to type their in-game name.

Only things Windows and the launchers already show are read; the game itself
is never touched (no reading its memory, nothing injected), so nothing here
can trip Easy Anti-Cheat:

  Epic   The Epic Games Launcher starts RocketLeague.exe with the account on
         its command line (-epicusername="Name" -epicuserid=<id>), the same
         command line Task Manager's "Command line" column shows. The game's
         own log (Documents\\My Games\\Rocket League\\TAGame\\Logs\\Launch.log)
         is the fallback.
  Steam  Steam keeps the signed-in account in the registry (ActiveUser, and
         RunningAppID = 252950 while Rocket League runs) and its name in
         <Steam>\\config\\loginusers.vdf (PersonaName).

The answer carries the account as the Stats API writes it ("Epic|<id>|0",
"Steam|<steamid64>|0"), so the HUD can match the cam to the player even if
their display name changed or has odd letters. Nothing else from the command
line (it also holds a one-time sign-in code) is kept, logged or sent.
"""

import os
import re
import sys

RL_EXE = "rocketleague.exe"
RL_STEAM_APP = 252950
STEAM_ID64_BASE = 76561197960265728


# --- pure parsing (tested on any OS) ------------------------------------------

def _arg(text, key):
    """The value of -key=value, -key="value with spaces" or "-key=value with
    spaces" in a command line."""
    for pat in (r'"-' + key + r'=([^"]*)"', r'(?:^|\s)-' + key + r'="([^"]*)"', r'(?:^|\s)-' + key + r'=([^\s"]+)'):
        m = re.search(pat, text or "", re.I)
        if m:
            return m.group(1).strip()
    return ""


def epic_from_args(text):
    """{"name", "account"} from an Epic-started game's command line, or None."""
    name = _arg(text, "epicusername")
    uid = _arg(text, "epicuserid")
    if not re.fullmatch(r"[0-9a-fA-F]{16,64}", uid or ""):
        uid = ""
    if not name and not uid:
        return None
    return {"platform": "Epic", "name": name[:32], "account": f"Epic|{uid.lower()}|0" if uid else ""}


def parse_vdf(text):
    """Valve's KeyValues text (loginusers.vdf) -> nested dicts."""
    tokens = re.findall(r'"((?:[^"\\]|\\.)*)"|([{}])', text or "")
    root, stack, key = {}, [], None
    cur = root
    for s, brace in tokens:
        if brace == "{":
            new = {}
            if key is not None:
                cur[key] = new
            stack.append(cur)
            cur, key = new, None
        elif brace == "}":
            cur, key = (stack.pop() if stack else root), None
        else:
            s = s.replace('\\"', '"').replace("\\\\", "\\")
            if key is None:
                key = s
            else:
                cur[key] = s
                key = None
    return root


def steam_from_loginusers(text, active=None):
    """{"name", "account"} for the Steam account signed in (active: its
    SteamID64, or 32-bit account id), else the most recent one; or None."""
    users = parse_vdf(text).get("users") or {}
    users = {k: v for k, v in users.items() if isinstance(v, dict) and k.isdigit()}
    if active:
        active = int(active)
        if active < STEAM_ID64_BASE:
            active += STEAM_ID64_BASE
        pick = users.get(str(active))
        if pick is None:   # (signed in to an account this file doesn't list yet)
            return {"platform": "Steam", "name": "", "account": f"Steam|{active}|0"}
        sid = str(active)
    else:
        recent = [k for k, v in users.items() if str(v.get("MostRecent") or v.get("mostrecent")) == "1"]
        if not recent:
            return None
        sid, pick = recent[0], users[recent[0]]
    name = (pick.get("PersonaName") or pick.get("personaname") or "").strip()
    return {"platform": "Steam", "name": name[:32], "account": f"Steam|{sid}|0"}


# --- this PC (Windows) --------------------------------------------------------

def _processes():
    """[(pid, exe name)] of the running processes (names only: no process is opened)."""
    import ctypes
    from ctypes import wintypes

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)   # TH32CS_SNAPPROCESS
    if not snap or snap == wintypes.HANDLE(-1).value:
        return []
    out = []
    try:
        e = PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(e)
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            out.append((e.th32ProcessID, e.szExeFile))
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    return out


def _process_info(pid):
    """(exe path, command line) of a process, asking only for the limited
    query right Task Manager uses (no access to the game's memory)."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ntdll = ctypes.WinDLL("ntdll")
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                               ctypes.POINTER(wintypes.DWORD)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    ntdll.NtQueryInformationProcess.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG,
                                                ctypes.POINTER(wintypes.ULONG)]
    h = k32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return "", ""
    path = cmd = ""
    try:
        buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            path = buf.value

        class UNICODE_STRING(ctypes.Structure):
            _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", ctypes.c_void_p)]
        need = wintypes.ULONG(0)
        ntdll.NtQueryInformationProcess(h, 60, None, 0, ctypes.byref(need))   # ProcessCommandLineInformation
        if 0 < need.value < 1 << 20:
            raw = ctypes.create_string_buffer(need.value)
            if ntdll.NtQueryInformationProcess(h, 60, raw, need.value, ctypes.byref(need)) == 0:
                us = UNICODE_STRING.from_buffer(raw)
                if us.Buffer and us.Length:
                    cmd = ctypes.wstring_at(us.Buffer, us.Length // 2)
    except Exception:
        pass
    finally:
        k32.CloseHandle(h)
    return path, cmd


def _reg(path, name):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def _documents():
    """The Documents folders (it may be moved, to OneDrive say)."""
    out = []
    p = _reg(r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders", "Personal")
    if p:
        out.append(os.path.expandvars(p))
    home = os.path.expanduser("~")
    out += [os.path.join(home, "Documents"), os.path.join(home, "OneDrive", "Documents")]
    return list(dict.fromkeys(out))


def _launch_log_epic():
    for docs in _documents():
        path = os.path.join(docs, "My Games", "Rocket League", "TAGame", "Logs", "Launch.log")
        try:
            with open(path, "rb") as f:
                head = f.read(256 * 1024)
        except OSError:
            continue
        found = epic_from_args(head.decode("utf-8", "replace"))
        if found:
            return found
    return None


def _steam_account():
    steam = _reg(r"Software\Valve\Steam", "SteamPath")
    active = _reg(r"Software\Valve\Steam\ActiveProcess", "ActiveUser") or None
    if not steam:
        return {"platform": "Steam", "name": "", "account": f"Steam|{int(active) + STEAM_ID64_BASE}|0"} if active else None
    try:
        with open(os.path.join(steam, "config", "loginusers.vdf"), encoding="utf-8", errors="replace") as f:
            return steam_from_loginusers(f.read(), active)
    except OSError:
        return {"platform": "Steam", "name": "", "account": f"Steam|{int(active) + STEAM_ID64_BASE}|0"} if active else None


def rl_account():
    """{"found": True, "platform", "name", "account"} for the account playing
    Rocket League on this PC, or {"found": False, "running": bool, "why"}."""
    if sys.platform != "win32":
        return {"found": False, "running": False, "why": "Only on Windows."}
    try:
        pids = [pid for pid, exe in _processes() if exe.lower() == RL_EXE]
    except Exception:
        pids = []
    steam_running = str(_reg(r"Software\Valve\Steam", "RunningAppID") or "") == str(RL_STEAM_APP)
    if not pids and not steam_running:
        return {"found": False, "running": False, "why": "Open Rocket League and your name fills in by itself."}
    path, cmd = _process_info(pids[0]) if pids else ("", "")
    on_steam = steam_running or "steamapps" in path.lower()
    if on_steam:
        found = _steam_account()
    else:
        found = epic_from_args(cmd) or _launch_log_epic()
    if found and found.get("name"):
        return {"found": True, **found}
    return {"found": False, "running": True, "account": (found or {}).get("account", ""),
            "why": "Rocket League is open but your name couldn't be read: type it instead."}


def local_names():
    """The player's own names this PC knows (now: the Steam account signed
    in), for picking theirs out of the names a HUD lists (Call of Duty)."""
    if sys.platform != "win32":
        return []
    try:
        steam = _steam_account()
    except Exception:
        return []
    return [steam["name"]] if steam and steam.get("name") else []
