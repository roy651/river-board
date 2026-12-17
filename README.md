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
  <img src="docs/media/river-board.gif" width="900" alt="A demo board. The person picks the recommended launch date on W3 and sends a short reply. The session at the right wakes, answers on the card and sets it running, then asks for a row count check on W1. The board switches to the split view.">
</p>

<p align="center"><sub>A demo board. Your reply on W3 wakes the session, which answers on the card and asks for the next step on W1.</sub></p>

## Quick start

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
versions by itself. See [Updates](docs/reference.md#updates).

## Why

A session that runs several streams of work at once reports on all of them in one chat. Its questions scroll away
under the next report, and your answers become long replies that cover every stream. It gets hard to see which
stream needs you, and for what.

The board moves that exchange to a page you keep open beside the session. Each stream is a card with its state and
what is new, and each thing that needs you is an item with its options and a reply box. You answer per item, and the
session picks your reply up at once.

## Features

- **One card per stream, what needs you first.** Every card has a number (W1, W2), a state and a one-line summary.
  A decision shows its options and Claude's recommendation. An action shows the exact command with a Copy button.
  See [What you get](docs/reference.md#what-you-get).

  <img src="docs/media/board-needs-you.png" width="800" alt="The stacked view: the Website launch card open on a decision with three options and Claude's recommendation, a reply box and a Send button. Two more cards above and below need the person.">

- **Replies that wake the session.** While the header says "listening", Send wakes the session. The card shows
  when Claude has read your reply and when it is working on it. A chat side per card keeps what was said on that
  stream.

- **A split view.** The cards as a list at the left and the chosen card at the right, as in a mail client. Arrow
  keys move through the list.

  <img src="docs/media/board-split.png" width="800" alt="The split view: a list of five cards at the left, and at the right the Orders database migration card open on an action with a command and a Copy button.">

- **Recurring cards.** Standing instructions on a schedule: every few hours, daily or weekly. A quiet run adds one
  line to the card. A run with findings opens a result card, such as W2.1, for you to read and answer. See
  [Recurring cards](docs/reference.md#recurring-cards).

  <img src="docs/media/board-recurring.png" width="800" alt="A result card, W2.1, with a table of weekly metrics, above its recurring card W2, which lists its last three runs and has Pause, Run now and Edit schedule buttons.">

- **Reminders.** Park a card until a date. At that time the session wakes by itself to run its check or ask you.
  See [Reminders](docs/reference.md#reminders).

- **Several sessions, one board.** A second session, or a session in another folder, joins the board under its own
  name. Tabs per session are one click in the settings.

- **Explain and full text.** The question mark beside any block explains it in plain words. Full text shows what
  Claude wrote in the terminal during that turn. See [Explain](docs/reference.md#explain) and
  [Full text of a turn](docs/reference.md#full-text-of-a-turn).

- **Yours, on your machine.** The page is served on 127.0.0.1 and the data are plain files in the project. Install
  the page as an app with a badge for what needs you, or publish a private read-only copy to claude.ai for your
  phone. See [Install as an app](docs/reference.md#install-as-an-app) and
  [Read-only copy on claude.ai](docs/reference.md#read-only-copy-on-claudeai).

## How it works

```mermaid
flowchart LR
    session["Claude Code session"] -- "board.py writes" --> server["Local server<br/>127.0.0.1"]
    server -- "live updates" --> page["The board page<br/>in your browser"]
    page -- "your replies" --> server
    server -- "a reply waits" --> waiter["board.py wait<br/>in the background"]
    waiter -- "wakes" --> session
```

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

- Claude Code.
- `python3` (standard library only) and a browser on the same machine. Recurring cards need Python 3.9 or later.

## Limits

- The page opens only on the machine that runs the session. Away from it, read the optional copy on claude.ai and
  answer by typing to the session.
- Claude cannot see the page, so layout problems are reported by you.
- More in [Limits](docs/reference.md#limits).

## License

MIT. See [LICENSE](../../LICENSE).
