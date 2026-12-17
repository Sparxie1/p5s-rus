"""Read-only discovery for Persona 5 Strikers (Steam AppID 1382330)."""
from pathlib import Path
import os
import re

APP_ID = '1382330'
BUILD = '20427252'
MANIFEST = 'appmanifest_' + APP_ID + '.acf'


def _pairs(path):
    if not path.is_file() or path.stat().st_size > 2_000_000:
        return []
    data = path.read_text(encoding='utf-8-sig', errors='strict')
    # Steam's quoted key/value lines. Keep drive letters and non-ASCII folder names intact.
    return [(k.lower(), v.replace('\\\\','\\')) for k,v in re.findall(
        r'^\s*"([^"\r\n]+)"\s*"((?:\\.|[^"\\\r\n])*)"\s*$', data, re.M)]


def library_roots():
    roots = []
    if os.name == 'nt':
        import winreg
        for hive, branch, key in [(winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam', 'SteamPath'),
                                  (winreg.HKEY_LOCAL_MACHINE, r'Software\WOW6432Node\Valve\Steam', 'InstallPath'),
                                  (winreg.HKEY_LOCAL_MACHINE, r'Software\Valve\Steam', 'InstallPath')]:
            try:
                with winreg.OpenKey(hive, branch) as h:
                    roots.append(Path(winreg.QueryValueEx(h, key)[0]))
            except OSError:
                pass
        for e in ('ProgramFiles(x86)', 'ProgramFiles'):
            if e in os.environ:
                roots.append(Path(os.environ[e]) / 'Steam')
    return roots


def discover(roots=None):
    roots = list(library_roots() if roots is None else roots)
    libraries = roots[:]
    for r in roots:
        try:
            for k, v in _pairs(r/'steamapps'/'libraryfolders.vdf'):
                if (k == 'path' or k.isdigit()) and Path(v).is_absolute():
                    libraries.append(Path(v))
        except (ValueError, OSError):
            continue
    found = []
    for r in dict.fromkeys(libraries):
        try:
            data = dict(_pairs(r/'steamapps'/MANIFEST))
            name = data.get('installdir', '')
            if data.get('appid') != APP_ID or not name or Path(name).name != name or name in ('.','..'):
                continue
            game = (r/'steamapps'/'common'/name).resolve()
            if (game/'game.exe').is_file() and game not in found:
                found.append(game)
        except (ValueError, OSError):
            continue
    return found


def confirm_build(game):
    # Fail closed instead of guessing the build, including when a manually copied game has no manifest.
    data = dict(_pairs(game.parent.parent / MANIFEST))
    if not data or data.get('appid') != APP_ID or data.get('installdir', '').casefold() != game.name.casefold():
        raise ValueError('Не нашёл Steam-манифест этого экземпляра игры. Открой Steam → Persona 5 Strikers → Управление → Просмотреть локальные файлы и выбери именно эту папку.')
    if data.get('buildid') != BUILD:
        raise ValueError('Поддерживается Steam Build ID ' + BUILD + '. Твоя сборка: ' + (data.get('buildid') or 'не определена') + '. Установка остановлена; не меняй ID вручную.')
