<p align="center">
  <img src="skills/board/icon.svg" width="96" height="96" alt="River Board icon">
</p>

<h1 align="center">River Board</h1>

<p align="center">Every stream of work, one place to steer.</p>

<p align="center">
  <a href=".claude-plugin/plugin.json"><img alt="Version" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2Froy651%2Friver-board%2Fmain%2F.claude-plugin%2Fplugin.json&query=%24.version&label=version&color=3b3fc4"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue"></a>
  <img alt="Claude Code plugin" src="https://img.shields.io/badge/Claude%20Code-plugin-d97757">
</p>

<p align="center">
  <img src="docs/media/river-board.gif" width="900" alt="A demo board with five cards. The person picks the recommended launch date on W3 and presses Send. The card shows running, then its update arrives. The parked card W5 comes due, moves to the top with a new decision, and the need-you count goes back to one.">
</p>

<p align="center"><sub>A demo board. Your pick on W3 wakes the session, which answers on the card. Then the parked W5 comes due and asks for you.</sub></p>

## Quick start

Paste this line in a terminal, in your project's folder:

```
curl -fsSL https://raw.githubusercontent.com/roy651/river-board/main/install.sh | sh
```

It finds [IBM Bob](#ibm-bob), [Antigravity](#antigravity), [Codex](#codex) and [Claude Code](#claude-code), says what it will write, and asks once. Then the board
of this folder opens in your browser. The same line again updates River Board. It needs `python3` (3.9 or later) on macOS or Linux, uses
no sudo and leaves your shell's files alone. To look first, end the line with `sh -s -- --dry-run`. To take it out, with
`sh -s -- --uninstall`: your boards stay. With a team's invite, `sh -s -- --join <link>` also joins the team. A new board shows the first steps for your agent. A board stays out of your git repository. More in [Install](docs/reference.md#install), also the steps by hand.

**On Windows** it is for IBM Bob, and takes three lines: download the script, look at it, run it. Type them in Git Bash, which comes with
[Git for Windows](https://git-scm.com/download/win), in your project's folder, not in PowerShell or cmd:

```
curl -fsSL https://raw.githubusercontent.com/roy651/river-board/main/install.sh > ~/river-board-install.sh
less ~/river-board-install.sh
sh ~/river-board-install.sh --agent bob
```

The file starts with `#!/bin/sh`. When a web page stands in it, stop there. The same three update River Board, and `sh ~/river-board-install.sh --uninstall` takes it out. On a company's machine, ask first whether you may install it. Bob updates itself when it
starts in a terminal, also when the board's Sign in opens it there. The installer does not start it. It was tried on Windows with a stand-in for Bob. See [On Windows](docs/reference.md#on-windows).

**All your boards on one page**: type `river-board`, or open River Board's icon, which the installer offers to make. The page shows each
board with what needs you, the agents on this machine, and a button for a new board. More in
[Start page](docs/reference.md#start-page).

### IBM Bob

Or tell Bob: "Install River Board: read https://raw.githubusercontent.com/roy651/river-board/main/INSTALL.md
and follow it."

Write the first card: what Bob should do in this project. Bob answers on the card, with no terminal.

**What you write on a card starts Bob. Each turn costs coins, about 0.1 for a small one, and Bob asks you only for what its own
approval settings do not allow.** You set those in "Tool Auto-approval" in the IBM Bob app's Settings, or `approval` in
`~/.bob/settings/settings.json` where there is no app.

The board runs Bob from Bob Shell 2.2.0 on. With 2.0 or 2.1, Bob reads a card at your next prompt in a terminal:
start `bob` in the project's folder, trust the folder when Bob asks, and type `/river-board:board open`. More in
[Bob](docs/reference.md#bob).

### Antigravity

Google's Antigravity (`agy`, 1.6 or later). The line above connects it to this folder's board only. What you write on a card of its tab
starts it, and uses up some of your quota. It asks you before commands and changes, unless you tick "Antigravity works without
asking (risky)" in the board's settings menu. More in [Antigravity](docs/reference.md#antigravity).

On a private Google account, Google may read what you write there and use it for training, so put no company work there. You can turn that use off in Antigravity: Enable Telemetry, in the app under Settings, Account, in a terminal under `/config` ([Google's page on this setting](https://antigravity.google/docs/settings#data-collection-settings)).

### Codex

OpenAI's Codex CLI, 0.180 or later. What you write on a card of the session `codex` starts it, and uses up some of your plan's limits. In a
folder it does not know, the board asks you once whether Codex may work there. It then works in its sandbox, and asks you on the card for
what the sandbox does not allow, such as the network. More in [Codex](docs/reference.md#codex).

In a session you type in, Codex's sandbox keeps `board.py` from the board on this machine. There are two ways, and the choice is yours: let
Codex run `board.py` outside the sandbox when it asks, or start it with `codex -c sandbox_workspace_write.network_access=true`, which opens the
whole network to every command of that session. At its first start Codex asks "Folder access", whether you trust the folder, then "Hooks need
review", whether you trust river-board's three hooks. Then type `$river-board open`.

### Claude Code

The line above runs Claude Code's own install. You can run it yourself:

```
claude plugin install river-board --marketplace roy651/river-board
```

A session that was already running loads it with `/reload-plugins`. A new session needs nothing. Then, in a session in your
project's folder, type `/board open` (full form `/river-board:board`). The session offers the work streams it would put on the
board and opens the page. From then on a new session in that folder shows on the page by itself: press Connect, and nothing is typed in it. Pick an option or write a reply, and press "Send to Claude": while the header says "listening", your reply wakes the
session with nothing typed in the chat.

Updates: turn on auto-update once (`/plugin`, the Marketplaces tab, `river-board`, or `cc-plugins` when you installed it from there), and Claude Code installs new
versions by itself. See [Updates](docs/reference.md#updates). What changed in each version: [CHANGELOG.md](CHANGELOG.md).

### Without Claude Code

Missing on a machine with only Codex or Bob: the board on your phone with its pushes, and the session meters. On Codex alone
also Explain, and a written overview is not started by its button: ask your session for one. With Bob each of
the two is a turn that costs coins.

## Why

A session that runs several streams of work reports on all of them in one chat. Its questions scroll away under the
next report, and it gets hard to see which stream needs you, and for what. One session per stream does not fix it:
it makes more chats to watch, each asking in its own scrollback.

The board moves that exchange to one page beside your sessions. Each stream is a card with its state and what is
new, each thing that needs you is an item with its options, and you answer per item. Your reply wakes the session
that owns the card.

## Features

- **What needs you, first.** A chip in the header counts the items that need you, and their cards come first. A
  decision shows its options with Claude's recommendation. An action shows the exact command with a Copy button.
  See [What you get](docs/reference.md#what-you-get).

  <img src="docs/media/board-needs-you.png" width="800" alt="The stacked view with three need-you cards first: the Website launch card open on a decision with three options and Claude's recommendation, a reply box and the button Send to Claude.">

- **Replies that wake the session.** While the header says "listening", Send wakes the session with nothing typed in
  the chat. The card shows when Claude has read your reply and when it is working on it.

- **Parking and reminders.** A card that waits on a date or a check is parked, with what it waits on and when. It
  comes back on its own when that time comes: the session wakes, runs the check or asks you, and the card returns
  with its news. Park a card yourself with "Remind me". See [Reminders](docs/reference.md#reminders).

  <img src="docs/media/board-parked.png" width="800" alt="The board's header with the need-you count and how much of its week Claude has used (41 percent), above six cards. The last, Docs refresh, is open and parked: waiting on the team review, due on a date.">

- **Recurring checks with result cards.** Standing instructions on a schedule: every few hours, daily or weekly. A
  quiet run adds one line to the card. A run with findings opens a result card, such as W2.1, for you to read and
  answer. See [Recurring cards](docs/reference.md#recurring-cards).

  <img src="docs/media/board-recurring.png" width="800" alt="A result card, W2.1, with a table of weekly metrics, above its recurring card W2, which lists its last three runs on its Summary tab.">

- **An id for every ask.** W20.10-D23 is a decision on card W20.10. It stands before the ask's title, and the search box
  and the page's address open it. See [The id of an ask](docs/reference.md#the-id-of-an-ask).

- **A morning digest.** Each morning the board's server, not a session, opens a card with what you have not read,
  the asks waiting on you, what is due in the next 24 hours and the cards that stalled. One button, Read, finishes it. On a team it adds a Team
  part: your deadlines that are near or past, and teammates' cards that moved. See
  [Morning digest](docs/reference.md#morning-digest).

- **Blocked cards.** A blocked card says who or what it waits on, with a link: "blocked by W20.10". A session's card that waits
  on another card, or on one of your answers, goes on by itself when that is there. Block a card yourself by another card,
  yours or a teammate's, and it comes back to Needs you with Unblock when that card is done. See
  [Blocked cards](docs/reference.md#blocked-cards).

- **You finish the cards.** When its work is done, a session puts the result on the card with one button, Read. Your press
  makes it done. Open a done card again from its Actions menu. See [Finished cards](docs/reference.md#finished-cards).

- **Keep what should not get lost.** "Save as knowledge..." on an answered decision, a finished card or a line of the chat puts it in a drawer: rules, decisions, recipes, findings. Your rules are
  given to every session at its start, whatever agent it is. Nothing is kept without your yes. See [Knowledge](docs/reference.md#knowledge).

- **Each board remembers where you were**: the card, its tab and the scroll, in this window, also after a reload.

- **Links and Back.** W20.10 and W20.10-D23 in a text open that card or that ask, and the browser's Back leads to where you were. A small pencil on a closed card says that it
  holds text you have not sent. See [Links between cards, and Back](docs/reference.md#links-between-cards-and-back).

- **Board search.** A search box in the header shows only the cards whose title, summary, text, items or talk
  lines hold your words, and where each matched. Include archived adds the archive. See
  [Board search](docs/reference.md#board-search).

- **Usage of all agents.** The header shows how much of each agent's quota is used and whether it lasts until the reset. A click shows the
  burn rate by the hour and each session's context window. See [Usage panel](docs/reference.md#usage-panel).

- **Several sessions, one workspace.** A second session, or a session in another folder, joins under its own
  name. The tabs are boards: each session has its own, and you add more with the plus button and move cards between
  them. See [Tabs and boards](docs/reference.md#tabs-and-boards).

- **Team boards.** A small hub on a machine the team reaches carries notes between the members' boards (a draft Claude wrote for
  a teammate goes out at your press, never before). Notes to you land in the inbox on the team's own tab, and you choose the board where a note becomes a card. An answer comes back to the card you asked from, and your agent sees a teammate's words only once you send them on. Each
  member's cards show read-only on the team's page. The page reads a copy your board keeps, so it answers at once. Its
  tabs: Cards, one table of the team's cards to filter, sort and group,
  People, and Insights, the team's numbers per week (a manager sees every person, everyone else the team totals and their
  own row), with an overview Claude writes on request, and the commits, lines, reviews and test runs on a card. Track a teammate's card to hear when it changes: any change, state changes, new decisions, a phrase or
  done only. See [Team](docs/reference.md#team) and
  [Tracking and blocked by](docs/reference.md#tracking-and-blocked-by).

- **Deadlines.** A card can carry a deadline, shown as "due <date>" and red once past. The team sees it
  with the board the card is on. See [What you get](docs/reference.md#what-you-get).

- **The board on your phone.** Tick one box and the home session keeps a private claude.ai page with the open cards
  and their asks. Reply there, and the session puts your reply on the board as your answer. See
  [Board on the phone](docs/reference.md#board-on-the-phone).

- **Claude Code, Codex, IBM Bob and Antigravity.** The board works with Claude Code, with OpenAI's Codex CLI, with IBM Bob and with
  Google's Antigravity.
  The one line connects the agents it finds, and `board.py doctor` says whether this session is wired up, one line
  per check with its fix. The board runs the turns of Bob, Antigravity and Codex itself, so a reply on a card gets an answer with no terminal.
  See [Agents](docs/reference.md#agents) and, for Bob, [docs/agents/bob.md](docs/agents/bob.md).

Also: a split view with the cards as a list beside the chosen card, an explanation of any block in plain words,
the full text of each turn, and the page as an installed app. See [What you get](docs/reference.md#what-you-get).

## How it works

```mermaid
flowchart LR
    session["Claude Code session"] -- "board.py writes" --> server["Local server<br/>127.0.0.1"]
    server -- "live updates" --> page["The board page<br/>in your browser"]
    page -- "your replies" --> server
    server -- "a reply waits" --> waiter["board.py wait<br/>in the background"]
    waiter -- "wakes" --> session
```

<p align="center">
  <img src="docs/media/how-it-works.gif" width="900" alt="The board page at the left and the session's terminal at the right. The person presses Send on W3. The terminal shows the reply arriving, the reply marked read, the deploy being scheduled and the card's update written, and the card turns to running with its new lines.">
</p>

<p align="center"><sub>What runs behind the page: the session wakes on your reply, marks it read and writes the card's update.</sub></p>

- A small server serves the page from your machine, one per project. Every card, item and chat line is a file under
  `.claude/board/data/` in the project folder.
- The session reads and writes through `board.py`, a command line over the server. The server is the only writer, so
  what you type and what Claude writes never overwrite each other.
- After `/board`, the session runs `board.py wait` in the background. It ends when a reply waits or a parked card
  comes due, and its end wakes the session.
- You never start or stop the server. `/board` starts it, and it stops by itself after 30 minutes with no page open
  and no waiter.

## Reference

The full reference is in [docs/reference.md](docs/reference.md):

- [Install](docs/reference.md#install), also by hand, and [Updates](docs/reference.md#updates)
- [Quick start](docs/reference.md#quick-start), every way in, as a table, and the [Start page](docs/reference.md#start-page)
- [What you get](docs/reference.md#what-you-get), every feature
- [How it works](docs/reference.md#how-it-works) and [Use](docs/reference.md#use)
- [Board on the phone](docs/reference.md#board-on-the-phone)
- [Layout choices and Chat](docs/reference.md#layout-choices-and-chat)
- [Reminders](docs/reference.md#reminders), [Blocked cards](docs/reference.md#blocked-cards), [Finished cards](docs/reference.md#finished-cards),
  [Recurring cards](docs/reference.md#recurring-cards) and the [Morning digest](docs/reference.md#morning-digest)
- [Full text of a turn](docs/reference.md#full-text-of-a-turn), [Session](docs/reference.md#session) and [Explain](docs/reference.md#explain)
- [Install as an app](docs/reference.md#install-as-an-app), [Session meters](docs/reference.md#session-meters) and
  [Usage statistics](docs/reference.md#usage-statistics), sent only after your yes
- [Agents](docs/reference.md#agents), with [doctor](docs/reference.md#doctor) and [init](docs/reference.md#init),
  and [Team](docs/reference.md#team)
- [Files](docs/reference.md#files), [Requirements](docs/reference.md#requirements) and
  [Limits](docs/reference.md#limits)

## Requirements

- Claude Code, or OpenAI's Codex CLI (0.180 or later for the board to run it). Codex has no session meters or board on the
  phone. See [Codex](docs/reference.md#codex).
- Or IBM Bob (Bob Shell 2.0 or later). Bob has no session meters, phone push or board on the phone, and runs
  river-board's hooks only in folders you trusted. See [Bob](docs/reference.md#bob).
- Or Google's Antigravity (`agy`, 1.6 or later), with the same three missing. See [Antigravity](docs/reference.md#antigravity).
- `python3` (standard library only) and a browser on the same machine. Recurring cards need Python 3.9 or later.
- Team boards need a hub (`river_hub.py`) on a machine every member reaches.

## Limits

- The page opens only on the machine that runs the session. Away from it, answer on the optional board on your
  phone. Its replies reach the board when a small Claude session of its own reads the page.
- Claude cannot see the page, so layout problems are reported by you.
- On IBM Bob older than Bob Shell 2.2.0, a reply reaches the session only with your next prompt in it. In a terminal, Bob runs the
  hooks only in a trusted folder, and skips them without a word elsewhere.
- More in [Limits](docs/reference.md#limits).

## License

MIT. See [LICENSE](LICENSE).
