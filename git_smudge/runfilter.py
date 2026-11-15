import sys
import subprocess
from .config import ConfigDispatchFilter
from .git_filter_io import GitFilterIO, set_binary_mode
from .cli import GitSmudge, setup_logging

def main():
    # HACK: On windows, git runs our filter process through 'sh.exe'. However since
    # 'sh.exe' can't just exec us, it has to stick around and wait for us to exit.
    # This is a problem, because it also holds a handle to the console, causing windows
    # to try to send all user input to 'sh' instead of 'git'. This means that running
    # 'git add -p' can hang while the filter is running.
    #
    # To work around this, we launch a separate process with a flag to actually run the
    # filter, then immediately exit so that 'sh.exe' exits. Git doesn't care if the
    # process that it launched exits as long as the pipe is still open.

    args = sys.argv[1:]
    if args and args[0] == '--run':
        del args[0]
    elif sys.platform == 'win32':
        subprocess.Popen(
            [sys.executable, '-m', 'git_smudge.runfilter', '--run'] + args)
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

if __name__ == '__main__':
    main()
