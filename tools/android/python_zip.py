#!/usr/bin/env python3
"""(CATONIX) The Python modules of the app's pack maker in one zip: the standard library, numpy and Pillow (python.sh),
or this repository's importer (tools/characters), as .pyc files in a fixed order with fixed times (the same sources
make the same zip). Python reads them from the zip itself (zipimport), nothing is unpacked on the phone.

usage: python_zip.py OUT.zip STDLIB NUMPY NUMPY_BUILD PILLOW     (python.sh)
       python_zip.py OUT.zip --importer REPOSITORY [BASE.zip]    (the importer, with BASE.zip's modules before it)
Run by the Python version whose modules they are (3.13): the .pyc format is that version's.
"""
import importlib._bootstrap_external as external
import os
import re
import sys
import zipfile

# Standard library folders and modules the importer never uses (and what needs modules this Python is built without).
LEFT_OUT = re.compile(r'^(test|idlelib|tkinter|turtledemo|ensurepip|venv|lib2to3|distutils|pydoc_data|unittest|asyncio|'
                      r'multiprocessing|sqlite3|curses|dbm|xmlrpc|wsgiref|http|_pyrepl|site-packages|config-[^/]*|'
                      r'__phello__|json/tool|turtle|pydoc|webbrowser|antigravity|this|ftplib|smtplib|imaplib|poplib|'
                      r'telnetlib|socketserver|mailbox|cProfile|profile|pstats|doctest|pdb|bdb|_sysconfigdata.*|_ios.*|'
                      r'_apple.*|_osx.*)(/|\.py$)')
NUMPY_LEFT_OUT = re.compile(r'(^|/)(tests|testing|f2py|distutils|_pyinstaller|random/_examples|_core/include|'
                            r'_core/code_generators|_build_utils)/|conftest\.py$|(^|/)setup\.py$')
PILLOW_LEFT_OUT = re.compile(r'(ImageTk|_tkinter_finder|ImageShow|ImageGrab|__main__|ImageQt|ImageWin)\.py$')


def files(root, left_out=None, prefix=''):
    found = {}
    for folder, folders, names in os.walk(root):
        folders[:] = sorted(f for f in folders if f != '__pycache__')
        for name in sorted(names):
            path = os.path.join(folder, name)
            inside = os.path.relpath(path, root).replace(os.sep, '/')
            if name.endswith('.py') and not (left_out and left_out.search(inside)):
                found[prefix + inside] = path
    return found


def pyc(name, path):
    with open(path, 'rb') as f:
        source = f.read()
    code = compile(source, name, 'exec', dont_inherit=True, optimize=0)     # (its path as said in an error's trace)
    # (unchecked: a hash of no source kept beside it)
    return bytes(external._code_to_hash_pyc(code, b'\0' * 8, checked=False))


def main():
    out, rest = sys.argv[1], sys.argv[2:]
    base, data = None, {}
    if rest[0] == '--importer':
        repository, base = rest[1], rest[2] if len(rest) > 2 else None
        characters = os.path.join(repository, 'tools', 'characters')
        modules = files(os.path.join(characters, 'ttt2char'), prefix='ttt2char/')
        modules['ttt2_phone.py'] = os.path.join(repository, 'tools', 'android', 'ttt2_phone.py')
        # The cat's own model and pictures (ttt2char/own, read with pkgutil).
        own = os.path.join(characters, 'ttt2char', 'own')
        for name in sorted(os.listdir(own)):
            if name.endswith(('.npz', '.png')):
                with open(os.path.join(own, name), 'rb') as f:
                    data['ttt2char/own/' + name] = f.read()
        # The texts it says to the player, as launcher/i18n's launcher_texts.py reads them.
        i18n = os.path.join(repository, 'launcher', 'i18n')
        modules['launcher_texts.py'] = os.path.join(i18n, 'launcher_texts.py')
        for name in sorted(os.listdir(i18n)):
            if name.endswith('.txt'):
                with open(os.path.join(i18n, name), 'rb') as f:
                    data['i18n/' + name] = f.read()
    else:
        stdlib, numpy, numpy_build, pillow = rest
        modules = files(stdlib, LEFT_OUT)
        modules.update(files(os.path.join(numpy, 'numpy'), NUMPY_LEFT_OUT, 'numpy/'))
        # (what its build writes: version.py, __config__.py)
        for name in ('version.py', '__config__.py'):
            path = os.path.join(numpy_build, 'numpy', name)
            if os.path.isfile(path):
                modules['numpy/' + name] = path
        modules.update(files(os.path.join(pillow, 'src', 'PIL'), PILLOW_LEFT_OUT, 'PIL/'))
    entries = dict(data)
    if base:
        with zipfile.ZipFile(base) as z:
            entries.update({name: z.read(name) for name in z.namelist()})
    for name, path in modules.items():
        entries[name[:-3] + '.pyc'] = pyc(name, path)
    with zipfile.ZipFile(out, 'w') as z:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=(1981, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, entries[name], compresslevel=9)
    print('%s: %d files, %.1f MB' % (out, len(entries), os.path.getsize(out) / 1e6), file=sys.stderr)


if __name__ == '__main__':
    main()
