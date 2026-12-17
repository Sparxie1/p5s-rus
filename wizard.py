"""P5S-RU: offline-capable console wizard. Agent-created patch; no telemetry."""
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # trusted files in the release directory; also works in Python -I / embedded
import argparse
import contextlib
import csv
import errno
import hashlib
import os
import shutil
import subprocess
import tempfile
import zipfile

try:
    from p5s_steam import BUILD, discover, confirm_build
except ImportError:
    print('[ФАЙЛ] Не хватает файлов мастера. Нажми правой кнопкой на ZIP установщика → Извлечь всё, затем открой INSTALL.cmd в распакованной папке. Не используй Source code.', file=sys.stderr)
    raise SystemExit(2)

VERSION = '0.1.1-beta'
PATCH = 'p5s-text-changes.zip'
TEXT_SHA = 'e8289e2844aa137655f0ecbdaad2758adeb9b90c6dcf9ca3c7a81b626b80c5ac'
CLEAN = ('clean_bin', 'clean_idx')
LOADERS = {'loader_dll':'dinput8.dll', 'loader_asi':'update/HexPatcher.asi', 'loader_ini':'update/HexPatcher.ini'}
OVERLAY = ('update/data/pd_ww/LINKDATA.BIN', 'update/data/pd_ww/LINKDATA.IDX', 'update/data/motor_rsc/RRPreview.rdb', 'update/data/motor_rsc/data/0x49071c1a.file')
URL = 'https://github.com/Sparxie1/p5s-rus/releases/tag/v0.1.1-beta'

class WizardError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code

class Cancel(Exception): pass


def say(message):
    print(message, flush=True)


def ask(question):
    value = input(question + ' ').strip()
    if value.casefold() in ('q','выход','отмена'):
        raise Cancel
    return value


def agree(question):
    return ask(question + ' [д/Н]:').casefold() in ('д','да','y','yes')


def menu(question, choices):
    say('\n' + question)
    for i, (_, label) in enumerate(choices, 1): say(f'  {i}. {label}')
    while True:
        a = ask('Номер (q — выход):')
        if a.isascii() and a.isdigit() and len(a) < 3 and 1 <= int(a) <= len(choices):
            return choices[int(a)-1][0]
        say('Введи номер из списка или q для выхода.')


def app_cache():
    base = os.environ.get('LOCALAPPDATA') if os.name == 'nt' else None
    return (Path(base) if base else Path.home()/'.cache')/'P5S-RU'/'inputs-v1'


def check_package():
    path = HERE/PATCH
    if not path.is_file() or path.stat().st_size != 695351 or hashlib.sha256(path.read_bytes()).hexdigest() != TEXT_SHA:
        raise WizardError('ПАКЕТ', f'Не найден или повреждён {PATCH}. Скачай ZIP установщика из релиза (не Source code) и полностью распакуй в новую папку.\n{URL}')
    from p5s_portable_font import check_recipe
    check_recipe()


def game_path(given=None):
    if given is not None: candidate = given
    else:
        games = discover()
        if games:
            candidate = menu('Где установлена игра?', [(p, str(p)) for p in games]+[(None, 'Выбрать другую папку')])
        else:
            say('Автоматически игру не нашёл. В Steam: Persona 5 Strikers → Управление → Просмотреть локальные файлы.')
            candidate = None
        if candidate is None:
            val = ask('Вставь путь к папке с game.exe (можно в кавычках):').strip('"')
            if not val: raise Cancel
            candidate = Path(val)
    game = Path(candidate).expanduser().resolve()
    if not (game/'game.exe').is_file():
        raise WizardError('ПАПКА','В этой папке нет game.exe. Выбери папку установленной игры, не update, не архив и не папку самого мастера.')
    return game


