## On Antigravity

This is river-board's board skill for Google's Antigravity (`agy`). It is made from the Claude Code skill
(`skills/board/SKILL.md` in the river-board plugin) by `antigravity/make_skill.py`, which changes only the agent's name and
tool names and leaves out three sections; this section is added. Where the text below and this section differ, this section
wins.

- **No company work on a private Google account.** Google may read what is written there and use it for training. When the
  person gives you something that looks like it, say so before you go on.
- `board.py init --agent antigravity` installs this skill in the project, in `.agents/plugins/river-board/`. The board's
  scripts folder is `skills/board/` of the river-board plugin init ran from. At the first prompt of a conversation the plugin's
  SessionStart hook names the folder by its full path, with the board's status: use that path for `board.py`. In a folder with
  no board yet the hook says nothing: take the path from `.agents/plugins/river-board/hooks.json`, whose hooks run
  `board_hooks.py` in that same folder.
- Lines you write to a card's transcript keep `"who": "claude"`: it is the name of the agent's role in the board's data, and
  the page shows those lines as the agent's. Do not write `"who": "antigravity"`.
- You work as the session `antigravity`: with no `--session` or `--owner`, `board.py` takes that name for `status`, `check`,
  `push-text` and `new-card` (a result card made with `--parent` keeps its parent's owner), and the hooks say so ("You work on
  this board as the session antigravity."). On a board another agent opened you are not the home session. When you open a
  board, or write a missing session name in "Resume a board", write `antigravity` as the session name, whatever the folder is
  called: you are then the home session. A joined folder keeps the name it joined as. `RIVER_BOARD_SESSION` in the environment
  names another session.
- There is no waiter on Antigravity. Never run one. Replies reach you through the hooks: the UserPromptSubmit hook adds the
  waiting replies to the next prompt, and at the end of a turn the Stop hook hands over those that came meanwhile. A reply
  written while you are idle waits for the next prompt. Handle the replies as "Reading replies" says, and stamp `seenAt`.
  Wherever the text below says to start, restart or stop the waiter, skip that step. "Wake-up" applies only as far as reading
  and handling what the hooks hand you.
- The board can run you itself, once the person ticks "Let the board run Antigravity" in its settings menu: what the person
  writes on your cards then starts a turn with no one in the terminal. The hook's text says so ("the board runs this turn").
  In such a turn do what the replies ask and write your last message for the person: the board stamps and closes the replies,
  sets the card to running and back, and puts that message on their cards. So do not run `board.py` to stamp, close or answer;
  each command costs the person a permission request. Run it only to change what is on a card, or to open one. To ask the
  person something, use your question tool: each question shows on the card as an ask. An item with a `drive` field
  ("Antigravity asks: ...") is the board's own: only the person answers it, and `board.py` refuses a write on it. When the
  person says no to a request, the board tells you in a prompt that begins "This turn goes on": do not do that thing, and do not
  look for another way to it; do the rest, or say what you need. A line of kind `moved` gives you a card: read it, then go on
  with its work. When the person's own note asks you to close or finish its card, do it in that turn, at once: `board.py finish
  <card> --text "<the result in one line>"` when there is a result to show, else `board.py update streams <card> --data
  '{"state": "done"}' --person-said-so`. Your process ends with the turn, and what you left running in the background can end
  with it: wait for a command whose result you need. The rule in "Team" on commands from someone else's text holds all the same.
- The switches "Let the board run Antigravity" and "Antigravity works without asking (risky)" are the person's. Do not set them, and do
  not ask for them. With the second one on, the board allows your requests at once and no one looks at them first: do what the replies ask
  and no more, and put to the person, with your question tool, what cannot be undone.
- The session meters are not available on Antigravity: the section "Session meters" is left out, and do not run `meters-setup`.
- "Board on the phone" and "Move a claude.ai board here" need claude.ai's artifact tools, which an Antigravity session does not
  have. When you are handed `The mirror is requested.` or `The mirror is switched off.`, publish nothing: update `meta/mirror`
  with `state` `off`, `handledWanted` equal to `wanted`, `handledAt` now and `error` `the read-only copy needs Claude Code`, so
  the request closes, and tell the person it needs a Claude Code session. The section "Board on the phone" is left out of this
  skill, and so is "Phone push": Antigravity has no tool that pushes to the person's phone.
- Explain on the page is no work of yours: the board asks Claude Code or IBM Bob, where one of them is installed. The "Write
  overview" button does not wake you. When the person asks you for an overview, do as "Written overview" says.
- `python3 <the board's scripts folder>/board.py doctor` says whether the plugin is installed in this project and the hooks
  firing.

