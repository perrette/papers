import os
import re
import shlex
import shutil
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from papers import logger


class PapersExit(Exception):
    """Expected command-line error: caught at the top level for a clean exit."""


class bcolors:
    """the colour codes of the output (https://stackoverflow.com/a/287944/2192272):
    empty strings when the output has no colours (see use_color)"""
    HEADER = '\033[95m'
    OKBLUE = '\033[94m'
    OKGREEN = '\033[92m'
    WARNING = '\033[93m'
    FAIL = '\033[91m'
    ENDC = '\033[0m'
    BOLD = '\033[1m'
    UNDERLINE = '\033[4m'


_COLOR_CODES = {name: code for name, code in vars(bcolors).items() if not name.startswith('_')}


def color_enabled(choice='auto', stream=None):
    """whether the output has colours and hyperlinks: --color always or
    never, else (auto) only when the standard output is a terminal and the
    NO_COLOR environment variable is not set (https://no-color.org)"""
    if choice == 'always':
        return True
    if choice == 'never' or os.environ.get('NO_COLOR'):
        return False
    stream = sys.stdout if stream is None else stream
    try:
        return stream.isatty()
    except (AttributeError, ValueError, OSError):
        return False


def use_color(enabled):
    "turn the colours and hyperlinks of the output on or off"
    global COLOR
    COLOR = enabled
    for name, code in _COLOR_CODES.items():
        setattr(bcolors, name, code if enabled else '')


COLOR = True
use_color(color_enabled())


def strip_colors(s):
    for c in _COLOR_CODES.values():
        s = s.replace(c, '')
    return s


def ansi_link(uri, label=None):
    """https://stackoverflow.com/a/71309268/2192272 (the label only, when
    the output has no colours)
    """
    if label is None:
        label = uri
    if not COLOR:
        return label
    parameters = ''

    # OSC 8 ; params ; URI ST <name> OSC 8 ;; ST
    escape_mask = '\033]8;{};{}\033\\{}\033]8;;\033\\'

    return escape_mask.format(parameters, uri, label)


ANSI_LINK_RE = re.compile(r'(?P<ansi_sequence>\033]8;(?P<parameter>.*?);(?P<uri>.*?)\033\\(?P<label>.*?)\033]8;;\033\\)')

def strip_ansi_link(s):
    for m in ANSI_LINK_RE.findall(s):
        s = s.replace(m[0], m[3])
    return s


def strip_all(s):
    s = strip_colors(s)
    s = strip_ansi_link(s)
    return s


def check_filesdir(folder):
    folder_size = 0
    file_count = 0
    for (path, dirs, files) in os.walk(folder):
      for file in files:
        filename = os.path.join(path, file)
        if filename.lower().endswith('.pdf'):
            folder_size += os.path.getsize(filename)
            file_count += 1
    return file_count, folder_size


def hash_bytestr_iter(bytesiter, hasher, ashexstr=False):
    for block in bytesiter:
        hasher.update(block)
    return (hasher.hexdigest() if ashexstr else hasher.digest())

def file_as_blockiter(afile, blocksize=65536):
    with afile:
        block = afile.read(blocksize)
        while len(block) > 0:
            yield block
            block = afile.read(blocksize)

def checksum(fname):
    """memory-efficient check sum (sha256)

    source: https://stackoverflow.com/a/3431835/2192272
    """
    import hashlib
    return hash_bytestr_iter(file_as_blockiter(open(fname, 'rb')), hashlib.sha256())


class Digests:
    """the sha256 (hex) of files, computed when first asked: a memo for one
    command, so that each file is read once. A file is known by its real
    path, its size and its modification time (a file replaced during the
    command is read again). None for a file that cannot be read."""

    def __init__(self):
        self._digests = {}

    def __call__(self, path):
        try:
            st = os.stat(path)
        except OSError:
            return None
        key = (os.path.realpath(path), st.st_size, st.st_mtime_ns)
        if key not in self._digests:
            try:
                self._digests[key] = checksum(path).hex()
            except OSError:
                self._digests[key] = None
        return self._digests[key]



# move / copy
def move(f1, f2, copy=False, interactive=True, dryrun=False, hardlink=False):
    maybe = 'dry-run:: ' if dryrun else ''
    # the same path, possibly spelled differently (relative vs absolute, symlinks)
    if f1 == f2 or os.path.realpath(f1) == os.path.realpath(f2):
        logger.info('dest is identical to src: '+f1)
        return
    dirname = os.path.dirname(f2)
    if dirname and not os.path.exists(dirname):
        logger.info(f'{maybe}create directory: {dirname}')
        if not dryrun: os.makedirs(dirname)

    if os.path.exists(f2) and os.path.samefile(f1, f2) \
            and os.path.normcase(os.path.realpath(f1)).lower() == os.path.normcase(os.path.realpath(f2)).lower():
        # case-only rename on a case-insensitive file system: f2 *is* f1,
        # removing either one would remove the file
        if copy:
            logger.info(f'{maybe}dest is identical to src (case-insensitive file system): {f1}')
            return
        logger.info(f'{maybe}mv {f1} {f2}')
        if not dryrun:
            os.rename(f1, f2)
        return

    if os.path.exists(f2):
        # if identical file (e.g. hard link or identical content), pretend nothing happened, skip copying
        if os.path.samefile(f1, f2) or checksum(f2) == checksum(f1):
            if not copy and not dryrun:
                logger.info(f'{maybe}rm {f1}')
                os.remove(f1)
            return

        elif interactive:
            ans = input(f'dest file already exists: {f2}. Replace? (y/n) ')
            if ans.lower() != 'y':
                return
        else:
            logger.info(f'{maybe}rm {f2}')
            if not dryrun:
                os.remove(f2)

    if copy:
        # If we can do a hard-link instead of copy-ing, let's do:
        def _hardlink(f1, f2):
            cmd = f'{maybe}ln {f1} {f2}'
            logger.info(cmd)
            if not dryrun:
                os.link(f1, f2)

        def _copy(f1, f2):
            logger.info(f'{maybe}cp {f1} {f2}')
            if not dryrun:
                shutil.copy(f1, f2)

        if hardlink:
            try:
                _hardlink(f1, f2)
            except OSError:  # e.g. another file system, or no hard links there
                _copy(f1, f2)
        else:
            _copy(f1, f2)

    else:
        cmd = f'{maybe}mv {f1} {f2}'
        logger.info(cmd)
        if not dryrun:
            shutil.move(f1, f2)




