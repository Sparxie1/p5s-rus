"""Conservative, journalled P5S overlay transaction (Windows/NTFS, stdlib).

Never replace an existing game file. Each new destination is atomically linked to
an exclusively staged file. This makes crash recovery distinguish our file from
an independently created identical file. Backup copies of reused files are kept
with the active journal; they are never copied over subsequent local edits.
"""
from __future__ import annotations

from contextlib import contextmanager
import functools
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import uuid

OVERLAY = (
    'update/data/pd_ww/LINKDATA.BIN', 'update/data/pd_ww/LINKDATA.IDX',
    'update/data/motor_rsc/RRPreview.rdb', 'update/data/motor_rsc/data/0x49071c1a.file',
)
LOADERS = ('dinput8.dll', 'update/HexPatcher.asi', 'update/HexPatcher.ini')
ALLOWED = OVERLAY + LOADERS
STATE = '.p5s-ru-installer-v1'
STAMP = b'P5S RU installer state version 1\n'


class TransactionError(RuntimeError):
    pass


def _friendly(f):
    @functools.wraps(f)
    def run(*a, **k):
        try:
            return f(*a, **k)
        except PermissionError as e:
            raise TransactionError('Нет доступа к файлу. Закройте игру и проверьте права на папку Steam. Если операция прервалась, выберите восстановление.') from e
        except OSError as e:
            if e.errno == 28 or getattr(e, 'winerror', None) == 112:
                raise TransactionError('На диске закончилось место. Освободите место и выберите восстановление.') from e
            raise TransactionError(f'Ошибка файловой системы (код {getattr(e, "winerror", None) or e.errno}). Закройте игру, проверьте диск и выберите восстановление.') from e
    return run


def _kind(p):
    try:
        info = p.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
        raise TransactionError('Символическая ссылка или точка повторной обработки в пути: ' + p.name + '. Мастер не будет следовать по ней.')
    if stat.S_ISDIR(info.st_mode):
        return 'dir'
    if stat.S_ISREG(info.st_mode):
        return 'file'
    raise TransactionError('Необычный тип файла: ' + p.name)


def _game(path):
    g = Path(path).absolute()
    for p in (*reversed(g.parents), g):
        if _kind(p) != 'dir':
            raise TransactionError('Не найдена папка игры.')
    if _kind(g/'game.exe') != 'file':
        raise TransactionError('Выберите папку установленной игры, содержащую game.exe.')
    return g


def _dest(g, rel, create=False):
    if rel not in ALLOWED:
        raise TransactionError('Путь не входит в список файлов мода.')
    p = g
    for part in rel.split('/')[:-1]:
        p = p / part
        kind = _kind(p)
        if kind is None and create:
            p.mkdir(exist_ok=True)
            kind = _kind(p)
        if kind not in (None, 'dir'):
            raise TransactionError('Файл мешает созданию папки: ' + part)
    p = g / rel
    if _kind(p) not in (None, 'file'):
        raise TransactionError('Ожидался файл мода, а найдена папка: ' + rel)
    return p


def _regular(p):
    return _kind(p) == 'file'


def _hash(p):
    h = hashlib.sha256()
    with p.open('rb') as f:
        while block := f.read(1024 * 1024):
            h.update(block)
    return h.hexdigest()


