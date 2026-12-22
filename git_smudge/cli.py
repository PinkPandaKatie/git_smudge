# git_smudge
#
# Copyright (C) 2026 Katie Rust (katie@ktpanda.org)
#
# Permission is hereby granted, free of charge, to any person obtaining
# a copy of this software and associated documentation files (the
# "Software"), to deal in the Software without restriction, including
# without limitation the rights to use, copy, modify, merge, publish,
# distribute, sublicense, and/or sell copies of the Software, and to
# permit persons to whom the Software is furnished to do so, subject to
# the following conditions:
#
# The above copyright notice and this permission notice shall be
# included in all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
# EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
# MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
# IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY
# CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT,
# TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE
# SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

import sys
import os
import subprocess
import tempfile
import argparse
import logging
import shlex
from io import StringIO
from pathlib import Path

try:
    from subprocess import CREATE_NO_WINDOW
except ImportError:
    CREATE_NO_WINDOW = 0

if sys.version_info < (3, 11):
    import tomli as tomllib
else:
    import tomllib

# Third-party imports
import argcomplete
from ktpanda.cli import Parser, arg

# Local imports
from . import VERSION
from .comment_map import LANG_MAP
from .filter import FileContent
from .git_filter_io import GitFilterIO, set_binary_mode
from .config import FilterConfig, ConfigDispatchFilter, CONFIG_TEMPLATE

IS_FROZEN = getattr(sys, 'frozen', False)

log = logging.getLogger(__name__)

def run_cmd(cmd, check=True, **kw):
    if CREATE_NO_WINDOW:
        kw['creationflags'] = CREATE_NO_WINDOW

    return subprocess.run(cmd, check=check, **kw)

def run_git(cmd, check=True, **kw):
    return run_cmd(
        ['git'] + cmd, stdout=subprocess.PIPE, check=check,
        encoding='utf8', errors='surrogateescape', **kw)

def git_path(relpath) -> Path:
    '''Return a `Path` object pointing to a file within the .git directory'''
    return Path(run_git(['rev-parse', '--git-path', relpath]).stdout.rstrip('\n'))

