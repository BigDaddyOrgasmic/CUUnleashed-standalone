"""Refuse a release whose firmware and app bundled different web trees."""
from pathlib import Path
from zipfile import BadZipFile, ZipFile
import hashlib


def contents(path):
    path = Path(path)
    try:
        with ZipFile(path) as package:
            return {
                info.filename: hashlib.sha256(package.read(info)).hexdigest()
                for info in package.infolist()
                # `releases/` carries the source commit and dirty flag, which
                # differ by design; `updates/` holds firmware packages, which a
                # local build has and an app-only CI build never produces.
                if not info.is_dir()
                and not info.filename.startswith(('releases/', 'updates/'))
            }
    except (OSError, BadZipFile) as error:
        raise ValueError(f'unreadable archive: {path}') from error


def compare(firmware, application):
    left, right = contents(firmware), contents(application)
    for name in sorted(set(left) ^ set(right)):
        raise ValueError(f'{name} differs: present in one archive only')
    for name, digest in left.items():
        if right[name] != digest:
            raise ValueError(f'{name} differs between the archives')
    return len(left)
