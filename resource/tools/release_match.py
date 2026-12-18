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
                # The release manifest carries the source commit and the dirty
                # flag, which legitimately differ between a local and a CI
                # build; its content-addressed resources are compared anyway.
                if not info.is_dir() and not info.filename.startswith('releases/')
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
