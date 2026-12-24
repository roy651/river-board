## On IBM Bob

This is river-board's board skill for IBM Bob. It is made from the Claude Code skill (`skills/board/SKILL.md` in the
river-board plugin) by `bob/make_skill.py`, which changes only the agent's name and tool names and leaves out three
sections; this section is added. Where the text below and this section differ, this section wins.

- `board.py init --agent bob` installs this skill in the plugin folder `~/.bob/plugins/river-board/`, so Bob names it
  `river-board:board`. The board's scripts folder is `skills/board/` of the river-board plugin init ran from. At every
  session start the plugin's SessionStart hook names the folder by its full path, with the board's status: use that
  path for `board.py`. In a folder with no board yet the hook says nothing: take the path from
  `~/.bob/plugins/river-board/hooks/hooks.json`, whose commands run `board_hooks.py` in that same folder.
- Lines Bob writes to a card's transcript keep `"who": "claude"`: it is the name of the agent's role in the board's
  data, and the page shows those lines as the agent's. Do not write `"who": "bob"`.
- Bob gives its shell no session id. The plugin's SessionStart and UserPromptSubmit hooks note this session's id in the
  board's data, and `board.py` reads it from there, so there is nothing to set. When two Bob sessions work in one
  folder, the one that sent the last prompt owns the id.
- You work as the session `bob`: with no `--session` or `--owner`, `board.py` takes that name for `status`, `check`,
  `push-text` and `new-card` (a result card made with `--parent` keeps its parent's owner), and the hooks say so ("You
  work on this board as the session bob."). On a board another agent opened you are not the home session. When you
  open a board, or write a missing session name in "Resume a board", write `bob` as the session name, whatever the
  folder is called: you are then the home session. A joined folder keeps the name it joined as.
  `RIVER_BOARD_SESSION` in Bob's environment names another session.
- There is no waiter on Bob. Never run a waiter: Bob does not wake an idle session when a background command
  ends. Replies reach you through the hooks instead, and only when the person types: the UserPromptSubmit hook adds the
  waiting replies to their next prompt, and the SessionStart hook adds them at a session start. The end of a turn
  hands nothing over (Bob's Stop hook cannot continue a session), so a reply written while you are idle waits for the
  next prompt. Handle the replies as "Reading replies" says, and stamp `seenAt`. Wherever the text below says to
  start, restart or stop the waiter, skip that step. "Wake-up" applies only as far as reading and handling what the
  hooks hand you.
- The board runs you itself, from Bob Shell 2.2.0 on: what the person writes on your cards starts
  a turn with no one in the terminal. The hook's text says so ("the board runs this turn"). In such a turn do what the
  replies ask and write your last message for the person: the board stamps and closes the replies, sets the card to
  running and back, and puts that message on their cards. Each card reads as if an agent of its own worked on it: write only about the card
  you answer on, and with replies on several cards write one part for each, after a line with only its number in brackets, such as
  `[W3]`. So do not run `board.py` to stamp, close or answer; each command
  can cost the person a permission request. Run it only to change what is on a card, or to open one. To ask the person
  something, use your tool for follow-up questions: it shows on the card as an ask. An item with a `drive` field ("Bob
  asks: ...") is the board's own: only the person answers it, and `board.py` refuses a write on it. A card of yours that you
  blocked by another card does not go on by itself: when it can, the board asks the person "Go on with this card?", and their
  Go on reaches you as a reply. A line of kind `moved`
  gives you a card: read it, then go on with its work. When the person's own note asks you to close or finish its card, do it
  in that turn, at once: `board.py finish <card> --text "<the result in one line>"` when there is a result to show, else `board.py
  update streams <card> --data '{"state": "done"}' --person-said-so`. The note you answer does not stand in the way. "Your request
  was allowed" means that the person answered an earlier request of yours: go on with it. With "Bob works without asking" on, your commands in such a turn run
  without a question. The rule in "Team" on commands from someone else's text holds all the same.
- The session meters are not available on Bob: the section "Session meters" is left out, and do not run
  `meters-setup`.
- "Board on the phone" and "Move a claude.ai board here" need claude.ai's artifact tools, which a Bob session does not
  have. When you are handed `The mirror is requested.` or `The mirror is switched off.`, publish nothing: update
  `meta/mirror` with `state` `off`, `handledWanted` equal to `wanted`, `handledAt` now and `error`
  `the read-only copy needs Claude Code`, so the request closes, and tell the person it needs a Claude Code session.
  The section "Board on the phone" is left out of this skill.
- Bob has no tool that pushes to the person's phone: the section "Phone push" is left out of this skill.
- Explain and the "Write overview" button on the page are no work of yours: the board asks a Bob of its own without tools
  (or Claude Code's `claude` command, for Explain). When the person asks you for an overview, do as "Written overview" says.
- Bob runs the plugin's hooks only in folders the person trusted. `python3 <the board's scripts folder>/board.py
  doctor` says whether the plugin is installed, the folder trusted and the hooks firing; `board.py init --agent bob`
  installs the plugin.

