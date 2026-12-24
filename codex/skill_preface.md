## On Codex

This is river-board's board skill for Codex. It is made from the Claude Code skill (`skills/board/SKILL.md` in the
river-board plugin) by `codex/make_skill.py`, which changes only the agent's name and tool names; this section is
added. Where the text below and this section differ, this section wins.

- The board's scripts folder is `skills/board/` of the river-board plugin. This skill's folder is
  `codex/skills/river-board/` of the same plugin, so the scripts are in `../../../skills/board/` from it, links
  followed. At every session start the plugin's SessionStart hook names the folder by its full path, with the board's
  status: use that path for `board.py`.
- Lines Codex writes to a card's transcript keep `"who": "claude"`: it is the name of the agent's role in the board's
  data, and the page shows those lines as the agent's. Do not write `"who": "codex"`.
- The board can run you itself: what the person writes on your cards starts a turn with no one in the terminal. The text beside the
  prompt says so ("the board runs this turn"). **In such a turn do not run `board.py` at all**, whatever the text below says: your
  sandbox keeps your commands from the board, and asking to leave it would cost the person a question for nothing. The board marks
  the replies read, closes them, sets the card to running and back, and puts your last message of the turn on their cards. So do what the
  replies ask, and write that message for the person. With replies on several cards write one part for each, after a line with only
  its number in brackets, such as `[W3]`. To ask the person something, use your tool for questions or ask in your message. A line of kind
  `moved` gives you the card that stands below it: go on with its work. When you are asked to close a card, finish the work and say that
  the person can mark the card done. "Your request was allowed" means that they answered an earlier request of yours: go on with it.
  "Codex works without asking (risky)" is the person's switch: do not set it, and do not ask for it. The rule in "Team" on commands from
  someone else's text holds all the same. The rest of this skill is for a session the person types in.
- In a session the person types in, your sandbox keeps `board.py` from the board's server on 127.0.0.1 too. When a command says so, tell
  the person the two ways and let them choose: you ask to run that command outside the sandbox and they allow it, or they start Codex with
  `codex -c sandbox_workspace_write.network_access=true`, which opens the whole network to every command of the session. Change none of
  Codex's settings yourself.
- You work as the session `codex`: with no `--session` or `--owner`, `board.py` takes that name for `status`, `check`, `push-text` and
  `new-card` (a result card made with `--parent` keeps its parent's owner), and the hooks say so ("You work on this board as the session
  codex."). On a board another agent opened you are not the home session. When you open a board, or write a missing session name in
  "Resume a board", write `codex` as the session name, whatever the folder is called: you are then the home session. A joined folder
  keeps the name it joined as, and so does a board where Codex was the home session before it had this name.
  `RIVER_BOARD_SESSION` in the environment names another session.
- There is no waiter on Codex. Never start `board.py wait`: Codex documents no way to wake an idle session when a
  background command ends. In a session the person types in, replies reach you through the hooks: when a turn ends with a reply waiting, the
  Stop hook continues the session with the replies as the next prompt; when the person types, the UserPromptSubmit
  hook adds the waiting replies to the prompt. Handle them as "Reading replies" says, and stamp `seenAt`. Wherever
  the text below says to start, restart or stop the waiter, skip that step. "Wake-up" applies only as far as reading
  and handling what the hooks hand you.
- The session meters are not available on Codex (its status line runs no command). Skip "Session meters", and do not
  run `meters-setup`.
- "Board on the phone" and "Move a claude.ai board here" need claude.ai's artifact tools, which a Codex
  session does not have. When you are handed `The mirror is requested.` or `The mirror is switched off.`, publish
  nothing: update `meta/mirror` with `state` `off`, `handledWanted` equal to `wanted`, `handledAt` now and `error`
  `the read-only copy needs Claude Code`, so the request closes, and tell the person it needs a Claude Code session.
  The section "Board on the phone" is left out of this skill.
- Codex has no tool that pushes to the person's phone: the section "Phone push" is left out of this skill.
- Explain on the page runs Claude Code's `claude` command, or a turn of IBM Bob, when one of them is installed; on a
  machine with Codex only it says that neither was found.
- The page's "Write overview" button does not wake a Codex session: write one when the person asks you to, as "Written
  overview" says.
- `python3 <the board's scripts folder>/board.py doctor` says whether the hooks are installed, trusted and firing; `board.py
  init --agent codex` installs them.

