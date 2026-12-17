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

River Board works with Claude Code only, for now.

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

- **Session meters.** The header shows the session's context window and its 5 hour and 7 day quotas, as your status
  line shows them, beside a Compact button. See [Session meters](docs/reference.md#session-meters).

- **Several sessions, one board.** A second session, or a session in another folder, joins the board under its own
  name. Tabs per session are one click in the settings.

- **A read-only copy for your phone.** Tick one box and the home session publishes a private copy of the open cards
  to claude.ai. See [Read-only copy on claude.ai](docs/reference.md#read-only-copy-on-claudeai).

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
- [Read-only copy on claude.ai](docs/reference.md#read-only-copy-on-claudeai)
- [Layout choices and Chat](docs/reference.md#layout-choices-and-chat)
- [Reminders](docs/reference.md#reminders) and [Recurring cards](docs/reference.md#recurring-cards)
- [Full text of a turn](docs/reference.md#full-text-of-a-turn) and [Explain](docs/reference.md#explain)
- [Install as an app](docs/reference.md#install-as-an-app) and [Session meters](docs/reference.md#session-meters)
- [Files](docs/reference.md#files), [Requirements](docs/reference.md#requirements) and
  [Limits](docs/reference.md#limits)

## Requirements

- Claude Code. River Board works with Claude Code only, for now.
- `python3` (standard library only) and a browser on the same machine. Recurring cards need Python 3.9 or later.

## Limits

- The page opens only on the machine that runs the session. Away from it, read the optional copy on claude.ai and
  answer by typing to the session.
- Claude cannot see the page, so layout problems are reported by you.
- More in [Limits](docs/reference.md#limits).

## License

MIT. See [LICENSE](../../LICENSE).
