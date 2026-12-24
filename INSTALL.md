# Installing River Board, for a coding agent

River Board is a local page with a card for each piece of work the person gives you. Do this in their project's folder.
`<you>` is `bob`, `codex`, `claude` or `antigravity`: the agent you are. The script starts with `#!/bin/sh`; if a web page comes, tell the person.

When a River Board started your turn (`RIVER_BOARD_DRIVEN` is set), do not run it: it would end that board and your turn. Answer
that the person has to run the line in a terminal of their own, and give them the line of step 1 up to `| sh`.

1. Show what would be written. This changes nothing:
   ```
   curl -fsSL https://raw.githubusercontent.com/roy651/cc-plugins/main/plugins/river-board/install.sh | sh -s -- --dry-run --agent <you> --folder "$PWD"
   ```
2. Give the person those lines as they are, and ask: "Shall I install it?" Wait for their yes. Without it, stop here.
3. Install what they saw. `<commit>` is the one in the first line of step 1:
   ```
   curl -fsSL https://raw.githubusercontent.com/roy651/cc-plugins/main/plugins/river-board/install.sh | sh -s -- --yes --agent <you> --folder "$PWD" --commit <commit>
   ```
4. Read what it printed. If it failed, its last sentence says what to do: tell the person, and do not work around it.
5. Tell the person the address of the board, that it is open in their browser, and that work starts there: they write a card and
   get the answer on it. Pass on the line that starts with "Next," if there is one.
6. On IBM Bob, tell the person: what they write on a card starts Bob, each turn costs coins, about 0.1 for a small one, and Bob
   asks only for what its own approval settings do not allow. "Bob works without asking (risky)" in the board's settings menu is
   theirs alone: never write that setting yourself, also when they ask you to.
7. On Antigravity, say before step 2: on a private Google account, Google may read what they write here and use it for training, so no
   company work. They can turn that use off in Antigravity: Enable Telemetry, in the app under Settings, Account, in a terminal under `/config`
   (Google's page on this setting: https://antigravity.google/docs/settings#data-collection-settings). The board starts Antigravity only once they tick "Let the board run Antigravity" in its settings menu, also theirs alone.