class GitSmudge:
    def __init__(self, worktree, git_dir, git_common_dir=None, config_path=None):
        self.worktree = worktree
        self.git_dir = git_dir
        self.git_common_dir = git_common_dir or git_dir

        self.raw_config = {}
        self.options = {}

        self.new_config = None
        self.working_config = None

        if config_path is None:
            config_path = git_dir / 'git-smudge.toml'
        self.config_path = config_path
        self.working_config_path = config_path.with_name('worktree-git-smudge.json')

    @classmethod
    def from_git(cls):
        paths = run_git([
            'rev-parse', '--show-toplevel', '--git-dir',
            '--git-common-dir', '--git-path', 'git-smudge.toml'
        ]).stdout.replace('\r\n', '\n').rstrip('\n').split('\n')

        worktree, gitdir, gitcommon, configpath = paths

        self = cls(Path(worktree), Path(gitdir), Path(gitcommon), Path(configpath))
        self.load_config()
        return self

    def check_config_newer(self):
        '''Check if the user configuration has been changed since the last time
        `git smudge apply` was run'''
        try:
            wt_mtime = self.working_config_path.stat().st_mtime
        except FileNotFoundError:
            wt_mtime = 0

        try:
            config_mtime = self.config_path.stat().st_mtime
            if (config_mtime - wt_mtime) > 2:
                return True
        except FileNotFoundError:
            pass

        return False

    def warn_config_newer(self):
        if self.check_config_newer():
            log.warning(
                'Configuration %s has changed, please run `git smudge apply`',
                self.config_path)

    def load_config(self):
        try:
            with self.config_path.open('rb') as fp:
                self.raw_config = tomllib.load(fp)
        except FileNotFoundError:
            self.raw_config = {}

        self.options = self.raw_config.get('options', {})
        FileContent.warn_inconsistent_line_endings = self.options.get('warn-inconsistent-line-endings', True)

        self.working_config = FilterConfig.load_json(self.working_config_path)
        self.working_config.load()

    def load_new_config(self, root=None):
        if root is None:
            root = self.raw_config

        self.new_config = FilterConfig.from_toml(
            root, self.worktree, self.git_common_dir)
        self.new_config.load()

    def walk_files(self, old_config, new_config):
        # Get a list of all files tracked in the repository. `git ls-files -z` will spit
        # out a NUL-separated list.
        repo_files = run_git(['ls-files', '--stage', '-z'], cwd=self.worktree).stdout.split('\0')

        # If there are no files, or there was a terminating NUL, there will be a blank
        # item at the end
        if repo_files[-1] == '':
            repo_files.pop()

        for entry in repo_files:
            path = entry.split('\t', 1)[-1]

            # Run the file through the `clean` method of the old filters, then the
            # `smudge` method of the new filters.
            old_filters = old_config.get_filters_for_path(path)
            new_filters = new_config.get_filters_for_path(path)
            if old_filters or new_filters:
                fpath = self.worktree / path

                orig_data = fpath.read_bytes()
                content = FileContent(fpath, orig_data, True)
                orig_content = content.copy()

                content.clean(old_filters)
                clean_content = content.copy()
                content.is_smudged = False
                content.smudge(new_filters)

                yield fpath, path, entry, orig_content, clean_content, content

    def apply(self, update_files=True):
        if not self.new_config:
            self.load_new_config()

        if not update_files:
            self.new_config.save_json(self.working_config_path)
            return

        update_index_data = []

        change_count = 0
        written_files = []
        try:
            itr = self.walk_files(self.working_config, self.new_config)
            for fpath, path, entry, orig_content, clean_content, new_content in itr:
                if not new_content.changed:
                    continue

                new_data = new_content.get_binary()
                if new_data == orig_content.get_binary():
                    continue

                change_count += 1
                log.info('apply: Content of %s has changed', path)
                update_index_data.append(entry + '\0')
                tf = tempfile.NamedTemporaryFile(
                    dir=str(fpath.parent), prefix=fpath.name,
                    suffix='.smudge-apply-temp', delete=False, mode='wb')
                written_files.append((fpath, tf.name))
                with tf:
                    tf.write(new_data)

                try:
                    os.chmod(tf.name, fpath.stat().st_mode)
                except OSError as e:
                    # Don't get too worked up about a chmod failure
                    log.debug('Failed to chmod %s: %s', tf.name, e)

            # Save the new config.
            self.new_config.save_json(self.working_config_path)

            self.working_config = self.new_config

            # Now we're ready to commit all the files. There's no going back now.
            to_replace = written_files

            # Clear this out - if we fail to replace the files with the temporaries, just
            # leave the temporaries for the user to sort out.
            written_files = []

            for path, temppath in to_replace:
                try:
                    os.replace(temppath, path)
                except OSError as e:
                    log.error('Could not apply new content to %s: %s', path, e)
                    log.error('Keeping temporary file %s.', temppath)

            # Have git stat() all the files we've changed so it doesn't automatically
            # assume they have been "modified" just because th
            if update_index_data:
                run_git(['update-index', '-z', '--index-info'], input=''.join(update_index_data), cwd=self.worktree)

            log.info('git-smudge configuration updated for %s, %d files changed',
                     self.worktree, change_count)

        finally:
            for path, temppath in written_files:
                try:
                    os.unlink(temppath)
                except FileNotFoundError:
                    pass
                except OSError as e:
                    log.warning('Failed to remove temporary path %s: %s', temppath, e)

    def diff(self, preview=False, current=False, extra_diff_args=()):
        if preview:
            if not self.new_config:
                self.load_new_config()
            new_config = self.new_config
        else:
            new_config = self.working_config

        with tempfile.TemporaryDirectory(prefix='git_smudge_diff_') as td:
            td = Path(td)
            dir_a = td / 'a'
            dir_b = td / 'b'
            dir_a.mkdir()
            dir_b.mkdir()

            itr = self.walk_files(self.working_config, new_config)
            for fpath, path, entry, orig_content, clean_content, new_content in itr:
                source_content = orig_content if current else clean_content
                if source_content != new_content:
                    for dir, content in [(dir_a, source_content), (dir_b, new_content)]:
                        npath = dir / path
                        npath.parent.mkdir(parents=True, exist_ok=True)
                        npath.write_bytes(content.get_binary())

            diff_args = ['git', 'diff', '--no-index', '--no-prefix']
            diff_args.extend(extra_diff_args)
            diff_args.extend(['--', 'a', 'b'])
            subprocess.run(diff_args, cwd=td, check=False)

    def setup(self):
        '''Prepare a git repository. Set up `git config` to define our filter, add an
        entry to `.git/info/attributes, and create an empty '''
        if not self.config_path.exists():
            self.config_path.write_text(CONFIG_TEMPLATE, encoding='ascii')
            print(f'Created template configuration in {self.config_path.absolute()}')
        else:
            print(f'Configuration {self.config_path.absolute()} already exists')

        if not self.working_config_path.exists():
            FilterConfig({}).save_json(self.working_config_path)

        exe_esc = sys.executable.replace("'", r"'\''")
        if IS_FROZEN:
            cmd = f"'{exe_esc}' --run-filter"
        else:
            cmd = f"'{exe_esc}' -m git_smudge --run-filter"

        run_git(['config', 'filter.git-smudge.process', cmd])

        attributes = git_path('info/attributes')
        try:
            attribute_data = attributes.read_bytes()
        except FileNotFoundError:
            attribute_data = b''

        content = FileContent(attributes, attribute_data)
        text = content.get_text()

        insert = '* filter=git-smudge'
        if insert not in text:
            if text and not text.endswith('\n'):
                text += '\n'

            text += (
                f'# Added by `git-smudge setup`\n'
                f'{insert}\n'
            )
            content.set_text(text)
            attributes.write_bytes(content.get_binary())
            print(f'Inserted {insert!r} into {attributes}')
        print(f'Repository {self.worktree.absolute()} set up for git-smudge')

