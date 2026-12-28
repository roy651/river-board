# A look at the one line on a real Windows machine, in Git Bash, with a stand-in bob made as npm makes it.
set -u
here=$(pwd)
work=$RUNNER_TEMP/look
work=$(cygpath -u "$work")
mkdir -p "$work/bin" "$work/bob" "$work/web shop"
export FAKE_BOB=$(cygpath -w "$work/bob")
[ -f "$work/bob/plan.json" ] || echo '{"version": "2.2.0", "hooks": false, "turns": []}' >"$work/bob/plan.json"
python=$(cygpath -w "$(command -v python)")
printf '@ECHO off\r\n"%s" "%s" %%*\r\n' "$python" "$(cygpath -w "$here/tests/fake_bob.py")" >"$work/bin/bob.cmd"
printf '#!/bin/sh\nexec "%s" "%s" "$@"\n' "$(cygpath -m "$python")" "$(cygpath -m "$here/tests/fake_bob.py")" >"$work/bin/bob"
export PATH="$work/bin:$PATH" RIVER_BOARD_NO_BROWSER=1 RIVER_BOARD_DIGEST_CARD=off
source=$work/source
if [ "$1" != uninstall ]; then
  rm -rf "$source"; cp -r "$here" "$source"
  if [ "$1" = mended ]; then
    sed -i 's/^import termios$/termios = None/; s/^    except OSError:$/    except (OSError, AttributeError):/' "$source/skills/board/board_install.py"
  fi
  (cd "$source" && git add -A >/dev/null 2>&1; git -c user.name=t -c user.email=t@example.com commit -q --allow-empty -m "look")
fi
export RIVER_BOARD_SOURCE=$(cygpath -m "$source")
cd "$work/web shop"
if [ "$1" = uninstall ]; then
  cat "$here/install.sh" | sh -s -- --uninstall --yes; echo "exit $?"
  ls -la ~/.river-board ~/.river-board/app ~/.bob ~/.bob/plugins 2>&1
  exit
fi
cat "$here/install.sh" | sh -s -- --agent bob --dry-run; echo "exit $?"
cat "$here/install.sh" | sh -s -- --agent bob --no-open; echo "without a terminal: exit $?"
cat "$here/install.sh" | sh -s -- --agent bob --yes --no-open; echo "exit $?"
find ~/.river-board ~/.bob "$work/web shop" -maxdepth 4 2>/dev/null | grep -v "/app/plugins/river-board/" | head -60
cat ~/.bob/plugins/river-board/hooks/hooks.json 2>/dev/null
echo "--- the line again"
cat "$here/install.sh" | sh -s -- --agent bob --yes --no-open; echo "exit $?"
ls -la ~/.river-board
