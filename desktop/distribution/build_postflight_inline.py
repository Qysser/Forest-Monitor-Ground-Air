"""Regenerate the inline archive for desktops with the v1.4.5 update whitelist.

Run before preparing a release. The installed launcher can update forestguard.py
but cannot install a previously unknown module or update its own whitelist.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
START = '# BEGIN INLINE POSTFLIGHT; regenerate from flight_archive.py before each release\n'
END = '# END INLINE POSTFLIGHT'


def build():
    app = ROOT / 'forestguard.py'
    text = app.read_text(encoding='utf-8')
    assert text.count(START) == text.count(END) == 1
    begin = text.index(START) + len(START)
    finish = text.index(END, begin)
    source = (ROOT / 'flight_archive.py').read_text(encoding='utf-8').rstrip() + '\n'
    result = text[:begin] + source + text[finish:]
    app.write_text(result, encoding='utf-8')
    compile(result, str(app), 'exec')


if __name__ == '__main__':
    build()