arg_parser = Parser(description=f'git_smudge version {VERSION}')
command = arg_parser.command

@command('init',
         help="Set up the repository / worktree to enable git-smudge and create an empty "
         "configuration if it doesn't exist")
@arg('-n', '--no-completion', action='store_true',
     help="Do not attempt to install bash-completion scripts")
def cmd_init(parser, args):
    if not args.no_completion:
        created, path = setup_completion(True)
        if created:
            print(f'Created bash-completion script for git-smudge in {path}')

    git_smudge = GitSmudge.from_git()
    git_smudge.setup()

@command('apply',
         help='Update the configuration from git-smudge.toml and apply changes to files')
@arg('-N', '--no-update-files',
     action='store_true',
     help="Apply the new configuration but do not update any files")
def cmd_apply(parser, args):
    git_smudge = GitSmudge.from_git()
    git_smudge.apply(not args.no_update_files)

@command('clean',
         help='Undo any changes made to files, as if an empty configuration were applied')
def cmd_clean(parser, args):
    git_smudge = GitSmudge.from_git()
    git_smudge.load_new_config({})
    git_smudge.apply()

@command('comment-styles',
         help='List all available values for `comment_style`')
def cmd_list_style(parser, args):
    for lang, (line, block, extensions) in LANG_MAP.items():
        extensions = ', '.join(extensions.split())
        print(f'{lang}, {extensions}:')
        if line:
            print(f'   {line[0]}LINE{line[1]}')
        if block:
            print(f'   {block[0]}BLOCK{block[1]}')
        print()

@command('comp', help='Reinstall the bash completion script')
def cmd_comp(parser, args):
    try:
        _, path = setup_completion(True)
        print(f'Set up completion in {path}')
    except OSError as e:
        print(f'Unable to install completion: {e}')

@command('edit', help='Edit the git-smudge configuration file')
@arg('-a', '--apply', action='store_true', help="Apply the new configuration after editing")
def cmd_edit(parser, args):
    git_smudge = GitSmudge.from_git()
    editor = run_git(['var', 'GIT_EDITOR']).stdout.strip()
    subprocess.run(f'{editor} git-smudge.toml', shell=True, cwd=git_smudge.config_path.parent, check=False)
    if args.apply:
        git_smudge.apply()
    else:
        print('Run `git smudge apply` to apply the new configuration', file=sys.stderr)

@command('diff', help='Show what changes have been applied to files')
@arg('-c', '--current', action='store_true',
     help="Compare to current content instead of cleaned content")
@arg('-p', '--preview', action='store_true',
     help="Show what changes would be applied with new configuration")
@arg('diffargs', nargs='*', help="Extra arguments to `git diff` (use '--' to pass options)")
def cmd_diff(parser, args):
    git_smudge = GitSmudge.from_git()
    git_smudge.diff(args.preview, args.current, args.diffargs)

def _getenv_path(var):
    if value := os.getenv(var):
        return Path(value)
    return None

