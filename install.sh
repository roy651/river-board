#!/bin/sh
# Installs or updates River Board for the coding agents on this machine: IBM Bob, Codex, Claude Code, Antigravity.
# In your project's folder:
#
#   curl -fsSL https://raw.githubusercontent.com/roy651/river-board/main/install.sh | sh
#
# Options go behind "sh -s --", for example:  ... | sh -s -- --dry-run
#
#   --dry-run         say what it would do, and change nothing
#   --yes             do not ask
#   --agent <name>    only this one: bob, codex, claude or antigravity
#                     can be given more than once
#   --join <link>     the board joins the team of this invite link. The link is a secret: run the line yourself
#   --folder <path>   the project to open a board for, in place of this folder
#   --icon            make an icon for the page with all your boards, without asking
#   --no-open         do not open the browser
#   --commit <id>     install only when this is the commit that comes, as a dry run showed it
#   --app <path>      where River Board's files go, in place of ~/.river-board/app
#   --uninstall       take River Board out again. Your boards stay.
#
# On Windows it is for IBM Bob, in Git Bash, which comes with Git for Windows (https://git-scm.com/download/win), not in PowerShell or cmd.
# There download this file, look at it, and run it in your project's folder: sh ~/river-board-install.sh --agent bob
#
# This script finds python3 and fetches River Board into a temporary folder. The rest is in
# skills/board/board_install.py: it says what it will write, and asks before it writes anything.
# No sudo, no change to your shell's files, nothing sent anywhere.

set -eu

source=${RIVER_BOARD_SOURCE:-https://github.com/roy651/river-board}
patience=${RIVER_BOARD_PATIENCE:-60} # seconds for git, before the archive is tried
installer=skills/board/board_install.py

stop() {
  printf '%s\n' "$1" >&2
  exit 1
}

# On a Mac without Apple's command line tools, /usr/bin/git and /usr/bin/python3 only open a window that offers the tools.
works() {
  found=$(command -v "$1") || return 1
  case "$(uname -s) $found" in
    "Darwin /usr/bin/"*) xcode-select -p >/dev/null 2>&1 ;;
  esac
}

# On Windows python3 is often only a stand-in that opens the Microsoft Store, and Python itself is python or py.
find_python() {
  python=python3
  case "$(uname -s)" in
    MINGW* | MSYS* | CYGWIN*) windows=yes ;;
    *)
      works python3
      return
      ;;
  esac
  # -X utf8: the path can have letters that the machine's old code page has not. A Python that is too old is taken for the sentence only.
  old=''
  for name in python3 python py; do
    if python=$("$name" -X utf8 -c 'import sys; sys.stdout.write(sys.executable.replace(chr(92), "/")); sys.exit(sys.version_info < (3, 9))' 2>/dev/null </dev/null) && [ -n "$python" ]; then
      return
    fi
    old=${old:-$python}
  done
  python=$old
  [ -n "$python" ]
}

# within <seconds> <command>: ends a command that takes longer.
within() {
  "$python" -c 'import subprocess, sys
try:
    sys.exit(subprocess.run(sys.argv[2:], timeout=float(sys.argv[1])).returncode)
except subprocess.TimeoutExpired:
    sys.exit("no answer within " + sys.argv[1] + " seconds")' "$@"
}

# git asks nothing: no password, no window of a password store, and no ssh question where a setting turns GitHub's address to ssh.
fetch_with_git() {
  works git &&
    GIT_TERMINAL_PROMPT=0 GIT_ASKPASS=true GIT_SSH_COMMAND='ssh -o BatchMode=yes -o ConnectTimeout=15' \
      within "$patience" git -c credential.helper= clone --quiet --depth 1 "$source" "$temporary/copy" 2>"$temporary/error"
}

fetch_archive() {
  rm -rf "$temporary/copy"
  mkdir "$temporary/copy"
  curl -fsSL --connect-timeout 15 --max-time 300 "$source/archive/HEAD.tar.gz" -o "$temporary/copy.tar.gz" 2>"$temporary/error" || return 1
  if head -c 500 "$temporary/copy.tar.gz" | LC_ALL=C grep -aqiE '<(!doctype|html)'; then
    echo "a web page came in its place, as a proxy or a sign-in page sends it" >"$temporary/error"
    return 1
  fi
  tar -xzf "$temporary/copy.tar.gz" -C "$temporary/copy" --strip-components 1 2>"$temporary/error"
}

main() {
  # The invite link after --join is a secret, and others on this machine can list the arguments of a process. This shell has it
  # there while it runs, since the person typed it. It goes no further: it is taken out here, and the installer reads it from
  # its standard input.
  link=''
  left=$#
  while [ "$left" -gt 0 ]; do
    argument=$1
    shift
    left=$((left - 1))
    case $argument in
      --join)
        [ "$left" -gt 0 ] || stop "Nothing was changed: --join needs the invite link behind it."
        link=$1
        shift
        left=$((left - 1))
        ;;
      --join=*)
        link=${argument#--join=}
        argument=--join
        ;;
    esac
    set -- "$@" "$argument"
  done

  windows=''
  find_python ||
    stop "River Board needs python3, and it is not on this machine. Install it from https://www.python.org/downloads${windows:+ (tick \"Add python.exe to PATH\" there, and open a new Git Bash after it)}, then run this line again."
  "$python" -c 'import sys; sys.exit(sys.version_info < (3, 9))' ||
    stop "River Board needs Python 3.9 or later, and python3 here is $("$python" --version 2>&1). Install a newer one from https://www.python.org/downloads, then run this line again."

  temporary=$(mktemp -d "${TMPDIR:-/tmp}/river-board.XXXXXX")
  trap 'rm -rf "$temporary"' EXIT
  trap 'exit 130' HUP INT TERM

  echo "Fetching River Board to look at what is needed..."
  fetch_with_git || fetch_archive ||
    stop "River Board could not be fetched from $source ($(tail -n 1 "$temporary/error")). Check the connection, then run this line again."
  [ -f "$temporary/copy/$installer" ] ||
    stop "What came from $source is not River Board with an installer. Try again later."

  # A Python for Windows cannot open /dev/tty. There the terminal is its standard input, and the link comes in its environment, which
  # only the person's own programs can read. The installer takes it out before it starts anything.
  if [ -n "$windows" ] && (: </dev/tty) 2>/dev/null; then
    # What was typed while it fetched is no answer to the question. The sh of Git Bash is bash, which knows -t.
    # shellcheck disable=SC3045
    while read -r -t 0.1 _; do :; done </dev/tty
    RIVER_BOARD_LINK=$link "$python" -B "$temporary/copy/$installer" --archive "$temporary/copy.tar.gz" --terminal "$@" </dev/tty
    return
  fi

  # printf is part of the shell, so this starts no other process with the link in its arguments.
  printf '%s\n' "$link" | "$python" -B "$temporary/copy/$installer" --archive "$temporary/copy.tar.gz" "$@"
}

# A download that breaks off runs nothing: the shell reads to the closing brace first. The script itself is on the standard
# input, so nothing it starts may read there.
{ main "$@" </dev/null; }
