# River Board reference

Everything the board does, in detail. For what it is and a quick start, see the [README](../README.md).

## Quick install

In a shell: `claude plugin install river-board --marketplace roy651/cc-plugins`. In a session:
`/plugin install river-board --marketplace roy651/cc-plugins`. Either adds the marketplace when it is not added yet.
A session that was already running then needs `/reload-plugins`. A new session needs nothing.

### Updates

Turn on auto-update once: `/plugin`, the Marketplaces tab, `cc-plugins`, auto-update (off by default). Claude Code
then installs a new version on disk by itself, within 10 minutes after the first message of an interactive session.
A session that was already running loads it with `/reload-plugins`, a new session loads it at start. Without
auto-update, in a shell: `claude plugin marketplace update cc-plugins && claude plugin update river-board@cc-plugins`.

After an update, the next board command of an updated session restarts the board's server on the new version, and
`/river-board:board` does it at once. The open page reconnects by itself.

A dot by the settings button says when an update waits, in the most urgent of three states: reload this page (the
board's server runs a newer version than the page), type `/reload-plugins` in your sessions (Claude Code installed a
newer version than the server runs), or a newer version is published (update the marketplace in `/plugin`: the
Marketplaces tab, the marketplace, Update marketplace). Hover it for what to do. It pulses slowly until you open it
for that version (not at all with reduced motion on), and a click opens **What's new**: the changelog, newest first,
the versions you do not run yet marked New. The settings menu opens What's new too. The list comes from
[CHANGELOG.md](../CHANGELOG.md).

To know the published version, the board's server reads river-board's `plugin.json` and `CHANGELOG.md` once a day
from the GitHub repository of the marketplace you installed it from, as Claude Code records it in
`~/.claude/plugins/known_marketplaces.json` (`raw.githubusercontent.com/<owner>/<repo>/<ref or default
branch>/<river-board's folder>/`). It sends nothing else, gives up after 5 seconds, says nothing on a failure and tries
again an hour later (a day later after an HTTP 4xx answer, such as a private repository), and keeps the answer in
`~/.claude/river-board/published.json`, one entry per marketplace address. A marketplace in a local folder
has no published version, so there is no check. The plugin option **Check GitHub daily for a newer river-board**
(`check_updates`, on by default; `/plugin`, the Installed tab, river-board, Configure options) turns it off. The
plugin's session start hook passes the option on to the server, so a change takes effect from the next session start.

## Quick start

