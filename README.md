<p align="center">
  <img src="skills/board/icon.svg" width="96" height="96" alt="River Board icon">
</p>

<h1 align="center">River Board</h1>

<p align="center">Every stream of work, one place to steer.</p>

<p align="center">
  <a href=".claude-plugin/plugin.json"><img alt="Version" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2Froy651%2Fcc-plugins%2Fmain%2Fplugins%2Friver-board%2F.claude-plugin%2Fplugin.json&query=%24.version&label=version&color=3b3fc4"></a>
  <a href="../../LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue"></a>
  <img alt="Claude Code plugin" src="https://img.shields.io/badge/Claude%20Code-plugin-d97757">
</p>

<p align="center">
  <img src="docs/media/river-board.gif" width="900" alt="A demo board with five cards and session meters in the header. The person picks the recommended launch date on W3 and presses Send. The card shows running, then its update arrives. The parked card W5 comes due, moves to the top with a new decision, and the need-you count goes back to one.">
</p>

<p align="center"><sub>A demo board. Your pick on W3 wakes the session, which answers on the card. Then the parked W5 comes due and asks for you.</sub></p>

## Quick start

One agent is enough: [Claude Code](#claude-code), [Codex](#codex) or [IBM Bob](#ibm-bob). Each needs `python3` and a
browser on the same machine.

### Claude Code

1. Install, in a shell:

   ```
   claude plugin install river-board --marketplace roy651/cc-plugins
   ```

   A session that was already running loads it with `/reload-plugins`. A new session needs nothing.

2. Open the board. In a Claude Code session in your project folder, type `/board open` (full form
   `/river-board:board`). The session offers the work streams it would put on the board and opens the page in your
   browser.

3. Answer on the page. Pick an option or write a reply, and press Send. While the header says "listening", your
   reply wakes the session with nothing typed in the chat.

Updates: turn on auto-update once (`/plugin`, the Marketplaces tab, `cc-plugins`), and Claude Code installs new
versions by itself. See [Updates](docs/reference.md#updates). What changed in each version: [CHANGELOG.md](CHANGELOG.md).

### Codex

1. Install. Clone the repository to a folder that stays, since Codex runs the board from there:

   ```
   git clone https://github.com/roy651/cc-plugins ~/cc-plugins
   ```

2. Connect. The first command shows what it would change, the second does it:

   ```
   python3 ~/cc-plugins/plugins/river-board/skills/board/board.py init --agent codex
   python3 ~/cc-plugins/plugins/river-board/skills/board/board.py init --agent codex --yes
   ```

   Then start a new Codex session in your project folder, type `/hooks` and trust river-board's three hooks.

3. Open the board: type `$river-board open`. The session offers the work streams it would put on it and
   opens the page in your browser.

4. Answer the first card: pick an option or write a reply, and press Send. Codex reads it when its turn ends, or with your
   next prompt when it sits idle.

To update, when the dot by the settings button says so: `git -C ~/cc-plugins pull`, then the last `init` command again. More
in [Codex](docs/reference.md#codex).

### IBM Bob

1. Install. Clone the repository to a folder that stays, since Bob runs the board from there:

   ```
   git clone https://github.com/roy651/cc-plugins ~/cc-plugins
   ```

2. Connect. The first command shows what it would write, the second does it. It needs Bob Shell 2.0 or later:

   ```
   python3 ~/cc-plugins/plugins/river-board/skills/board/board.py init --agent bob
   python3 ~/cc-plugins/plugins/river-board/skills/board/board.py init --agent bob --yes
   ```

   Then start `bob` in your project folder, and trust the folder when Bob asks: it runs river-board's hooks only in
   folders you trust.

3. Open the board: type `/river-board:board open`. The session offers the work streams it would put on it and opens the page
   in your browser.

4. Answer the first card: pick an option or write a reply, and press Send. Bob reads it with your next prompt. To have it
   answered at once, press "Let the board run Bob" under the reply (Bob Shell 2.2.0 or later). Each turn costs coins. What Bob
   does without asking you is its own setting: "Tool Auto-approval" in the IBM Bob app's Settings, or `approval` in
   `~/.bob/settings/settings.json` where there is no app.

To update, when the dot by the settings button says so: `git -C ~/cc-plugins pull`, then the last `init` command again. More
in [Bob](docs/reference.md#bob).

### Without Claude Code

Missing on a machine with only Codex or Bob: the board on your phone with its pushes, and the session meters. On Codex alone
also Explain, and a written overview is not started by its button: ask your session for one. With Bob both need "Let the
board run Bob", since each is a turn that costs coins.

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

  <img src="docs/media/board-needs-you.png" width="800" alt="The stacked view with three need-you cards first: the Website launch card open on a decision with three options and Claude's recommendation, a reply box and a Send button.">

- **Replies that wake the session.** While the header says "listening", Send wakes the session with nothing typed in
  the chat. The card shows when Claude has read your reply and when it is working on it.

- **Parking and reminders.** A card that waits on a date or a check is parked, with what it waits on and when. It
  comes back on its own when that time comes: the session wakes, runs the check or asks you, and the card returns
  with its news. Park a card yourself with "Remind me". See [Reminders](docs/reference.md#reminders).

  <img src="docs/media/board-parked.png" width="800" alt="The board's header with the need-you count, a Compact button and three meters (context 34 percent, 5 hours 22 percent, 7 days 41 percent), above six cards. The last, Docs refresh, is open and parked: waiting on the team review, due on a date.">

- **Recurring checks with result cards.** Standing instructions on a schedule: every few hours, daily or weekly. A
  quiet run adds one line to the card. A run with findings opens a result card, such as W2.1, for you to read and
  answer. See [Recurring cards](docs/reference.md#recurring-cards).

  <img src="docs/media/board-recurring.png" width="800" alt="A result card, W2.1, with a table of weekly metrics, above its recurring card W2, which lists its last three runs and has Pause, Run now and Edit schedule buttons.">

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

- **Each area remembers where you were**: the card, its tab and the scroll, in this window, also after a reload.

- **Board search.** A search box in the header shows only the cards whose title, summary, text, items or talk
  lines hold your words, and where each matched. Include archived adds the archive. See
  [Board search](docs/reference.md#board-search).

- **Session meters.** The header shows the session's context window and its 5 hour and 7 day quotas, as your status
  line shows them, beside a Compact button. See [Session meters](docs/reference.md#session-meters).

- **Several sessions, one board.** A second session, or a session in another folder, joins the board under its own
  name. The tabs are areas: each session has its own, and you add more with the plus button and move cards between
  them. See [Tabs and areas](docs/reference.md#tabs-and-areas).

- **Team boards.** A small hub on a machine the team reaches carries notes between the members' boards (a draft Claude wrote for
  a teammate goes out at your press, never before), and each
  member's cards show read-only on the Team page. The page reads a copy your board keeps, so it answers at once. Its
  tabs: Cards, one table of the team's cards to filter, sort and group, Messages, your notes and their answers,
  People, and Insights, the team's numbers per week (a manager sees every person, everyone else the team totals and their
  own row), with an overview Claude writes on request, and the commits, lines, reviews and test runs on a card. Track a teammate's card to hear when it changes: any change, state changes, new decisions, a phrase or
  done only. See [Team](docs/reference.md#team) and
  [Tracking and blocked by](docs/reference.md#tracking-and-blocked-by).

- **Deadlines and areas.** A card can carry a deadline, shown as "due <date>" and red once past, and sits in an
  area. Both are shared with the team. See [What you get](docs/reference.md#what-you-get).

- **The board on your phone.** Tick one box and the home session keeps a private claude.ai page with the open cards
  and their asks. Reply there, and the session puts your reply on the board as your answer. See
  [Board on the phone](docs/reference.md#board-on-the-phone).

- **Claude Code, Codex and IBM Bob.** The board works with Claude Code, with OpenAI's Codex CLI and with IBM Bob.
  `board.py init` connects the agents it finds, and `board.py doctor` says whether this session is wired up, one line
  per check with its fix. The board can run Bob's turns itself, so a reply on a card gets an answer with no terminal.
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

- [Quick install](docs/reference.md#quick-install) and [Updates](docs/reference.md#updates)
- [Quick start](docs/reference.md#quick-start), every way in, as a table
- [What you get](docs/reference.md#what-you-get), every feature
- [How it works](docs/reference.md#how-it-works) and [Use](docs/reference.md#use)
- [Board on the phone](docs/reference.md#board-on-the-phone)
- [Layout choices and Chat](docs/reference.md#layout-choices-and-chat)
- [Reminders](docs/reference.md#reminders), [Blocked cards](docs/reference.md#blocked-cards), [Finished cards](docs/reference.md#finished-cards),
  [Recurring cards](docs/reference.md#recurring-cards) and the [Morning digest](docs/reference.md#morning-digest)
- [Full text of a turn](docs/reference.md#full-text-of-a-turn) and [Explain](docs/reference.md#explain)
- [Install as an app](docs/reference.md#install-as-an-app) and [Session meters](docs/reference.md#session-meters)
- [Agents](docs/reference.md#agents), with [doctor](docs/reference.md#doctor) and [init](docs/reference.md#init),
  and [Team](docs/reference.md#team)
- [Files](docs/reference.md#files), [Requirements](docs/reference.md#requirements) and
  [Limits](docs/reference.md#limits)

## Requirements

- Claude Code, or OpenAI's Codex CLI. Codex has no session meters or board on the phone, and a reply
  sent while a Codex session sits idle waits for its next prompt or turn end. See [Codex](docs/reference.md#codex).
- Or IBM Bob (Bob Shell 2.0 or later). Bob has no session meters, phone push or board on the phone, and runs
  river-board's hooks only in folders you trusted. See [Bob](docs/reference.md#bob).
- `python3` (standard library only) and a browser on the same machine. Recurring cards need Python 3.9 or later.
- Team boards need a hub (`river_hub.py`) on a machine every member reaches.

## Limits

- The page opens only on the machine that runs the session. Away from it, answer on the optional board on your
  phone. Its replies reach the board when the home session reads the page.
- Claude cannot see the page, so layout problems are reported by you.
- On IBM Bob, a reply reaches the session only with your next prompt in it, unless the board runs Bob ("Let the board
  run Bob" in the cog, off by default since each turn costs coins; Bob Shell 2.2.0 or later). It then asks you only for what
  its own approval settings do not allow already. In a terminal, Bob runs the
  hooks only in a trusted folder, and skips them without a word elsewhere.
- More in [Limits](docs/reference.md#limits).

## License

MIT. See [LICENSE](../../LICENSE).
