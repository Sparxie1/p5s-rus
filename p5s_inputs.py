"""Pinned optional inputs for the P5S installer. No download occurs on import.

Only the interactive caller decides whether the player consents to fetching a
particular group of inputs. This module never executes or opens their content.
"""
from dataclasses import dataclass
import errno
import hashlib
import http.client
import os
from pathlib import Path
import shutil
import stat
import tempfile
import time
from urllib import error, request

COMMIT = 'bb076f3347f1ca6397e1b8c29ed2e7921e639d49'
SOURCE = 'https://github.com/Ahtheerr/P5S-Translation-Tool/tree/' + COMMIT
_RAW = 'https://raw.githubusercontent.com/Ahtheerr/P5S-Translation-Tool/' + COMMIT + '/'
CHUNK = 256 * 1024


@dataclass(frozen=True)
class Spec:
    filename: str
    size: int
    sha256: str
    url: str


SPECS = {
    'clean_bin': Spec('LINKDATA.BIN', 59823872,
                      '2c9255006d4889b29c94dcb4dc50392f94c1a37e2d02223d8828811a42d7e272',
                      _RAW + 'Main/PC/LINKDATA/LINKDATA.bin'),
    'clean_idx': Spec('LINKDATA.IDX', 462976,
                      'e78e4eb02bfe669a513ab2ddd0e81b7409e590adf5735cbad0bb82e04c722943',
                      _RAW + 'Main/PC/LINKDATA/LINKDATA.IDX'),
    'loader_dll': Spec('dinput8.dll', 1155072,
                       '2da9374dbe7089706ec86fe008e406bc9f562e105f7a07d5478542e738a45662',
                       _RAW + 'Output/PC/dinput8.dll'),
    'loader_asi': Spec('HexPatcher.asi', 278528,
                       'a2cd1f08fab6037033ce75c8ecd437bb6414cd2749c8b8b420470b7a40273fdd',
                       _RAW + 'Output/PC/update/HexPatcher.asi'),
    'loader_ini': Spec('HexPatcher.ini', 138,
                       'c4b0f8031c3e424a936c4087ece6d04a5fd751b33613b4821f9e9aa8ffff5272',
                       _RAW + 'Output/PC/update/HexPatcher.ini'),
}


class InputError(RuntimeError):
    pass


def _get(key):
    if key not in SPECS:
        raise InputError('Неизвестный тип входного файла.')
    return SPECS[key]


def _link(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0)
                                              & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 1024))


def validate(key, path):
    spec = _get(key)
    try:
        path = Path(path)
        info = path.lstat()
        if _link(info) or not stat.S_ISREG(info.st_mode) or info.st_size != spec.size:
            return False
        digest = hashlib.sha256()
        left = spec.size
        with path.open('rb') as src:
            while left:
                chunk = src.read(min(left, CHUNK))
                if not chunk:
                    return False
                digest.update(chunk)
                left -= len(chunk)
            if src.read(1):
                return False
        return digest.hexdigest() == spec.sha256
    except (OSError, ValueError):
        return False


class _Direct(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise InputError('Источник предложил перенаправление. Используйте проверенную локальную копию.')


def _open(spec):
    req = request.Request(spec.url, headers={'User-Agent': 'P5S-RU-installer/0.1.1',
                                              'Accept-Encoding': 'identity'})
    return request.build_opener(_Direct()).open(req, timeout=20)


def _verified_download(spec, out):
    deadline = time.monotonic() + 300
    size = 0
    digest = hashlib.sha256()
    with _open(spec) as response:
        if response.status != 200 or response.geturl() != spec.url:
            raise InputError(f'Ответ источника не подходит для {spec.filename}. Используйте локальную копию.')
        if response.headers.get('Content-Encoding', 'identity').lower() != 'identity':
            raise InputError(f'Источник изменил кодирование {spec.filename}; сборка остановлена.')
        length = response.headers.get('Content-Length')
        if length is not None and length.strip() != str(spec.size):
            raise InputError(f'Размер {spec.filename} на сервере отличается от ожидаемого. Загрузка отменена.')
        while True:
            if time.monotonic() > deadline:
                raise InputError(f'Истекло время загрузки {spec.filename}. Повторите или укажите локальный файл.')
            data = response.read(min(CHUNK, spec.size - size + 1))
            if not data:
                break
            size += len(data)
            if size > spec.size:
                raise InputError(f'{spec.filename} больше ожидаемого; файл не сохранён.')
            digest.update(data)
            out.write(data)
        if size != spec.size or digest.hexdigest() != spec.sha256:
            raise InputError(f'{spec.filename}: размер или SHA-256 не совпадает. Файл не сохранён. '
                             'Нужна точная версия из указанной ревизии, а не файл от другого мода.')


def _cache_dir(cache):
    cache = Path(cache).absolute()
    for node in (*reversed(cache.parents), cache):
        try:
            info = node.lstat()
        except FileNotFoundError:
            continue
        if _link(info) or not stat.S_ISDIR(info.st_mode):
            raise InputError('Папка кэша недоступна или содержит перенаправление. Выберите обычную папку.')
    cache.mkdir(parents=True, exist_ok=True)
    return cache


def cache_fetch(key, cache):
    """Return verified cached Path, or fetch this single known input. Never overwrite."""
    spec = _get(key)
    tmp = None
    try:
        folder = _cache_dir(cache)
        dest = folder / spec.filename
        if validate(key, dest):
            return dest
        if os.path.lexists(dest):
            raise InputError(f'В кэше уже есть другой {spec.filename}. Не перезаписываю его. '
                             'Переместите этот файл из кэша или укажите свою проверенную копию.')
        if shutil.disk_usage(folder).free < spec.size + 1024**2:
            raise InputError(f'Недостаточно места в кэше для {spec.filename}. Освободите место и повторите.')
        fd, tmp = tempfile.mkstemp(prefix='.p5s-', suffix='.part', dir=folder)
        with os.fdopen(fd, 'wb') as out:
            _verified_download(spec, out)
            out.flush()
            os.fsync(out.fileno())
        try:
            if os.name == 'nt':
                os.rename(tmp, dest)  # Windows never overwrites an existing destination.
                tmp = None
            else:
                os.link(tmp, dest)  # Atomic no-clobber publication on POSIX.
        except FileExistsError:
            pass  # Another installer may have finished first. Verify, never overwrite.
        if not validate(key, dest):
            raise InputError(f'{spec.filename} в кэше не прошёл контрольную проверку. Установка остановлена.')
        return dest
    except error.HTTPError as ex:
        raise InputError(f'GitHub вернул HTTP {ex.code} для {spec.filename}. Повторите позже '
                         'или укажите свою проверенную копию.') from ex
    except (error.URLError, TimeoutError, ConnectionError, http.client.HTTPException) as ex:
        raise InputError(f'Не удалось получить {spec.filename} по HTTPS. Проверьте сеть, прокси и время '
                         'компьютера либо укажите проверенный локальный файл.') from ex
    except OSError as ex:
        if ex.errno == errno.ENOSPC:
            detail = 'Закончилось место в кэше.'
        elif isinstance(ex, PermissionError):
            detail = 'Нет доступа к кэшу: файл занят или запись запрещена.'
        else:
            detail = 'Не удалось прочитать или сохранить файл в кэше.'
        raise InputError(f'{spec.filename}: {detail} Проверьте папку и повторите.') from ex
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass  # A blocked .part is never considered a usable input.