def stopped():
    if os.name != 'nt': return
    # The executable name is generic. Use an absolute OS-provided path, never run programs out of cwd.
    import ctypes
    sysdir = ctypes.create_unicode_buffer(32768)
    n = ctypes.windll.kernel32.GetSystemDirectoryW(sysdir, len(sysdir))
    try:
        if not 0 < n < len(sysdir): raise OSError
        result = subprocess.run([str(Path(sysdir.value)/'tasklist.exe'), '/NH','/FO','CSV','/FI','IMAGENAME eq game.exe'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15, check=True)
    except (OSError, subprocess.SubprocessError) as err:
        raise WizardError('ПРОЦЕСС','Не удалось проверить запущенные процессы. Закрой игру и перезапусти мастер; если ошибка повторяется, проверь доступность системной утилиты tasklist.') from err
    if any(row and row[0].strip().casefold() == 'game.exe' for row in csv.reader(result.stdout.decode('latin-1').splitlines())):
        raise WizardError('ИГРА-ОТКРЫТА','Запущен процесс game.exe. Закрой Persona 5 Strikers (или другую игру с таким именем) и повтори. Мастер сам процессы не завершает.')


def room(path, mib):
    p = Path(path).resolve()
    while not p.is_dir() and p.parent != p: p = p.parent
    if shutil.disk_usage(p).free < mib * 1024**2:
        raise WizardError('МЕСТО', f'Мало свободного места на томе {p.anchor}: нужно минимум {mib} МиБ. Освободи место и запусти мастер снова.')


def local_file(key, folders):
    from p5s_inputs import SPECS, validate
    for folder in folders:
        candidates = [folder / SPECS[key].filename]
        if key in LOADERS: candidates.append(folder / LOADERS[key])
        if key in CLEAN: candidates.extend([folder/'clean'/SPECS[key].filename, folder/'Main'/'PC'/'LINKDATA'/SPECS[key].filename])
        if key in LOADERS: candidates.append(folder/'Output'/'PC'/LOADERS[key])
        for p in candidates:
            # Native Windows is case-insensitive; a Linux/CI folder may have original .bin spelling.
            if key == 'clean_bin' and not p.is_file(): p = p.with_suffix('.bin')
            if validate(key,p): return p
    return None


def collect(keys, folders, game, cache, offline, title, about):
    from p5s_inputs import SPECS, validate, cache_fetch
    resolved = {}
    for k in keys:
        if k in LOADERS:
            installed = game/LOADERS[k]
            if os.path.lexists(installed):
                if not validate(k, installed):
                    raise WizardError('КОНФЛИКТ', 'Уже есть отличающийся '+LOADERS[k]+'. Это может быть другой загрузчик или мод. Не удаляй его наугад: сохрани копию и отключи конфликтующий мод по его инструкции. Установка остановлена.')
                resolved[k] = installed
                continue
        p = local_file(k, folders)
        if p: resolved[k] = p
    while len(resolved) != len(keys):
        missing = [k for k in keys if k not in resolved]
        say('\n'+title+'\n'+about+'\nНе хватает проверенных файлов: '+', '.join(SPECS[k].filename for k in missing)+'.')
        options = ([] if offline else [('download','Скачать с указанного источника и сверить SHA-256')])+[('local','Указать папку со своими файлами'),('cancel','Отменить')]
        for k in missing:
            say('  '+SPECS[k].filename+'  '+SPECS[k].url)
        what = menu('Как их получить?',options)
        if what == 'cancel': raise Cancel
        if what == 'download':
            room(cache,80)
            for k in missing:
                say('Загружаю и сверяю '+SPECS[k].filename+'…')
                resolved[k] = cache_fetch(k,cache)
        else:
            folder = ask('Путь к папке (q — отмена):').strip('"')
            if not folder: raise Cancel
            for k in missing:
                p = local_file(k,[Path(folder)])
                if p: resolved[k] = p
            if len(resolved) != len(keys): say('Папка не содержит всех подходящих версий. Файлы с другими хешами не используются.')
    return resolved


def install(game,args):
    from p5s_inputs import SPECS, validate
    from p5s_transaction import plan, apply, has_state, verify
    from build_p5s import assemble
    check_package()
    try: confirm_build(game)
    except (ValueError,OSError) as exc: raise WizardError('СБОРКА',str(exc)) from exc
    if not (game/'data'/'motor_rsc'/'RRPreview.rdb').is_file():
        raise WizardError('РЕСУРС','В игре нет исходного data/motor_rsc/RRPreview.rdb. В Steam проверь целостность файлов и выбери верную папку.')
    stopped()
    if has_state(game) and all(v == 'ok' for v in verify(game).values()):
        say('Этот комплект уже установлен и прошёл проверку. Ничего менять не нужно. Язык текста игры: English.'); return
    room(game,180); room(tempfile.gettempdir(),240)
    cache = app_cache()
    folders = ([Path(args.inputs)] if args.inputs else [])+[HERE/'inputs',cache]
    say('\nНужны два набора файлов. Сначала мастер ищет проверенные локальные копии. Без твоего выбора он ничего не скачивает и не меняет в папке игры.')
    if args.offline: say('Включён автономный режим: сеть отключена для этой операции.')
    clean = collect(CLEAN,folders,game,cache,args.offline,'1/3 · Базовые таблицы для сборки','Это совместимая ПК-пара из инструментария Ahtheerr, около 58 МиБ. В релизе перевода её нет. Штатный LINKDATA.BIN Steam не заменяется.')
    loaders = collect(tuple(LOADERS),folders,game,cache,args.offline,'2/3 · Загрузчик модов','Источник: сторонний проект Ahtheerr/P5S-Translation-Tool. Это DLL, ASI и конфигурация: в следующем запуске Steam их загрузит игра. Проверка хеша подтверждает версию, не безопасность стороннего кода. Мастер их не запускает. Можно отказаться.')
    with tempfile.TemporaryDirectory(prefix='p5s-ru-stage-') as tmp:
        temp = Path(tmp); clean_dir = temp/'clean'; clean_dir.mkdir()
        for k,p in clean.items(): shutil.copyfile(p, clean_dir/SPECS[k].filename)
        out = temp/'build'
        say('\n3/3 · Собираю перевод и шрифт из проверенных ресурсов. Это может занять несколько минут; игру пока не запускай.')
        with contextlib.redirect_stdout(sys.stderr):
            assemble(game,clean_dir,HERE/PATCH,None,out,portable_font=True)
        files = {r:out/r for r in OVERLAY}
        for k, rel in LOADERS.items():
            frozen = temp/SPECS[k].filename
            shutil.copyfile(loaders[k], frozen)
            if not validate(k, frozen):
                raise WizardError('ИСТОЧНИК', SPECS[k].filename+' изменился при подготовке. Не устанавливаю.')
            files[rel] = frozen
        state = plan(game,files)
        say('\nГотово к установке: '+str(game))
        for rel,status in state.items(): say('  '+{'create':'+ добавить', 'reuse':'= сохранить существующий','owned':'= уже установлен'}.get(status,status)+'  '+rel)
        say('Сохранения и штатные ресурсы не меняются. Загрузчик стороннего проекта Ahtheerr/P5S-Translation-Tool: игра при следующем запуске загрузит dinput8.dll и HexPatcher.asi. Мастер их не запускает. Отменить установку позже можно в этом же мастере.')
        if not agree('Установить указанные файлы?'): raise Cancel
        stopped(); apply(game,files)
    if not all(v=='ok' for v in verify(game).values()):
        raise WizardError('ПРОВЕРКА','Проверка после установки обнаружила изменения. Не запускай игру: запусти мастер снова и выбери «Проверить».')
    say('\nГотово. Запускай Persona 5 Strikers через Steam и оставь язык текста English. Для быстрой проверки открой обучение: текст должен читаться по-русски.')


def main(argv=None):
    parser=argparse.ArgumentParser(description='Мастер русского перевода Persona 5 Strikers для Windows / Steam.')
    parser.add_argument('--game',type=Path,help='папка Steam-игры с game.exe')
    parser.add_argument('--inputs',type=Path,help='папка с локальными входными файлами')
    parser.add_argument('--offline',action='store_true',help='никогда не использовать сеть для файлов мода')
    parser.add_argument('--check-package',action='store_true',help='проверить данные этого релиза без игры')
    parser.add_argument('--action',choices=['install','verify','uninstall','recover'])
    a=parser.parse_args(argv)
    try:
        say(f'PERSONA 5 STRIKERS · Русский текст | Мастер {VERSION}\nWindows / Steam · Build {BUILD} · q — отмена')
        if a.check_package:
            check_package(); say('Данные релиза проверены.'); return 0
        from p5s_transaction import recover, uninstall, verify
        action=a.action or menu('Что сделать?', [('install','Установить перевод'),('verify','Проверить установку'),('uninstall','Убрать перевод'),('recover','Восстановить после прерванной операции'),('cancel','Выход')])
        if action=='cancel': raise Cancel
        game=game_path(a.game)
        if action=='install': install(game,a)
        elif action=='verify':
            result=verify(game)
            for f,status in result.items(): say('  '+{'ok':'OK','missing':'нет файла','changed':'отличается'}[status]+'  '+f)
            if any(s!='ok' for s in result.values()): raise WizardError('ПРОВЕРКА','Не все файлы совпали. Не перезаписывай чужие моды. Сохрани изменённые файлы отдельно перед переустановкой.')
            say('Проверено: все файлы установки совпадают.')
        else:
            stopped()
            if not agree(('Убрать файлы, добавленные мастером' if action=='uninstall' else 'Откатить незавершённую операцию')+' в '+str(game)+'?'): raise Cancel
            n=(uninstall if action=='uninstall' else recover)(game)
            say('Готово. Убрано файлов мастера: '+str(len(n))+'. Файлы, которые уже стояли до установки, не удалялись.')
        return 0
    except (Cancel,EOFError,KeyboardInterrupt):
        say('\nОперация отменена. Если установка прервалась во время записи, запусти мастер снова → «Восстановить».'); return 1
    except Exception as exc:
        if isinstance(exc,WizardError): code,detail=exc.code,str(exc)
        elif isinstance(exc,PermissionError): code,detail='ДОСТУП','Закрой игру и программы, занявшие файлы. Проверь доступ на запись в библиотеку и временную папку. Не отключай антивирус.'
        elif isinstance(exc,OSError) and exc.errno==errno.ENOSPC: code,detail='МЕСТО','Недостаточно места в кэше, временной папке или библиотеке Steam.'
        elif type(exc).__name__=='TransactionError': code,detail='ФАЙЛЫ',str(exc)
        elif type(exc).__name__=='InputError': code,detail='ИСТОЧНИК',str(exc)
        elif isinstance(exc,(ImportError,FileNotFoundError)): code,detail='ФАЙЛ','Не найден компонент установщика или игры. Полностью распакуй релизный ZIP; проверь файлы игры в Steam. Не используй Source code.'
        elif isinstance(exc,(ValueError,KeyError,zipfile.BadZipFile)): code,detail='ДАННЫЕ','Проверка исходных данных не прошла. Проверь целостность оригинальных файлов игры и что распакован именно нужный релиз. Причина: '+str(exc)
        else: code,detail='СБОЙ','Непредвиденная ошибка '+type(exc).__name__+'. Не удаляй файлы игры. При прерывании записи запусти «Восстановить».'
        say(f'\n[{code}] {detail}\nПри обращении укажи версию {VERSION}, этап и код [{code}]. Не присылай сохранения, архивы игры или личные пути.'); return 2

if __name__=='__main__': raise SystemExit(main())