def setup_completion(ignore_existing=False):
    if not (completion_user_dir := _getenv_path('BASH_COMPLETION_USER_DIR')):
        data_home = _getenv_path('XDG_DATA_HOME') or (Path.home() / '.local/share')
        completion_user_dir = data_home / 'bash-completion'

    completion_user_dir = completion_user_dir / 'completions'

    user_path = completion_user_dir / 'git-smudge'
    if not ignore_existing and user_path.exists():
        return False, user_path

    text = argcomplete.shellcode(['git-smudge'], True, 'bash', [], None)
    text += '\n\n_git_smudge() { _python_argcomplete "git-smudge"; }\n'

    # First, try to install it in global completion if we can
    data_dirs = os.getenv('XDG_DATA_DIRS') or '/usr/local/share:/usr/share'
    for dir in data_dirs.split(':'):
        if not dir:
            continue

        path = Path(dir) / 'bash-completion/completions/git-smudge'
        if not ignore_existing and path.exists():
            return False, path

        try:
            path.write_text(text)
            return True, path
        except OSError:
            pass

    completion_user_dir.mkdir(exist_ok=True, parents=True)

    try:
        user_path.write_text(text)
        return True, user_path
    except OSError:
        if ignore_existing:
            raise
        return False, None

def add_common_args(p):
    '''Add common arguments to an `argparse.ArgumentParser`'''
    p.add_argument(
        '-V', '--version', action='store_true',
        help='Shows version of git_smudge and exits')

    p.add_argument(
        '-D', '--debug', action='store_true',
        help='Show debugging output. Always set true if environment variable '
        'GIT_SMUDGE_DEBUG is set to "1"')

    p.add_argument(
        '--run-filter', action='store_true',
        help=argparse.SUPPRESS
    )

    p.add_argument(
        '--run-filter-inner', action='store_true',
        help=argparse.SUPPRESS
    )

def add_arguments_for_main(p):
    p.set_defaults(debug=False)
    add_common_args(p)

def setup_logging(debug):
    if os.getenv('GIT_SMUDGE_DEBUG') not in {None, '', '0'}:
        debug = True

    root = logging.getLogger()
    root.setLevel(logging.DEBUG if debug else logging.INFO)

    console_formatter = logging.Formatter('git-smudge: %(levelname)s: [%(name)s] %(message)s')
    console_handler = logging.StreamHandler(sys.stderr)
    console_handler.setFormatter(console_formatter)
    root.addHandler(console_handler)

def fix_comp_line():
    comp_line = os.getenv('COMP_LINE')
    comp_point = os.getenv('COMP_POINT') or ''
    if comp_line is not None:
        try:
            comp_point = int(comp_point)
        except ValueError:
            comp_point = len(comp_line)

        io = StringIO(comp_line)
        lex = shlex.shlex(io, posix=True)
        while True:
            split_pos = io.tell()
            tok = lex.read_token()
            if tok is None:
                return

            if tok == 'smudge':
                # If we found the word "smudge", then process the rest of the line past
                # the current token.
                split_pos = io.tell()
                break
            elif (tok,) in arg_parser.commands:
                # If we found a supported command, process the rest of the line including
                # the current token.
                break

        new_prefix = 'git-smudge '
        comp_point += len(new_prefix) - split_pos
        os.environ['COMP_LINE'] = new_prefix + comp_line[split_pos:]
        os.environ['COMP_POINT'] = str(comp_point)

def run_filter(inner):
    # HACK: On windows, git runs our filter process through 'sh.exe'. However since
    # 'sh.exe' can't just exec us, it has to stick around and wait for us to exit.
    # This is a problem, because it also holds a handle to the console, causing windows
    # to try to send all user input to 'sh' instead of 'git'. This means that running
    # 'git add -p' can hang while the filter is running.
    #
    # To work around this, we launch a separate process with a flag to actually run the
    # filter, then immediately exit so that 'sh.exe' exits. Git doesn't care if the
    # process that it launched exits as long as the pipe is still open.

    if not inner and sys.platform == 'win32':
        if IS_FROZEN:
            subargs = [sys.executable]
        else:
            subargs = [sys.executable, '-m', 'git_smudge']
        subargs.append('--run-filter')
        subargs.append('--run-filter-inner')
        subprocess.Popen(subargs)
        return

    set_binary_mode(sys.stdin.fileno())
    set_binary_mode(sys.stdout.fileno())

    setup_logging(False)
    git_smudge = GitSmudge.from_git()
    git_smudge.warn_config_newer()
    filter_gen = ConfigDispatchFilter(git_smudge.working_config)

    io = GitFilterIO(sys.stdin.buffer, sys.stdout.buffer, filter_gen)

    try:
        io.run_process()
    except EOFError:
        pass


def main(prog='git-smudge'):
    p = arg_parser.root_parser

    add_arguments_for_main(p)

    fix_comp_line()
    argcomplete.autocomplete(p)

    args = p.parse_args()

    if args.run_filter:
        run_filter(args.run_filter_inner)
        return

    if args.version:
        print(VERSION)
        return

    setup_logging(args.debug)

    arg_parser.dispatch(args)