@contextmanager
def set_directory(path: Path):
    """Sets the cwd within the context

    Args:
        path (Path): The path to the cwd

    Yields:
        None
    """

    origin = Path().absolute()
    try:
        os.chdir(path)
        yield
    finally:
        os.chdir(origin)


def open_with_system(path):
    """open a file or a folder with the application the system associates with it
    (https://stackoverflow.com/questions/434597)"""
    import platform
    import subprocess
    if platform.system() == 'Darwin':       # macOS
        subprocess.call(('open', path))
    elif platform.system() == 'Windows':    # Windows
        os.startfile(path)
    else:                                   # linux variants
        subprocess.call(('xdg-open', path))


def file_uri_to_path(arg):
    """Return the local path of a file:// URI, or `arg` unchanged otherwise

    Desktop entries launch viewers with `%U`, i.e. with file:// URIs.
    """
    if arg.startswith('file://'):
        from urllib.parse import urlparse, unquote
        return unquote(urlparse(arg).path)
    return arg


def _is_papers_cli_script(path):
    """True if `path` is a console script of this package (`papers` or `papers-cli`)"""
    try:
        with open(path, 'rb') as f:
            head = f.read(1024)
    except OSError:
        return False
    return b'papers.__main__' in head


def find_masked_viewer(name='papers'):
    """Return the first `name` executable on $PATH that is not this tool, or None

    This tool's `papers` command often masks the GNOME Papers document viewer
    in $PATH (issue #107). Console scripts of this package are recognized by
    their content, so other installs of it (pipx, venvs) are skipped too.
    """
    for d in os.environ.get('PATH', '').split(os.pathsep):
        candidate = os.path.join(d or '.', name)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK) \
                and not _is_papers_cli_script(candidate):
            return candidate
    return None


def write_atomic(path, text):
    """write `text` to `path` through a temporary file next to it, then
    replaced in one step: a crash, or a program reading the file meanwhile
    (a sync client), never sees a partial file. A symbolic link is followed
    (its target is written), and the permissions of the file are kept. The
    text is written as UTF-8 with LF line endings on every platform."""
    path = os.path.realpath(path)
    directory = os.path.dirname(path)
    if os.path.exists(path):
        mode = os.stat(path).st_mode & 0o7777
    else:
        umask = os.umask(0)
        os.umask(umask)
        mode = 0o666 & ~umask
    fd, tmp = tempfile.mkstemp(dir=directory, prefix='.' + os.path.basename(path) + '.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


# the standard output of --porcelain (papers.cli.main): the other messages go to the standard error
PORCELAIN = None


@contextmanager
def porcelain_output(enabled):
    """with --porcelain: the standard output is the standard error, and
    PORCELAIN the real standard output (for papers.cli.common._print_biblio_diff)"""
    global PORCELAIN
    if not enabled:
        yield
        return
    PORCELAIN, sys.stdout = sys.stdout, sys.stderr
    try:
        yield
    finally:
        sys.stdout, PORCELAIN = PORCELAIN, None


# the `editor` setting of the library of the command (set by papers.cli.main)
EDITOR = None


def edit_text(text, editor=None):
    """edit a text in a text editor (the `editor` setting, else $VISUAL, else
    $EDITOR, else vi): the edited text, or None if the editor failed. The
    editor is a command that may have arguments (e.g. "subl -w"); it must
    wait until the file is closed."""
    editor = editor or EDITOR or os.environ.get('VISUAL') or os.environ.get('EDITOR') or 'vi'
    fd, filename = tempfile.mkstemp(suffix='.bib')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(text)
        if os.system(f'{editor} {shlex.quote(filename)}') != 0:
            logger.error('the editor failed')
            return None
        with open(filename, encoding='utf-8-sig') as f:
            return f.read()
    finally:
        os.remove(filename)


def read_entry_text(stdin=None, terminal=None):
    """the text of one entry from the standard input. From a pipe or a file:
    all of it. From a terminal (a paste): until the braces of the first
    @type{...} close, or the end of the input (Ctrl-D), with a hint on the
    standard error first. Only for one entry: the braces of a second entry
    are not waited for."""
    stdin = stdin or sys.stdin
    if terminal is None:
        terminal = stdin_is_terminal()
    if not terminal:
        return stdin.read()
    print('Paste or type the entry: papers continues when its closing brace is read '
          '(Ctrl-D ends the input, Ctrl-C cancels)', file=sys.stderr)
    lines, depth, started, opened = [], 0, False, False
    for line in stdin:
        lines.append(line)
        for char in line:
            if char == '@':
                started = True
            elif started and char == '{':
                depth += 1
                opened = True
            elif started and char == '}':
                depth -= 1
        if opened and depth <= 0:
            break
    return ''.join(lines)


def stdin_is_terminal():
    "the standard input is a terminal (papers can ask)"
    try:
        return sys.stdin.isatty()
    except (AttributeError, ValueError, OSError):
        return False
