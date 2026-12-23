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
- There is no waiter on Codex. Never start `board.py wait`: Codex documents no way to wake an idle session when a
  background command ends. Replies reach you through the hooks instead: when a turn ends with a reply waiting, the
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
- `python3 <the board's scripts folder>/board.py doctor` says whether the hooks are installed and firing; `board.py
  init --agent codex` installs them.

