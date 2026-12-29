# Installing River Board, for a coding agent

River Board is a local page with a card for each piece of work the person gives you. Do this in their project's folder.
`<you>` is `bob`, `codex`, `claude` or `antigravity`: the agent you are. The script starts with `#!/bin/sh`; if a web page comes, tell the person. On a company's machine, ask the person first whether they may install it. Never install or update an agent, such as Bob, yourself. On Windows, in Git Bash of [Git for Windows](https://git-scm.com/download/win), do not pipe it: run `curl -fsSL https://raw.githubusercontent.com/roy651/river-board/main/install.sh -o ~/river-board-install.sh`, let the person look at the file, and write `sh ~/river-board-install.sh` in the steps for all from `curl` to `sh -s --`. From PowerShell, in the project's folder and without `--folder`: `& "$env:ProgramFiles\Git\bin\bash.exe" -c '<the line>'`.

When a River Board started your turn (`RIVER_BOARD_DRIVEN` is set), do not run it: it would end that board and your turn. Answer
that the person has to run the line in a terminal of their own, and give them the line of step 1 up to `| sh`, on Windows https://github.com/roy651/river-board/blob/main/docs/reference.md#on-windows.

1. Show what would be written. This changes nothing:
   ```
   curl -fsSL https://raw.githubusercontent.com/roy651/river-board/main/install.sh | sh -s -- --dry-run --agent <you> --folder "$PWD"
   ```
2. Give the person those lines as they are, and ask: "Shall I install it, and do you want an icon for it too?" Without a yes, stop
   here. A line with `--join` holds a secret link: do not run it, let the person run it in a terminal.
3. Install what they saw. `<commit>` is the one in the first line of step 1. For the icon add `--icon`:
   ```
   curl -fsSL https://raw.githubusercontent.com/roy651/river-board/main/install.sh | sh -s -- --yes --agent <you> --folder "$PWD" --commit <commit>
   ```
4. Read what it printed. If it failed, its last sentence says what to do: tell the person, and do not work around it.
5. Tell the person the address of the board, that it is open in their browser, and that work starts there: they write a card and
   get the answer on it. Pass on the line that starts with "Next," if there is one, and the one on `river-board`, the page with all boards.
6. On IBM Bob, tell the person: what they write on a card starts Bob, each turn costs coins, about 0.1 for a small one, and Bob
   asks only for what its own approval settings do not allow. On Antigravity or Codex: it starts that agent, and uses up some of their quota.
7. "Bob works without asking (risky)" in the board's settings menu, and the same line for Antigravity and Codex, are the person's
   alone: never write that setting yourself, also when they ask you to.