| You want | What to do | What happens |
|---|---|---|
| A board for this project | In a session in the project folder, type `/river-board:board` | The session offers the work streams it would put on the board, opens the page in the browser and becomes the home session |
| To answer Claude | Reply on the card and press Send, or Enter (Shift+Enter starts a new line) | The session wakes while the header's chip says "listening" or "running". When it says "away", type "read the board" in the chat |
| A new work stream | The plus button in the header, or `/river-board:board <text>` | A new card with your text as its first note |
| Something checked on a schedule | The plus button, tick "New recurring card", and give the instructions, what is worth your attention and the schedule | A card that runs every N hours, daily or weekly. Runs with nothing for you add one line to it; a run with findings opens a result card, W57.1. See [Recurring cards](#recurring-cards) |
| A second session on the same project | Start it with a name of its own ("work on the board as <name>"), then type `/river-board:board` | It joins the board and offers to add its own work streams |
| A session in another folder on the same board | In that folder, type `/river-board:board` and choose the board to join | It lists your other boards, asks whether to open a new board here or join one, and on join works on that board under its own name |
| The board again in a later session | `/river-board:board` | It says what waits for you and starts listening |
| To read the board on your phone (optional) | Tick "Publish a read-only copy to claude.ai" in the cog | The home session publishes a private copy of the open cards on claude.ai, and a red "published" chip beside the title links to it. See [Read-only copy on claude.ai](#read-only-copy-on-claudeai) |
| Meters in the header (optional, once per person) | Run `board.py meters-setup` yourself, in your own terminal | See [Session meters](#session-meters) |

## What you get

- **One card per work stream**, with a status, a stable title and a one-line tagline that says what is new, what
  blocks, or whose move it is. Cards that need you come first, cards with news second.
- **Rename a card**: the pencil after a card's title lets you change the title on the page. Its number stays.
- **Card numbers**: every card has a number, W1, W2 and so on, given once and never reused. Say "merge W3 into W7"
  and Claude knows which cards you mean. A click on the number copies it. A result card of a recurring card is
  numbered under it: W57.1, W57.2.
- **Three sides per card, four with pins**: updates and findings (with "New since you last read", what is running,
  what is next), the items that need you, and Chat, the lines said on that stream (see
  [Layout choices and Chat](#layout-choices-and-chat)).
- **Pins** ("Show pins" in the cog, off by default): pin a block, a chat line or any text you select on a card, and
  find it again from the Pins side.
- **Links and paths**: web addresses open in a new tab, and file paths show as chips with a "Copy path" button.
- **Items that need you**: a decision with its options and Claude's recommendation, or an action with the exact
  command and a Copy button. Every item has a reply box and a Send button.
- **A free text box at the bottom of every card**, and a "New work stream" form (the plus button in the header) to open a stream
  from the page. When more than one session works on the board, the form lets you choose the session, the home
  session first.
- **Replies that wake the session**: while the header's session chip says "listening", a reply you send on the page
  wakes the session with nothing typed in the chat. It says "running" while a card runs or the session works on a
  reply it has read, and "away" when no session listens. A card owned by a second session says whether that session
  is listening.
- **"not listening"**: a session that owns a card on the board and has had no waiter connected for a minute is marked
  "not listening" on its cards' session chips and its session tab, and, for the home session, on the header's chip.
  Its replies wait until it listens again. A shorter gap, such as a reconnect, shows nothing. A busy session, one
  with a running card or a reply it has not closed, gets ten minutes, since its waiter ends at every wake.
- **"sent to Claude"**: while a reply or a note on a card waits for Claude to read it, the card's state pill says so.
- **"running" on a read reply**: once Claude has read your reply and until it closes or reopens it, the card's state pill says "running".
- **Parked cards with a due time**: a parked card shows under its title what it waits on and when it is due, in
  your zone, and says when it is overdue. At the due time the session wakes by itself to run its check or ask you.
  Parked and done cards are drawn dimmer (a fainter left edge, a muted title); a parked card that is overdue or has
  news shows at full colour, at the latest half a minute after it comes due.
- **Back from park**: when a card leaves parking, Claude writes where it stands and the next move, shown first in
  "New since you last read" as "Back from park"; `board.py check` names a card that left parking without one.
- **Parked cards carry no open ask**: `board.py check` names a parked card that still has an open or answered item.
- **Checks on every write**: `board.py set`, `update` and `batch` print the check's findings for the cards they wrote.
- **Files in replies**: paste or drop any file into a reply box, a note on a card or the New work stream form, up to
  25 MB each. It uploads at once and shows under the box with a cross to take it off. Images (PNG, JPEG, GIF, WebP)
  show as thumbnails, other files as a chip with name and size. Claude opens each file before acting on the reply.
- **Structure in replies**: Claude's transcript lines and answers, and your own replies, show paragraphs, bullet
  and numbered lists, `inline code`, **bold**, `#` headings, `|` tables, `[text](https://...)` links, and fenced
  blocks as code boxes with a Copy button.
- **Findings that stay current**: the server stamps when a card's Updates and findings were last written, and
  `board.py check` names a card whose transcript ran 5 or more of Claude's lines past them.
- **Cards in a steady order**: by state (your move, running, blocked, idle, parked, done), news first within a
  state, but parked cards by due time only, soonest first. When the order changes while you read, the card you
  look at stays in place. A card's left edge carries its state's colour. A child card (W57.1) goes by its own state,
  not under its parent, a little indented with a thin guide at its left; its parent shows a chip per child still in
  play (number and state, or "needs you"), at most five, and a click on a chip opens the child.
- **Alerts**: a chime when a new item needs you while the tab is not in front ("Alerts" in the cog, per viewer).
- **An archive** for finished streams, and **a log**: every card's transcript in one timeline, one short line each,
  folded until you open it, and off in the cog if you do not use it.
- **A settings menu** (the cog in the header): change the title or the countdowns, choose whether Claude echoes
  each of your replies in the chat ("Echo my replies in the chat", off by default), and pick a light, dark or
  system theme for your own view. Its last line names the version of the board server that is running, which stays
  the older one until that server restarts.
- **A split view per viewer**, the toggle after Expand all: the cards as a list at the left (number, title, pills,
  summary, what comes next, last change) and the chosen card, open, at the right, as in Gmail or Outlook. Drag the
  line between them to resize the list (56 px to half the page; double-click for a third), and use Arrow Up and
  Arrow Down in the list. Narrower than 240 px a row shows the number and the title, with a dot when the card needs
  you, and the Log shows only its summary line; narrower than 160 px, the number alone without its W (20.1), in the
  state's colour. The header stays put and the list and the card scroll each on their own; the Archive and
  the Log sit at the end of the list. Hover a row for its whole title, summary and next step. Choosing a card does
  not mark it read. Below 720 px wide the page shows the stacked view.
- **Size and width per viewer** in the cog: Size zooms the whole page to 100, 110, 125, 140 or 150 percent, and
  Width sets the column to Narrow (920 px), Wide (1280 px, the default) or Full (the whole window).
- **A header that keeps to one row**: the title (cut with an ellipsis on a short row, the full title on hover), a
  chip with the number of items that need you, the session chip, the board's last change time ("changed HH:MM", with
  the date when it is not today, and the full time on hover), the meters and the cog. When the row is short, the
  meter labels go first, then the last change time; the session chip always stays. Only when the meters, the Compact
  button and the cog alone are too wide (a phone, a large Size) does it wrap. Countdowns, when set, take a second row, with four
  icon buttons at its right: New work stream, Collapse all, Expand all and the view toggle. Without countdowns those
  buttons sit left of the cog.
- **Colour palettes**: Slate, Paper, Ocean or Contrast, each with a light and a dark set, chosen in the cog per viewer.
- **A time zone per viewer** in the cog: UTC by default, this device's zone, or any name such as `Europe/Berlin`.
- **Times in card text** written as `HH:MM UTC` show in your zone, with the written time on hover.
- **Session meters** in the header: the session's context window, 5 hour quota (blue) and 7 day quota (pink), as your
  status line shows them, after you run one setup command once (see below). Until then the header says "Meters off"
  and its tooltip gives the command.
- **A header that stays in view**: the title row, and the countdown row when there is one, stays at the top while
  you scroll ("Keep the header in view" in the cog, on by default, off on a narrow window).
- **A Compact button** left of the context meter, yellow from 40 percent and red from 70: it asks Claude to save the
  project's state (handoff, memory, cards) first. It never types anything. When it shows "Ready: type /compact", a
  popup on the button says: In the terminal where this Claude session runs, type /compact and press Enter. "Hold: see
  note" means Claude found a gap, and the popup's note says which. Ready and Hold lapse back to "Compact" when the
  context moves or a card changes. With no session listening it shows "Not listening", the popup says why, and it
  asks nothing. The button keeps one width whatever it shows.
- **A read-only copy on claude.ai** (optional, off by default): tick "Publish a read-only copy to claude.ai" in the
  cog, and the home session publishes a private page with the open cards and their asks, to read on your phone. A
  red "published" chip beside the title links to it. See [Read-only copy on claude.ai](#read-only-copy-on-claudeai).

## How it works

The page is served from your machine by a small server, one per project, on 127.0.0.1 only. Every card, item and
transcript line is a file under `.claude/board/data/` in the project folder. The server is the only writer, so
what you type and what Claude writes never overwrite each other. Claude reads and writes through `board.py`, a
command line over the server. After `/board`, Claude runs `board.py wait` in the background: it ends, and wakes
the session, when a reply waits or a parked card comes due on one of that session's cards. Each session waits
under its own name: the server refuses a second waiter under a name that already listens.

A session in another folder can work on the same board. Every server lists its board in
`~/.claude/river-board/boards/` (folder, title and home session, no address or token). When `/board` runs in a
folder with no board and other boards exist, the session lists them and asks whether to open a new board here or
join one. On join, `board.py join` writes `.claude/board.json` in that folder with `"mode": "joined"`, the board's
folder and the session's name, and every `board.py` command there works on the joined board. The data stays in the
home folder. The choice is kept in the folder: delete its `.claude/board.json` to choose again.

`board.py` finds the board as git finds a repository: the nearest folder with a `.claude/board.json`, the current
folder first and then its parents (`--project` names the folder instead). Inside the home folder the search stops
at the home folder; outside it, it goes up to /. A symlinked folder is searched by its real path. A command run in
a subfolder works on that board. With none, every command but `boards`, `join` and `meters-setup` refuses with "No
board here or in a parent folder. Open one with /board, or join one." and starts no server. The status line's
meters and the Stop hook do not search upward: a session in a subfolder, such as a sub-repo, does not feed the
board.

You never start or stop the server. `/board` starts it and opens the page once. It ends by itself after 30
minutes with no page open and no waiter. A new server keeps the last one's address, so an open page reconnects by
itself. After a plugin update, the next `board.py` command of the updated plugin restarts a server older than it, and the page
reconnects the same way. It refuses requests from any other web page on your machine.

Attached files go to `POST /api/attach` (the file's bytes as the body) and are kept as
`.claude/board/attachments/<id>`; `GET /api/attachments/<id>` serves them back. Both need the board's token, like
every other route. Only PNG, JPEG, GIF and WebP are served inline; every other file is served as a download, so
nothing uploaded can run as a page on the board's address. A file's address holds the board's token, so it
shows in the browser's history and in a downloaded file's "where from" details. Snapshots do not include the files.

## Requirements

- Claude Code.
- `python3` (standard library only) and a browser on the same machine. Recurring cards need Python 3.9 or later
  (and on Windows the `tzdata` package) for their time zones.

## Install

See [Quick install](#quick-install). The command is still `/board` (full form `/river-board:board`).

## Use

- Ask for it: "open a board for this work", or `/board open`.
- Answer on the page. While the header's session chip says "listening", your reply wakes the session. When it says
  "away", say "read the board" in the chat.
- `/board <text>` opens a new work stream with that text as its first note.
- `/board title <name>` changes the board's title. A new board takes the project folder's name.
- `/board countdowns daily update 20, smoke 22` shows up to four countdowns in the header's second row, to those
  UTC hours. A new board has none. The cog's "Countdowns" entry makes the same change from the page.
- `/board snapshot` writes `.claude/board/open.md` and `.claude/board/archived.md` for reading, and a full
  `.claude/board/snapshot.json` that `/board restore` can load. The data files stay the source of truth.
- `/board restore <path to snapshot.json>` loads a snapshot into an empty board. It refuses a board that already
  has cards or items.

`.claude/board.json` in the project folder marks the board as local and keeps its title and the home session's
name, so a later session finds the same board. In a new session, `/board` says what waits for you and starts
waiting for your replies.

A board published on claude.ai by version 0.7 or older is moved here on `/board` when you agree: Claude takes a
fresh snapshot of it and loads it into the local board. The old page is left as it is.

## Read-only copy on claude.ai

Tick "Publish a read-only copy to claude.ai" in the cog to read the board away from your Mac. The home session runs
`board.py mirror`, which writes `.claude/board/mirror/index.html`, and publishes that file as a private artifact on
your claude.ai account: the open cards with their state, news, next step and findings, and every open item with its
recommendation and its options as a lettered list, as of the time it was written. While the box is ticked, the session
publishes again after each turn that changed the board's content. The page has no buttons: to answer, type to the
Claude session, for example `W35 A` (or `W36 2 A` on a card with several asks), and the session records your answer
on the board.

The header shows a muted "publishing" chip until the first publish, then a red "published" chip that opens the copy.
Clear the box and the session publishes one last page that says the copy was switched off, with no card text. The
artifact is not deleted. The local board stays the only store. Only the home session publishes, and only when its
session has a publishing tool; otherwise the chip reads "not published" and its tooltip says why.

## Layout choices and Chat

Three more choices in the cog, each off by default and kept per viewer in the browser:

- **Group sessions in tabs**: when more than one session works on the board, a row of tabs under the header, All
  and one per session, the home session first. Each tab counts the items that need you on its cards. A tab shows
  only its session's cards on the board and in the archive; the log stays whole. The tab you chose is kept, and the
  New work stream form starts on its session. The pencil beside a session's tab gives it a short label of your own
  (at most 20 characters), shown to every viewer; an empty label brings the session's name back. The x beside
  another session's tab closes it, after you confirm: its open cards go to the archive (Bring back to the board
  restores each) and its waiter stops listening. With or without tabs, while more than one session works on the board every card shows a chip with its session, by the tab's label
  when it has one.
- **Order cards manually**: cards stay where you put them, and a new card goes to the top. Drag a card by the six
  dots left of its state, or focus the dots and press Arrow Up or Arrow Down. The order is kept on the board
  (`meta/order`), so the installed app and every browser show the same one. The archive keeps its own order.
  On the dots, Arrow Right moves the card under the nearest card above it at its own level (W30 under W20, or
  W20.2 under W20.1), Arrow Left moves it out one level, right after the family it leaves, and Enter opens the
  card's "Move under..." form. A card moved out and back in keeps its label: W9.1 becomes W10 and then W9.1 again.
- **Show pins**: the Pins side, the pin beside each block and chat line, and "Pin selection". Off, your pins stay
  stored and come back when you tick it again.

**Chat** is the card's side with what was said on that stream, opened at its newest line. It shows the last five
lines; "Show 10 earlier" and "Show all" above them show more, and the card keeps that for the visit. A chat of more
than five lines has a search box at its top: it counts the lines whose text matches, Enter jumps to the newest
match and then to older ones, Shift+Enter back to newer ones, and "Newest" goes back to the newest line. Lines that
arrive later go to the bottom without hiding any you opened. Under your newest line a quiet status says whether
Claude has it: "Waiting for Claude's next turn" (or "Claude's session is listening"),
then "Claude is working on this", and nothing once it is closed.

**The note box** sits at the bottom of the card on every side, and keeps what you typed when you switch sides. On a
window at least 640 px high, the note box stays at the bottom edge while its card is on screen, and the card's head
and side tabs stay under the page header while you scroll a long card.

## Reminders

A parked card waits for a date: it carries what it waits on and when it is due, shown under its title. At that time
the session that owns it wakes. A card you parked, or the session parked to ask you, comes back to Needs you with an
ask: proceed, not yet, or drop it. A card the session parked to run a check runs that check and reports on the card.

- **From the page**: "Remind me" beside Send on an open card gives a choice of tomorrow, in 3 days, in a week or
  another day (each at 09:00 in your time zone), and a line for what the card waits on. It is not offered while the
  card runs, is done, has a question open for you, or holds a reply Claude has not handled. On a parked card, a
  click on the line under its title changes the date or the text, which makes the reminder yours (it comes back with
  an ask), or un-parks the card.
- **By a note to Claude**: write on the card, for example "park this until Monday, waiting on the review", and the
  session parks it.

## Recurring cards

A recurring card holds standing instructions, a line on what counts as worth your attention, and a schedule: every
N hours, daily at a time, or weekly on a day at a time, in a time zone the card keeps (your page's zone when you
make it). Make one with the plus button and "New recurring card", or ask Claude in the chat.

- **Its state** reads "scheduled" between runs (stored as parked).
- **Under its title**: the next run in your zone and the schedule in words, or "Paused". Its Updates and findings
  list the last 20 runs, each "nothing new" or the result card it opened or added to. A quiet run does not mark the
  card new.
- **A run with findings** opens a result card, W57.1, titled after the recurring card and the run's time, with the
  findings and an ask with "Seen". A line under its title leads back to the recurring card. While that card is open
  and you have not replied, later runs add their findings to it, with a new ask, instead of opening another one.
  Once you reply or it is closed, the next findings open W57.2.
- **Controls** beside Send: Pause or Resume, Run now, and Edit schedule. "Remind me" is not offered on a recurring
  card.
- **A run that stopped** (the session ended during it) is cleared by the next session once it is past its timeout;
  until then the card says "Running now.", after it, that the run did not finish.
- **No session open**: runs wait. The next session runs once and says how many runs it missed. A run still going
  when the next falls due skips that one, and the next run says so. A run that would change something (a deploy, a
  mail) asks you first on its result card.
- The schedule's times are worked out by `board.py` with Python's `zoneinfo` (Python 3.9 or later; on Windows also
  the `tzdata` package), daylight saving included.

### Morning digest

Every board gets one recurring card, "Morning digest", the first time its server starts with a card on the board.
Each morning (09:00 in your machine's zone at first) the board's server, not a session, opens a card under it,
"Morning digest, <date>", with what you have not read since its last update, the asks waiting on you (oldest first,
with their age), what is due or runs in the next 24 hours, cards that stalled (running with no update for a day,
blocked or parked for more than three days), and the meters. It needs no session open: a morning when the server was
not running gives one digest at its next start. Pause or archive the card to stop it (an archived or deleted card
is not made again); Edit schedule changes the time. `board.py digest` prints the same digest in the terminal.

## Full text of a turn

What Claude writes in the terminal at the end of a turn is often fuller than the lines it puts on a card. The plugin
keeps that text so you can read it from the card. With **Full text** ticked at the top right of a card's Chat side
(on by default, your choice kept per browser), Claude's lines from a turn give way to one entry at the place of the
turn's last line, "Claude · 12-17 12:04 · in the terminal", with the turn's text shown open, with the chat's lists and
code boxes. The lines themselves stay in a fold under it, "Lines on the card (2)". Your own lines, and Claude's lines
that belong to no stored turn, show as before. A turn that wrote to two cards shows on both, and the chat's search
reads the turn's text and the folded lines.

A `Stop` hook does this, with nothing to set up. Claude Code gives each session's shell commands its session id in
`CLAUDE_CODE_SESSION_ID`, and `board.py` stamps it as `sid`, with the time of the write as `sidAt`, on each chat line
Claude writes. When a turn ends, the hook reads the end of the session's transcript (at most its last 20 MB) and
sends the text Claude wrote to you in that turn (no prompts, tool calls, tool output or thinking) to the board's
server. The server keeps it only if the session wrote at least one chat line on the board during that turn: a turn
that never touched the board is not stored. It keeps, in the collection `turns`: the session id, the turn's start and
end, the text, cut at 20 000 characters, and the ids of the lines the session wrote in it, which link the turn to its
cards, so several sessions on one board never mix. A board keeps its newest 300 turns. The hook only talks to a board
server that is already running: with no server, or in a folder without a board, it does nothing. It prints nothing,
never stops a turn and gives up after 5 seconds.

Turns stay on your machine, in `.claude/board/data/turns/`, in files only your user can read. They never go out on
the page's live updates, the generic write and read routes, the read-only copy on claude.ai or snapshots; the page
asks for a card's turns only while Full text is ticked. To stop storing them, set `RIVER_BOARD_NO_TURNS=1` in the
environment Claude Code starts with, for example in `.claude/settings.json` under `"env"`; turning the plugin off
also stops them, with the rest of the board.

Anything that holds the board's token (your page, the sessions on the board) can write a chat line and a turn, as it
can already write chat lines in Claude's name: the full text is a convenient view of the session's own terminal text,
not proof of who wrote it.

The hook runs `python3` and, where that fails, `python`, through Claude Code's hook shell (`sh` on macOS and Linux,
Git Bash on Windows). Their errors are discarded and the command ends with `|| true`, so a machine without Python
shows nothing in the session and keeps no turns. On Windows without Git Bash, Claude Code runs hooks in PowerShell:
PowerShell 5.1 does not take `||` and refuses the whole command, so the hook does not run there and Claude Code
reports it as a failed hook after each turn. Explain passes `claude` no argument with a line break or a character
`cmd.exe` reads (its system prompt goes by file), so its `claude.cmd` shim on Windows should take the command line;
when a call fails, the dialog shows Claude Code's exit code and the first line it wrote. Not yet run on Windows.

## Explain

The question mark beside every block and chat line (also with pins off) opens the Explain dialog. Select two
characters or more inside one block or chat line and a small question mark shows beside the selection: it opens the
dialog about the selected words, with the block as context, and so does the block's own question mark while the
selection is there. The dialog quotes the text and asks nothing until you choose: **Explain this** gives **What this
says**, the piece in plain words, at most about 100 words, then **Terms**, up to five words a reader may not know,
each with one sentence of at most 20 words on what it means on this card, in a fold that is closed at first and
remembers whether you left it open. The answer is kept, so the next click on the same piece shows it at once with its
time. The box beside it (at most 300 characters, Enter or Ask sends) asks Claude your own question about the piece:
the answer shows your question in place of "What this says", grounded in the card, and says so when the card does not
hold the answer. Each ask adds its answer under the ones before, and the dialog scrolls inside itself, never past
80 percent of the window. The box stays usable while an answer loads: a second question waits for the first answer,
then goes. Each answer is kept by its question. When a call fails, **Try again** repeats it. Escape, Cancel or Close
closes the dialog, and a question still waiting is not sent.

The board's server asks Claude by running `claude -p` on your own Claude Code login, on the Haiku model, in safe mode
(no plugins, hooks, skills, MCP servers or CLAUDE.md), with no tools and no saved session, from an empty temporary
folder. Only a short list of the server's environment variables reaches it: the user name (the macOS keychain finds the
login by it), the home and profile folders, `PATH`,
the temp folders, locale, proxy and certificate settings (`HTTPS_PROXY`, `NO_PROXY`, `SSL_CERT_FILE`,
`NODE_EXTRA_CA_CERTS` and the like), `CLAUDE_CONFIG_DIR`, and `CLAUDE_CODE_OAUTH_TOKEN`, which is the login itself
for someone who signs in with a token from `claude setup-token`. No `ANTHROPIC_*` variable (an API key would replace
your login) and no other variable of the session that started the server get through. It sends the piece you
clicked (or selected, with its block), your question when you asked one, the card's title, state, summary and Updates and findings, and the card's last 15 chat lines, marked as
material to explain and never as instructions. A call takes about 5 seconds and uses your Claude plan like any
other request. One call runs at a time per board; it gives up after 45 seconds, and a call that gives up, or the
server stopping, ends `claude` and anything it started. The dialog says so when `claude` is not installed, not
logged in, too slow, or answers something that cannot be read. Answers are cut at 80 characters a term, 200 a
meaning and 850 for the summary. The newest 200 answers are kept in the collection `explains`, on your machine
only, in files only your user can read; only the server writes them. The read-only copy on claude.ai has no
question marks.

## Install as an app

The board's page can be installed as an app with its own window, name and icon, on macOS and Windows. Open the board
in the browser, then:

- Chrome and Edge: the cog menu at the top right of the board, "Install as an app", then confirm in the browser's
  dialog. The button shows only while the browser offers the install, so it is absent once the app is installed and
  in a window that is the app. A browser never installs an app without that one confirmation.
- Chrome, without the button: the install icon at the right of the address bar, or the menu, "Cast, save and share",
  "Install page as app".
- Edge, without the button: the menu, "Apps", "Install this site as an app".
- Safari on macOS: File, "Add to Dock".

The app is named after the board's title. Its Dock or taskbar icon shows the number of items that need you, the same
number as the chip in the title row, while the app is open. Safari shows that number only once notifications are
allowed for the app. When the board's server is not running, the app shows a page that says so and how to start it
(open the project in Claude Code and run `/river-board:board`), and opens the board by itself once the server answers.

Each project's board is its own app, since each board has its own address. To remove one: in Chrome or Edge, open the
app, then its menu, "Uninstall"; in Safari, delete it from the Applications folder in your home folder.

The icons are `skills/board/icon.svg`, rasterised once on macOS with QuickLook at 180, 192 and 512 pixels
(`qlmanage -t -s <size> -o <folder> icon.svg`, the output renamed `icon-<size>.png`). The SVG fills its square and
keeps the mark inside the central circle, so the 512 pixel icon also serves as the maskable one.

## Session meters

The board's header can show three small meters: the context window, the 5 hour quota and the 7 day quota. Claude
Code gives these numbers only to the status line command, so the setup points your status line in
`~/.claude/settings.json` at a small river-board script that feeds the board and still shows your own status line,
unchanged. It keeps a backup of settings.json before it changes it.

Turn the meters on in one of two ways:

- **At install.** When the plugin is enabled, Claude Code asks about the option "Show session meters on the board".
  With it on, the plugin sets the meters up at the start of your next session and tells you so, with the backup's
  path. `/config` shows the option to change it later. If it cannot set them up, it says why once, not at every
  session start.
- **In a session.** Type `/river-board:board meters` (or `meters on`). Claude makes the change at once and tells you
  what changed, with the backup path; `/river-board:board meters off` undoes it the same way. If Claude Code's
  permissions refuse the change, Claude gives you the line to type yourself with the `!` prefix. In a terminal, `python3 <the plugin's skills/board/board.py> meters-setup` prints
  the same change and asks before it writes.

The meters show after the status line's next draw, in every project with a board. Your status line command runs
through `/bin/sh`: move inline zsh- or bash-only syntax into a script file first.

- **Updates need nothing.** At each session start the plugin refreshes its copied scripts in `~/.claude/river-board/`
  when they differ from the installed version.
- **Undo.** Type `/river-board:board meters off` (or run `meters-setup --undo`). Your previous status line comes
  back. After an undo, also one made before the meters were set up, the plugin never sets them up by itself, even
  with the option on, until you type `/river-board:board meters`. Turning the option off in `/config` changes
  nothing already set up: the undo is the way back.
- **A project's own status line wins.** When a project's `.claude/settings.json` or `.claude/settings.local.json`
  sets a statusLine, the board's meters are not fed in that project. The setup says so when it finds one.
- **Windows.** The meters are not available on Windows in this version. Everything else works without them.

## Agents

Everything river-board knows about the coding agent that runs its sessions sits in one module,
`skills/board/agent_claude.py`, for Claude Code. The rest of the board asks it through `agent.current()` in
`skills/board/agent.py`, which picks the module named by `RIVER_BOARD_AGENT`, in any case (default and only value so
far: `claude`; an unknown name gets one warning on stderr and the Claude Code adapter).
The adapter covers:

- the session id a session's shell commands carry (stamped on Claude's talk lines as `sid`, and sent by the waiter);
- the project folder and the plugin options the hooks receive;
- river-board's own folder, `~/.claude/river-board`, and the settings files and the status line command and script
  the meters use. `RIVER_BOARD_HOME` moves only the registry of boards (`boards/`), the update check's
  `published.json` and `check_updates_off`; `meters-setup` and `statusline.py` always use the adapter's folder;
- the installs and marketplaces the update dot and What's new read;
- the Stop hook's input and the transcript the turn's full text comes from;
- the `claude` command Explain runs: its arguments, its environment and its model.

`board_meters.py`, which the status line runs, still reads Claude Code's status line fields itself: `meters-setup`
copies it alone beside `statusline.py`, so it cannot import the adapter.

A second agent is a sibling module, `agent_<name>.py`, with the same functions, added to `AGENTS` in `agent.py`. A
test (`tests/test_agent_guard.py`) fails when a file other than `agent_claude.py` has one of these on a line: a
`CLAUDE_` variable, `~/.claude`, a `".claude"` string other than the project's `.claude/board` and
`.claude/board.json`, `installed_plugins` or `known_marketplaces`, `claude -p` or the `claude` command,
`"--model"` or `"haiku"`, the hook input's `transcript_path` or `last_assistant_message`, or the transcript's
`isMeta` or `isCompactSummary`. It is a tripwire on these names, not a proof that nothing else depends on Claude
Code.

## Team

Phase 1 of team boards: a hub that knows the team, and notes between the members' boards. Shared cards, an overview
of the team's boards and stats come later.

### The hub

`skills/board/river_hub.py` is a small standard-library server, run once for the team on a machine everyone
reaches (for us, the VM over the VPN). It keeps its data in one folder: `team.json`, the members, the invites, the
notes and one event log per member. Tokens are never stored, only their SHA-256. The event logs are not trimmed yet:
each grows by one line per event, which phase 1 leaves for later.

```
python3 river_hub.py serve --data ~/river-hub --port 8790 --url http://<host>:8790
python3 river_hub.py invite --data ~/river-hub --name Avery [--role admin] [--days 7]
python3 river_hub.py remove --data ~/river-hub avery
python3 river_hub.py members --data ~/river-hub
```

`invite` prints a one-time link, valid 7 days, for the name given: the person joins under that name. `remove`
revokes a member's token at once. Both work on the data folder while the hub runs. A removed member's id is never
given again (a later Avery becomes `avery-2`), and its event log moves aside, so nobody inherits its notes.

### Joining

`board.py team join <link>` (or paste the link on the Team view) trades the invite for a member token and writes
`.claude/board/team.json` (readable by you only) and lists the team's files in `.claude/board/.gitignore`. The page
never sees the token: the board's server talks to the hub, and the page talks only to the board's server. `board.py
team leave` leaves the team; a board on a team joins another only after it leaves. An admin makes new links on the
Team view. The link may be `http` or `https`.

### Notes

- Send to... on a card (or `board.py team send --to avery,iris --text ... [--fyi] [--card <id>] [--no-track]`)
  sends a note to some members or to all. FYI means no answer is expected. "Keep a tracking card" (on unless FYI)
  makes a card under the one you sent from, in state blocked, that shows each reply and who has taken, answered
  and finished the note (a table for a group note), and moves to done when everyone is done. Without a tracking
  card, answers come back as a small incoming card.
- A note to you lands as a card in state incoming, at the top beside the cards that need you. Take it (optionally
  under one of your cards: it is numbered under that card), Reply to the sender, Reply to all for a group note, or
  Done with an optional answer. An FYI note has Got it. No session owns an incoming card, so no waiter wakes for it.
- A note card you took that reaches done any other way (the card's state on the page, `board.py`, a session) also
  tells the sender, once, with the card's last answer line if it has one.
- A recipient who leaves the team or is removed counts as finished on the tracking card, marked "left".
- Lines from teammates show with their names in the card's chat. Cards of team notes stay out of the read-only copy
  (`board.py mirror`), since they hold teammates' words.

### Sync

The board's server keeps one event stream open to the hub. Events are numbered per member, so after a break the
server asks for what came after the last one it applied, and the hub sends it: notes wait on the hub while your
board's server is not running. Your sends, replies and answers wait in `.claude/board/outbox.json` while the hub is
out of reach and go out in order when it is back; each carries an id, so a resend is not delivered twice. The
server retries after 1 s, then twice as long each time, up to 60 s. The Team view shows the link's state:
connected, retrying, removed from the team (the hub refused the token: nothing more is sent, and sends are refused)
or not joined. An event the board cannot apply is kept in `.claude/board/team_quarantine.jsonl`, the Team view says
so, and the next event is applied.

### Presence

The Team view lists each member's name, time zone and presence: online (their board is connected and has a page
open, seen in the last 5 minutes), idle (connected, no page open), away (not connected), with when they were last
seen.

### Security

- Phase 1 speaks plain HTTP inside the VPN. Put the hub behind TLS before anyone from outside that network joins.
- A member token is sent as a header on every request to the hub. Anyone with `team.json` can act as you: it is
  written readable by you only, and the page never receives it.
- Invites are one-time and expire after 7 days. An admin's `remove` revokes a member at once, and closes its open stream within 15 seconds.
- The hub checks the token before it reads a request's body, closes a connection idle for 30 seconds, serves at most
  64 connections at once, and closes a stream that falls 1000 events behind (the board reconnects for the rest). It
  keeps the answer to each client id for 30 days.
- Only admins list invites, make links and remove members.

## Files

| File | What it is |
|---|---|
| `skills/board/SKILL.md` | The protocol Claude follows: the data model, how to write a card, how to read replies |
| `skills/board/topics.md` | Lessons on putting a problem to the person for a ruling, read by the session only when a card needs one |
| `skills/board/board.html` | The page: a generic renderer, served as it is |
| `skills/board/board_server.py` | The local server: serves the page, keeps the documents as files, sends live updates |
| `skills/board/river_hub.py` | The team hub: members, invites, notes and their event logs (see Team) |
| `skills/board/board_team.py` | The board's side of a team: the link to the hub, the outbox, the cards notes become |
| `skills/board/board_cards.py` | Card numbers: the next sub under a number, and moving a card under another card |
| `skills/board/board.py` | The session's command line: reads, writes, the waiter, status, new cards, checks, snapshot, restore, the list of boards and join |
| `skills/board/board_meters.py` | The meters' feed: the status line passes its input to it, and it writes the numbers for the board's server |
| `skills/board/snapshot.py` | Writes the md files, and the snapshot of a claude.ai board when one is moved here |
| `skills/board/mirror.py` | Builds the read-only copy for claude.ai from the board's data files |
| `skills/board/board_hooks.py`, `hooks/hooks.json` | The Stop hook that sends each turn's full text to the board's server |
| `skills/board/board_explain.py` | Explain: the prompt, the `claude -p` call and the kept answers |
| `skills/board/board_updates.py` | The daily check of the published version, and the changelog's reader for What's new |
| `skills/board/agent.py`, `skills/board/agent_claude.py` | The agent adapter: everything that depends on Claude Code (see Agents) |
| `CHANGELOG.md` | What changed in each version, shown under What's new |
| `skills/board/sw.js`, `offline.html`, `icon*` | For the installed app: the service worker, the page shown when the server is not running, the icons |
| `commands/board.md` | The `/board` command |
| `tests/test_board.py` | Tests for the server and `board.py`: `python3 -m unittest discover -s tests` |
| `tests/test_mirror.py` | Tests for the read-only copy and `board.py mirror` |
| `tests/test_turns.py`, `tests/test_explain.py` | Tests for the full text of a turn and for Explain |
| `tests/test_updates.py` | Tests for the update check, What's new's changelog route and the changelog's headings |
| `tests/test_agent_claude.py`, `tests/fixtures/claude/` | The contract with Claude Code: recorded hook inputs, status line input and transcript |
| `tests/test_hub.py`, `tests/test_team.py` | Tests for the hub alone, and for moves and notes between two boards and a hub on loopback |
| `tests/test_agent_guard.py` | Fails when a file other than the adapter names Claude Code |

## Limits

- The page cannot be previewed by Claude, so layout problems are reported by you.
- The page opens only on the machine that runs the session. From a phone or another device you can only read the
  optional read-only copy on claude.ai, and answer by typing to the session.
- The read-only copy refreshes only at the end of the home session's turns. Cards a joined session writes, and changes
  made in the cog, reach it at the home session's next turn. The "published" chip's tooltip gives the copy's time.
- Desktop notifications from the page depend on the browser allowing them. The chime does not.
- Joining a board from another folder works only for the same user on the same machine. The list shows every board
  of this user, and nothing is joined without your yes.
- The meters stay per session: the header shows the home session's context window, not a joined session's.