def _write_json(d, data):
    target = d/'state.json'
    if _kind(target) not in (None, 'file'):
        raise TransactionError('Неверный тип файла журнала мастера.')
    fd, name = tempfile.mkstemp(prefix='journal-', suffix='.tmp', dir=d)
    p = Path(name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(p, target)
        if os.name != 'nt':
            fd = os.open(d, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        p.unlink(missing_ok=True)


def _load(d):
    path = d/'state.json'
    if not _regular(path) or path.stat().st_size > 32768:
        raise TransactionError('Журнал установки отсутствует или повреждён; резервные файлы оставлены на месте.')
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        phase = data['phase']
        if phase == 'empty' and data == {'phase': 'empty'}:
            return data
        if phase not in ('installing', 'installed', 'removing') or not re.fullmatch(r'[0-9a-f]{32}', data['generation']):
            raise ValueError()
        rows = data['files']
        if not isinstance(rows, dict) or not set(OVERLAY) <= rows.keys() <= set(ALLOWED):
            raise ValueError()
        for item in rows.values():
            if set(item) != {'owned', 'sha'} or type(item['owned']) is not bool or not re.fullmatch(r'[0-9a-f]{64}', item['sha']):
                raise ValueError()
        return data
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise TransactionError('Непонятный журнал установки. Мастер ничего не удалит: сохраните папку ' + STATE + ' для диагностики.') from e


@contextmanager
def _locked(g, create=False):
    d = g/STATE
    if _kind(d) is None:
        if not create:
            yield None
            return
        # Only the process winning mkdir may initialise the directory.
        try:
            d.mkdir(mode=0o700)
        except FileExistsError:
            pass
        else:
            with (d/'lock').open('xb') as f:
                f.write(b'1')
            _write_json(d, {'phase':'empty'})
            with (d/'owner').open('xb') as f:
                f.write(STAMP)
    stamp, lock = d/'owner', d/'lock'
    if _kind(d) != 'dir' or not _regular(stamp) or stamp.stat().st_size != len(STAMP) or stamp.read_bytes() != STAMP or not _regular(lock):
        raise TransactionError('Служебная папка ' + STATE + ' не распознана или создаётся другим мастером. Чужие файлы не затронуты.')
    with lock.open('r+b') as f:
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise TransactionError('Другой экземпляр мастера уже работает. Закройте второе окно.') from e
        yield d  # OS releases the lock on close, including after process termination.


def _source_map(sources):
    if not isinstance(sources, dict) or not set(OVERLAY) <= sources.keys() <= set(ALLOWED):
        raise TransactionError('Неполный комплект оверлея или неизвестный путь в комплекте.')
    result = {}
    for rel, value in sources.items():
        p = Path(value)
        if not _regular(p):
            raise TransactionError('Нет подготовленного файла: ' + rel)
        result[rel] = _hash(p)
    return result


def _active(d):
    return _load(d) if d is not None else {'phase':'empty'}


def _check(g, d, sources):
    hashes = _source_map(sources)
    s = _active(d)
    if s['phase'] not in ('installed','empty'):
        raise TransactionError('Предыдущая операция не завершилась. Выберите восстановление перед новой установкой.')
    if s['phase'] == 'installed' and {k:v['sha'] for k,v in s['files'].items()} != hashes:
        raise TransactionError('Уже установлен другой комплект. Сначала удалите его этим мастером.')
    result = {}
    for rel, digest in hashes.items():
        p = _dest(g, rel)
        if not _regular(p):
            if s['phase'] == 'installed':
                raise TransactionError('В установленном комплекте отсутствует ' + rel + '. Удалите комплект мастером и установите снова.')
            result[rel] = 'create'
        elif _hash(p) != digest:
            raise TransactionError('Конфликт: ' + rel + ' отличается от версии патча. Мастер не перезаписывает этот файл. Сохраните свою копию и отключите конфликтующий мод.')
        elif s['phase'] == 'installed' and s['files'][rel]['owned']:
            result[rel] = 'owned'
        else:
            result[rel] = 'reuse'
    return result, hashes


@_friendly
def has_state(game):
    g = _game(game)
    with _locked(g) as d:
        return _active(d)['phase'] == 'installed'


@_friendly
def plan(game, sources):
    g = _game(game)
    with _locked(g) as d:
        return _check(g, d, sources)[0]


def _snapshot_dir(d, s):
    p = d / s['generation']
    if _kind(p) not in (None, 'dir'):
        raise TransactionError('Некорректная папка резервной копии.')
    return p


def _anchor(folder, rel):
    p = folder / ('file-' + str(ALLOWED.index(rel)))
    if _kind(p) not in (None, 'file'):
        raise TransactionError('Повреждена резервная копия: ' + rel)
    return p


def _copy(src, dest, required):
    h = hashlib.sha256()
    created = None
    try:
        with src.open('rb') as a, dest.open('xb') as b:
            created = os.fstat(b.fileno())
            while block := a.read(1024 * 1024):
                b.write(block)
                h.update(block)
            b.flush()
            os.fsync(b.fileno())
        if h.hexdigest() != required or _hash(dest) != required:
            raise TransactionError('Файл изменился в процессе подготовки. Операция отменена.')
    except BaseException:
        # Release a partially written staging copy (not a game file), including
        # on ENOSPC. Do not remove a pre-existing or externally replaced file.
        if created is not None and _regular(dest) and os.path.samestat(created, dest.stat()):
            dest.unlink()
        raise


def _erase(g, d, s):
    folder = _snapshot_dir(d, s)
    deleting = []
    for rel, row in s['files'].items():
        if not row['owned']:
            continue
        p = _dest(g, rel)
        if not _regular(p):
            continue
        anchor = _anchor(folder, rel)
        if not _regular(anchor) or not p.samefile(anchor):
            # External program supplied a file of its own. Never unlink it.
            continue
        if _hash(p) != row['sha']:
            raise TransactionError('После установки изменён файл ' + rel + '. Сохраните его вне папки игры и повторите удаление/восстановление. Мастер его не удалил.')
        deleting.append((rel,p,anchor))
    if s['phase'] == 'installed':
        s = dict(s, phase='removing')
        _write_json(d,s)
    done = []
    for rel,p,anchor in deleting:
        if _regular(p) and p.samefile(anchor) and _hash(p) == s['files'][rel]['sha']:
            p.unlink()
            done.append(rel)
        elif _regular(p):
            raise TransactionError('Во время удаления изменился файл ' + rel + '. Повторите восстановление после проверки.')
    _write_json(d, {'phase':'empty'})
    # The patch never removes game directories. Only its own known staging files;
    # preserve unknown/changed backup files for the user rather than deleting them.
    if _kind(folder) == 'dir':
        for rel,row in s['files'].items():
            p = _anchor(folder, rel)
            if _regular(p) and _hash(p) == row['sha']:
                p.unlink()
        try:
            folder.rmdir()
        except OSError:
            pass
    return done


@_friendly
def apply(game, sources):
    g = _game(game)
    with _locked(g, create=True) as d:
        status, hashes = _check(g, d, sources)
        if _active(d)['phase'] == 'installed':
            return status
        state = {'phase':'installing', 'generation':uuid.uuid4().hex,
                 'files':{rel:{'sha':digest,'owned':status[rel]=='create'} for rel,digest in hashes.items()}}
        folder = _snapshot_dir(d,state)
        folder.mkdir(mode=0o700, exist_ok=False)
        _write_json(d,state)
        try:
            # Stage everything (including a backup of each reused file) before touching game paths.
            for rel,digest in hashes.items():
                src = _dest(g,rel) if status[rel]=='reuse' else Path(sources[rel])
                _copy(src,_anchor(folder,rel),digest)
            for rel,value in status.items():
                if value != 'create':
                    continue
                dest = _dest(g,rel,True)
                try:
                    os.link(_anchor(folder,rel),dest)
                except FileExistsError as e:
                    raise TransactionError('Во время установки появился чужой файл: ' + rel + '. Отмена без перезаписи.') from e
                except OSError as e:
                    if e.errno in (18, 38, 95) or getattr(e, 'winerror', None) in (1, 17, 50):
                        raise TransactionError('Не удалось создать жёсткую ссылку. Нужен один том с поддержкой жёстких ссылок (например NTFS).') from e
                    raise
            for rel,digest in hashes.items():
                p = _dest(g,rel)
                if not _regular(p) or _hash(p) != digest or (status[rel]=='create' and not p.samefile(_anchor(folder,rel))):
                    raise TransactionError('Проверка после записи не прошла: ' + rel)
            _write_json(d,dict(state, phase='installed'))
        except (OSError, TransactionError):
            _erase(g,d,state)
            raise
        return status


@_friendly
def verify(game):
    g = _game(game)
    with _locked(g) as d:
        s = _active(d)
        if s['phase'] != 'installed':
            raise TransactionError('Нет завершённой установки этого мастера. Если установка прервалась, выберите восстановление.')
        result = {}
        for rel,row in s['files'].items():
            p = _dest(g,rel)
            result[rel] = ('missing' if not _regular(p) else 'ok' if _hash(p) == row['sha'] else 'changed')
        return result


@_friendly
def recover(game):
    g = _game(game)
    with _locked(g) as d:
        s = _active(d)
        return _erase(g,d,s) if s['phase'] in ('installing','removing') else []


@_friendly
def uninstall(game):
    g = _game(game)
    with _locked(g) as d:
        s = _active(d)
        if s['phase'] == 'empty':
            return []
        return _erase(g,d,s)
