"""Association facultative du compte Windows avec les scripts Python."""
import ctypes
import winreg


def register(program):
    base = r"Software\Classes"
    command = f'"{program}" -- "%1"'
    def put(path, name, value, kind=winreg.REG_SZ):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base + "\\" + path) as key:
            winreg.SetValueEx(key, name, 0, kind, value)
    put("TECd.Python", "", "Script Python (TECd)")
    put(r"TECd.Python\shell\open\command", "", command)
    put(r"Applications\TECd.exe", "FriendlyAppName", "TECd")
    put(r"Applications\TECd.exe\shell\open\command", "", command)
    put(r"Applications\TECd.exe\SupportedTypes", ".py", "")
    put(r".py\OpenWithProgids", "TECd.Python", b"", winreg.REG_NONE)
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)

