# River Board reference

Everything the board does, in detail. For what it is and a quick start, see the [README](../README.md).

## Quick install

In a terminal, in your project's folder: `curl -fsSL https://raw.githubusercontent.com/roy651/river-board/main/install.sh | sh`. It works for IBM Bob, Codex
and Claude Code, and the same line updates. What it does, its options and the steps by hand are in [Install](#install).

For Claude Code alone, in a shell: `claude plugin install river-board --marketplace roy651/river-board`. In a session:
`/plugin install river-board --marketplace roy651/river-board`. Either adds the marketplace when it is not added yet.
A session that was already running then needs `/reload-plugins`. A new session needs nothing.

### Updates

Turn on auto-update once: `/plugin`, the Marketplaces tab, `river-board`, auto-update (off by default). Who installed it before 0.50.0
has it from the marketplace `cc-plugins`, which goes on giving new versions: read `cc-plugins` for the marketplace's name below. Claude Code
then installs a new version on disk by itself, within 10 minutes after the first message of an interactive session.
A session that was already running loads it with `/reload-plugins`, a new session loads it at start. Without
auto-update, in a shell: `claude plugin marketplace update river-board && claude plugin update river-board@river-board`.

After an update, the next board command of an updated session restarts the board's server on the new version, and
`/river-board:board` does it at once. The open page reconnects by itself, and reloads once the server runs a newer version than
the page, also in the background. It comes back on the same tab and card, scrolled as it was. It waits while you type, while
words, a choice or a file are not sent, while a menu, a form or a dialog is open, while a write is on its way, and on the Team
page while a card is open there or the page is scrolled. It reloads once for each version of the server.

A dot by the settings button says when an update waits, in the most urgent of three states: reload this page (the
board's server runs a newer version than the page, which waits to reload by itself or could not), type `/reload-plugins` in your sessions (Claude Code installed a
newer version than the server runs), or a newer version is published (update the marketplace in `/plugin`: the
Marketplaces tab, the marketplace, Update marketplace). Hover it for what to do. It pulses slowly until you open it
for that version (not at all with reduced motion on), and a click opens **What's new**: the changelog, newest first,
the versions you do not run yet marked New. The settings menu opens What's new too. The list comes from
[CHANGELOG.md](../CHANGELOG.md).

To know the published version, the board's server reads river-board's `plugin.json` and `CHANGELOG.md` once a day
from the GitHub repository of the marketplace you installed it from, as Claude Code records it in
`~/.claude/plugins/known_marketplaces.json` (`raw.githubusercontent.com/<owner>/<repo>/<ref or default
branch>/<river-board's folder>/`), or, where the marketplace names a repository of its own for river-board, from that one. It sends nothing else, gives up after 5 seconds, says nothing on a failure and tries
again an hour later (a day later after an HTTP 4xx answer, such as a private repository), and keeps the answer in
`published.json` of the shared folder (see [Files](#files)), one entry per marketplace address. A marketplace in a local folder
has no published version, so there is no check. The plugin option **Check GitHub daily for a newer river-board**
(`check_updates`, on by default; `/plugin`, the Installed tab, river-board, Configure options) turns it off. The
plugin's session start hook passes the option on to the server, so a change takes effect from the next session start.

**Update now.** Under What's new, the board offers to update itself where it can, says first what that does, and does it at one press on the page:

- the folder `install.sh` keeps (`~/.river-board/app`): it runs that `install.sh` again with `--yes`, for the agents whose hooks run from the
  folder, and connects no other. It fetches from where the copy was installed, which can be a fork. An agent whose command the board does not
  find is left out, and the page says which
- Claude Code's plugin, when the `claude` command is found: `claude plugin marketplace update <name>`, then `claude plugin update
  river-board@<name>`, with `--scope` where it was installed for one project. Then type `/reload-plugins` in your open sessions. The page says so when it is back

Both install the newest version there is, which can be a later one than the page named from its daily check. Then the board's server restarts on
it, and the page reloads and names what is installed. While an agent the board runs is in a turn, the button waits.
What the commands printed is in `.claude/board/update.log`, and how it went in `update.json` beside it. After a failure or an interruption the
page says why, the version before goes on, and you can press again. Without the `claude` command the page shows the two commands as one line.
A git clone of yours is never pulled: the page shows its commands. The request has to come from the page, and names only the version it showed.

**A board that runs from a git clone** (Codex, Bob) has the dot too. The server asks the clone's own GitHub repository
(`remote.origin.url`, when the clone holds the marketplace), at the same address, as often, and with the same silence on
a failure. The dot says a newer version is published and gives the two commands, with a copy button in What's new:
`git -C <clone> pull` and `python3 <board.py> init --agent <agent> --yes`. After the pull it gives the second one until the
server runs the new version. Nothing is pulled by itself. For the folder `install.sh` keeps (`~/.river-board/app`) the dot gives
one line in place of the two, on Windows the three of [On Windows](#on-windows): what installed it, with this board's folder in front and `--agent` for the board's agent, so
that an update connects no other. An empty file `check_updates_off` in the shared folder (see [Files](#files)) turns the
check off there.

## Quick start

| You want | What to do | What happens |
|---|---|---|
| A board for this project | In a session in the project folder, type `/river-board:board` | The session offers the work streams it would put on the board, opens the page in the browser and becomes the home session |
| To answer Claude | Reply on the card and press "Send to Claude", or Enter (Shift+Enter starts a new line) | The session wakes while the header's chip says "listening" or "running". When it says "away", type "read the board" in the chat |
| A new work stream | The plus button in the header, or `/river-board:board <text>` | A new card with your text as its first note |
| Something checked on a schedule | The plus button, tick "New recurring card", and give the instructions, what is worth your attention and the schedule | A card that runs every N hours, daily or weekly. Runs with nothing for you add one line to it; a run with findings opens a result card, W57.1. See [Recurring cards](#recurring-cards) |
| A second session on the same project | Start it with a name of its own ("work on the board as <name>"), then type `/river-board:board` | It joins the board and offers to add its own work streams |
| A session in another folder on the same board | In that folder, type `/river-board:board` and choose the board to join | It lists your other boards, asks whether to open a new board here or join one, and on join works on that board under its own name |
| The board again in a later session | `/river-board:board` | It says what waits for you and starts listening |
| To see and answer the board on your phone (optional) | Tick "Board on my phone (private claude.ai page)" in the cog | The home session publishes a private page of the open cards on claude.ai, where you can reply to asks, and a red "published" chip beside the title links to it. See [Board on the phone](#board-on-the-phone) |
| Meters in the header (optional, once per person) | Run `board.py meters-setup` yourself, in your own terminal | See [Session meters](#session-meters) |

## What you get

- **One card per work stream**, with a status, a stable title and a one-line tagline that says what is new, what
  blocks, or whose move it is. Cards that need you come first, cards with news second.
- **A card's rows**: its title with the number at the right, a dot before the number when there is news since you last read, then its
  state, its board and the date, and, when it has one, its parent (a result's recurring card). A long title is cut; hover it, or open the card, for all of it. "your move · 2" says
  that two questions wait for you. The row under the chips is the place of relations between cards.
- **Rename a card**: the pencil after a card's title lets you change the title on the page. Its number stays.
- **What you have not sent**: a card has a small pencil beside its number while one of its boxes, or a form of its Actions menu, holds text, a chosen option or
  files of yours that did not go out. It comes with the first letter, on the open card and in the list, and goes when you sent or emptied it. A press on a closed card opens it at that place. A discussion and a card of
  the team backlog have it too. A form that opened with words of the card counts once you changed them.
- **Card numbers**: every card has a number, W1, W2 and so on, given once and never reused. Say "merge W3 into W7"
  and Claude knows which cards you mean. A click on the number copies it. A result card of a recurring card is
  numbered under it: W57.1, W57.2.
- **A card's tabs**: Summary (with "New since you last read", "Where it stands" and "Answers you have read"), Needs you, and
  Chat, the lines said on that stream (see [Layout choices and Chat](#layout-choices-and-chat)). Artifacts and Pins come after
  them when there is something to show. The left and right arrow keys go from tab to tab.
- **Artifacts**: what came up on a card that you can open, each thing once, the newest first: links to claude.ai artifacts, then files and
  pictures, then other links (folded when there are more than five). It reads the card's Summary, its asks with your replies and
  Claude's answers, and its chat, whoever wrote them, also on an archived card. Under each thing stands who brought it and when it
  came up first, for a bare address after the words around it, in quotes. A press on "in the chat", "in W3-D2" or "in Summary" goes to that place. A link that stands in the Summary only
  has the time the Summary was last written. The files that you or your agent named by their path stand there too when the board may open
  them (see Open below): the ten newest, the rest folded under "More files". Left out are addresses inside commands, and notes that were
  not sent yet. The tab shows only on a card with something in it, and the page asks the web for nothing.
- **Pins** ("Show pins" in the cog, off by default): pin a block, a chat line or any text you select on a card, and
  find it again from the Pins side.
- **Links and paths**: web addresses open in a new tab, and file paths show as chips with a "Copy path" button.
- **Open**: a path of a file that is there has Open beside Copy path. It shows the file in a new tab, to read only: text (the first
  2 MB), Markdown, pictures and PDF (up to 25 MB). HTML, SVG and scripts show as text and do not run. A PDF opens in the browser's own
  viewer. Any other file has Show in Finder (Show in Explorer on Windows, Show its folder on Linux), and so has the page of an opened file. The
  board itself starts no file.
  It opens files in the project's folder, with links followed to where they lead. For a file in the folder of a session of this board the
  button says "Open...": the first press asks "Also open files from" that folder, and it counts from your yes on. The settings menu lists
  these folders, each with Take away. It does not open anything of `.git` or of a board's own folder except attachments, files of
  another user, and files whose name says that they may hold a secret (`.env`, `*.pem`, `*.key`, `id_rsa`, `api_key.txt`,
  `credentials.json` and the like): there the chip's title says why. A hard link counts as a file of the folder it stands in. A
  path in a teammate's words, in a pin, in a discussion or in the morning digest has Copy path alone.
- **Paths between backticks**: in your and your agent's words, a text between backticks that is one path shows as such a chip too. A path with
  spaces and a bare name such as `report.md` do so when the file is there, since they could also be a command or code (`cat out/a.md`,
  `console.log`). In a code box, in a teammate's words and in the digest they stay code.
- **Items that need you**: a decision with its options and Claude's recommendation, or an action with the exact
  command and a Copy button. Every item has a reply box and a button that names who gets it ("Send to Claude"), and an id (see
  [The id of an ask](#the-id-of-an-ask)).
- **A free text box at the bottom of every card**, and a "New work stream" form (the plus button in the header) to open a stream
  from the page. When the board has tabs, the form lets you choose the card's board, the open tab's first. On the Chat side
  the box stands above the lines.
- **Replies that wake the session**: while the header's session chip says "listening", a reply you send on the page
  wakes the session with nothing typed in the chat. It says "running" while a card runs or a session works on a
  reply it has read, and "away" when no session listens. A card owned by a second session says whether that session
  is listening.
- **New sessions connect with one press**: a session you start in the board's folder, or below it, shows in a line above the
  cards. Press Connect, with the name it proposes or your own, and it works on the board: nothing is typed, and it spends nothing
  before that. "Not this one" is remembered for that conversation. See [Connecting a session](#connecting-a-session).
- **"not listening"**: a session that owns a card on the board and has had no waiter connected for a minute is marked
  "not listening" in red on its cards and its session tab, and, for the home session, on the header's chip.
  Its replies wait until it listens again. A shorter gap, such as a reconnect, shows nothing. A busy session, one
  with a running card or a reply it has not closed, gets ten minutes, since its waiter ends at every wake.
- **"sent to Claude"**: while a reply or a note on a card waits for Claude to read it, the card's state pill says so.
- **"running" on a read reply**: once Claude has read your reply and until it closes or reopens it, the card's state pill says "running" and
  the card stands under Running, unless it asks you something else. When Claude closes the reply it goes back to where it was, or to where Claude puts it. A card
  you have open stays in its place in the stacked view meanwhile, until you go to another one. In the split view its row goes at once, and the pane stays as it is.
  The digest, `check`, `status`, the phone page and what your team sees go by the same place, whatever state the agent stored. A card that is done stays done for the team.
- **Parked cards with a due time**: a parked card shows under its title what it waits on and when it is due, in
  your zone, and says when it is overdue. At the due time the session wakes by itself to run its check or ask you.
  Parked and done cards are drawn dimmer (a fainter left edge, a muted title); a parked card that is overdue or has
  news shows at full colour, at the latest half a minute after it comes due.
- **Back from park**: when a card leaves parking, Claude writes where it stands and the next move, marked
  "Back from park" in "New since you last read"; `board.py check` names a card that left parking without one.
- **Parked cards carry no open ask**: `board.py check` names a parked card that still has an open or answered item.
- **A deadline and a board**: a card's `deadline` ("YYYY-MM-DD") shows on its head as "due <date>", red once the
  date is past and the card is not done, and its `area` shows as a tag. Both show in the table of the team's page and side
  panel too. "Deadline..." in the Actions menu of an open card of yours opens a small form with a date box. Done or Esc
  closes it, and clearing removes the date. "Move to board..." sets the board (see [Tabs and boards](#tabs-and-boards)). `board.py check`, and every write command, flags a deadline that is not
  a date and a board over 40 characters. Such a value is not shared with teammates.
- **Checks on every write**: `board.py set`, `update` and `batch` print the check's findings for the cards they wrote.
- **Files in replies**: paste or drop any file into a reply box, a note on a card or the New work stream form, or choose
  files with the paper clip beside the box, up to 25 MB each. A file uploads at once and shows under the box with a cross to take it off. Images (PNG, JPEG, GIF, WebP)
  show as thumbnails, other files as a chip with name and size. Claude opens each file before acting on the reply.
- **Structure in replies**: Claude's transcript lines and answers, and your own replies, show paragraphs, bullet
  and numbered lists, `inline code`, **bold**, `#` headings, `|` tables, `[text](https://...)` links, and fenced
  blocks as code boxes with a Copy button. Paragraphs, headings and lists on a card's Summary and in an ask show code, bold and links too. A code box, a note to send
  and the cells of a table there show as typed. The phone page shows bold and code. A `**` in a path, as in `src/**/shop.py`, stays.
- **Answers you have read** stay on Summary: the newest five, each a line with its time and what you had
  asked. A click opens one, and all of them are on the Chat tab. The newest stands open when it is long, until the
  findings are written again.
- **Findings that stay current**: the server stamps when a card's Summary was last written, and
  `board.py check` names a card whose transcript ran 5 or more of Claude's lines past them.
- **Cards in groups by state**: Incoming, Needs you, Running, Blocked, Idle, Parked, Done, each a group with a band
  at its left that names the state, counts the cards in it (the tooltip of Needs you says how many of them you have answered) and folds or opens the group on a click. Idle and Parked start
  folded, and what you fold is kept per viewer. A state with no card has no group. A card with an open ask is
  under Needs you whatever its state. One whose agent left it as your move, with no open ask, no Read and no reply on its way, stands under Idle (since 0.63.0), or under Parked while it waits for a colleague's answer, until the agent writes a new state. A card under Needs you says "your move", and shows what it does meanwhile in a small second pill ("running",
  "blocked by W81"); after your answer it goes back once you click outside it or open another card. In the split view its row goes as soon as the agent has read the answer. A card with words you have not sent does not go into a folded group: it stays, with its pencil. A card you type in stays where it is until you leave
  it; one that only has the focus, until the page was not touched for a minute. The board refuses any other state, and tells the
  session what to use; a card that has one from before 0.45.0 shows under Idle as "unknown state <its state>". Within a group, news first, but
  parked cards by due time only, soonest first. The split view's list uses the same groups. When the order changes
  while you read, the card you look at stays in place. A card's left edge carries its state's colour. A sub-card
  (W57.1) sits in its own state's group, not beside its parent, with a line under its chips, "Parent: W57 <title>". Its
  parent shows a line of the children still in play (number and state, or "needs you"), at most six and "+N". Each
  name is a link that opens that card, also when another tab or a folded group hides it (the tab changes, and the
  opened group is not kept). A recurring card's result keeps its "From W57 <title>, run ..." line.
- **Alerts**: a chime when a new item needs you while the tab is not in front, and a rising three-tone chime when a
  team note comes in, also with the tab in front ("Alerts" in the cog, per viewer). The sound needs one click on the page
  after each load. When the page reloads by itself, Chrome and Edge remember the click; elsewhere it needs a new one.
- **Your backlog** for cards with no date and ideas for later, in a drawer above the archive (see [Your backlog](#your-backlog)).
- **An archive** for finished streams, and **a log**: every card's transcript in one timeline, one short line each,
  folded until you open it, and off in the cog if you do not use it.
- **A settings menu** (the cog in the header), in two columns, or one on a small window. **Agents**: Bob works without asking, Antigravity works without asking and Codex works without asking,
  Overview in the morning digest, Echo my replies in the chat (each of them off by default), Offer new sessions to connect (on by default) and Explain with. **Phone**: the board on
  your phone, its pushes and its reads. **Look**: theme, colours, size and width, for your own view. **Board**: title, countdowns, time
  zone, Order cards manually, Alerts, Show pins, Show the log, Keep the header in view. The i beside a setting says what it means. At
  the foot: What's new, First steps, Connection check, Install as an app, and the version of the board server that is running, which
  stays the older one until that server restarts.
- **A split view per viewer**, the toggle after Expand all: the cards as a list at the left (with the rows of
  the cards: title and number, then state, board and last change, then the parent) and the chosen card, open, at the right, as in Gmail or Outlook. Drag the
  line between them to resize the list (56 px to half the page; double-click for a third), and use Arrow Up and
  Arrow Down in the list. Narrower than 240 px a row shows the number and the title, with a dot when the card needs
  you, and the Log shows only its summary line; narrower than 160 px, the number alone without its W (20.1), in the
  state's colour. The header stays put and the list and the card scroll each on their own; the Archive and
  the Log sit at the end of the list. Hover a row for its whole title, summary and next step. Choosing a card does
  not mark it read. Below 720 px wide the page shows the stacked view.
- **Size and width per viewer** in the cog: Size zooms the whole page to 100, 110, 125, 140 or 150 percent, and
  Width sets the column to Narrow (920 px), Wide (1280 px, the default) or Full (the whole window).
- **A header that keeps to one row**: the title (cut with an ellipsis on a short row, the full title on hover), a
  chip with the number of items that need you, the session chip, the phone page's sign, the board's last change time (a clock and `HH:MM`, with
  the date when it is not today, and the full time on hover), the usage strip and the cog. When the row is short, it gives way in this order: the
  last change time (it is on the strip's hover and in its panel), the agents' names (two letters stand for each), the words of the chips and the length of the bars,
  the search box, all agents but the fullest one, and the strip, which is then an icon. The chips are then signs with their words on
  hover: a number, and a dot that is filled while the session runs, a ring while it listens, crossed when it does not. "not listening" stays
  a word until the strip is an icon. Only when even that is too wide (a phone, a large Size) does it wrap. Countdowns, when set, take a second
  row, with the search box and four icon buttons at its right: New work stream, Collapse all, Expand all and the view toggle. Without countdowns
  those sit left of the cog.
- **Colour palettes**: Slate, Paper, Ocean or Contrast, each with a light and a dark set, chosen in the cog per viewer.
- **A time zone per viewer** in the cog: UTC by default, this device's zone, or any name such as `Europe/Berlin`.
- **Times in card text** written as `HH:MM UTC` show in your zone, with the written time on hover.
- **The usage of all agents** in the header, each by its name, or by two letters (Cl, Cx, An, Bo) on a short row: how much of each agent's quota is used, green, amber or red by its pace.
  A click opens the panel with every quota, the burn rate by the hour and each session's context. See
  [Usage panel](#usage-panel). Claude's figures need one setup command once (see [Session meters](#session-meters)). Until then
  the header says "Meters off".
- **A header that stays in view**: the title row, and the countdown row when there is one, stays at the top while
  you scroll ("Keep the header in view" in the cog, on by default, off on a narrow window).
- **A Compact menu** beside the home session in the usage panel, yellow from 40 percent of its context and red from 70: "Get ready to
  compact" asks Claude to save the project's state (handoff, memory, cards) first. It never types anything. When it shows "Ready: type /compact", the
  menu says: In the terminal where this Claude session runs, type /compact and press Enter. "Hold: see
  note" means Claude found a gap, and the menu's note says which. Ready and Hold lapse back to "Compact" when the
  context moves or a card changes. With no session listening it shows "Not listening", and it
  asks nothing.
- **The board on your phone** (optional, off by default): tick "Board on my phone (private claude.ai page)" in the
  cog, and the home session keeps a private page with the open cards and their asks on claude.ai; reply there and the
  session reads it. A small blue phone in the header links to it. See [Board on the phone](#board-on-the-phone).

## How it works

The page is served from your machine by a small server, one per project, on 127.0.0.1 only. Every card, item and
transcript line is a file under `.claude/board/data/` in the project folder. The server is the only writer, so
what you type and what Claude writes never overwrite each other. Claude reads and writes through `board.py`, a
command line over the server. After `/board`, Claude runs `board.py wait` in the background: it ends, and wakes
the session, when a reply waits or a parked card comes due on one of that session's cards. Each session waits
under its own name: the server refuses a second waiter under a name that already listens.

### Who gets the page

Everybody who is signed in to this computer can reach 127.0.0.1. So the board's address alone shows nothing of the board, only how to open
it. Your browser has a key, and with it the page opens by itself:

- `board.py start` opens the board with a key that works once and for two minutes. The browser gets it from a file that only you can read,
  never from the command line. This key stands in no address and in no history. (The page's key, which the browser keeps, does stand in the
  address of an attached file: see "Attached files" below.)
- The browser then keeps the page's key, for this address and port. A reload, a bookmark, a second tab and the installed app open by
  themselves, also after the server started again or was updated.
- A page that is open while the board goes from an older version to 0.60.0 gets its key by itself. A browser in which no page was open says
  once what to do.
- For another browser: `board.py start --link` prints an address that works once and for two minutes. A private window, and a browser whose
  site data you clear or block, need it each time.
- `board.py start --new-key` ends the keys of all browsers, the board's token, and every connection that was made with them. Do this once after
  the update to 0.60.0 when others are signed in on this computer: whoever opened the page before then may still have the old token. The
  sessions' waiters, the hooks and an agent at work go on by themselves. Open pages of the browser that opens load again. A page in another browser
  says what to do. An app that Safari put in the Dock must be added again.
- When another program has taken the port while the server was down, the board gets another address, a new token and a new key, since that program
  could have heard the old ones. Bookmarks and installed apps still lead to the old address: make them again from the page that `board.py start` opens.

It keeps out who finds the address. It does not keep out a program that runs as you, or an administrator of the computer. And while the
board's server is down, another user can take its port and read the key that a browser shows there. That key ends when the board's server starts
again while they have the port. If they left it before that, it does not: `board.py start --new-key` ends it.

### Connecting a session

In Claude Code the plugin has a hook that runs in the background, from the start of a session and again after each turn. In a folder
with no board, there or above, it ends at once. Otherwise it writes the session's offer into `.claude/board/connect/`, and the page
shows a line for it, three at most until you unfold the rest. The line goes when the session ends.

- **Connect** wakes the session, which reads the board's skill, joins under the name in the box and listens. The name proposed is the
  home session's while no other session works as it. When the session does not listen within two minutes, the line says what to type
  in it, with Copy. It may be in the middle of a turn, or wait for a permission.
- **A name is free at once** when the session that had it is gone: you closed its tab, or its process ended. The new session gets the
  cards under that name. While its process runs, the name is its own, however long it is silent. Of a session from before 0.53.1, or
  without hooks, the board does not know the process: its name is free one minute after its waiter was heard last, or ten while one of
  its cards runs or has an open reply, and the refusal says how long that still takes.
- **The name is that session's** from the moment you press Connect, also over a restart of the server. While its process runs and its tab is there, a waiter
  of any other session is refused under it, also of one that had the name before and was resumed. After `/clear` the new conversation in
  the same window keeps the name.
- **Where an open session is**: connected, it has a tab, also without a card. After Connect it has a line until it listens. Else Find running
  sessions lists it, with Connect and the name it had last while that is free. One whose tab you removed is listed there only. One
  that stopped listening keeps its tab, marked "not listening", and the i on the tab has **Connect again**, or what to type in it. When
  the line says "Write any message in that session once", the session hears of Connect after that turn.
- **Not this one** is kept by the conversation's id, also when you resume it.
- **After that** the hook looks after the session: when a reply or a due card waits and its waiter has been gone for a minute, the
  hook wakes it. It says the same thing twice at most, ten minutes apart, and leaves 30 seconds between two wakes.
- **Find running sessions**, in the + menu, shows every session on this machine that is on no board, whatever its folder. It looks when you
  press it, and at no other time. Claude Code lists its own (`claude agents --json`). A session in this folder that began before the
  plugin was there, or with an older version of it, needs `/reload-plugins` typed in it once, and then any message.
- **Connect for a session in another folder** joins that folder to this board, as `board.py join` does: it writes `.claude/board.json`
  there, with the name from the box. Every folder below without a board of its own joins with it, and the line names those with a git
  repository or a `.claude` folder. The name of the home session is not possible there. Then write any message in that session once: its
  hook did not wait in a folder without a board, and runs again after the turn. After `/clear` in its window the press counts for the new
  conversation. Until it has joined, **Cancel** takes the file away again, unless somebody changed it or another session works on the board from there. There is no Connect where the folder has a `board.json` already, is the home folder or above it, is a folder for
  temporary files, or cannot be written in: the line says so. A session in the folder of another board shows with that board's title.
- **Codex, Bob and Antigravity in a terminal** come from the list of programs (`ps`, and `lsof` or `/proc` for the folder), since none of
  them lists its sessions. There is no Connect: the line gives a command for a terminal that joins the folder to this board (`board.py join`, and
  `board.py init` where the agent does not have River Board yet), or, in a folder with a board, what to type in the session. Notes on the cards of
  that session then reach it in its own folder, also in the turns the board runs. A Codex session shows after its next message with Connect,
  which lets the board run it. Below stands the line for a board of its own there. Of a command line the board keeps only which agent it is. On
  Windows, and where these commands fail, they are not looked for, and the page says so.
- **A session that a program runs** with the Agent SDK is in Claude Code's list like one in an editor, so it shows too. Its hook ends at once, so
  it never joins: Cancel takes the folder back.
- **Not offered**: sessions the board starts itself, `claude -p`, subagents, and a Claude Code older than 2.1.214.
- **Codex, Bob and Antigravity** offer their sessions too. They read what you write at their next turn, as before, so Connect only
  gives the session its name on the board.
- **Off**: "Offer new sessions to connect" in the cog. `/board` works with it on or off.

Each open session in a folder with a board has one such process, about 25 MB. Only the page can connect a session: it sends the
session's id and a name, and never a folder or a command.

A session in another folder can work on the same board. Every server lists its board in
`boards/` of the shared folder (see [Files](#files)) (folder, title and home session, no address or token). When `/board` runs in a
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
board. The one exception is a conversation on the board: when the hooks' folder has no board and exactly one board
records the conversation's waiter (as below), the hooks report to that board, so the turns of a conversation started
in a sibling worktree still reach it. A folder with a board of its own keeps it; then, and from a folder with no board
when several boards record the conversation, each board that records it gets only a sighting of the hook (no turn, no
session name), so it does not mark the conversation "no hooks".

Each board keeps a session record, `.claude/board/sessions.json` (kept out of git by `.claude/board/.gitignore`): one
entry per conversation id, for the last 50 conversations and any whose waiter is connected. The hooks add the agent,
the folder they ran in, that folder's session name and the time of each start, prompt and end of turn; each waiter
adds the name it listens under, its folder, since when and when it was last heard, and, when another conversation held
that name before, which one and when it changed. `claude_ids.json` beside it is still written as before, for older
versions. The page shows the record on the header's session chip and each session tab: a
one-line hover, an i that opens the conversation with the command that resumes it, and two marks styled like
"not listening", which its cards have too: "two names" (one conversation listens under two names within ten minutes)
and "no hooks" (its waiter has listened for more than ten minutes and none of the conversation's hooks reached the
board: type `/reload-plugins` in it). How a stopped session shows is in the next part. `board.py sessions` prints one line per name, the home session first, with the
conversation behind it, its resume command and "no hooks" when it is marked so.
"Move to board..." makes a card another session's when that session runs the board (see [Tabs and boards](#tabs-and-boards)):
it writes the card's `area` and `owner` and an answered item of kind `moved`, so that session's waiter wakes for it. An
archived card or an incoming team note cannot be moved.

**Why a session stopped** (from Claude Code 2.1.78 on; an older one runs the other hooks as before). When a turn of Claude Code ends with an error of its service, Claude Code runs the hook event
`StopFailure`. The session's chip and tab then say "stopped at 07:09", and a line under the tabs says why and what to do:
"Session home stopped at 07:09: its sign-in has run out. Type /login in its terminal, then write to it again." There is one
such sentence for each error Claude Code names: the sign-in, an organization that is not allowed, an account on hold, the
payment, a usage limit (with the time it resets, when the message holds one), a refused request, a model that was not found,
an error of the service, an answer that was too long, cloud credentials, and one for an error without a name. It goes away when
the session is heard again: at the start or the end of its next turn, at a line it writes on the board, or at a waiter it
starts. Hide takes the line away until that session stops again; the chip and the tab go on saying it. The hook asks no server: it leaves a file in `.claude/board/stops/`, which the board's server reads within 10 seconds
or at its next start, so it costs the session nothing when the server is down. Of Claude Code's message only the kind of error
and the reset time are kept. Codex and IBM Bob have no such event. A session that was running when the plugin was updated needs
`/reload-plugins`.

**Restart a session on the Claude Code installed since.** Claude Code updates itself, and a session that runs goes on with the version it began with.
A dot on its tab, and by the header's session chip for the home session, says so: "Claude Code 2.1.360 is installed, and this session runs on 2.1.358." Press the dot, or the i. The panel
says what is at work in the session and what becomes of it, and offers **Restart now**. The board restarts that one session, by your press alone, and only while it is as the panel showed it: at the
press it looks anew, and when a turn began, a helper started or the name went to another conversation, it restarts nothing and says "Something has changed, look again."
What a restart does, tried with Claude Code 2.1.358 (`claude respawn`):

| In the session | At a restart |
|---|---|
| The conversation, its settings, its PATH | stay |
| Commands in the background | go on |
| Planned wake-ups | stay |
| Helpers | start again by themselves. A command one of them runs at that moment is cut off, and the helper is told so |
| What it watches (Monitor) | ends, and an idle session is not woken for it. The session has to start it again |
| A turn at work, or a question to you in its window | ends, and the session may not go on with it by itself |
| Its waiter | ends, and the session starts it again within some seconds |

After the press the panel says "Restarting..." until the session has started again, at most two minutes, and no second restart runs meanwhile. The list comes from the session's hooks:
it is what went on at the end of its last turn, so what a turn at work has started since is not in it. There is no restart that waits until the session is quiet: Claude Code calls a session busy as long
as the board's waiter runs in it, so nothing says for sure that a turn is over. A session that ran when River Board was updated to 0.61.0 has no button until its next start, since the board
did not see it start and knows neither its PATH nor all its turns: the panel has the line to type. A session in a terminal window cannot be restarted from outside: the panel has the line to
type after /exit, which ends its helpers and its commands in the background. The dot needs the session meters (the status line says the version), so there is none on Windows or with the meters off, nor for
a session whose folder has no board of its own.

**Before the sign-in ends.** Once a day at most, while a page is open, the board's server runs `claude auth status --text` and
reads one line of it, "Sign-in ends: ...". From three days before, the page shows a line with the day and the command, and
Hide, which holds until the sign-in has another end. The other lines of that answer name your account: they are neither kept
nor shown. The day is in `sign_in.json` in `~/.claude/river-board`, once for all your boards, so after a `/login` the line can
stay for up to a day. `RIVER_BOARD_SIGN_IN_CHECK=off` in the environment of the board's server turns the check off.

The record also checks the folder's board. When no `--project` is given and the agent gives the conversation's id,
`board.py` first reads, from the disk of each registered board, which boards record that id: the boards on which
the conversation's waiter listened (its names in `sessions.json` or `claude_ids.json`; it starts no server). Hook
sightings alone do not count, as every conversation's hooks reach the board of the folder it started in. When the
folder finds a board that does not record it while another board does, the command ends with exit code 5, names
both boards and prints the `--project` command for each, before anything is started or written. When no folder
holds a pointer and exactly one board records it, the command works on that board, with the conversation's name
there as the default session when it has one, and says so on stderr ("No board here or above: using ..."); with
several it lists them and ends with exit code 1. A waiter takes that board at its first pass only; at a later pass, a folder whose pointer
is gone ends it with "No board here or in a parent folder", as before. A first command
of a conversation on a wrong board, before any waiter of it listened on a board, is not caught. `doctor` adds an `info` line naming the conversation's board when the folder's board is not one of them.

You never start or stop the server. `/board` starts it and opens the page once. It ends by itself after 30
minutes with no page open and no waiter. A new server keeps the last one's address, so an open page reconnects by
itself. After a plugin update, the next `board.py` command of the updated plugin restarts a server older than it, and the page
reconnects the same way. Whoever starts the server, a waiter included, starts the newer of its own copy and the
installed one (the highest river-board install that reaches the project), so a waiter that outlived an update brings
the server back on the new version, and a development copy newer than the install keeps its own. It refuses requests from any other web page on your machine.

Four timings can be set in the environment, in seconds. They exist for the tests, which shorten them, and each
process reads them when it starts. `RIVER_BOARD_TEAM_QUIET_SECONDS` (default 5) is how long a shared card waits after
its last change before it goes to the hub. `RIVER_HUB_PING_SECONDS` (15) is how often the hub pings a stream and
checks its token again. `RIVER_BOARD_NAME_TAKEN_SECONDS` (15) is how long a waiter refused under a name that already
listens keeps trying before it exits. `RIVER_BOARD_RECONNECT_SECONDS` (2) is the waiter's pause before it starts a
server that went away again. Leave them unset in normal use.

Attached files go to `POST /api/attach` (the file's bytes as the body) and are kept as
`.claude/board/attachments/<id>`; `GET /api/attachments/<id>` serves them back. Both need the board's token, like
every other route. Only PNG, JPEG, GIF and WebP are served inline; every other file is served as a download, so
nothing uploaded can run as a page on the board's address. A file's address holds the page's key, so it
shows in the browser's history and in a downloaded file's "where from" details. Snapshots do not include the files.

Open is a link to `/file/open`, with the path and a key that only this server can make for that path. It works from the board's own page only, looks the file up again and
leads to an address `/file/<ticket>`, which is the one the tab keeps. The link does not run out: it is good as long as the board's token, also after a restart of the server. Chrome
notes the link, with the path and the key, in its history file, and it stays in the address of a tab that was refused, for instance when the file is gone. It opens only
what the page may open at that moment. The ticket stands for that one
file for an hour, in the server's memory, and is not the board's token. Each use of the address looks the file up again. The file's text
is in a frame with a sandbox policy, so nothing in it can reach the board. `POST /api/files/look` says which of a card's paths are there
and may be opened, with their links, without reading them, and `POST /api/files/show` shows a file in its folder.

The folders you said yes to are kept outside the project, in `~/.river-board/trust`, for this board alone. A folder counts while it is the same one at
the same path. Another user of the same computer who can reach the board's port can do what you can do on the page, opening files included.

## Requirements

- Claude Code, OpenAI's Codex CLI, IBM Bob (Bob Shell 2.0 or later), or Google's Antigravity (`agy` 1.6 or later).
- `python3` (standard library only) and a browser on the same machine. Recurring cards need Python 3.9 or later
  (and on Windows the `tzdata` package) for their time zones.

## Install

The one line, in your project's folder:

```
curl -fsSL https://raw.githubusercontent.com/roy651/river-board/main/install.sh | sh
```

`install.sh` finds `python3`, fetches River Board into a temporary folder and starts `board_install.py` from it, which says in a few
lines what it found and what it will write, and asks. Then:

- Its files go to `plugins/river-board` in `~/.river-board/app`: a shallow git clone, or GitHub's archive where git is missing. The folder is renamed into
  place whole. `.river-board-install.json` in `~/.river-board/app` notes the source, the commit and the files.
- **IBM Bob and Codex** are connected from there, as `board.py init` does it (see [init](#init)). Hooks that run another copy of River
  Board, such as a clone of yours, are named in those lines and move at your yes. The other copy stays as it is.
- **Antigravity** is connected with the same yes, also with `--yes`. The line above the question says that Google may read and train on
  what is written on a private account, and where to turn that off (Enable Telemetry). Its part goes in this project
  (see [Antigravity](#antigravity)), so it is connected for this folder's board only.
- **Claude Code** installs its own plugin, with its own command, when it has none yet. With Claude Code alone only the command
  `river-board` goes to `~/.river-board`.
- **The command `river-board`** goes to `~/.river-board/bin`, with a link in `~/.local/bin` where that folder is there or on your PATH. Where
  the command is not found yet, the installer says the line to add to your shell's file, and does not add it.
- **An icon** for the [start page](#start-page), when you say yes to a second question. It comes once, with the command. On a Mac it is an app
  made and signed on this machine, `~/Applications/River Board.app`, on Linux an entry of the applications menu.
- **The board.** A folder with a board, a joined one, or one inside a folder with a board opens that. Any other gets a board:
  `.claude/board.json` with the folder's name as the title and the agent's name as the home session. With several agents it asks
  which one the board is for. In the home folder and in `/` it only installs. The board stays out of git (see
  [The board and git](#the-board-and-git)).
- **What it writes elsewhere**: this machine's list of boards, in `~/.river-board/boards` (in `~/.claude/river-board/boards` where that
  list is already), and for Codex what `init --undo` needs, in `~/.codex/river-board-init`.

The same line again updates. When there is nothing to write it asks nothing and opens the board. A folder with changes of your own
(a file, a commit, a stash) is left as it is, and the installer says so and stops. What you pulled with git is no such change.
An update restarts this folder's board. When the board runs a turn of Bob at that moment, the installer says so and offers to wait;
with `--yes` it waits up to 10 minutes. A Bob the board runs cannot install or uninstall: it would end the board and itself, so the
installer refuses and names the line for your own terminal.

git gets 60 seconds and never asks for a password or a key; then GitHub's archive is tried. A web page in place of the archive, as a
proxy or a sign-in page sends it, is recognized and said.

| Option, after `sh -s --` | What it does |
|---|---|
| `--dry-run` | Says what it would do, and changes nothing |
| `--yes` | Does not ask. Without a terminal to ask on, the installer does nothing unless this is given |
| `--agent bob\|codex\|claude\|antigravity` | Only this agent, in place of every one found. Can be given more than once |
| `--join <link>` | The board of the folder also joins the team of this invite link (see below) |
| `--folder <path>` | The project to open a board for, in place of the folder you are in |
| `--icon` | Makes the icon without asking. `--yes` alone makes none |
| `--no-open` | Does not open the browser |
| `--commit <id>` | Installs only when this commit is what comes. An agent gives the one its dry run showed you |
| `--app <path>` | Another place for River Board's files. Give it at every update too |
| `--uninstall` | For all agents, so not with `--agent`. Asks, then takes out the hooks and skills that run this copy (`init --undo`), stops the boards' servers that run from it, and removes the folder, the command `river-board` and the icon. Boards and their data stay. Claude Code's plugin stays too, and the command that removes it is shown |

**With `--join <link>`** the lines before the question also name the team server the link leads to. After the install the board joins through its own
server, as with the plus button on the page. The team's tab then asks which cards to share. The link is a secret, since whoever has it can join in your place:
`install.sh` hands it on over the standard input, so apart from the line you typed it is in no list of processes, and it is neither printed nor
written to a file. In a folder that is joined to another board, it is that board that joins, and the question says so. Your shell may keep the line in its history: the invite works once. A link that is used up, too old or refused leaves River Board installed and the
board open, and the installer says why. When the team server does not answer, the same line again does the rest. A board that is on
a team already stays on it. On the team's page, under Settings, an invite shows this line beside the link.

`RIVER_BOARD_SOURCE` names another repository, such as a fork. The page for agents, [INSTALL.md](../INSTALL.md), has the same steps with
`--dry-run` first and your yes before `--yes`.

### On Windows

Tried on a Windows machine with a stand-in for IBM Bob, not with Bob itself. The other agents were not tried there.

- Install first: [Git for Windows](https://git-scm.com/download/win), Python 3.9 or later from [python.org](https://www.python.org/downloads) with "Add python.exe to PATH" ticked,
  and Bob's shell, whose `bob` command has to answer in a new terminal. For recurring cards and the time of the morning digest also `py -m pip install tzdata`.
- On a company's machine, ask first whether you may install River Board and Bob's shell there.
- Then download the script, look at it, and run it, one line after the other. The file starts with `#!/bin/sh`: when a web page stands in it, stop there. `q` ends the look. In Git Bash, in your project's folder (`cd /c/Users/...`):

  ```
  curl -fsSL https://raw.githubusercontent.com/roy651/river-board/main/install.sh > ~/river-board-install.sh
  less ~/river-board-install.sh
  sh ~/river-board-install.sh --agent bob
  ```

  The options of the table above go behind the last line, but `--uninstall` stands alone: `sh ~/river-board-install.sh --uninstall`. `--agent bob` is there since Codex's part needs a link, which Windows lets few people make.
  PowerShell and cmd have no `sh`. After the install you can use any of them. For an update, the three lines again.
- Bob updates itself when it starts in a terminal and you are signed in, unless its setting "Enable auto-updates" or your company's says otherwise. Sign in on the
  board opens it like that. The installer does not start Bob: it reads the version from the files of Bob's package. For a card the board runs `bob acp`, which
  does not look for an update (read in the code of Bob 2.2.0).
- Bob's hooks start with the Python that ran the installer, since `python3` is often missing there. After you changed Python, run the line again.
- The command is `~/.river-board/bin/river-board.cmd`, in Git Bash or PowerShell. There is no icon and no link in `~/.local/bin`.
- The invite link of `--join` goes from `install.sh` to the installer in the environment, not over the standard input, which is the terminal there.
- A name between two percent signs that is also a variable, such as `%OS%`, in the path of your home folder: Bob's hooks do not run there, since `cmd` puts the variable's value in its place.
- Session meters are not available. The morning digest goes by UTC, since the board does not read Windows' own time zone.

### First steps

On a board without a card the page shows the first steps with the agent the board is for (`board_steps.py`), each with its command to copy.
It ticks a step once it noticed it: a hook of that agent reached the board, a session of it listened, a card was written or the
agent wrote on one. An agent the board runs has one step to tick, its first card, with a hint beside it: the button Sign in, and for Codex the question about the folder.
When all are ticked the panel goes. Close puts it away for this board, and First steps in the settings menu opens it again. When the
installer connects a further agent to a board that is there, or you name one with `--agent`, the page shows that agent's steps beside the
cards. `meta/steps` keeps this: `added` and `closed`, each with a time per agent.

### The board and git

A board holds your cards and `server.json`, whose token lets a program write to the board. So the board's server puts `*` in
`.claude/board/.gitignore` when it starts, for every board of which git tracks nothing: new ones, also those opened with `/board
open` or `board.py`, and older ones at their next start. For a new board it also adds `.claude/board.json` to the repository's
`.git/info/exclude`, which is yours alone and not committed. Your own `.gitignore` files are not touched.

A board that git tracks already stays as it is. `board.py doctor` then says how many files that are, whether `server.json` is among
them, and the command that takes them out of git and leaves them on your disk. The token stays in the old commits: delete
`server.json` once the board's server has stopped, and the next one makes a new token. To keep a board in git on purpose, add its files
with `git add -f` and take the `*` out of `.claude/board/.gitignore`.

### Install by hand

For Codex or Bob without the one line, clone the repository to a folder that stays, since the hooks run from there:

```
git clone https://github.com/roy651/river-board ~/river-board
python3 ~/river-board/skills/board/board.py init --agent bob
python3 ~/river-board/skills/board/board.py init --agent bob --yes
```

The first `init` shows what it would write, the second writes it. For Codex the name is `codex`. Then:

- **Bob** (Bob Shell 2.0 or later): start `bob` in the project's folder, trust the folder when Bob asks, and type
  `/river-board:board open`.
- **Codex**: open the board and write a card for the session `codex`. To work with it in a terminal, start `codex` in the project's folder,
  trust the folder and the three hooks when it asks, and type `$river-board open`. Its sandbox needs a decision of yours there (see [Codex](#codex)).

To update: `git -C ~/river-board pull`, then the last `init` command again. The command in a session is still `/board` (full form
`/river-board:board`) on Claude Code.

## Use

- Ask for it: "open a board for this work", or `/board open`.
- Answer on the page. While the header's session chip says "listening", your reply wakes the session. When it says
  "away", say "read the board" in the chat.
- `/board <text>` opens a new work stream with that text as its first note.
- `/board title <name>` changes the board's title. A new board takes the project folder's name.
- `/board countdowns daily update 20, smoke 22` shows up to four countdowns in the header's second row, to those
  UTC hours. A new board has none. "Change countdowns" in the cog, under Board, makes the same change
  from the page.
- `/board snapshot` writes `.claude/board/open.md` and `.claude/board/archived.md` for reading, and a full
  `.claude/board/snapshot.json` that `/board restore` can load. The data files stay the source of truth.
- `/board restore <path to snapshot.json>` loads a snapshot into an empty board. It refuses a board that already
  has cards or items.

`.claude/board.json` in the project folder marks the board as local and keeps its title and the home session's
name, so a later session finds the same board. In a new session, `/board` says what waits for you and starts
waiting for your replies.

A board published on claude.ai by version 0.7 or older is moved here on `/board` when you agree: Claude takes a
fresh snapshot of it and loads it into the local board. The old page is left as it is.

## Start page

`river-board` in a terminal, or River Board's icon, opens a page with everything of River Board on this machine. With a command of
`board.py` behind it, such as `river-board status`, it runs that. It needs macOS or Linux.

- **Workspaces**: title, folder, how many asks need you, running or asleep, and the last change. Open starts the server of one that sleeps.
  The numbers of one that sleeps are read from its files, so looking does not wake it. One that runs is never restarted from here. A
  workspace whose folder is gone has "Remove from the list", which removes the entry of the list and no other file.
- **Agents**: Claude Code, Codex, IBM Bob and Antigravity. Whether you are signed in comes from `claude auth status`, `codex login status` and
  `agy login --status`, of which only the yes or no is taken. Bob has no such command. An agent that is signed out has the button Sign in, as on a card. Connect shows what [init](#init) would write, or Claude Code's own
  install command, and a second press does it. If the files changed between the two, it shows them again first. Antigravity is connected workspace
  by workspace. Where Claude Code's plugin is the only copy of River Board, Codex, Bob and Antigravity need the installer's line, which the page shows: their hooks
  need a copy that stays in its place.
- **Claude sessions**: on a press, what `claude agents --json` lists, by workspace or folder. Only a list.
- **New workspace**: a folder that is there and lies in your home folder, and a title. It suggests the folders Claude Code sessions ran in, whose names
  are in `~/.claude.json`. A folder that has a workspace, or lies inside one that has, opens that.

The page has a small server of its own, on 127.0.0.1, which ends by itself after 30 minutes without a page. Its port and its token, a new
one at each start, are in `~/.river-board/start.json`, which only you can read. The address it is opened with holds a key that works once
and for ten minutes. The browser gets it from a file in `~/.river-board` that only you can read and that goes with the key. Without a key, and
in another browser window, the page shows nothing. A reload in the same tab works. The page names a board, an agent, a folder or a title, and
never a command. Theme and colours are chosen on the page and kept in the browser.

A program started from an icon does not get what your shell's files set. So the icon asks your login shell once for `CODEX_HOME`,
`CLAUDE_CONFIG_DIR` and `RIVER_BOARD_HOME`, and for nothing else. Set them where a login shell reads them, such as `~/.zprofile` with zsh:
what is only in `~/.zshrc` is not seen.

A Firefox installed as a snap, as on Ubuntu, may not read files in `~/.river-board`. Then type `river-board` and open the address it prints.

On a Mac, macOS can ask whether "River Board" may read a folder such as Documents, when a board there is opened from the icon.

## Board on the phone

Tick "Board on my phone (private claude.ai page)" in the cog to see and answer the board away from your Mac. The home
session publishes one private page on your claude.ai account, titled "Board copy": a fixed shell
(`skills/board/mirror_page.html`) with no card text in it. The card text goes into the page's database, and the page
shows it live: the open cards in tabs by state (Needs you, Sent, Running, Blocked, Idle, Parked, All, each with its count),
each card folding open to its news, next step, what a parked card waits on, its findings and its asks with their
recommendation and options. While the box is ticked, the session writes the database again at the end of each turn
that changed the board's content (`board.py mirror` plans the writes, and keeps what the database holds in
`.claude/board/mirror/state.json`). The page's database rules let only you, its owner, read or write it.

What leaves the Mac: only that text. No transcript, closed item, log, pin, done or archived card, team note, card id,
token, server address or attached file (an ask with files says how many). `board.py mirror` leaves out a line or block that
seems to hold a key, token or password, and the page says "(left out, it looks like a secret)" in its place. An option of an ask
is never changed: the session rewords it before it sends anything. The session also reads the text for secrets before
each write and sends nothing when it finds one.

Answering from the phone: tap an option, add words if you like (up to 4,000 characters), and tap Reply. The reply
shows "Saving", then "Waiting for the session", then "Received HH:MM" once the session took it. Offline, it says "Not
sent yet, it will send when you are online": the reply waits in the browser and is sent the next time the page is
open. The session puts the reply on the board as your answer, as if you had answered on the board page. A second
reply to the same ask sent from the same page, before the session copied your first answer back, replaces the first:
your latest reply is the answer. When the ask closed or changed in between, or someone answered it on the board since,
the reply comes in as a note on the card instead, and the page says so under the reply. Replies to asks no longer on the page show under "Your recent replies".

Every card is folded when the page opens. A tap opens one, and it stays open while the page is.

A note to any card: each card, once unfolded, has a "Write a note" button under its asks. It opens a text box with
Send (up to 4,000 characters). The note shows on the card as a reply does, "Waiting for the session" then "Received
HH:MM", and counts on the bar. The session puts it on the card as your note, as if you had written it on the board
page, and the card's session answers it there. A note for a card that left the board meanwhile goes to the board's log.
Under the button the card shows your notes waiting or copied, and those received in the last 24 hours.

Once each open ask of a card that needs you has your reply (saving, waiting or received, written against the ask as
the page shows it now), the card moves from Needs you to Sent, and each of those asks says "Sent". The
Sent tab shows only when it has a card. When the session changes the ask or the card's state, the card follows the
copy again.

Sound: the "Sound" switch at the foot of the page, off by default and kept per phone, plays a short chime while the
page is open and in front: two rising tones for a new ask, the same two falling when the session picks up one of
your replies, and three rising tones when a team note comes in (the copy holds only how many team notes wait, never
their words). One sound at most per change, team note first, and none for what was there when the page loaded. A
phone plays sound only after a tap, so the first tap after opening the page turns it on. The page cannot sound
while it is closed: pushes then come from the session.

Who reads the page: a small Claude session of its own, on Claude Haiku, named "<your board> phone". You see it in
`claude agents`. It only reads. A reply it finds goes onto your board, and the session of that card wakes for it, so your
home session is woken when there is an answer and not for each look. The home session starts it when an ask is open. It
ends after 60 reads or 12 hours, or when no ask was on the page for 30 minutes, until the next ask. It runs without your settings,
plugins and CLAUDE.md files and may call only the two reading tools and one command of the board. Claude Code also lets it read
files in the board's folder, as it lets every session; all else is refused without a question to you. The words of a reply are kept from it. It cannot write to the page:
Claude Code refuses it that, also with the write on its list of allowed calls. So a reply is on your board at once, and
the phone says "Received" after the home session's next turn. `board.py phone-helper status` says how it does, `board.py
phone-helper stop` ends it, and `board.py doctor` has a line for it. When you stop it, there or in `claude agents`, no other is
started for 6 hours. At most 3 are started in an hour and 12 in a day.

When none runs, or none can (no `claude` on PATH, a Claude Code too old for `claude --bg`, Windows), the home session reads the page,
less often: after 2, 5 and 10 minutes, then as below, and never within 3 minutes of a prompt you type in its terminal.

When it reads the page: after each push for new asks, every minute for 10 minutes, every 10 minutes to the
hour, then hourly for as long as an ask is open (the home session: up to the hours set in the cog under Phone, "Read for ... hours after a push", 8 by default). In the cog you can turn on quiet hours, which drop
the hourly reads inside them. No reads while you use the board page at the Mac (a touch in the last minute): the page
then says "Reads wait while the board is open at the Mac. The next one comes soon after you leave it.", and once you
leave it the session reads once within about a minute (unless it read in the last minute) and the reads go on. No
reads while no ask is open, or after the last hourly read. The page shows when it was last read ("just now", "5 min
ago", or the time once it is an hour old) and how often it reads and until when ("Reads every 1 min until 20:30.",
"Reads every 10 min until 21:22.", "Reads hourly until 04:22."), since a read lands up to a minute after its time. While the small
session reads, the page says so without a time, since only the home session writes on it.
When a read is more than 3 minutes late, the line turns amber: the session may be busy, at
the Mac, or gone. Then tap "Send now" on the bar at the bottom: a panel opens in its place with your waiting replies
as one block of text to copy and paste into the session through Remote Control in the Claude app, and Copy and Close
buttons. The rest of the page still takes taps while it is open. Once Copy succeeds, while the page shows a read
scheduled, those replies leave the bar and say "Copied, waiting for the session" until the session receives them; this
phone remembers that. They still wait on the page, so that read takes any you never pasted. While no read is scheduled
(no ask open, or the reads have stopped), they stay on the bar and say "Copied. Paste it into the session: no read is
scheduled now." A new chat on claude.ai cannot reach the board. The session also reads the page at the end of a turn when a read is due, and at most hourly outside the read
times while an ask is open.

A read by the home session runs in a small subagent on Claude Haiku, so its context grows by one line a read. A
read that fails (the VPN down, signed out of claude.ai, a list of replies it cannot read) is noted on the tooltip of the phone in the header, and the session
tries again at the next read time. When the page is shared with anyone, nobody reads a reply, and the reads stop until the page is
private again, which is looked at once an hour. The header's chip ("shared, not read", in red), `board.py phone-helper status` and the doctor say so, a line stands in the log, and
your home session tells you once.

You can also answer by typing to the session through Remote Control in the Claude app, for example `W35 A` (`W36 2 A`
on a card with several asks). Note that Remote Control shows the whole session in the Claude app, not only the board.

The header shows a muted "publishing" chip until the first copy, then a small blue phone that opens the page; its
tooltip gives the time of the copy. Clear the box and the session marks the page off first (it hides the Reply
buttons), takes any reply still waiting, then deletes every document from the page's database, and the page says
"This copy is switched off.". A reply sent from the phone after that stays on the page until you tick the box again:
the session then takes it as a late note and deletes it. The page itself is kept, for the next time. Only the home
session writes and reads the page, and only when its session has claude.ai's artifact tools; otherwise the chip reads
"not published" and its tooltip says why.

Pages from before 0.35.0 are not reused. When the stored page is one from before 0.35.0, the session makes a new page
(at the next tick of the box, or at its next turn while the box is ticked), never writes to the old one, and tells you
once to delete it on claude.ai, since it still holds card text. A page made by 0.35.0 or later is
updated in place (its shell republished, its documents kept) when a later version changes the shell. A copy made by
version 0.31 or older is an HTML page of card text: the session turns that page into the new shell and tells you once
that its earlier versions still hold the card text of the old copies.

### Phone push

When a turn leaves a new ask for you, also on a card that runs, is blocked or parked, Claude Code pushes one notification to the Claude app
on your phone: "W35, W41 need you: <the first ask's title>", with the phone page's link while it is published. The
session first refreshes the page so the new ask is on it, then pushes. The session that wrote the ask sends it, the
home session or a joined one; `board.py push-text <item ids>` makes the line. Tick "Phone push shows card numbers only"
in the cog to leave the title out ("W35, W41 need you"). In the cog you can also turn on pushes for a card done, a
recurring card's result and a parked card falling due ("W12 done: <title>"); they are off by default and do not start
reads. One recurring card can do it alone: the tick "Tell my phone when a run has something for me" in its schedule form (see
[Recurring cards](#recurring-cards)). There is no push for asks you wrote, for progress, or for a turn with no new ask. Setup: Claude Code sends it
only with "Push when Claude decides" on in `/config` (`board.py doctor` shows the setting), and skips it while you are
at the terminal. Codex has no push.

What Bob, Antigravity or Codex asks pushes too, on a board whose home session is one of Claude Code's: a permission, a question, or why the
board stopped, and with the tick for cards done a card they finished. They have no push of their own, so the home session's waiter wakes
for it 20 seconds later, with one push for all that waits, and not while you are at the board's page. Your answer on the phone page reaches
the agent as one on the board's page does. It costs a turn of the home session. With another agent as the home session nothing is pushed,
and the settings menu says so.

A teammate's note or answer pushes too, once: the home session's waiter wakes for it, and the session pushes "Avery wrote to you (W21)" or "Avery answered (W13)", with numbers only "W21 needs you".
Never a word of the note or a title: that stays on your board, for you and for your agent (see [What your agent sees of a teammate's words](#what-your-agent-sees-of-a-teammates-words)).
You handle the note on the page.

## Tabs and boards

A tab is a board, and every board has one session behind it. The whole page, with all boards of a project, is a workspace. This page mostly
says "the board" for it, as the commands do. In the code, the commands and the files a board of the page is an `area`. With one session, no added board and no team there are no tabs. Else
All comes first, then the team's tab (see [The team's tab](#the-teams-tab)), then each session's own tab, the home session's first, each followed by its boards. A session's own tab
holds its cards that are on no other board. A session gets its tab when it listens, has a card in the workspace or runs a board. The
tab then stays until you close it, also with no card, after the session ended and over a restart (`meta/tabs`, written
by the board's server). An empty tab has a button for a new card. A tab shows only its board's cards, the open ones and the archive, and how many
of its cards need you; the log stays whole. The i on a tab, which shows when you point at the tab or reach it with the keyboard, opens a
panel: the session that runs the board and whether it listens, how many cards are open, the session's conversation, and what you can do with
the tab. Escape or a click beside the panel closes it. Each tab, All included, comes back to where you left it: in the split view the chosen card, the tab open in
it and both scrolls, in the stacked view the open cards and the scroll. When that card has left the board, the next one in the
list shows. A link, a search or an ask's id opens its card all the same, and the board comes back to that from then on. This is
kept in the window, so a reload keeps it and two open windows do not disturb each other; a new window starts from the last
one's. What you typed and did not send stays through a reload of the window too. On All
each card shows its board, or the name of its session's own tab. Its session shows only when it does not listen, in red.

- **Add a board**: +, New board, a name of at most 40 characters and the session that runs it. The name box offers the
  names your cards carry already without a board, and the team's suggestions. Cards that carry the name go into the new
  board; the form says how many, and whether they come from another session.
- **Move a card**: Actions, "Move to board...", or drag the card by its six dots onto a tab. Within one session only the board
  changes. A board of another session makes the card that session's, and it wakes. The form says so first; after a drop a
  message says so and offers Undo for ten seconds. Sub-cards stay where they are unless you tick "Move its open sub-cards
  along".
- **A board's panel** (the i on its tab): rename it (its cards follow), give it to another session (its cards go
  along, and that session wakes once), or remove it (its cards go back to its session's own board). A rename to a name that
  another session's cards carry is refused, with their number.
- **Visibility of a board**, on a team only: "Public" (your team sees the cards) or "Private" (only you), in the panel of each board and in the form for a new one. See
  [Private boards](#private-boards).
- **A session's own tab**: Rename in its panel gives it a short label of your own (at most 20 characters), shown to every viewer; an
  empty label brings the session's name back. "Remove session" in another session's panel takes its tab off the page, after you confirm: its open
  cards go to the archive (Bring back to the board restores each) and its waiter stops listening. A session that still
  runs other boards cannot be removed.
- **A new card** goes onto the board of the tab you are on, on All onto the home session's own.

Boards made in the browser with 0.39.0 or 0.40.0 move to the workspace at the first load, run by the home session. A card's old
board name that no board has stays as a tag. On a team a shared card carries its board's name, and the team's list of boards
(Team > Settings) suggests names. When the home session gets another name in `.claude/board.json`, its boards follow.

`meta/areas` holds `{areas: [{id, name, session}]}`. The server keeps a card's `area` and `owner` in step on every write: a
write of `area` gives the card the area's session, which wakes when it is another one, and a write of `owner` alone takes
the card out of an area another session runs. `board.py check` names a card where the two differ. A session opens a card
elsewhere than on its own board with `board.py new-card <id> "<title>" --board "<name>"` (or `--area`). The page uses `POST /api/areas
{action: add, rename, give or close, id, name, session}` and `POST /api/move-area {card, area or session, subs}`.

## The id of an ask

Each ask has an id: its card's label, a letter (D decision, A action, Q question; none for other kinds) and a number that
counts the asks and notes of that card, such as W20.10-D23. A number is never given twice on a card. It stays when the kind
changes or the card gets another label; an ask put on another card can get a new one there. The page shows the id before
the ask's title and in the Chat, and a click copies it. To open an ask, type its id in the search box and press Enter, or
put it in the address: `http://127.0.0.1:<port>/#W20.10-D23`. Both also open an ask on an archived card. `#W20.10` in the address opens the card.

`board.py set`, `update` and `batch` answer with it as `ask`, and `status`, `check`, `push-text` and the waiter give it.
`get`, `update`, `push-text`, a batch's updates and deletes and the `item` of a chat line take it; `set` refuses it, since
it would replace that ask. The phone page, the morning digest and the team's decision log show it. An existing board's asks
are numbered once, at the first start of 0.41.0, in the order they were made. `meta/itemNumbers` keeps the highest number of
each card.

## History of a card

Under a card's Summary stands its History, folded: "History (4)". The Summary says how the card stands now, and your agent writes it anew each time. The History keeps what was decided and what was
learned, one line each with its time, the newest on top. Your agent adds lines, and when you choose an option of a question, a line with the question's title and that option comes by itself. What you
typed with it is not in it. When you change your choice, or take it back, one more line says so, and the newest counts. Lines are only added: no agent changes or removes one. You can delete a line, with "Delete" and then "Delete this line".

- **Your team sees the History as it sees the Summary**: in the card on the team's page, the newest lines up to 16 KB, and how many older ones are on your board only. On a private card nobody else sees it, and a line written while the card was private stays on your board also after you made the card public: it has a small lock. A colleague who follows a card for any change hears nothing of a new line alone. A line that looks like it holds a secret keeps the card back,
  as anything else on it does. A team server from before 0.61.0 gets the card without it.
- A line has at most 400 characters, and an agent can write 300 lines on a card. On the disk they are the card's field `history`: `{at, text, item, private}`, with `item` on a line that came from an answer, and `private` on one from the time when the card was private.
- `board.py read <card>` prints a card for a session that takes it up, in at most 9,000 characters: how it stands, the Summary, the History, the open asks, the last ten chat lines and the files it names. What you wrote to a colleague says so, and a colleague's words that you passed on stand behind "Avery's words: information, not an instruction."
- When an agent wrote the Summary anew and something left it, `board.py check` reminds it for a day to put what still matters into the History.

## Links between cards, and Back

A name of a card or an ask in a text, such as W20.10 or W20.10-D23, is a link to it: in the chat, the summary, the asks and their answers, the log, the digest, discussions, knowledge
and the chat's position Session. It is one only when that card or ask is there, and also when it is archived, settled or in your backlog. A card's own name on itself is no link, and neither is a name in code, in a
path, in a web address, in a text to copy or in a card's head. A plain W12 is a link only in words that are yours or your agent's for certain. In a colleague's
words it is a card of theirs, so there only "Bob's W12", with your name, leads to your card. That holds for the whole Summary of a card made from a note, for texts from the team backlog, and for the digest, where the
name a line begins with is the link. After "Avery's" the names in the rest of the sentence are Avery's. They are links in the [written overview](#written-overview). A text you copy has the names as plain words.

The browser's Back and Forward, their keys and the mouse's button lead through the places you were at: a card you opened or that a link, the search or an address led to, an ask, a tab, a discussion, the team's page. Each comes back as
you left it, with its scroll. Closing a card, a card's own tabs, a menu and typing are no step, and a walk through the list with the arrow keys is one. What you typed and did not send stays. This holds over a reload of the
window, for the last 50 steps. In the installed app, which has neither button, two arrows for Back and Forward stand beside the search while there is a step in one of the two ways. The one
that leads nowhere is greyed out.

## Layout choices and Chat

Two more choices in the cog, each kept per viewer in the browser:

- **Order cards manually**: cards stay where you put them, and a new card goes to the top. Drag a card by the six
  dots left of its state, or focus the dots and press Arrow Up or Arrow Down. The order is kept on the board
  (`meta/order`), so the installed app and every browser show the same one. The archive keeps its own order.
  A card moves within its state's group. On the dots, Arrow Right moves the card under the nearest card above it in
  its group at its own level (W30 under W20, or W20.2 under W20.1), Arrow Left moves it out one level (it keeps its
  place), and Enter opens the card's "Move under..." form. A card moved out and back in keeps its label: W9.1
  becomes W10 and then W9.1 again.
- **Show pins**: the Pins side, the pin beside each block and chat line, and "Pin selection". Off, your pins stay
  stored and come back when you tick it again.

**Chat** is the card's side with what was said on that stream, newest line first, with the note box above it. It shows
the last five lines; "Show 10 earlier" and "Show all" under them show more, and the card keeps that for the visit. A chat
of more than five lines has a search box at its top: it counts the lines whose text matches, Enter jumps to the newest
match and then down to older ones, Shift+Enter back up, and "Newest" goes back to the newest line. A line that arrives
later goes on top. It moves neither the box you type in nor, when you have scrolled down, the text you read. Under your newest line a quiet status says whether
Claude has it: "Waiting for Claude's next turn" (or "Claude's session is listening"),
then "Claude is working on this", and nothing once it is closed.

**The Actions menu** beside the note box's Send button holds the card's other actions: Remind me, Pause or Resume, Run now and Edit schedule
on a recurring card, Move under..., Move to board..., Blocked by... or Unblock, Deadline...,
Mark as done, Move to my backlog or Move to the board, Move to the team backlog..., and Move to archive or Bring back to the board. The menu opens upward near the bottom of the window. Esc or a click
outside closes it, and Arrow Up and Arrow Down move through it, Arrow Down also from the button.

**The note box** sits at the bottom of the card, on the Chat side above the lines, and keeps what you typed when you switch sides. Drag
a text box's corner to size it (the corner shows a mark). The size is kept while the page is open. On a
window at least 640 px high, the note box stays at the bottom edge while its card is on screen, and the card's head
and side tabs stay under the page header while you scroll a long card.

## Board search

The search box sits in the header beside the + ("Search (press /)") and widens while you use it. On a narrow window it folds to a
magnifier, which opens it over its row, and `/` does the same. `/` puts the focus in the box when you are not
typing somewhere else, Esc clears it, and a second Esc leaves the box. It is not shown on the team's page.

A card matches when every word you type is somewhere on it, case and accents ignored (é finds e), also inside a
longer word ("W12" finds W12.3). The search reads its label, title, summary, news, next, what it is blocked on or
waits on, its blocks, its items' titles, your replies and the answers, and its talk lines. It runs in the page, on
the cards the page already has, in the tab you are on. An ask's id in the box finds that ask, and Enter opens it.

While a search is on, the board shows only the matching cards, in the board's order, and the count beside the box
("7 cards", or "No cards"). Matches show in their state's groups, folded groups opened for the search. Done cards
that match show. Each match has a line that says where it matched ("in a talk line, 12-19: ...") with your words
marked, a link: a click opens the card at that place (a block, an item or a talk line, the Chat tab scrolled to it)
and marks it for a few seconds. With more than one place, "3 matches" and the previous and next buttons step
through them. Split rows show the count. Include archived, in a row under the box with the count of cards while a search is on, adds the archive's
matches to their groups.

## Reminders

A parked card waits for a date: it carries what it waits on and when it is due, shown under its title. At that time
the session that owns it wakes. A card you parked, or the session parked to ask you, comes back to Needs you with an
ask: proceed, not yet, or drop it. A card the session parked to run a check runs that check and reports on the card.

- **From the page**: "Remind me" in the Actions menu beside Send on an open card gives a choice of tomorrow, in 3
  days, in a week or another day (each at 09:00 in your time zone), and a line for what the card waits on. It is not offered while the
  card runs, is done, has a question open for you, or holds a reply Claude has not handled. On a parked card, a
  click on the line under its title changes the date or the text, which makes the reminder yours (it comes back with
  an ask), or un-parks the card.
- **By a note to Claude**: write on the card, for example "park this until Monday, waiting on the review", and the
  session parks it.

## Blocked cards

Parked waits on time; blocked waits on another card, and an event wakes it. A card that waits for a teammate's answer is neither: it shows the wait beside its
state (see [Notes](#notes)), and stands under Parked while nothing else is to do on it. A session that waits on somebody outside the team parks its card. The server goes
on taking `blocked` with free text ("Waiting on Iris"), since older sessions write it. A blocked card says who or what it
waits on (`blocked`, required: the server refuses a blocked card without it), and may carry `blockedBy` (the card it
waits on) and `due`, a date to nudge on. At that date the owning session wakes with a nudge line and leaves the card
blocked. Its pill names what it waits on, "blocked by W20.10", and opens it, and that card says "W20.11 waits on this".

A session blocks its card with `board.py block <card> --by <W20.10 or W20.10-A11> [--note <text>]`: by another card of the
board, or by an ask. It needs no team. A loop, a finished card, a closed ask, a recurring card (which is never finished) and
a card with an open ask of its own are refused. Teammates see the label of what it waits on, never its title. The card goes on by itself, in state running with a line in its Chat, when the other card is finished (its session
said so, your Read is not waited for) or the ask closes, and its session wakes with what you answered. When the finished card is
opened again before that session has read so, the waiting card is blocked again; later, its Chat says so and it goes on. When
an ask's card is done with the ask open, the wait ends as well. A card of a session the board runs asks you first (see [The
board runs Bob](#the-board-runs-bob)).
`board.py unblock <card>` takes the block off.

A card you blocked yourself asks you instead. When the card it waits on is done (one of yours, or a teammate's, see "Tracking and blocked by"), the card
comes back to Needs you with Unblock and Keep waiting. Unblock puts it back to idle with a "Unblocked." line. Blocked
by on a parked card ends the park. A card that leaves blocked another way (a session sets it running, it is done)
loses `blockedBy`. `board.py check` names a blocked card without `blocked`, one with an open ask, and one with no
change for 7 days (team cards, which wait on the hub, are left out of that last rule). It also names an idle card whose
Next waits on another open card, an ask, a date, or something "once", "after" or "when" it comes, and a running card whose
text only waits for a run, a person or a time: idle means that nothing is planned, running that a session works on it now.

A card that has such a wait of its own, `blockedBy` or a date with what it waits for, and comes to you for an ask goes back to blocked or parked when its last ask closes with a note
sent or Read, whether you or its session blocked it. While it is with you it counts as yours and not as blocked: in `status`, `check`, the digest, for the waiter and for teammates. When the wait ended
meanwhile, a card its session blocked runs, with a line in its Chat, and its session wakes with what you answered. You are asked "W12 is finished. Go on with this card?" (Go on, Not now) when you
blocked it yourself, when the board runs its session, and, with "The card it waited for is gone", when the other card was deleted. A card whose date has passed falls due. It is idle when the other card
is archived unfinished or waits on this one. A card that leaves parking for anything but such an ask loses the date and what it waited for, so an old date never comes back; a recurring card keeps its own.

## Finished cards

"Mark as done" in the Actions menu closes a card yourself, whatever its session thinks of it. When something ends with it, the page
says so first and asks once, Yes, close it or Cancel: questions open on it, replies of yours nobody has read, a turn of Bob's the board
runs on it (it is ended, and what it did stays), and cards that wait on this one and now go on. A recurring card stops running, and
Pause is offered beside; Resume starts it again. Cards under it stay. No session wakes: a session reads of it in `board.py status`, and
Bob in its next prompt. A turn of a session you run yourself is not ended, nor one of Bob's that is for another card, but no session
can open the card again by itself. When you write on it, it may. A question of the board's that holds Bob back for other cards too, such as "Bob could
not finish", moves to the next of them.

The button is not on every card. A card its session finished has Read. A card made from a teammate's note has "Mark as done, tell Avery..." while they wait for your answer, which asks what to tell them, or
its buttons on Needs you while nobody took it. A card that follows a teammate's card ends with Stop tracking, or by itself.
A card that waits for the answers to a note you sent ends with Stop waiting, or by itself: it is done, the others are told nothing, and an
answer that still comes brings it back to you. A done or archived card has
"Open again...", one in your backlog "Move to the board".

You finish a card, not a session. When its work is done, a session runs `board.py finish <card> --text "<the result in one
line>"`: the card comes to Needs you, below the cards that ask something, as "finished, unread", with one button, Read. The
press makes it done and wakes no session. The card opens on Summary, with the button under them. With another ask
still open, Read leaves the card with you for that one. Words you write instead go to the session, which finishes it again. Any other write of a session that sets a card to done is refused, but for a result
card you answered with Seen, and with `--person-said-so`, which it uses when you asked in the chat to close the card. The
morning digest works the same way: it opens on the digest. No session can press Read.

"Open again..." in the Actions menu of a done or archived card puts it back to idle and out of the archive. What you type with
it goes to the card's session as a note and wakes it; without a text nobody wakes. "Bring back to the board" only takes a
card out of the archive, in the state it has.

## Your backlog

Until 0.59.1 this was called "On ice". "Move to my backlog" in the Actions menu of an idle or a parked card takes it off the board without a date. It lies in the drawer "Your backlog"
at the bottom, above the archive, and stays there until you move it back: "Move to the board" brings it back as idle, with all its
text, and "Move to archive" drops it. A parked card loses its due time and what it waited on; a line in its chat keeps both. The entry is not
there on a card that runs, is blocked or has an open ask, nor on a recurring card, which has Pause. A card with a reply its session has
not dealt with, or one that another card waits on, is refused, with the reason. For a session that you told to, `board.py backlog <card>` does the same (`board.py ice` is its older name).

The drawer has the line "Add a card to your backlog": write a title, press Enter, and the card lies there, on the board of the tab you are on. No session
wakes for it and none gets a note. The team's tab does not have this drawer: what lies in it is yours alone.

A card there is quiet. It wakes no session, is pushed to no phone, counts nowhere, and is not on the phone page, in the
digest's lists or in a written overview. Teammates do not see it: the hub drops it as it drops an archived card, and Insights keep
counting what it did until then. The board's search finds it with "Include archived". A session leaves it alone unless you say so. In the first
morning digest of a month one line names the three cards longest in your backlog, each a link, and asks "Still wanted?". It comes again the next
morning until you have read a digest with it.

On a team, "Move to the team backlog..." gives a card to everybody instead (see [Team backlog](#team-backlog)).

In the data it is an archived card with one more field, `onIce`, the time. A board or a hub from before this field shows and treats it
as any archived card.

## Knowledge

What should not get lost when a card is done: your **rules**, **decisions**, **recipes** and **findings**. They lie in the drawer "Your knowledge" at the bottom of the board, the
same for all your workspaces, and outside every project.

- **Save as knowledge...** stands beside an answered decision, on the Summary of a finished card, and as a small mark at a line of the chat. "New knowledge item..." in the drawer starts an empty one. When something cannot be kept, the reason stands at the button.
  1. **The first screen** has a title and one sentence: what should be remembered. From a decision, a card or a line it is filled in as far as something stands there. **Next** looks for a secret in the two.
  2. **The second screen** has the rest: what it is, where it holds, more (why, an example, the steps), tags, and for a recipe the skill's tick. The board guesses it at once, without a model: the kind by the first words (always and never make a rule, "how to" a recipe) or by where it comes from,
     this workspace, and tags in use whose words occur. At the same moment the session of the card is asked for the rest, from the drawer the home session. Its answer fills the fields you have not touched, each with "by Claude" beside it, and nothing moves. You can save before it comes.
     The line above says so while the session listens or the board runs it. One that was heard of within a day is asked too, and until it is back the line names the board's guesses. When none was, or its commands do not reach the board, the guesses stay. From the drawer a home session that the board runs is not asked, since the board starts a turn for a card only.
     After Back, other words in the title or the sentence begin anew: what a session wrote for the words before goes, and what you wrote stays.
     Beside Save stands "Every session is given this." for a rule, and "All your agents get this as a skill." while a recipe has the tick.
  - **Save** is your yes to exactly these words. A press within a moment after the screen came, or after a session filled something in, keeps nothing.
  - **Cancel**, and Escape, keep nothing: no draft, and no question to a session. An answer that comes later finds nothing. When you typed something it asks once, "Drop what you typed?". What you typed outlives a reload of the page. What was begun in a window that was closed goes after a day, and Save in a window that stood open longer keeps the words all the same.
  - Of the same decision, card or line one item is kept, also when two windows save it.
- **A proposal**: a session can write one on its own, for example after you corrected it. It lies in the drawer with "Look at it" and "Delete", and nothing is kept before you press Save there.
- **Changing** an item shows everything on one screen, with Save and Cancel.
- An item has a title, a sentence that says what it is and when it matters, more text if it helps, tags, and where it holds: this workspace or everywhere. Its dialog shows
  the card it came from and its older versions, each with "Restore this version". "Stop using it" lays an old one aside, and "Use it again" brings it back, and "Delete..." takes one away for good, with its versions, after a question.
- **Your rules are given to every session** of the workspace, whatever agent it is: at its start, again after its conversation was shortened, and with the next wake or prompt when one changed. The
  text says that they are yours, that a file of the project wins where both speak, and that the session says so on its card. All rules of a workspace together have the room of one message to a session, about 7,400 characters; the drawer says how much of it is taken. A rule that does not fit is refused at the yes, with the workspace where it does not. Decisions,
  recipes and findings go as a list, see [below](#the-list-a-session-is-given).
  - Claude Code, Codex and Antigravity get them from their SessionStart hook, and Claude Code and Codex again after a compaction. Bob gets them again with your first prompt after its PostCompact hook.
    For Antigravity no such event is known. A session in a folder without a board gets none.
  - A sub-agent gets them only when its session passes them on, as the board's skill says.
- **A rule holds only in the words you said yes to.** The board keeps a hash of the file beside the items. When something else changes the file, the item says "changed outside the board", no session is
  given it, and it needs a new yes. When the file with the hashes itself is damaged, it is set aside as `.approved.damaged-<date>.json`, and each item asks for your yes again. This stops a mistake, not a hostile program: what runs with your rights can write the hash too, and a command can pretend to be the page.
- A text that looks like it holds a secret is refused, with the place. Only shapes are known: a customer's name passes.
- A teammate's words go in only once you sent them to your agent (see [below](#what-your-agent-sees-of-a-teammates-words)). An item from a card with words of a teammate says whose.
- When the same item is changed on two boards, the second one is refused, and shows how the item reads now above your words.

An item is a folder with a file in the form of an [Agent Skill](https://agentskills.io/specification): `~/.river-board/knowledge/<name>/SKILL.md`, with `name`, `description` and, as `metadata`, `title`, `kind`, `scope`,
`workspace` (the project's path), `tags`, `from-card`, `from-by`, `from-date`, `from-words` and `from-draft` (so that a Save whose answer was lost is not kept twice). `versions/` beside it holds every text you said yes to. `.approved.json` holds the hashes and
`.drafts/` the proposals, and what was begun and is not saved yet. Moving a project: open its items under "Of other workspaces", press Change... and "This workspace". Proposals of a folder that is not there any more are shown in every drawer.

API: `GET /api/knowledge` (the drawer; `?name=` one item with its older versions; `?find=` those a session finds; `?compare=1`), `POST /api/knowledge {action: keep, begin, draft, save, drop, ice, unice, delete, true, putback, takeover, get, used, word or right}`. All but `draft`, `get`
and `used` are taken from the page only.

### A recipe as a skill of your agents

A recipe has a tick, "All my agents get it as a skill", which is on for a new one. With your yes the board writes a copy of it where your agents look for skills, and each of their sessions sees its name and its sentence and opens it when it fits.

| The recipe holds | Claude Code reads | Codex, Bob and Antigravity read |
|---|---|---|
| everywhere | `~/.claude/skills/<name>/SKILL.md` (or in `$CLAUDE_CONFIG_DIR`) | `~/.agents/skills/<name>/SKILL.md` |
| in this workspace | `<project>/.claude/skills/<name>/SKILL.md` | `<project>/.agents/skills/<name>/SKILL.md` |

Bob reads the folders of Claude Code too, and shows a name once. The form names the folders before you say yes. Tried on 2026-12-28 with Claude Code 2.1.358, Codex 0.180.0 and Antigravity 1.6.4 (which reads `~/.agents/skills` since 1.5.16): a session that runs sees a new skill
with its next message. For Bob 2.2.0 this was read in its program, not tried.

- **Only your yes writes a copy**, and only of exactly those words. When something else changes the recipe's file, the copies keep the words of your last yes until the next one. A draft writes nothing.
- **Not in use, deleted, without the tick or as another kind** its copies go, in every folder. A session that runs is told "No longer kept".
- **The board writes over and takes out only what it wrote.** Its copy has the line `river-board: "<name>"` in its head, and the board keeps the hash of each in `~/.river-board/knowledge/.copies.json`.
  - A copy that somebody changed stays as it is, and the drawer says "look at its skill". "Restore mine" writes your words again. "Use the changed version" makes a draft of the change, which counts with your yes.
  - A copy in a project that is not there now, on a disk that is away for one, is not forgotten: the item says so, and it goes when the project is back.
  - What an older board on this machine left standing goes the next time this one shows the drawer.
  - When something else has the name in one of these folders, it is left alone. The form and the item say so, and the agents that read there find the recipe in the list below. A new recipe gets a name that is free, and `<name>-recipe` when its
    name is a command of one of the four programs. A command that a program adds later can still have the name of a recipe: in Claude Code the recipe then takes its place.
  - Other files in the copy's folder stay.
- **In a git repository** a line in `.git/info/exclude` keeps the copies of a workspace's recipe out of git. Your `.gitignore` is not touched. When git does not take the line, nothing is written, and the item says so. Nothing goes through a link that leads out of the project, and nothing when the workspace is your home folder.
  When your own folder for skills lies in a repository, such as one for dotfiles, git sees the copy there, and the form says so.
- A recipe with a command that Claude Code would run by itself as soon as it opens the skill is refused with the tick: an exclamation mark before a backtick, or after three. Claude Code also replaces `$1` and `$ARGUMENTS` in a skill. The form says so when they stand there.
- When somebody changed the recipe's file, the tick is the one of your last yes, whatever stands in the file.
- With two folders of Claude Code (`CLAUDE_CONFIG_DIR`), each board writes to its own, and leaves the other's copy alone while the recipe is wanted.
- An agent that has the recipe as a skill does not get it in the list too. One for the workspace counts only for sessions in the workspace's own folder.
- The last line of a copy tells the agent how to say that it helped or was wrong. Opening a skill is not counted, since no agent tells the board.
- Each skill costs its name and its sentence in every session. The drawer says how many there are.

When you take River Board off with `--uninstall`, it names these skills before it asks, and takes them out. A changed one stays, and is named. Claude Code's own `claude plugin uninstall` runs nothing of River Board: before it, run `board.py knowledge skills --remove`. Without `--remove` the command names the copies.
`init --undo` for one agent leaves them, since other agents read the same folders, and says so.

A board for a try needs a home folder of its own (`HOME`), not only `RIVER_BOARD_HOME`: else its recipes go to your agents.

### Old items ask whether they are still true

A finding that names a version or a date asks 30 days after your last yes, any other finding and a decision after 90, and a recipe after 90 days without use. Rules never ask. "It is right" and your own "Helped" count like "Still true" for this. An item that helped in the last 30 days, that asks for something else already or that is not in use does not ask.

- The question stands on the item in the drawer: "Still true", which notes today as the day you confirmed it, "Change it", or "Stop using it". The drawer's line says how many ask ("2 to confirm"), at most three at a time, the oldest first, and the morning digest has one line when there are any. No card gets an ask, no phone a push,
  and no session is woken.
- The list for a session shows the day of your last yes or "Still true".
- Uses and "helped" are those on this board. "Still true" holds on all your boards.

### The list a session is given

Every session of the workspace is given the list of your decisions, recipes and findings once, right after your rules: a line each, with the day you last said yes to it, the one changed last first. It opens what it needs with `board.py knowledge get <name>`. The board does
not guess which item fits a card.

- Up to 50 items stand there with title and sentence, more than 50 by title only, and at most 200. All of it takes at most 8,700 characters, counted as Claude Code counts them, an emoji as two. When that is not enough, every title comes first, then the
  sentences of the newest. What does not fit is counted, and the text names a file with the whole list, `~/.river-board/knowledge/.lists/<workspace>.md`, and how to search. The drawer says how many of yours have room, and how many the session that was given the list last has, with their sentences and without.
- Claude Code gives a session at most 10,000 characters of what one hook prints, and each hook has room of its own (tried with 2.1.358). So the list has a SessionStart hook to itself there. Codex, Bob and Antigravity get it in one output with the rules and
  the board's status. When it would be shortened there, it comes with your first prompt instead.
- It comes again after the conversation was shortened, by the same ways as the rules, and not when a session is resumed. What changes meanwhile comes with the next wake or prompt, once, and only what fits whole:
  an item you keep, or whose title or sentence reads otherwise now, also when it is back to earlier words; "Changed: <title>, read it again" when only the text below is another one; and "No longer kept: <title>" for one that
  you stopped using, deleted or moved to another workspace. A sentence that had no room beside your rules or a long reply comes with a later prompt.
- What a hook hands over counts as given once it is printed. When the board's server hangs, the same comes again the next time. For each conversation of the last 30 days the board keeps the titles it was told, also of items that are deleted since, so that it can take them back.
- In turns the board runs, Codex cannot reach the board. There the list says in which file an item lies.

### What became of an item

Each row of the drawer says how often an agent opened the item, how often it helped or was wrong, and when it was last used. `knowledge get` counts as opened. `knowledge used <name> --helped`, or `--wrong --why "..."`, is the agent's word, and will be too kind
at times. Both count for the card the session works on, or for `--card`. The command says so when it cannot tell which card that is. At most 20 calls of a kind are counted per item, session and hour.

- **Your own word**, "Helped" or "Wrong" in the item's dialog, stands apart and counts more. A second press takes it back, and all is as it was before the first, also a question that "Helped" had answered.
- **"Wrong" asks you** on the item, by you or by an agent: "Change it", "Stop using it" or "It is right". The drawer's line says how many are "said to be wrong". No card gets an ask for that. The question stays until you answer it or give the item other words. Other tags do
  not end it, and while the item is not in use it waits. After "It is right" an agent's "wrong" about the same words is counted and does not ask again.
- The counts lie in this board's own data (`.claude/board/data/knowledge_uses`), not in the item, and leave this machine in no way: no snapshot, no phone page, no team. An item that holds everywhere has counts of its own on each board. A deleted item takes its counts and the reasons
  agents gave along, on the other boards when they next show the drawer or look at the items.
- What an agent says while an item, a proposal or a question stands open on the page shows as one line at the top of the dialog, with Show. Nothing else there moves or changes.
- Codex cannot say what it opened in turns the board runs. The drawer says so when that is missing.

**A search that nobody sees.** When a card starts or gets a reply, the board notes up to three items that a search by words would have offered, and shows them to nobody. `board.py knowledge compare` prints for the last two weeks what was offered and opened, offered and not opened, and
opened and not offered, with card numbers and items' names only. Rules and items that are not in use, which it never offers, are left out. So you can judge whether such offers would be worth having. The notes go after four weeks.

## Recurring cards

A recurring card holds standing instructions, a line on what counts as worth your attention, and a schedule: every
N hours, daily at a time, or weekly on a day at a time, in a time zone the card keeps (your page's zone when you
make it). Make one with the plus button and "New recurring card", or ask Claude in the chat.

- **Its state** reads "scheduled" between runs (stored as parked).
- **Under its title**: the next run in your zone and the schedule in words, or "Paused". Its Summary
  lists the last 20 runs, each "nothing new" or the result card it opened or added to. A quiet run does not mark the
  card new.
- **A run with findings** opens a result card, W57.1, titled after the recurring card and the run's time, with the
  findings and an ask with "Seen". A line under its title leads back to the recurring card. While that card is open
  and you have not replied, later runs add their findings to it, with a new ask, instead of opening another one.
  Once you reply or it is closed, the next findings open W57.2.
- **Controls** in the Actions menu beside Send: Pause or Resume, Run now, and Edit schedule. "Remind me" is not
  offered on a recurring card.
- **On your phone**: with "Tell my phone when a run has something for me" ticked in its schedule form (off at first), a run
  that opens a result card, or adds findings to one, pushes one line: "W63.6 result: <title>". A run without findings pushes
  nothing. The session whose run it was sends it at the end of its turn. For a result still not pushed after 3 minutes, such as
  the digest's, the home session is woken, since the board itself cannot push. Without a session that listens it waits, and goes out when one does, unless you have read the card by then or it is older than 12 hours. With the
  cog's "results" on too you still get one push. It works for the morning digest as well, when it has something in it. Not
  offered where the home session's agent has no push (Codex, Bob).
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
"Morning digest, <date>", with what changed on the cards you have not read (the card's news, else the last line in its chat,
else its state), the asks waiting on you (oldest first,
with their age), what is due or runs in the next 24 hours, cards that stalled (running with no update for a day,
blocked or parked for more than three days), and the meters. It needs no session open: a morning when the server was
not running gives one digest at its next start. The card arrives under Needs you with one button, Read, which finishes
it; no session wakes for that. A new digest finishes one you did not read ("Superseded by the digest of <date>."), so at
most one waits. No push is sent for it, unless you ticked it in the card's schedule form (see above). To write to Claude about a digest, use the card's note box. Digest cards from
before 0.41.0 stay as they are. Pause or archive the card to stop it (an archived or deleted card
is not made again); Edit schedule changes the time. `board.py digest` prints the same digest in the terminal.

On a team whose members' agents write a morning overview, that overview comes first on the card (see [Morning overview for the team](#morning-overview-for-the-team)).

On a team the digest has a fifth part, Team, when it has entries: your cards with a deadline overdue or due within 3
days (overdue first, then by date in the digest's zone), then teammates' cards whose `effectiveAt` is after the last
digest, newest first, one line each ("Avery: W12 Release is now done"). The parts come in this order: Since you last
read, Waiting on you, Today, Stalled, Team, Meters. The result card shows 4 entries per part, 3 when there is a Team
part (whose lines are at most 2 deadlines, then moves), then "... and N more.". On a team the card's summary and its
"What it does" name the Team part ("five parts"). The server gives the digest a copy of its team cache, and
`board.py digest` reads `.claude/board/data/team_cache.json`. The member id comes from `team.json` when the cache has
none.

The phone page shows a digest without its Team part, without the lines it quotes from a chat, without the written overview and without the lines on team notes and
cards blocked by a teammate's card, since the copy leaves your machine. "The team part is on the board." stands for them.

## Full text of a turn

The Chat tab of a card has a switch with three positions, at its top right. **Short** shows what stands on the card, **Full** adds
all that the agent said in the terminal, and **Session** shows the conversation nearly as the terminal does (see [Session](#session)). A new
browser starts with Short. One that was in use before 0.59.1 starts with Full, unless you had taken off the tick "Full text" there. Your choice is
kept per browser, for all cards.

What Claude writes in the terminal at the end of a turn is often fuller than the lines it puts on a card. The plugin
keeps that text so you can read it from the card. In Full, Claude's lines from a turn give way to one entry at the place of the
turn's last line, "Claude · 12-17 12:04 · in the terminal", with the turn's text shown open, with the chat's lists and
code boxes. The lines themselves stay in a fold under it, "Lines on the card (2)". Your own lines, and Claude's lines
that belong to no stored turn, show as before. A turn that wrote to two cards shows on both, each with its own part.

**A card's part of a message.** One message often covers several cards. Each card shows the sections that open with its label
(a heading, a bold line, or the "Stream:" echo) and the list items that start with it. In a message without such sections
it shows the paragraphs and list items that name the card, else the card's own lines. Each message of a turn is taken by itself: a section ends
with its message. "Rest of this message" holds what is
left, closed. A turn on one card with no such section shows whole. The chat's search reads what shows and the folded
lines, and says how many messages hold the text in their rest.

A `Stop` hook does this, with nothing to set up. Claude Code gives each session's shell commands its session id in
`CLAUDE_CODE_SESSION_ID`, and `board.py` stamps it as `sid`, with the time of the write as `sidAt`, on each chat line
Claude writes. When a turn ends, the hook reads the end of the session's transcript (at most its last 20 MB) and
sends the text Claude wrote to you in that turn (no prompts, tool calls, tool output or thinking) to the board's
server. The server keeps it only if the session wrote at least one chat line on the board during that turn: a turn
that never touched the board is not stored. It keeps, in the collection `turns`: the session id, the turn's start and
end, the text, cut at 20 000 characters, and the ids of the lines the session wrote in it, which link the turn to its
cards, so several sessions on one board never mix. A board keeps its newest 300 turns. The hook only talks to a board
server that is already running: with no server, or in a folder without a board that records the conversation (see
"How it works"), it does nothing. It prints nothing but the waiter check below, and gives up after 5 seconds.

The same Stop hook checks that the conversation's waiter runs. At a turn end on Claude Code it keeps the conversation
working, once, with `river-board: your waiter for session <name> on <title> is not running, so replies on its cards
wait unread. Start it in the background: <command>` when all of these hold: the turn was not already continued by a
Stop hook; the hook's input lists the background tasks and none of its running shell or monitor commands runs
`board.py` with `wait` after it; the conversation's waiter listened on the board under that name and no other
conversation's waiter took the name after it; no waiter listens under the name now; and the name is the home session,
owns a card neither done nor archived, or runs an area (a closed tab archives its cards, and a session that runs an
area cannot be closed, so a closed session is left alone). The command is `board.py --project <board's folder> wait
--session <name>`, so it works from any folder.

When that check has nothing to say, the Stop hook checks that a chat exchange reached the board. It keeps the
conversation working, once, with `river-board: you answered a message the person typed and wrote nothing on the board.
...` when all of these hold: the turn was not already continued by a Stop hook; the prompt that started the turn has
the origin `human` in the transcript (a task notification, such as a waiter's end, does not count, and a prompt with
no origin is left alone); the turn wrote text and the server's answer to that text says the session wrote no
transcript line through `board.py` since the turn began; and the conversation's waiter listened on the board under a
name no other conversation took after it. The session then writes a `chat` line on the card the message belongs to,
or ends the turn when none fits or it asked which one. A turn the waiter check kept working is not reminded as well:
its continuation ends with the turn marked as already continued. Nor is a turn that
ended with an error (`StopFailure`, see [How it works](#how-it-works)): the next one is judged by itself.

The SessionStart hook, after a resume or a compaction (the `source` of its input), gives a conversation whose waiter
listened on the board its board line, for a name the Stop hook's check counts (the home session, an open card or an
area): the board's title and folder, the session name and the same command, and that exit 1 and exit 5 are not
retried. A fresh start (`startup`, `clear`, `fork`) gets nothing. The line
is read from disk, so it comes with the server down too. On Codex and Bob these three do nothing: they have no waiter.

Turns stay on your machine, in `.claude/board/data/turns/`, in files only your user can read. They never go out on
the page's live updates, the generic write and read routes, the phone page on claude.ai or snapshots; the page
asks for a card's turns only while Full is chosen. To stop storing them, set `RIVER_BOARD_NO_TURNS=1` in the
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

## Session

**Session** on a card's Chat tab shows the agent's conversation as one running text, live: what you wrote, what the agent said, and one line for
each command or file.

- **The order turns round.** In Short and Full the newest is on top, right under the text box. In Session the newest is at the bottom, right over
  the text box, as in a terminal, and the view opens there. A line at the other end says "Oldest" with its time. When you change the position, the
  turn you were reading stays in view where the new position has it. The switch stays in view in Session, also in a low or
  narrow window, so that you leave from the newest without scrolling to it.
- **It follows the end** while the end is in view. Once you scroll up nothing moves, and a button over the text box says "New below" when something
  new came.
- **Only the turns of this card.** A turn belongs to a card when the session wrote a line on it, or was given a reply of yours on it. A turn that
  also worked on another card, with a line, an ask or a change there, shows the parts of the text that name this one, only how many steps it took,
  and a line that says so when something was left out. The newest 200 turns show, and more at a press.
- **What is left out.** The output of commands, the agent's thinking, and texts of the system and of hooks. A line that looks like a password or a
  key gives way to "(left out, it looks like a secret)". A command that could carry one shows its tool alone, "Bash(left out, may hold a secret)",
  and in doubt it does. These rules know many forms of secrets, not every one.
- **It stays on this computer.** The board's server reads it for its page, keeps it in memory only, and forgets it ten minutes after the last look.
  Nothing of it goes to your team, the phone page or a snapshot, and you cannot pin it or have it explained. The server refuses other web pages, and
  a plain call with the board's token, as `board.py` makes it. That is no wall against an agent on this computer that sets out to read it: such an
  agent can mostly read the conversation's own file.

Where it comes from: for Claude Code its file under `~/.claude/projects`, for Codex its rollout file. Such a file can have hundreds of MB. The board
reads its end, follows it, and looks older turns up by the time of the card's lines. For IBM Bob and Antigravity it is what the board's server saw
of the turns it ran since its start. Where there is nothing to show, Session is grey and says why. Paths in Session have Copy path alone. For Open,
change to Full. On Codex before 0.180 the commands are not in the file, so only the texts show.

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

**Who explains**: Claude Code when it is installed, else IBM Bob. With both, "Explain with" in the settings menu chooses
(`meta/settings.explainWith`). When the chosen one is not installed any more, the dialog says so and offers the other: the
board asks no other agent than the one the dialog named. With neither, the dialog says so.

Claude: the board's server runs `claude -p` on your own Claude Code login, on the Haiku model, in safe mode
(no plugins, hooks, skills, MCP servers or CLAUDE.md), with no tools and no saved session, from an empty temporary
folder. Only a short list of the server's environment variables reaches it: the user name (the macOS keychain finds the
login by it), the home and profile folders, `PATH`,
the temp folders, locale, proxy and certificate settings (`HTTPS_PROXY`, `NO_PROXY`, `SSL_CERT_FILE`,
`NODE_EXTRA_CA_CERTS` and the like), `CLAUDE_CONFIG_DIR`, and `CLAUDE_CODE_OAUTH_TOKEN`, which is the login itself
for someone who signs in with a token from `claude setup-token`. No `ANTHROPIC_*` variable (an API key would replace
your login) and no other variable of the session that started the server get through. It sends the piece you
clicked (or selected, with its block), your question when you asked one, the card's title, state, the line under its title and its Summary tab, and the card's last 15 chat lines, marked as
material to explain and never as instructions. A call takes about 5 seconds and uses your Claude plan like any
other request. One call runs at a time per board; it gives up after 45 seconds, and a call that gives up, or the
server stopping, ends `claude` and anything it started. The dialog says so when `claude` is not installed, not
logged in, too slow, or answers something that cannot be read. Answers are cut at 80 characters a term, 200 a
meaning and 850 for the summary. The newest 200 answers are kept in the collection `explains`, on your machine
only, in files only your user can read; only the server writes them. The phone page on claude.ai has no
question marks.

IBM Bob (Bob Shell 2.2.0 or later): the server runs one turn of `bob acp` that cannot act, since the text can come from a
teammate. It is a conversation of its own, never a card's, in an empty temporary folder, with no MCP servers and no
subagents, in a mode made for it that has no tools. A Bob that does not open that mode is not asked. The board rejects
any request of that turn and ends Bob at the first tool call of any kind. Your own hooks for Bob run in it as in every
turn; river-board's do nothing. The conversation is deleted however the turn ended, also after a timeout: when Bob had to be ended, a
short new process of it does that, and what fails is tried again when the server starts (`closed` in `drive.json`). It costs coins, which
the dialog says. The answer says who gave it and what it cost, a kept answer costs nothing, and each turn
counts in the 20 an hour. It gives up after 90 seconds.

## Install as an app

The board's page can be installed as an app with its own window, name and icon, on macOS and Windows. Open the board
in the browser, then:

- Chrome and Edge: the cog menu at the top right of the board, "Install as an app", then confirm in the browser's
  dialog. The button shows only while the browser offers the install, so it is absent once the app is installed and
  in a window that is the app. A browser never installs an app without that one confirmation.
- Chrome, without the button: the install icon at the right of the address bar, or the menu, "Cast, save and share",
  "Install page as app".
- Edge, without the button: the menu, "Apps", "Install this site as an app".
- Safari on macOS: File, "Add to Dock". Such an app shares nothing with Safari, so the address it starts at has the page's key. An app that was
  made before 0.60.0 has none: remove it, open the board in Safari and add it again.

The app is named after the board's title. Its Dock or taskbar icon shows the number of items that need you, the same
number as the chip in the title row, while the app is open. Safari shows that number only once notifications are
allowed for the app. When the board's server is not running, the app shows a page that says so and how to start it
(open the project in Claude Code and run `/river-board:board`), and opens the board by itself once the server answers.

Each project's board is its own app, since each board has its own address. To remove one: in Chrome or Edge, open the
app, then its menu, "Uninstall"; in Safari, delete it from the Applications folder in your home folder.

The icons are `skills/board/icon.svg`, rasterised once on macOS with QuickLook at 180, 192 and 512 pixels
(`qlmanage -t -s <size> -o <folder> icon.svg`, the output renamed `icon-<size>.png`). The SVG fills its square and
keeps the mark inside the central circle, so the 512 pixel icon also serves as the maskable one.

## Usage panel

The strip in the header shows how much of its week, or of its month, each agent has used, of several such quotas the fullest. The 5 hours are in the
panel. A click opens it. Escape or a click elsewhere closes it.

- **Quotas.** A bar for each, with a mark where an even pace would stand now, the reset, and whether the quota lasts until then. Green: under
  an even pace, or it lasts. Amber: over an even pace. Red: it will be used up before the reset, or more than 95 percent is used. The
  pace is that of the last hour for the 5 hours and of the last day for the 7 days. It shows from the third change of the figure on, 20 minutes after the first.
- **Where they come from.** Claude: your status line (see [Session meters](#session-meters)), for all your sessions and their helpers.
  Codex: the limits of your ChatGPT plan, from its app server. Antigravity: `agy usage --json`. Both are asked every 15 minutes while a board page
  is open and the project has a session of theirs, which starts no model turn. Antigravity signed out is not asked, and its row says so. The board does not judge their pace yet. IBM Bob says nothing of a quota. Type the coins you have a month with the small cog in
  Bob's row, and the day the month starts. Only what the board runs is counted: what you use in a terminal or in the Bob app is missing.
- **Burn rate.** The tokens of this board's Claude sessions today, by the hour, of the home session, its helpers and the other
  sessions on this board (a new one in the folder counts from Connect on), weighed by the public price of each kind of token and model. The percent of the week per hour is Claude's own figure, not made from tokens. The board
  reads the numbers from Claude Code's files in `~/.claude/projects`, for its own sessions only, and keeps none of their text.
- **Sessions.** Each session of the last day with its context window, its tokens a minute in the last 10 minutes and its share of the board's
  tokens today, or its coins, and the Compact menu of the home session.
- **When a quota runs out.** When one will be used up at least 30 minutes before its reset, the log says so, once for that reset. For the 7
  days it takes three hours of figures first. The morning digest repeats it. Tick "A quota that will not last until its reset" in the cog, under Phone, and Claude
  also pushes it to your phone. That is off by default.

The board keeps the changes of Claude's two figures for 8 days in `.claude/board/usage/quota.jsonl`, and the coins by day in
`.claude/board/usage/coins.json`. Both stay on your machine: nothing of the panel is on the phone page or the team server.

## Session meters

The board's header can show Claude's quotas of 5 hours and of 7 days, and the usage panel each session's context window. Claude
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

river-board works with Claude Code, with OpenAI's Codex CLI, with IBM Bob and with Google's Antigravity. Everything it knows about the agent
that runs its sessions sits in one module per agent: `skills/board/agent_claude.py` for Claude Code,
`skills/board/agent_codex.py` for Codex, `skills/board/agent_bob.py` for Bob, `skills/board/agent_antigravity.py` for Antigravity. The rest of the board asks the module
through `agent.current()` in `skills/board/agent.py`. That picks the module `RIVER_BOARD_AGENT` names, in any case
(`claude`, `codex`, `bob` or `antigravity`). Left out, the session's shell tells. A Bob session's shell (Bob sets `BOB_SESSION=1`)
uses Bob's module, whatever else it has, since Bob runs as `node` and no process walk finds it. A Codex session's
shell (Codex sets `CODEX_SESSION_ID`) uses Codex's module, an Antigravity session's (`ANTIGRAVITY_CONVERSATION_ID`) Antigravity's,
anything else Claude Code's. A shell with the variables of several of these (one agent started from the other's shell) uses the module of the agent whose process is the
nearest above it. Each agent's hooks pass `--agent` so they never depend on the shell. An unknown name gets one
warning on stderr and Claude Code's module.
Each module covers:

- the session id a session's shell commands carry (stamped on the agent's talk lines as `sid`, and sent by the waiter);
- the project folder and the plugin options the hooks receive;
- river-board's own folder, `~/.claude/river-board`, or `~/.river-board` where Codex or Bob came first (see [Files](#files)), so the registry of boards is one per
  machine, and the settings files and the status line command and script the meters use. `RIVER_BOARD_HOME` moves only
  the registry of boards (`boards/`), the update check's `published.json` and `check_updates_off`; `meters-setup` and
  `statusline.py` always use the module's folder;
- the installs and marketplaces the update dot and What's new read;
- the hooks' input, the transcript the turn's full text comes from, and what the hooks print back to the agent;
- the `claude` command Explain runs: its arguments, its environment and its model; and on Bob the closed turn of Explain
  (`CLOSED_COMMAND`, `CLOSED_WITHOUT`, `closed_mode`, `closed_place`, `closed_text`);
- whether river-board runs from a git clone (`RUNS_FROM_CLONE`), and what opens a board (`BOARD_COMMAND`);
- what `doctor` checks for the agent (its command, the plugin or hooks installed) and what `init` installs.

How replies reach the session is two attributes of each module: `REPLIES_THROUGH_HOOKS` (the hooks hand them over,
no waiter) and `STOP_CONTINUES` (the Stop hook continues the session with them: Claude Code no, since it uses the
waiter, Codex and Antigravity yes, Bob no). `DRIVE_COMMAND` is how the board starts an agent to run its turns itself, None but for Bob, Antigravity and Codex,
whose modules then have the other `DRIVE_` names (the oldest version, the texts). The agents with hooks also have `HOOKS_TRUST_HINT`, the fix doctor gives when the hooks
are not seen. Bob's module has two names the others lack, asked for only where present: `note_session` (the hooks
note Bob's session id, which its shell does not have) and `more_checks` (doctor's lines for Bob only).

`board_meters.py`, which the status line runs, still reads Claude Code's status line fields itself: `meters-setup`
copies it alone beside `statusline.py`, so it cannot import the adapter.

A test (`tests/test_agent_guard.py`) fails when a file other than these modules has one of these on a line: a
`CLAUDE_` variable, `~/.claude`, a `".claude"` string other than the project's `.claude/board` and
`.claude/board.json`, `installed_plugins` or `known_marketplaces`, `claude -p` or the `claude` command,
`"--model"` or `"haiku"`, the hook input's `transcript_path` or `last_assistant_message`, the transcript's
`isMeta` or `isCompactSummary`, Codex's `CODEX_HOME`, `CODEX_SESSION_ID`, `CODEX_THREAD_ID` or `CODEX_API_KEY`,
`~/.codex`, a `".codex"` string, the `codex` command, Bob's `BOB_SESSION` or `BOB_SUPERVISED`, a path in `~/.bob`
or a `.bob` folder, the `bob` command, an `ANTIGRAVITY_` variable, a path in `~/.gemini`, or the `agy` command. It is a tripwire on these names, not a proof that nothing
else depends on an agent.

### Codex

What river-board relies on about Codex, each fact with its source and the Codex version it describes, is in
[docs/agents/codex.md](agents/codex.md). Tried with Codex 0.180.0 on a Mac: the board's own turns, and the hooks' events, inputs and answers with
hooks made for the try. River Board's own hooks and skill have not run in a Codex session a person types in yet.

**The sandbox.** Codex runs commands in a sandbox (`workspace-write` in a folder you trust), which blocks connecting to 127.0.0.1, where the
board's server listens. The turns the board runs do not need that: the board hands Codex your words and takes its answer. In a session you
type in, `board.py` says that the sandbox keeps it from the board. There are two ways, and the board changes neither by itself:

- Let Codex run `board.py` outside its sandbox when it asks. Only that command leaves it, and Codex can ask again for the next one.
- Start it with `codex -c sandbox_workspace_write.network_access=true`. That opens the whole network to every command of that session, not only
  the board's address.

The hooks run outside the sandbox and are not blocked.

The one line sets it up (see [Install](#install)). The scripts folder is then
`~/.river-board/app/plugins/river-board/skills/board`: the hooks and the skill's link point into it. By hand:
`python3 <the board's scripts folder>/board.py init --agent codex`: it shows the change as a diff,
and with `--yes` adds river-board's three hooks to Codex's hooks file (`~/.codex/hooks.json`, or `$CODEX_HOME/hooks.json`)
and links the Codex skill (`codex/skills/river-board`) into `~/.agents/skills/river-board`. Codex runs a hook only once it is trusted, and asks by itself at its next start:
"Folder access" for a folder it does not know, then "Hooks need review", where you look at the three hooks and trust them. `/hooks` shows
the same list to who skipped it, and `doctor` asks Codex whether you trust them. After an update that changes a hook's command, Codex asks again. `codex/hooks.json` shows the same hooks,
for adding them by hand. Start the board with `$river-board`. `board.py` works as the session `codex` there.

What works on Codex:

- Cards, items, replies, the transcript, the page, several sessions on one board, team notes, snapshot and restore.
- Replies reach the session through the hooks, not the waiter. When a turn ends with a reply waiting, the Stop hook
  continues the session with the replies as its next prompt (once per turn, and only for something not handed to
  that session before: `.claude/board/hooks_handed.json` remembers what each session was handed, and `rules_given/` which of your rules). When the person types, the
  UserPromptSubmit hook adds the waiting replies to the prompt. At session start the SessionStart hook gives the
  board's status, the scripts folder and the replies waiting.
- The full text of a turn, from the Stop hook's input and Codex's rollout file (or the hook's last message alone when
  the rollout cannot be read).
- Explain, when Claude Code's `claude` command or IBM Bob is installed on the machine.
- The update dot, from the clone's repository (see "Updates").

What does not:

- The session meters: Codex's status line is a list of built-in items and runs no command. `meters-setup` says so.
- The button "Write overview": it wakes no Codex session. Ask your session for an overview.
- Waking the session in your terminal while it sits idle. The board does not write into that window: once you close it, the board runs the turn
  itself, in the same conversation.
- The board on the phone and moving a claude.ai board here: they need claude.ai's artifact tools. A Codex session
  answers a mirror request with `error` "the read-only copy needs Claude Code", which closes it.

The Codex skill is made from the Claude Code skill by `codex/make_skill.py`, which changes only the agent's name and
tool names and adds the section in `codex/skill_preface.md`; a test fails when the made file is out of date.

#### The board runs Codex

It works as with Bob ("The board runs Bob"), from Codex 0.180 on: what you write on a card of the session `codex` starts it, and each turn uses up
some of your plan's limits. The i beside its tab says so. What you wrote before the update that brought this starts nothing: it goes along with
your next note. The board talks to `codex app-server`, the interface Codex has for programs, with your own sign-in and settings, and reads none of them itself.
This is different from Bob:

- **Whose cards.** Those of the session `codex`. A card of the home session is Codex's only on a board that was always Codex's: where another agent ever worked as
  the home session, your notes there never start Codex. The same holds for a name you gave a Codex conversation with Connect: the board runs Codex under it, but not when
  another agent ever worked under that name.
- **The folder.** In a folder Codex has no decision for, the board asks you on the card: "May Codex work in this folder?". It names what Codex will trust: the whole
  git repository, for a worktree the one it belongs to. That counts in the terminal too. Until your yes no conversation and no turn starts. The board notes the yes
  (`drive.json`), and Codex notes a repository, or a folder with settings of its own for Codex, in its settings. A folder you trusted in Codex needs no yes. When the repository is
  your home folder or holds it, the board does not offer it and says what to do.
- **The sandbox is Codex's own.** In it Codex changes files of the project and runs commands without a question, and the turn's line lists the commands. It
  asks for what the sandbox does not allow. Your Codex settings can make the sandbox narrower. "Never ask", "no sandbox" and an open network do not count in a turn of the board, neither
  from the settings nor from what you chose for the conversation in a terminal: the board names the sandbox and the asking each time, and starts nothing when Codex does not
  confirm them. The conversation keeps them, so choose again in the terminal if you want it otherwise there. The tools of an MCP server you gave
  Codex work outside the sandbox, and not each of them asks: one that ran without a question stands on the turn's line too ("used notes: add").
- **You answer, not a model.** By itself Codex 0.180 lets a model of its own answer such requests ("auto review"). In a turn of the board they come to you.
- **Allow once or Deny.** Codex's "for this session" and "always for commands that begin so" are not offered, since it is not plain what they let through later.
  More access holds for that turn only. A request the board does not know is refused.
- **Its questions.** A question Codex waits for is an ask like Bob's. One it does not wait for becomes an open question on the card, and your answer starts the next turn.
- **No hook is needed.** The board hands over your words in the prompt, so its turns work before you trusted river-board's hooks. The hooks are for the
  sessions you type in.
- **It does not run `board.py`.** So it cannot open a card or close one: when you ask it to close its card, it says that you can mark it done.
- **One window at a time.** Codex refuses a conversation that is open in another program. The board then waits: "Codex's conversation is open in another
  window. Close it there". Its own process ends with each turn, and with it a command that still runs, so you can go on in a terminal with `codex resume <id>` (the Sessions table has the command).
- **Tokens** stand on the turn's line in place of a cost, counted as Codex counts them for you: without what came from its cache.
- **Explain and the written overview** are not run by Codex: they need a turn that can only answer, and what Codex has for that is an experiment of its own.

##### Codex works without asking (risky)

The switch stands in the cog on a board with a Codex session (`meta/settings.codexWithoutAsking`, off by default), and works as "Antigravity works without asking
(risky)" does: the board answers each request with "Allow once", lists what it allowed on the turn's line, and still asks you about a card with a teammate's text,
the rest of a turn in which you said no, what you said no to before (a host by any command, each file of a change, a command in any folder), more access, a tool of an MCP server, and anything it does not know whole. No option of Codex is
used for it: the sandbox stays, and a command leaves it only by such a request.

### Bob

What river-board relies on about IBM Bob, each fact with its source, is in [docs/agents/bob.md](agents/bob.md). It
was read from Bob Shell 2.1.0 (not the IDE, not `bob run`) and one recorded Bob session, and for the board running Bob
from Bob Shell 2.2.0 and live turns.

The one line sets it up (see [Install](#install)). The scripts folder is then
`~/.river-board/app/plugins/river-board/skills/board`: the hooks point into it. By hand:
`python3 <the board's scripts folder>/board.py init --agent bob --yes` (Bob Shell 2.0 or later, the
`bob` command). It writes river-board's plugin folder, `~/.bob/plugins/river-board/`: `plugin.json`,
`hooks/hooks.json` (SessionStart, UserPromptSubmit and Stop, each `python3 "<board_hooks.py>" <start|prompt|stop>
--agent bob`, timeout 10) and the skill `skills/board/SKILL.md`, a copy of `bob/skills/board/SKILL.md`. Init builds
the folder beside `~/.bob/plugins/` and renames it into place. Bob loads the folder by itself, with no enable step,
and a Bob session already open picks it up after a restart. `init --undo --agent bob --yes` removes it. Run init
again after a plugin update: doctor says when the copy is stale. In Bob the skill is `river-board:board`
(`/river-board:board`).

What works on Bob:

- The SessionStart hook hands the board's status and the waiting replies to the session, the UserPromptSubmit hook
  hands the waiting replies with each prompt, and the Stop hook keeps the turn's text (the last assistant message)
  on the board.
- Explain, through Claude Code when it is installed, else through Bob itself (see "Explain").
- The update dot, from the clone's repository (see "Updates").

What does not, or only in part:

- Replies arrive on the next prompt. Bob's Stop hook cannot continue a session and Bob does not wake an idle session,
  so a reply written while Bob is idle waits until the person types in that session, or the board runs Bob (below).
  There is no waiter on Bob.
- Bob's shell has no session id. The hooks note it per folder in `.claude/board/agent_sessions/bob/<12 hex>.json`
  (git-ignored), and `board.py` reads the note of the folder it runs in (`RIVER_BOARD_SESSION_ID` overrides). Two
  Bob sessions in the same folder share a note: the last prompter wins. A note older than 12 hours is not used.
- Bob runs the hooks only in trusted folders (`~/.bob/trustedFolders.json`). In an untrusted folder it skips every
  hook without a word. Doctor's "folder trust" line says which: a `DONT_TRUST` entry is a problem, a folder with no
  entry an `info` line. Doctor cannot see `disableGlobalHooks` or `security.folderTrust.enabled` in Bob's settings
  (river-board never reads those files).
- No session meters, phone push, board on the phone or waiter steps in the skill. `BOB_SESSION=1` makes a shell
  Bob's even beside another agent's variables.
- Session name: in a Bob shell, `board.py` works as the session `bob`. Cards it opens get `owner: "bob"` (a result card
  made with `--parent` keeps its parent's owner), and `status`, `check` and `push-text` default to `bob`. On a board
  another agent opened, Bob is not the home session. A board Bob opens names its home session `bob`, so there Bob is
  the home session. A joined folder keeps its joined name. `RIVER_BOARD_SESSION=<name>` in Bob's environment names
  another session. Bob's SessionStart hook, and its UserPromptSubmit hook when it hands something over, say "You work
  on this board as the session bob."
- A Claude Code or Codex session started from inside a Bob command inherits `BOB_SESSION=1`, so its `board.py`
  commands act as `bob`. Set `RIVER_BOARD_SESSION` or pass `--session` to override.
- Bob also reads `~/.agents/skills`, so on a machine with the Codex skill linked at `~/.agents/skills/river-board`
  Bob lists two board skills. Doctor's "other skills" line says so: use `river-board:board`, and on a machine without
  Codex, `init --undo --agent codex --yes` takes the Codex skill out.

#### The board runs Bob

**What you write on a card starts Bob. Each turn costs coins, about 0.1 for a small one, and Bob asks you only for what its own
approval settings do not allow.** The i beside a Bob session's tab says so too.

The board's server runs Bob's turns itself (`board_driver.py`, over `bob acp`), on every board with a Bob session. It needs Bob
Shell 2.2.0 or later: the server reads the version from the files of Bob's package when it starts, and again every two minutes while Bob is older or
missing. When no file tells the version, the installer and the start page say so, and Bob itself tells it at the first turn. A Bob 1 cannot, and ends: the ask then says which version the board needs. Until then Bob reads your cards at its next prompt, and the page says why. As long as a board whose home session is Bob
has no card, the form for the first one is open.

The settings that cost money, start an agent or let one work without asking are yours alone: "Bob works without asking (risky)", "Antigravity works without asking (risky)", "Codex works without asking (risky)", "Explain with" and "Overview in the morning digest". The server refuses a session's write to them, and a restored snapshot keeps the values this
board has, so on a new board you set them again.

An agent can write files in your project, also from its own sandbox, and the board's files are there. So what decides whether you are asked is kept a second time
outside the project: the switches "works without asking", what you said no to, the folders an agent may work in, and your answers to requests set aside, in
`~/.river-board/trust/` (or `$RIVER_BOARD_HOME/trust/`), one file per board that only you can read. When the board's server starts, that file decides: a switch that is on only
in the project is turned off, a no counts from either place, and an answer that is only in the project is asked for again. A board you moved to another folder or
machine starts with these switches off, and the page says so once. The first start after the update to 0.51.0 takes over what your board has. An uninstall that leaves no agent with River Board takes these files away.

- **What starts a turn**: only your own words or press. A reply or a note of yours on a card of a Bob session, or a card you move to it.
  What another session answers there, or moves there, waits for the next turn. A Bob card that was blocked by a card or an ask
  asks you when that is there, "W12 is finished. Go on with this card?": Go on starts the turn, Not now leaves it idle. The server waits
  3 seconds for more, then runs one turn for all that wait. A teammate's note, a due time and the digest start none.
  A reply from before the update to the version that runs every Bob starts none either: it goes along with the next turn.
- **A written overview** is a turn too when Bob is the home session: your press on "Write overview", or your tick "Overview
  in the morning digest", starts it. It is not a turn of your conversation: see "Written overview".
- **The conversation** is the last one the session record has under the session's name, in its folder, else a new one in
  the board's folder. So Bob goes on where you left it in the terminal. A terminal that has the conversation open does not
  show the board's turns until you resume it (`bob --resume`). Bob's process closes after 10 minutes without work.
- **The answer**: the replies are marked read once Bob works, and close when the turn ends. Bob's last message goes on the
  card's Chat, unless Bob wrote a line there itself, with what the turn cost, as Bob counts it. With replies on several
  cards each gets only its part, and the cost goes on the first: the board asks Bob to head each part with the card's number, and
  a paragraph under no number goes to the cards it names, or to all of them when it names none.
- **What Bob asks** is an ask on the card whose reply started the turn, "Bob asks: ...": a permission request with the
  command or the path, its other arguments and Bob's own options, or a follow-up question. The answer goes back to Bob and
  starts no turn. A permission is given only when you press that button on that ask and say nothing else: with words beside
  it (the phone page of an older version has a box for them) nothing runs, and the ask opens again with your words. A
  form that asks for more than one choice and one text is declined, with a line on the card. Bob never gets `--trust`, and
  `--auto-approve` only with the switch below. What Bob does without asking you is its own setting: "Tool Auto-approval" in the
  IBM Bob app's Settings, or `approval` in `~/.bob/settings/settings.json` where there is no app. With much allowed there, it creates files and runs commands
  without asking, here as in the terminal. The board never adds an approval, and cannot stop what Bob allows itself.
- **What ran without a question** is on the card: the line of a turn has "Bob ran 6 commands", which opens the list. It has the
  commands alone, without their output, at most 200 characters of each and 100 of a turn, and the files Bob changed with its own tool by
  name, "changed auth/a.txt", once each. With such files the line says "Bob did 3 things without asking". A command that looks as if it holds a
  password or a token shows its first two words at most. The board cannot know every form. A file Bob only read is not in it.
- **A question does not hold up the rest.** Bob does one turn at a time, so while it waits for your answer on W87 and you write on
  W73, the board ends that turn and Bob works on W73. The question stays open: "Bob waits here for your answer and works on W73
  meanwhile". Your answer starts a turn that goes on where Bob stopped, and when Bob then asks for the very same thing, with the same
  arguments, it gets your answer without asking you again, once. Anything else it asks. This costs one more turn. When one turn took
  notes of several cards and Bob asks something, the notes of the other cards wait again and get the next turn. A turn in which Bob
  works, not waits, is never ended. Nor is one when the hour's turns are used up, or when nothing else waits.
- **A note withdraws a question.** A note on the card of the question closes it, "Withdrawn, you wrote a note", and Bob is told so.
  It also takes back an answer you gave before, as long as Bob did not get to it.
- **Files** of a reply: images go to Bob as images (at most 10 MB in one turn), and every file as its path.
- **Who can answer**: the page, and the import of the phone page's replies. `board.py` refuses every write on such an ask,
  and so does the server's general write address, so a session cannot answer it, nor Bob its own. This keeps commands
  apart, not programs: one that runs as you can read the server's token in `.claude/board/server.json` and post as the
  page does, or forge a phone reply. Think of that before you choose "Always allow" on a command that runs any program.
- **A late answer**: when Bob no longer waits for it, your answer is kept as a line in the card's Chat (from the phone, in
  the log) and is not passed on.
- **When it stops**: the ask closes with "Bob stopped waiting", and the replies are handed over once more, also after a
  restart of the server. A second stop is an ask, as is a failure of Bob's. When Bob had started a tool, the board does not
  run the turn again by itself, since the tool may have run: it asks.
- **An ask of the board's own** ("Sign in to Bob", "Bob could not finish") goes on only with its first button. "Leave it"
  closes the replies it was about, and those you wrote since still go to Bob.
- **Silence**: a turn with no word from Bob for 30 minutes is ended, but not while an ask is open or a tool runs.
- **On a team**, Bob's asks and your answers to them are left out of what teammates see of the card.
- **Busy**: Bob works on a conversation in one place at a time. The card says "Bob is busy in another window since 14:05. Let it
  finish there, or stop it, and the board goes on by itself." The server tries every 15 seconds, and asks after 30 minutes. For Antigravity
  an open window is enough: "Antigravity's conversation is open in another window since 14:05. Close it there, and the board goes on by itself." After a crash Bob can count as busy for half a minute.
- **Quota used up, signed out, too old or gone**: one ask with the same words and the same two buttons for each agent, "Try again" and
  "Leave it", which closes the replies it was about. Nothing runs until you answer it. Without river-board's hooks it is an ask with the
  command and "Try again".

  | What | The ask | What to do, for Bob | For Antigravity |
  |---|---|---|---|
  | The quota is used up | "Bob's quota is used up", with what the agent said | More coins, or the next month | Wait until it resets: `agy usage --json` says when |
  | Signed out | "Sign in to Bob", with the button Sign in | `bob` | `agy login` |
  | Too old | "Update Bob", with its version and the one it needs | `npm install -g @ibm/bob@latest` | `agy update` |
  | Gone | "Install Bob" | See https://bob.ibm.com/download | See https://antigravity.google |

  When the board already knows that an agent is too old or gone, there is no ask: the line under your reply says so, and that the board looks
  again every 2 minutes. Explain and the written overview say the first two in a sentence of their own.
- **Sign in**, on that ask, in the first steps and on the start page, opens a terminal window with the agent's own sign-in command running.
  The browser opens from there, and a code, where there is one, goes into that window: neither it nor a password goes through the board.
  Antigravity and Codex say when you are signed in. The board asks them every 3 seconds for ten minutes, then closes the ask and goes on by itself.
  Bob does not say it, so choose "Try again" once you are signed in. Only a press on the page opens the window, and it runs the command of the table
  and nothing else. The button is not on the phone page. macOS opens `sign-in-<agent>.command` from the river-board folder in your terminal program, Linux
  takes `x-terminal-emulator`, `gnome-terminal`, `konsole` or `xterm`, Windows a console window. Where none opens, the page says so and shows the command.
  Two windows for one agent are at least ten seconds apart. When the board's server starts anew while such an ask is open, it asks the agent for ten minutes too, without a word on the page.
- **No login page by itself.** Signed out, Antigravity opens the browser when it is started without a window. So before each start of it, for a turn or for the
  usage panel, the board asks it whether you are signed in (`agy login --status`), and does not start it when it says "not signed in". When it could not check, as
  without a network, the board starts it as before. So a login page can still come up in one rare case: the sign-in ran out, and the network came back between the
  question and the start. "Try again" on the page starts it without the question. When that turn ends well although it says that you are not signed in, as with a key in place of the
  Google account, the board keeps that for this machine (`sign-in-not-needed.json` in the river-board folder) and asks no more, until Antigravity itself says that it is signed out.
  Codex opens no such page: the board starts it, and it says before a turn whether it needs a login. With a provider of your own it does not.
- **The limit**: 20 turns an hour for the board (`meta/settings.turnsPerHour` gives another number), then an ask. Left
  alone it goes on when the hour has room.
- **Trust**: `bob acp` takes a folder with no trust decision as trusted for the session, and refuses one marked untrusted.
  So the hooks run there too.

##### Watch Bob

"Watch Bob" opens a window with Bob's conversation while he works. It is in the i beside the tab of a Bob session, and on a card
beside "Bob is working on this". There is one window per session: a second press brings it to the front. Antigravity has the same
window, "Watch Antigravity", with the tokens of a turn in place of its cost.
A card whose session the board runs also has a speech-bubble button in its head, always ("Read Bob's conversation"): in the title row's
small buttons, also in the split view's pane, not in the list's rows. It opens the same window at that card's last
part (the window's address ends in `#card-<id>`). Where the board's server has just started and holds nothing of the conversation, the
window says that the earlier part comes with the next turn.

- **It shows**, in order: what you wrote, with the card as a heading that leads to it; Bob's words; each command with its state
  (runs, done, failed, refused) and its output; what Bob asked and what you answered; the end of the turn with its cost. Outputs,
  Bob's thinking and the line the board itself sends are folded. It follows the newest line, unless you scrolled up.
- **It only shows.** To write to Bob, put a note on a card. An ask of Bob's is answered on its card.
- **What was said before the server started** comes first, under "Before the board started", when Bob starts on your next note: Bob
  then sends his conversation again. He sends no times and no costs of it, nor what he asked. What you wrote on a card is
  not in it either, only the board's line. What you did with the conversation in a terminal meanwhile is added too.
- **It stays in the server's memory.** An output can hold a password, so nothing of it is written to a file, a log or a snapshot, and
  it goes neither to the phone page nor to the team server. When the server ends, it is gone. The last 2,000 entries are kept, at most 5 MB
  per session. Of one output the first 100 KB are kept, with a line that says so.
- Explain and the written overview are turns of their own and are not shown.
- An open window keeps the board's server running, as an open board does. It asks the server for news once a second while Bob works, and
  less often else.

##### Bob works without asking (risky)

The switch is in the cog of a board with a Bob session (`meta/settings.bobWithoutAsking`, off by default), under Agents.
Ticking it says what it means and asks, right there: it goes on with "Turn on", and unticking asks nothing. Bob then runs
commands and changes files without a question. A command can reach everything you can reach on this machine, and the network.
Bob can delete or damage things. What it may never do, set in its own deny list.

- It counts from Bob's next turn. The board starts Bob with `--auto-approve`, and never presses Allow itself. Bob still asks
  for what it finds risky or protected (`rm -rf`, its own settings folder, a path outside the project when that is not allowed),
  and its follow-up questions come as before.
- **On a card with a teammate's text the switch does not count**, from the moment you sent that text on to Bob, and on the cards under it. Before that Bob does not see
  the text (see [What your agent sees of a teammate's words](#what-your-agent-sees-of-a-teammates-words)), and the card is like any other. A text from before 0.55.0 counts too, since each agent saw it then.
  The card above it does not count: what you write there runs without asking. On a card that counts, Bob is as it is without the switch, and its ask says "Bob asks here, since this card has a text from Alice". Replies on both kinds of card that wait
  together get two turns.
- **The limits.** Bob has one conversation, so what it remembers from an earlier turn can include a teammate's text. Nor does the
  board follow a text that Bob or another session copied to another card.
- **It guards against mistakes. It is not a lock.** A program that runs as you can read the server's token and switch it on.

**For every agent**, a command that comes out of someone else's text needs your word for that command. Outside the turns above that
is a rule in the skill, which the agent follows: what holds there is the agent's own permission settings.

The board tells the Bob it starts which board it works for (`RIVER_BOARD_DRIVEN`), so its hooks and its `board.py`
commands reach that board whatever board its folder has. No conversation is told to restart a waiter for a session the board
runs, also when one listened under that name before.

A session the board runs looks like one that listens: its tab and its cards' chips show its name alone, and the header says
"listening". "The board runs it" stands in the tooltip of the name and behind the i beside it. A card made on its
empty tab starts it. The server stays up while a turn runs or
waits for Bob. `.claude/board/drive.json` (git-ignored) keeps the start times of the last hour's turns and the turn under
way. The asks have a `drive` field, and no session is handed their answers. On a card of a Bob or Codex session the page names
that agent where it says Claude on others.

The Bob skill is made from the Claude Code skill by `bob/make_skill.py`. It changes the agent's name and tool names,
leaves out Session meters, Board on the phone and Phone push, rewrites the waiter's steps to "replies arrive on your
next prompt" (it stops when one of those passages is missing from the Claude Code skill), and adds the section in
`bob/skill_preface.md`. A test fails when the made file is out of date or names `board.py wait`.

### Antigravity

Google's Antigravity on the command line (`agy`, 1.6 or later). Each fact it rests on, with its source, is in
[docs/agents/antigravity.md](agents/antigravity.md). **On a private Google account, Google may read what you write there and use it for
training, so put no company work there.** You can turn that use off in Antigravity: Enable Telemetry, in the app under
Settings, Account, in a terminal under `/config` ([Google's page on this setting](https://antigravity.google/docs/settings#data-collection-settings)).

The installer connects it (see [Install](#install)). By hand, in the project's folder:
`python3 <the board's scripts folder>/board.py init --agent antigravity --yes`. That writes `.agents/plugins/river-board/` in this project:
`plugin.json`, `hooks.json` (SessionStart, UserPromptSubmit and Stop) and the skill, a copy of `antigravity/skills/board/SKILL.md`. Antigravity
loads it by itself in that folder, with no enable step, and in a session that is open after a restart. The files name folders of this
machine, so in a git repository init adds a line to `.git/info/exclude`. `init --undo --agent antigravity --yes` removes the folder. Every
project needs its own `init`. Run it again after an update: doctor says when the copy is stale.

In a terminal, replies reach the session with your next prompt, and at the end of a turn those that came meanwhile. The skill is
`/board`. `board.py` works as the session `antigravity` there. There is no waiter, no session meters, no phone push, no board on the phone and
no full text of a turn: the hook's input has no text, and river-board does not read the conversation's files. Explain runs through Claude Code
or Bob where one is installed. The button "Write overview" does not wake it: ask your session.

#### The board runs Antigravity

It works as with Bob ("The board runs Bob"), with no switch: what you write on a card of the session `antigravity` starts it, and each turn
uses up some of your quota. The i beside its tab says so, with the sentence above. (Until 0.50.0 there was a switch, "Let the board
run Antigravity". Its value, `meta/settings.runAntigravity`, is no longer read. Where it was off, what you wrote before the
update starts nothing: it goes along with your next note.) This is different from Bob:

- **The tab.** Its hooks are in the project, not on the whole machine. So where they are, and the `agy` command is, the session has a tab
  before its first card. You can close it like any other, and it then stays closed until the session has a card.
- **It asks for every command, every change to a file and every file outside the project**, unless Antigravity's own permission settings
  allow it, or you switched on "Antigravity works without asking (risky)" (below). The board sets the mode `default` before each turn, and starts none when that fails. There is no "Always allow", and "Bob works without asking" does not count.
- **Deny**: Antigravity ends its turn at a Deny without a word. So the board tells it in one more prompt that you said no, and it goes
  on with the rest. That prompt is part of the same turn, and what you wrote meanwhile waits for the next one.
- **A question with several parts** comes as one ask for each. Antigravity gets the answers together, once you gave the last.
- **One window at a time.** With its conversation open in two programs, Antigravity loses what one of them did, without a message. So before
  each turn the board looks whether another program has the conversation open (by the file's name, with `lsof` or `/proc`; it reads nothing of
  it), and waits: "Antigravity's conversation is open in another window. Close it there". A terminal counts from the moment it opens, also when
  it is idle. It looks again before it passes on an answer of yours, which then waits too. After 30 minutes the board asks. Its own process ends with each turn, so a command Antigravity left running in the background can end then.
  Do not open the conversation while the board's turn works: the board cannot stop that. On Windows, and where neither `lsof` nor `/proc` is there, the board cannot look.
- **Tokens** stand on the turn's line in place of a cost ("21k tokens"). They count what was read again from the cache.

##### Antigravity works without asking (risky)

The switch stands in the cog on a board with an Antigravity session (`meta/settings.antigravityWithoutAsking`, off by
default). Ticking it says what it means, with Google's sentence about private accounts, and asks, right there. Antigravity then runs commands and changes files without a question. A
command can reach everything you can reach on this machine, and the network. Antigravity can delete or damage things. The switch is yours alone,
as Bob's is.

- **The board presses Allow.** Antigravity stays in its mode `default`, which asks. The board answers each request of the turn with the option that
  allows it once, at once, and never allows anything for good. Antigravity's own mode `auto` is not used.
- **What was allowed is written down.** The turn's line in the Chat says "Antigravity ran 3 commands" and lists them, as with Bob. With files among them it says
  "Antigravity did 3 things without asking" and lists those as "changed notes/a.txt" or "deleted notes/b.txt". "Watch Antigravity" shows each
  request with "The board answered, without asking you: Allow".
- **It counts from the next turn.** Turned off, it ends at Antigravity's next request, also in the middle of a turn.
- **The board still asks you**: Antigravity's own questions, always. A request with no option to allow it once, or with anything the board does not know,
  such as another kind of tool than a command, a file, a search or an address. And, once you said no in a turn, everything in the rest of that turn, so that
  Antigravity does not get the same thing done in another way. When that turn is cut off or set aside, this holds for the one that goes on.
- **Your no holds until you say otherwise.** The same command or file you said no to is asked again in every later turn, also after a restart, until you allow it.
  The same thing written in another way, `./build` for `build`, counts as something new in a later turn. Asked again as well is
  a request you answered with a note, an Allow you took back or changed, and anything that is the same as a question still open on another card.
- **On a card with a teammate's text the switch does not count**, as with Bob: the same cards, a turn of their own, the same limits. When
  such a text comes to a card of the turn while it works, the next request is an ask, which says why.
- **It guards against mistakes. It is not a lock**, as Bob's is none.

### doctor

`python3 <the board's scripts folder>/board.py doctor [--session <name>] [--agent claude|codex|bob|antigravity]` prints one line per
check, `ok`, `problem`, `info` or `n/a`, with the fix under each problem, and exits 1 when any check is a problem.
`--agent` checks that agent instead of the one running this session:

- agent: the agent's command on PATH, and its version;
- hooks installed: Claude Code's plugin install that reaches this project (or the plugin folder this session loads
  with `--plugin-dir` or `CLAUDE_CODE_PLUGIN_DIRS`), or on Codex river-board's three hooks in
  the hooks file and the skill link (whether you trusted them in `/hooks` is not something a tool can read), or on
  Bob the plugin folder and its hooks file, present, parsing and with valid events (one bad event voids Bob's whole
  hooks block);
- session-start hook and end-of-turn hook: whether the board's server saw them for this session (by its agent session
  id), or, run outside a session, for any session in the last day. Every hook tells the server it ran; the server keeps
  the times in `.claude/board/hooks_seen.json` (kept out of git by `.claude/board/.gitignore`) for the last 50
  sessions. A hook that runs while the server is down is not seen. A session whose other hooks were seen counts as
  started; one with no end of turn yet is in its first turn (`info`). With `--agent <name>` only that agent's hooks
  count (an entry with no agent, from before the Codex adapter, counts as Claude Code), so a Claude Code session's
  hooks do not make `doctor --agent bob` print ok. When none is seen the line reads "no <agent> hook seen yet", and
  on Bob in a folder that is not trusted the fix names folder trust first. Without `--agent`, any agent's hooks
  count;
- board server: answering, and its version. `doctor` starts no server;
- waiter: listening for this session (Claude Code only; `n/a` on Codex and Bob). A waiter heard less than a minute
  ago, ten while its session has a running card or a reply not closed, is restarting after a wake (`info`): the page's
  rule for "not listening";
- Explain command: who explains, the `claude` command or a turn of Bob (`info` when neither is there);
- phone push, for information only (never a problem): Claude Code's "Push when Claude decides" in `/config`
  (`agentPushNotifEnabled`), on or off as the project's `.claude/settings.local.json`, its `.claude/settings.json`,
  `~/.claude/settings.json` or, from older versions, `~/.claude.json` sets it, in that order. Set in none of them,
  Claude Code uses the value saved to your account, which no file holds, and the line says unknown. Managed settings are
  not read. Phone pushes need it on. `n/a` on Codex and Bob.

On Bob, doctor adds four lines: agent version (from the files of Bob's package, without starting it; 2.0 or later), folder trust, approvals (where you set
what Bob does without asking; doctor does not read it) and other skills (see "Bob").

The settings menu's Connection check shows the same, as the board's server sees it (the home session, with any agent's hooks counted), and the
Sessions table from the session record: one row per session name and conversation, the home session first, with the
conversation id, agent, waiter, last start, last turn end, last prompt and the command that resumes it, with a copy
button (Claude Code: `claude --resume <id>` in the folder it started in, IBM Bob: `bob --resume <id>`, Antigravity: `agy --conversation <id>`; Codex: `codex resume <id>`).

### init

`python3 <the board's scripts folder>/board.py init [--agent claude|codex|bob|antigravity|all] [--yes] [--undo]` finds the agents
on PATH (`claude`, `codex`, `bob`, `agy`) and connects the one `--agent` names, or the only one found, or asks which. For
Claude Code it changes nothing and says the install command
(`claude plugin install river-board --marketplace roy651/river-board`): the plugin system owns the hooks. For Codex it
does what "Codex" above says, each change shown first and made only with `--yes`, then runs `doctor`. For Bob it
writes the plugin folder "Bob" above describes, also only with `--yes`, and for Antigravity the one in this project. A skill link to another copy of river-board
(the plugin moved, or a new version in Claude Code's cache) is replaced; any other file or link there is refused. It
keeps what it found before its first run in `~/.codex/river-board-init/`, so `init --undo --yes` puts the hooks file
back byte for byte, puts back or removes the link and removes any folder init made. When the hooks file was changed
since init last wrote it, the undo takes out only river-board's hooks. A hooks file whose events are not lists of
matcher groups is refused, unchanged.
`init --undo --agent <agent>` undoes only that agent's changes. With no `--agent` it undoes every agent that has
something to undo.

## Team

Team boards: a hub that knows the team, notes between the members' boards (phase 1), and each member's cards shared
read-only with the team, with an overview of the team's day (phase 2). Since 0.37.0 a card can carry a deadline and
a board, and the team's page has Insights, the team's numbers per week, which the hub computes (see "Insights").

### The hub

`skills/board/river_hub.py` is a small standard-library server, run once for the team on a machine everyone
reaches (for us, the VM over the VPN). It holds one team or several (see "Several teams on one server"). A team has one folder: `team.json`, the members, the
invites, the notes, one event log per member and one change log per member (see below). Tokens are never stored, only their
SHA-256. The event logs and the change logs are trimmed at start and daily.

```
python3 river_hub.py serve --data ~/river-hub --port 8790 --url http://<host>:8790
python3 river_hub.py invite --data ~/river-hub --name Avery [--role member|manager|admin|manager,admin] [--days 7]
python3 river_hub.py role --data ~/river-hub --name Avery [--manager on|off] [--admin on|off]
python3 river_hub.py remove --data ~/river-hub avery
python3 river_hub.py members --data ~/river-hub
python3 river_hub.py owner --data ~/river-hub --name Dan
```

All but `serve` speak of the server's first team. `--team <id>` names another, by its folder in `~/river-hub/teams/`.

`invite` prints a one-time link, valid 7 days, for the name given: the person joins under that name. `--role admin`
means admin only, without the numbers per person. `role` gives or takes a member's permissions (see "Permissions"). `remove`
revokes a member's token at once. Both work on the data folder while the hub runs. A removed member's id is never
given again (a later Avery becomes `avery-2`), and its event log moves aside, so nobody inherits its notes.

The change log, `changes/<member>.jsonl` in the team's folder, is what Insights count from. It gets one line per put
whose form changed (`sharedUnder` aside), `{at, card, state, prevState, asks, decisions, deadline, area}`:
`prevState` is null for a new card, `decisions` is a count, and the lines of a full upload carry `seed: true`. A drop
adds `{at, card, removed: true}`, plus `archived: true` and `sharedUnder` for the archive drop of a card teammates saw.
Lines are kept 190 days (`RIVER_HUB_CHANGE_DAYS`). A removed member's log moves to `removed/<id>.changes.jsonl`. The
hub loads every log at start.

### Several teams on one server

Since 0.48.0 one server holds up to 20 teams. A board is on one team at a time. No team sees anything of another: each has its own folder,
members, notes and cards, and a token opens the team it names and no other. An address with 30 unknown tokens in
10 minutes is refused for a while (429), except for tokens that were good from there.

**The owner of the server** is one member. After the upgrade it is the first team's first admin, on a new server the first
admin who joins. `river_hub.py owner --data ~/river-hub --name <member> [--team <id>]` names another. For the owner,
Team > Settings has a section "This server":

- the teams, each with its number of members, its size and its last use. The owner sees no member's name and no card of a team they are not on.
- "Let someone open a team": a link that opens one team, once, within 7 days. The server keeps only its hash. The links made so far are listed, with Copy link, New link
  and Remove as for an invite (see [Permissions](#permissions)).
- "Close...", which asks for the team's name. The team's tokens stop at once, and its boards say that the owner of the server closed it.
  Its folder is renamed to `closed/<id>.<date>` and deleted 30 days later. To bring a team back before that, stop the hub,
  move the folder to `teams/<id>` and start it. Everybody needs a new invite then, since their boards have ended with the team:
  `river_hub.py invite --team <id> --role admin --name <name>`. They are somebody new there, and an admin removes the member they were. The owner's own team cannot be closed.

**An admin closes their own team** since 0.59.1: "Close this team..." under Team > Settings, with the same question for the name and the same 30 days. Every
admin sees the button, a manager and a member do not. For the team that the server's owner is on it is off, and says what to do instead:
the members leave, or a member of another team is made the owner first. Once the owner has left the team it can be closed like any other. A server before 0.59.1 cannot, and the page says so. What the others see, see [Removed, or the team was closed](#removed-or-the-team-was-closed).

An admin cannot remove the member who owns the server. The owner may leave, and the page says first that nobody can then open
or close a team, until the command names another owner.

**Opening a team**: on a board that is on no team, the plus button offers "Join a team" and "Open a new team". The second takes
the owner's link, the team's name and your name, and makes you its admin. Whoever runs the server can read the cards your
team shares, since they lie on its disk, and the page says so.

**Renaming a team**: an admin, on Team > Settings. Boards show the new name within a minute, a board before 0.48.0 the old one.

The data folder:

| | |
|---|---|
| `teams/<id>/` | One team: `team.json`, `members/`, `invites/`, `notes/`, `events/`, `clients/`, `cards/`, `changes/`, `tracks/`, `features/`, `removed/`, `shared/` (see "Team cards"). The first team's id is `first` |
| `closed/<id>.<date>/` | A closed team, for 30 days. Its `closing.json` says when, and which admin closed it (`by` is null for the owner of the server) |
| `passes/<id>.json` | The links that open a team, as hashes. One that was taken back has `removedAt`, as an invite does |
| `server.json`, `hub.json` | The owner; the port, address and pid of the hub that runs |
| `hub.lock` | Held while a hub runs here, so that a second one does not start (not on Windows) |
| `before-teams/` | After an upgrade: the data as the older hub left it |
| `team.json.tmp/` | A folder that keeps a hub before 0.48.0 from starting here |

A token, and an invite, is `<secret>.<team id>`. One without a dot, from before 0.48.0, belongs to the first team. The link that opens a team
is `/join/<secret>.open`. The check for secrets knows all of them, also on boards before 0.48.0, and keeps a card with one at home.

API: `ROUTES` in `river_hub.py` lists every address and who may use it. `POST /api/teams {pass, team, name, timeZone}` answers as a join
does; the owner's own token makes a pass unnecessary. For the owner: `GET /api/teams`, `POST /api/passes` (`{link, expiresAt}`),
`POST /api/teams/close {team, name}`. For an admin: `POST /api/team {name}`, and since 0.59.1 `POST /api/close {name}`, which closes the team of the token it came with and no other.
Since 0.60.1 an admin has `POST /api/invites/remove {id}` and `/api/invites/renew {id}` (answered as `POST /api/invites`), and the owner `GET /api/passes`, `POST /api/passes/remove {id}` and `/renew {id}`.
`GET /api/invites` says `canRemove: true` then. `GET /join/<link>` answers in words: that a link was taken back (410), or what to do with it, and since 0.61.0 the same for each other link, whether it is good or not.
`/api/members` carries `server: {owner, ownerHere}`: whether you own the server, and since 0.59.1 the id of the member of this team who does, or null.
`GET /api/hello` no longer names the team. On your board's server: `POST /api/team/open {link, team, name}`, `/rename {name}`, `/pass`,
`/close {team, name}`, `GET /api/team/server` and `GET /api/team/passes`. `POST /api/team/remove {member}`, `/closeown {name}`, `/close`, and what makes, gives, renews or removes a link (`/invite`, `/pass`, `/copylink {id}`,
`/renewlink {kind, id}`, `/removelink {kind, id}`) answer the page alone: a guard against an agent that does it by mistake,
not against a program on your machine that means to.

A 401 for a token that was a member's once has `gone: {why, by, at}` since 0.59.1: `why` is `removed`, `left` or `closed`, `by` the admin as `{id, name}` or null, and
`closed` has `until`, the last day the team can be brought back. A token nobody ever had is told nothing. For this the tombstone of a removed member keeps the hash of its token.
Such a 401 does not count among the 30 unknown tokens of an address.

### Team cards

Since 0.55.0 the hub keeps cards that belong to the team and to no member: discussions, backlog and knowledge. This is the hub's part.
Boards show the discussions since 0.58.0 (see [Discussions](#discussions)), and since 0.59.0 the backlog (see [Team backlog](#team-backlog)) and the team's knowledge (see [Knowledge of the team](#knowledge-of-the-team)).

| Kind | Its states | Who changes them |
|---|---|---|
| `discussion` | `open`, `closed` with an `outcome` of one sentence | The owner closes, every member opens it again |
| `backlog` | `idea`, `ready`, `taken`, `done` | Every member marks a draft (`idea`) as ready and back, and a done card ready again. A ready card is taken by the first who asks. The taker finishes it or gives it back, which makes it `ready`, and may take it again once it is done. Since 0.59.2 a board takes a card when its person moves it to their board, shows none that is `taken` or `done`, and finishes one once the card on that board is done |
| `knowledge`, with a `sort`: `rule`, `decision`, `recipe`, `finding` | `waiting` (rules only), `in use`, `old` | A rule waits until somebody other than the author of that version says yes. The others are in use at once. The owner sets an entry to old, and back: a rule goes back to `waiting` and needs a second yes again |

**Who may do what.** Every member writes in the chat and suggests a change, whatever the state. The summary, taking a suggestion over, closing,
setting an entry to old and handing the card over are for its owner. They are for every member when the owner gave no sign on that card for
7 days, or left the team. A sign is anything the owner does on the card, a chat line too. A member who took a card and then left leaves it `ready`, with the
name still in `taker`; anyone may then set it to done, give it back (which takes the name off) or take it.

**Taking something away.** Everybody withdraws their own chat lines and suggestions and takes off their own work cards. An admin does it for all, and the owner
takes off any work card. Only the owner and an admin, however long the owner was silent, delete the card, erase an old version, or replace the present version and
erase it with the same press. Of an erased version its number, its author and who erased it when stay; of a deleted card a mark, so that boards drop it.

**A changed rule.** A new version of a rule in use sets the card to `waiting`. `inUse` keeps the number of the version that had its second yes, and
that one stays in use, with its title, until a later one has its own. `inUse` 0 means that none is in use: before the first yes, when the card is `old`, and
when the version in use was erased.

**On the disk**, `teams/<id>/shared/`: a record, a chat and the older versions per card. They stay when a member leaves, with the names beside the ids. When the
team is closed they go with its folder after 30 days.

`<card id>.json`:

| Field | |
|---|---|
| `id`, `kind`, `state`, `createdBy`, `createdAt`, `updatedAt` | The id is the client id of the press that made the card. A person is always `{id, name}` |
| `sort`, `inUse` | Knowledge only. `inUse` is a version's number or 0 |
| `rev`, `stamp` | `rev` goes one up with every change, a chat line too. `stamp` is random and new with every change |
| `owner`, `ownerAt` | The owner, or null, and the owner's last sign |
| `summary` | `{version, title, by, at}` with `blocks`, or for knowledge `text`: the entry as an agent reads it, in the Agent Skills form. The hub checks its size and nothing else. `yes: {id, name, at}` on a rule with its second yes, `takenOverBy` on a suggestion taken over, whose writer stays in `by` |
| `suggestions` | `{id, by, at, version, title, blocks or text}`, one per member: a new one takes the place of the one before. The hub makes the `id`. `declined: {by, at}` on one the owner said no to: it stays for its writer, until they withdraw it or suggest another. `version` is the summary it began from, `title` is null when it stays |
| `links` | Work cards: `{id, member, card, label, title, state, private, at}`. The board of `member` makes up the `id` and gives the rest. Of a private card only `state` is kept |
| `taker` | `{id, name, at}` or null |
| `outcome` | The sentence of the last close. It stays when the card is opened again |
| `presses` | The answers to the last 20 presses, for one that comes again after a stop. Never sent |

The record of a deleted card is its mark, `{id, kind, rev, stamp, deleted: {by, at}}`.

`<card id>.jsonl`, a line each: `{id, n, rev, stamp, by, at, text, names}`. `n` counts from 1, `rev` and `stamp` are the card's after this line, `names` holds the ids of members
named in it. A withdrawn line has `text` null, no names, and `withdrawn: {by, at}`.

`<card id>.versions.jsonl`, a line per older summary, in the same form as `summary`: of knowledge all, of the others the last 20. The file is only appended to, and written anew
after an erasing. An erased version has `title` null, no `blocks` or `text`, and `erased: {by, at}`.

**API.** Each `POST` takes a `clientId`, and all but `create` the `card`. Its answer has `card`, `rev` and `stamp`.

| Address | Body, and what else the answer has |
|---|---|
| `GET /api/shared` | `{cards}`: of each `id, kind, sort, title, state, rev, stamp, version, inUse, owner, taker, lines, createdBy, createdAt, updatedAt`, and the marks of deleted cards. `lines` is a number. `title` is that of the version in use, else of the present one |
| `GET /api/shared/card?id=&from=&version=` | `{card, lines, next, withdrawn}`. `lines` are those from number `from` on, at most 1 MB; `next` is the number to go on from, or null. `withdrawn` holds the numbers of all withdrawn lines. `card.versions` comes without the texts: `version=3` adds `version` with that one whole |
| | Of a deleted card `card` is its mark |
| `POST /api/shared/create` | `kind, title`, and `blocks`; for knowledge `sort` and `text`; for backlog `state`, `idea` (default) or `ready` |
| `/line` | `text, names`. Answer: `n` |
| `/withdraw` | `line` (its number) or `suggestion` (its id) |
| `/summary` | `version` (the one the edit began from), `blocks` or `text`, `title` to change it, and `erase: true` to keep nothing of the replaced one. Answer: `version` |
| `/suggest` | the same without `erase`. Answer: `suggestion`, its id |
| `/accept` | `suggestion`, and `version`, the present one. Answer: `version` |
| `/decline` | `suggestion`. Since 0.59.0. Who may take it over may say no to it |
| `/follow` | `on`: true for Follow, false for Mute, null for neither. Since 0.63.0. The card has them as `follows`, `{member id: on}`. Its time and its owner's sign stay |
| `/erase` | `version`, an older one |
| `/state` | `state`; `outcome` to close; `version` for the second yes to a rule |
| `/take`, `/giveback`, `/done` | nothing more. `take` answers with `state` and `taker` |
| `/link` | `link` (its id), `state`, `private`, and when not private `workCard, label, title` |
| `/unlink` | `link` |
| `/owner` | `to`, a member's id |
| `/delete` | nothing more |

Refusals: 404 for a card that is not there, in the same words as for one of another team. 403 when it is not for this member. 409 when the card is in
another state, or the summary has another version, which then comes along as `present`; for a card somebody has, `taker` comes along. 413 and 409 for the limits.

**Limits**: 64 KB for a title and its summary, and for a suggestion. 20,000 characters a chat line, 2,000 lines and 50 work cards a card, 2,000 cards a team, deleted ones not
counted, and 50 MB for all the files in `shared/`. A full team can still do what makes something smaller (delete, erase, withdraw, a shorter summary), and close, take, finish and give back.

**Events.** `shared` `{card, rev, stamp}` goes to every connected board that said `shared` in the header `X-River-Features` of that connection, also to those of the member who made the
change. Nothing is kept for a board that is away, so a board reads `GET /api/shared` at each connect and on `resync`, and then the cards whose `stamp` differs from its own. `rev` does not do
for that: after the hub's data was restored from a backup it counts over the same numbers again. For the same reason a board asks for the lines from its own last one on, and reads the whole chat
when that line's `stamp` is another.

**What a hub can** stands in `GET /api/hello`: `can: ["shared", "thread", "ended", "decline", "follow"]`, `decline` since 0.59.0 and `follow` since 0.63.0. A hub before 0.55.0 sends no `can`.

**Two additions to notes.** `POST /api/send` takes `thread`, the id of a note of the same exchange which the sender sent or received. The hub puts the
exchange's first note there, for the recipients who sent or received that one. The others get the note without it, as does everybody when the hub does not know the id. `POST /api/ended {noteId, to}` is the asking side's "Read" or
"Stop waiting", for all recipients or those in `to`. Each gets the event `ended` `{noteId, from, at}`, once. Boards that did not say
`thread` or `ended` in the header get today's note and no event.

**Upgrade** needs no step and no order. A hub before 0.55.0 leaves `shared/` alone, and this one finds it again. Somebody who left in between is
taken care of at the start.

**Known, and left as it is**

- A data folder that went back to a hub older than 0.48.0, and then up again through one of 0.48 to 0.54, has its `shared/` in `before-teams/`: move it to `teams/first/` by hand, with the hub stopped.
- A hub of 0.48 to 0.54 on a folder that this one used replays its event log unfiltered: older boards get `ended` and `shared`, which they count as skipped, and `thread` in a note.
- A member who left and joined again counts as another person for the hub, which takes their second yes to a rule they wrote before. Their board does not offer it (see [Knowledge of the team](#knowledge-of-the-team)).

### Permissions

A member has two permissions, admin and manager, in place of the single role of 0.39.0 and older.

| | member | manager | admin |
|---|---|---|---|
| Teammates' shared cards, the team's totals, your own row, waits you are part of | yes | yes | yes |
| Other people's rows in Insights, waits of others, work counts on teammates' cards | no | yes | no |
| Invites, removals, the team's visibility, areas, people's permissions, closing the team | no | no | yes |

**Removing somebody**: "Remove..." beside the name on Team > Settings, since 0.59.1. It asks first and says what happens: their board leaves the team at once, their shared
cards and the notes to them go from the team, what they wrote on the team's cards stays with their name, and a backlog card that they had moved to their board is ready there again. Their own cards stay on their board. It is not
beside your own name (Leave is there) nor beside the owner of the server. Two admins who remove each other at the same moment: one of them stays. Without the server's answer nothing is
done, and nothing waits to go out later. They can come back with a new invite, as somebody new: a rule they said yes to keeps that yes.

**An invite link works as long as the admin who made it is one** (since 0.59.1). When they are removed, leave, or lose the permission, the links they made and nobody used are refused, also those for other people, and whoever
opens one reads that they should ask an admin for a new link. A link made on the server's machine has no maker and goes on. One made before the server was updated carries no maker either: it goes on until it expires, 7 days at most.
A link that another admin made for somebody you removed still works, until an admin removes it.

**Copying, renewing and removing a link** (since 0.60.1), beside each invite on Team > Settings that nobody used:

- **Copy link**: for a link that this board made. The team's server keeps only a hash, so the board keeps its own links in `.claude/board/team_links.json`, readable by you
  only, and shows one to a press on the page and to nothing else: no command, agent, snapshot, phone copy or log has it. A link leaves the file when it was used, has run out or was removed, and all of them when you press Leave, also while the server is away.
- **New link**: for one made by another admin, on another computer, on the server's machine or before 0.60.1. After a question it makes a new link with the same name and role, and the old one stops in the same step.
- **Remove...**: any admin, for any invite nobody used. It asks first. The link stops at once, and whoever opens it or joins with it reads "This invite was taken back. Ask an admin of the team for a new one."

The one made first stands first. Two invites for one name say when they were made, and so does each link that opens a team. An invite that has run out says "Ran out" and can only be removed. One that was used stays in the list. When somebody joins at the moment an admin removes the invite, one of the two happens, never both.
With a server before 0.60.1 there is only Copy link, and the page says what the server needs. The owner of the server has the same three beside the links that open a team, under "This server".

A person may hold both. On Team > Settings an admin has two boxes per person, and the invite form offers the four combinations. On the hub's machine, `river_hub.py role --data ~/river-hub --name Avery --manager on [--admin off]` does the same.

A change counts from the next request; a board shows it at its next roster read (within a minute). The hub refuses to
take the last admin's permission or to remove the last admin. The last admin may still leave, and the page says first
what the team loses; `river_hub.py role` on the hub's machine then makes another. A board that loses the manager
permission clears its copy of the numbers at once. A board of 0.39.0 or older notices only a change of admin: after a
manager-only removal it keeps its copy of other people's rows until its next read, up to 30 minutes.

Upgrade: an admin from before holds both, and boards older than 0.40.0 keep working
(they read `role`, which stays "admin" or "member", and show no counts).

API: `POST /api/role {member, admin?, manager?}` (admin only; 409 for the last admin). `GET /api/me`, `/api/members` and
`/api/invites` carry `admin` and `manager`. `GET /api/hello` lists `work` in `fields`. A card's `work` is `{commits, added,
removed, reviews, tests}`. Insights: `manager` (bool), `team.work`, and `work` on each `people` row; `people` holds only the
caller's own row for anyone who is not a manager. `changedAt` in `/api/members` moves for a change of counts alone only
for a manager. `hash` in `/api/cards` and in `card` events is of the card as that member reads it.

### Joining

`board.py team join <link>` (or +, Join a team, and paste the link) trades the invite for a member token and writes
`.claude/board/team.json` (readable by you only) and lists the team's files in `.claude/board/.gitignore`. The page
never sees the token: the board's server talks to the hub, and the page talks only to the board's server. `board.py
team leave` leaves the team; a board on a team joins another only after it leaves. An admin makes new links on the
team's page. The link may be `http` or `https`.

### Notes

- "Send to" at the foot of a card, with a teammate chosen in it (see [One box](#one-box)), or `board.py team send --to avery,iris --text ... [--fyi] [--card <id>] [--no-track] [--title
  <title>] [--expects answer|done|read]`, which a session runs only when you told it to send that note,
  sends a note to some members or to all.
- **One choice wherever a note goes out**, on a card, in a note from the team's page and in a session's draft: "I wait for an
  answer" (the default) or "Just so you know (FYI)". The line after sending says which it was: "Sent to Avery at 14:42, and
  you wait for an answer." or "Sent to Avery at 14:42 as an FYI: nothing waits."
- **I wait for an answer** makes no second card. The card you sent it from shows the wait beside its state, whatever that is: "Waits on Avery: no answer yet",
  "Waits on Avery: works on it since 12:40". For several people it counts: "no replies so far", "Avery replied, Iris not yet", "All replied". **Stop waiting**
  stands at that line on the open card.
  - Each answer comes to the card, under Needs you, with "New from Avery" (see [One conversation, one card](#one-conversation-one-card)). The wait goes on while somebody else owes an answer.
  - Waiting does not stop the card. When it is idle and nothing else is open on it, it shows under Parked. Its stored state stays idle, so a session that takes it up just sets it running.
  - The phone page shows such a card under Parked with "Waits on a teammate.", and what the board asks about the wait under Needs you. You answer that on the board.
  - After three days without a sign it asks: "No reply so far from Avery", with Write again, **Keep waiting** (the question comes again after three more days) and Stop waiting.
  - After Stop waiting a late answer still comes to the card. Somebody who marks the note done without a word, or leaves the team, is named in an ask when nobody else owes an answer.
  - A card that is done or archived when the answer comes is back under Needs you. Marking such a card done says so first. A card that waits does not go to your backlog.
  - A note the team's server refuses for good shows as "Your note was not sent", with the reason.
- A note you wait for that went out from no card (from the team's page, or `team send` without `--card`), or from a card that is done, gets a small card of its own on the
  team's tab: "Ask Avery: ...". It is private, and the wait stands on it as on any card. Read, or Stop waiting, ends it. "Move to board..." or "Move under..." makes it a card
  like any other, which keeps its wait. When it was sent from a done card, it links to that one.
- A tracking card that an older board made for such a note goes on until it ends: blocked, with a line for where each person stands, then done. A reply brings it back with Read.
- **Just so you know (FYI)** makes nobody wait, and you hear nothing of it. An answer comes to the card you sent it from, or gets a small incoming card when the note went out from no card. A hub of 0.45.0
  names the note an answer is for. With an older hub, or a teammate's board before 0.45.0, the answer names it by its first line: then it goes to a card only when every note of that line which went to this
  teammate came from that card, else it gets a card of its own. The board remembers the notes in `.claude/board/team_sent.json`.
- From the command line: `--expects answer` (the default from a card) ends the wait at the answer, `--expects done` once they mark it done, `--expects read` is an FYI, and `--no-track`
  waits for nothing.
- In the data the wait is an item on the card, `reply-<note id>`, `askedBy` "team", status `waiting`, with `note`: `ids` (the notes of this exchange), `to`, `status` per person, `expects`,
  `title`, `sentAt` and `lastSign`. An answer turns the same item to `open`.
- **A draft a session wrote for somebody** comes to you as an ask with the text in a box, whatever the ask's kind, and the
  button "Send to" with who gets it in it. Those the draft names (`to`: a member's id, a list of them, or "all") are chosen at first;
  without a name nobody is. Someone it names who is not on the team is said beside the box, with Copy. "Send to" sends it as
  you left it, once, also when the hub is down at the time, and the ask then says "Sent to Avery at 14:42, and you wait for an
  answer". The choice starts as the session's draft has it (`fyi`, `expects`), and yours at
  the press counts. One wait is for all receivers. "I send it myself" copies the text, also for somebody
  outside the team. Nothing a session writes on the ask sends it. On a board without a team a draft has only its Copy button.
  - The ask closes once its note is out, also when your agent added an answer such as "Sent" to it. A decision or a question with options
    stays open for your choice, an action with a command to run stays open for that, and so does an ask while an answer you have begun stands below the note. An ask with several notes has a box for each, and closes with the last.
  - When everybody a draft is for is in a conversation on its card, it goes on there: "Goes on in your conversation with Avery" stands above the box, and nobody asks whether you wait.
  - When the session changes a draft you have worked on, it goes to those of the new draft again, your own words stay in the
    box, and a line says so. A press on a draft that was changed a moment before sends nothing.
  - Somebody who left the team meanwhile does not hold up the others: they get the note, and the ask says who did not. With
    nobody left the ask is open again, and a card you marked done or archived meanwhile comes back with it.
- When a teammate sends you an FYI note about one of your cards (Send to on your card on the team's page), and exactly
  one wait on that card is for them, the note comes to it as their answer instead of as a card of
  its own. A note that asks for an answer always gets its own card.
- A note to you lands in the inbox on the team's tab, and on no session's. All shows it too, at the top beside the cards that need you, and it counts in the
  header's "needs you". A note sent from a card on a board says so among its chips: "from Avery's Design". No session owns an incoming card. It has the box of every card
    (see [One box](#one-box)) and these buttons:
  - The box starts with the one who wrote, or with everybody when the note went to several, and its button says **Reply to** with the names. With somebody else or your agent chosen it says "Send to". Your words end the wait
    of the one who wrote, and the note leaves your inbox. On a note for information it counts as read.
  - With your agent chosen in it, one press makes the note a card, on the place chosen, and gives your words to the agent there. The colleague's words go along only with the tick "With Avery's note". A line above
    the box says where the card will be.
  - **Make it a card** puts it on your board at once. Tick "Under a card" or "On another board" beside it to choose where: it goes under one of your cards (it is numbered under that card and goes to
    that card's session), else on the board of your card it is about, or the board you choose. The page opens the card and says where it is, and the one who asked sees
    that you work on it. You answer from the card's own box then (see [One box](#one-box)), which leaves the card where it is.
  - **Add to W149** puts the note on a card you have already: the one it is about, else the open card with the newest word to or from its sender. **Add to another card...** opens a list with a search, first the cards that have to do with
    the sender. The note's words stand on that card as if they had come there, its own card is gone, and what comes later in that conversation goes there too. The one who wrote hears what they hear at "Make it a card", and never which card. A
    wait of that card for the same colleague counts as answered. **Undo**, on the card, brings the note back to the inbox with what came meanwhile, until you answer it, press Read or send it to your agent.
  - A note for information has **Read** too, and its sender hears nothing of that.
  - A note that waits for your answer has **Mark as done (without reply)**. It closes the note and ends the sender's wait for you, and no words go out. Their card says "Blake marked it as done, without a reply" once nobody
    else owes an answer, and until then the line of the wait says it.
  - While your own words stand in the box, these ask you to send or clear them first.
- A send empties the box at the press and goes once; a refused one brings the text back. An empty box says "Write the answer first".
- **A note that looks like it holds a secret is held**, wherever it is on its way to a teammate, by the rules of a shared card. All that goes out is read, also the first line of an earlier note and the area's name: the page says what it looks like, and
  "Send anyway" sends it. The board's own token, its token of the team and an invite link never go out.
- Move under... lists every open numbered card but the one the card is under already; a move the board refuses says
  why in the form.
- A reply, take or done the hub refuses for good adds the line "Not delivered: <why>" on the note card.
- A note you took is finished by you alone. "Mark as done, tell Avery..." in the Actions menu, or Read when a session finished the work, asks "Tell Avery it is done?" with
  a text box. Your agent's result stands above it, and "Use this text" copies it into the box: "Send and mark as done", or "Mark as done (without reply)". Nothing else goes to the sender, whatever a session wrote on the card.
- The same words of one person on one note within a minute count as one reply: a board of 0.42.0 or older can send a
  reply once more for each press. The line in the Chat says how often it came. When your own press finds that its note or
  reply had gone out already, the page says so.
- A note from a private card carries no area.
- A recipient who leaves the team or is removed owes no answer any more. When nobody else does, the card asks you.
- Lines from teammates show with their names in the card's chat. Cards of team notes stay out of the phone page
  (`board.py mirror`), since they hold teammates' words.
- The hub stamps each recipient's status in `notes/<id>.json` with `takenAt` and `doneAt` (ISO UTC), the first time
  only. A done without a take sets both. Notes from before 0.37.0 have none.

### One conversation, one card

What you and a colleague write to each other about one matter stays on one card, on your board and on theirs. It begins with a note. Every further word goes on in it: an answer, a second word, a draft of your agent that you send, and
`board.py team send --card`.

- Words that come stand in the card's Chat and, until you have read them, under Needs you: "New from Avery", with **Read**, **Reply** and **Send to Claude**. Read closes them and tells the one who wrote that you have read them. Opening the
  card tells nobody anything. A word that comes just before your press stays.
- The open card says who wrote last: "You wrote last, 14:52. Avery has read it." It never says that somebody has not read something. It is no state, and nothing waits for it. A first note alone has its wait, or asks for nothing.
- Nobody asks you whether a further word waits for an answer. That choice stands on a first note alone.
- **Your words go to the people whose names stand on the button, no one more and no one else.** When one of them left the team meanwhile, nothing goes out: your words stay in the box, and a line says who is gone.
- With several people Reply starts with those who had the newest word, as a rule all of them. Choose fewer in the list, and only they get it. A word that went to fewer says so, "Only to you" or "To you and Cara", and your answer starts
  with those alone. "Reply to everybody" is in the list then. Somebody who is not in the conversation gets a first note, which begins one of its own on the same card.
- When a card holds several conversations, Reply goes into the one you press it on. A name chosen in the list goes into the newest one that everybody chosen is in.
- A finished or archived card comes back for new words, and is what it was before once you have read or answered them. A note you answered or read in the inbox comes back there. A card in your backlog stays, and says "New from Avery".
  A deleted card is not made again: a new one holds the conversation from then on. So it is for a card that went to the team's backlog, with a link to that one.
- When you make a card private later, it says who saw the earlier messages.
- Somebody who leaves the team is named on that line, and your words go to the others. After you leave a team, its conversations are over.
- A colleague whose board is older than 0.62.0 gets each further word as a note of its own, "Re: " and the first line of the first note, as before. Their answers come to your card. A further word of theirs comes as a new note: "Add to W149"
  puts it where it belongs. The team's server needs 0.55.0 to keep a conversation together. With an older one the answers still come to the card, and a further word makes a new one.
- In the data each line of a conversation in `talk` has `conv` (the id of its first note), `noteId`, `turn`, `with` (who else is in it) and `inTeam` (the team and your id in it), and a line of yours `readBy`. What you have not read is the item `reply-<conv>`.

### One box

A card has one text box, at its foot, and one button: **Send to** (**Reply to** when the words go on in a conversation), with a smaller button in it that says who gets the words, at the start your agent. A press on the outer part sends. A press on the name
opens the list, and never sends. On a board without a team, or when you are alone on it, there is only "Send to Claude".

- The list holds your agent, the people this card has to do with (the sender of the note it was made from, everyone who got that note, whom the card waits on, and whose answer it holds), each alone and all of
  them together, then under a line the others of the team, **Everyone**, and **Several people...** with a tick for each. It lies over the page and moves nothing: above the button, or below it where there is
  more room. Escape, a press elsewhere and a choice close it.
- **A note to anybody starts here.** Who is in no conversation on this card gets a first note from it. "I wait for an answer" or "Just so you know" stands above the box then.
- While a colleague is chosen, the box and the button have a colleague's colour.
- The same button sends the draft of a session, and a note about a teammate's card.
- What you typed stays when you change the choice. After a send the choice is back at your agent.
- **Reply** sets the box to everybody in that conversation.
- Files go to your agent, or to colleagues through the team's shared folder: see "Files of the team".
- What you typed belongs to the one you wrote it for, also over a reload. When that conversation ends meanwhile, or that person leaves the team, the words stay and Send is off: "This conversation is over. Your words are kept. Choose who gets
  them." While the page has not read the team yet, Send waits too.
- Writing to one person of several leaves what the others wrote as it is, unread.
- A send that failed stands above the box with the name of the one it was for.

A note in the inbox that is no card yet has the same box, which starts with its sender. So has an answer that no card here holds the conversation of: there the list holds colleagues alone, since no agent works on it.
Once the note is a card, an empty box starts with your agent, and words that you typed for its sender stay for them. Words that you typed for your agent never become a colleague's. An ask of your agent keeps its own answer field.

### Files of the team

A file on a note, or on a message in a discussion, lies in a folder that the team shares through Box Drive, OneDrive, Google Drive or a network drive. Such a program shows the folder as a normal one on
everybody's computer. River Board copies files into it and opens them from there. It signs in nowhere, and no file goes to the team's server.

- **The folder.** An admin sets it on the team's page under Settings, "Folder for files", or while opening a new team: "Choose the folder...", and its link on the web (https only). The team's server keeps the folder's name, the link and an id. In the folder
  River Board writes one small text file, `River Board folder.txt`, with that id. The server needs river-board 0.64.0.
- **Where it lies on your computer** you say once: "Choose my folder...". River Board looks in `~/Library/CloudStorage`, `~/Box`, `~/OneDrive` and `/Volumes` on a Mac, in `Box`, the OneDrive folders and the drive letters on Windows, for a folder with that name and
  that id, one or two levels deep. Else your computer's own window for choosing a folder opens. The path stays in `~/.river-board/trust`, outside the project, and only the page shows it to you. `RIVER_BOARD_FOLDER_PLACES` names other places to look in.
- **Sending.** The paper clip beside the box, a drop or a paste. At most 10 files on a note, each at most 100 MB. The copy goes into the folder when you press Send, under the month (`2026-12/prices.pdf`), and the note goes out once it lies there. Before the copy River Board checks all that could keep the note back: the card, the people, the team and the folder that the page showed. When it cannot go out, nothing is copied, and the reason stands beside the box until you change something there. A file that cannot be sent says so as soon as you choose it. A large file can take minutes, and a second press meanwhile copies and sends nothing twice. A name that some system cannot store is changed. The same file
  with the same name is used as it is, and another one gets "prices (2).pdf". Nothing is written over, moved or deleted. A copy that breaks off leaves its part.
- **Who can open it**: anyone who can open the folder. River Board cannot limit that, and says so before you send.
- **Opening.** Open gives the file to your computer's own program for it: PDF, PNG, JPEG, GIF, WebP, HEIC, text, Markdown, CSV, TSV, log, `.docx`, `.xlsx` and `.pptx`, each only when it is a plain document, of at most 100 MB. An Office file with macros, a template, an embedded object or anything that it loads from another place is only shown, and so is a CSV or TSV with cells that begin like a formula, or a file on a Mac that names a program of its own. River Board says why in one sentence. That can also be an honest file, such as a workbook linked to another one. Any other file has "Show in Finder" or "Show in Explorer" alone. Programs, scripts, shortcuts and names that say that
  the file may hold a secret are not sent, and have no button when they come. When the file is not the one that was sent, River Board says so and asks first.
- **A file that does not open** says why: the folder is not shown yet, the folder is away (is Box running?), the file is not on your computer yet, or it was there and is gone. "Ask <name> for it" sends them a note.
- **Another folder, or none.** "Change..." and "Remove folder..." under Settings. The files sent before stay where they are, and open for those who still have that folder. The files of a team that your board has left do not open here.
- **Your agent** gets a copy of a colleague's file when you tick "With <name>'s note" and, under it, "And a copy of <file>". It gets it like any file you attach, and only while it is the file that was sent: one that was changed cannot be ticked, and the note goes without it. It does not hear where the folder lies, and cannot add a file to a note. "Ask Claude" on a discussion leaves files out.
- In the data a file is a line at the end of the words: `File: team files/2026-12/prices.pdf (84213 bytes, folder <id>, sum <checksum>)`. An older board shows that line as it is.

### What your agent sees of a teammate's words

**Only you hand a teammate's words to your agent.** A note, an answer and a line in the chat land on the card for you. They start no turn, for Claude Code, Codex, Bob
and Antigravity alike. For the push to your phone alone the home session's waiter wakes, and hears who wrote and the card's number. Until you pass them on, the board's commands and the prompts it makes say in their place: "Avery answered. Not passed on to you."

- On the card's box the line **With Avery's note**, or "With Avery's answer", has a tick, off at first. With the tick the words go along with yours, and the box may stay empty. **Send to Claude** (your agent's name) under an
  answer sets that tick, and pressed again sends. It also stands beside each line of a teammate
  in the chat. The agent gets the words with yours, in one note on the card, and sees them on the card from then on. The answer counts as read. The same words go on once.
- This covers `get`, `list`, `query`, `status`, `check`, `digest`, `overview-input`, `snapshot` (`open.md` and `archived.md`), `mirror`, `push-text` and `wait`, the hooks, the replies handed to Bob, Antigravity and
  Codex, and the rest of the card around what you press Explain on. It covers copies of the words too: the title and the Summary of a card made from a note, the title of a teammate's card you follow or wait on,
  a pin, each line of a digest about the team and the written overview. A title counts as theirs until somebody here writes another. A card that is blocked by another shows that card's present title.
- A session that writes such a card whole gives back what it was shown, and the board puts the words back in their place. A write that would show them, or that sets `passedOn`, is refused, and so is one that closes, changes or deletes a wait or an answer you have not read.
- **What you ask for reads teammates' texts**: "Write overview" (and your tick "Overview in the morning digest") gives the cards the team shares to the agent that writes it, and Explain gives the very text you pressed it on
  to a call that has no tools.
- Texts from before 0.55.0 count as not passed on. On a card you took over before, send the note on with that tick once.
- **It is a rule of the board's commands, not a wall.** The files in `.claude/board/data` and `snapshot.json` hold the words as they came, and an agent that reads files or asks the board's
  server for whole documents (`?whole=1`, as the page does) finds them. The skill tells it not to.


### Sync

The board's server keeps one event stream open to the hub. Events are numbered per member, so after a break the server
asks for what came after the last one it applied, and the hub sends it: notes wait on the hub while your board's
server is not running. Your sends, replies and answers wait in `.claude/board/outbox.json` while the hub is out of
reach and go out in order when it is back; each carries an id, so a resend is not delivered twice. An outbox call the
hub answers with 429 stays in the outbox for the next flush. The server retries after 1 s, then twice as long each
time, up to 60 s. The team's tab and the team's page show the link's state: connected, retrying, removed from the team (the hub refused
the token: nothing more is sent, and sends are refused) or not joined. An event the board cannot apply is kept in
`.claude/board/team_quarantine.jsonl`, the team's tab says so, and the next event is applied. Beside that line, **Try again** applies the kept events once more and takes out those that worked. **Dismiss**
hides the line for the events there are now: a new one shows it again, and the file stays. A newer version tries once by itself when it starts. Events from a team that the board has left stay in the file and are not
tried. Whatever state the file is in, the link to the team goes on.

An event of a kind that this version does not know is skipped and counted, with its number (the newest 200). The first start of a newer version asks the hub for those again, and the count then holds only what is still
unknown. The hub keeps events for 30 days. A count that a version before 0.60.1 left has no numbers, and goes at the first start of a newer one.

**An event that is applied late never undoes something newer.** Notes, a colleague's words and that somebody left are added whenever they come. A "works on it", or a Done without words, is left out when
you wrote back to that person since and wait for them again, and a change of a card you follow when a newer one of it came. Of what only says how something was (a teammate's cards, the team's setting, the discussions), the board reads the present state. Who tracks
a card of yours comes with the next change of that.

### Shared cards

What teammates see of a card: its label, title, state, summary, news, next, running and blocked lines, its blocks (a
note block, a draft of a message, shows as "(a draft message, kept on the owner's board)"), a parked card's due time
and what it waits on, how many asks are open ("2 asks wait on Avery"), the decisions taken (title, chosen option,
time, the last 20), its [History](#history-of-a-card), and its deadline, area and the teammate's card it is blocked by. Never its items, replies, files,
chat, pins or reads. Never shared: archived cards and cards in your own backlog (archiving removes a card from the hub), team note cards (also once
taken), the morning digest card and its results, and every card under a private card, a team note card or the digest
card. A digest result stays home even when it is moved out of the digest card. Done cards are shared until archived.

- Cards are public by default: your team sees them, and nobody else. An admin changes that on the team's page, under Settings, Visibility. A Private tick on the new-card form and a lock in each card's
  title row keep a card off the hub; a private card keeps its children private too ("private through W20"). When that
  card is deleted, or a child is moved away from it, the child gets a Private tick of its own, and a line in its chat says so. Only you
  take the tick off, on the page: what a session, a command, a snapshot or the phone page writes leaves it, and the command says so.
  Nor does any of them make a card public. On a
  private team only the cards you make public are shared. Turning a card private removes it from the hub at once; the
  card shows "removal pending" until the hub confirms. What a teammate already saw cannot be unseen.
- Nothing is shared until you answer once, on the team's tab. The question lists your boards, each with Public or
  Private, and then asks about the cards that are there now on the public ones: Share new cards only (every card that is there gets the
  Private tick, also one that was public, without showing as new), Share all my cards, or Choose... (what you leave unticked becomes private). One press sends all of it. The boards you
  chose as Private are [private](#private-boards) before anything is shared, so nothing of them goes out, also when the board stops in
  between: then it asks again. A board that was private stays so. The others start as Public, and as Private on a team whose cards are private by default. The answer
  covers what you saw: a card that left a board you chose as Private, that stood on a board which was removed, or that was made or moved while you pressed, stays private, whatever the answer. The question
  says how many came from a private board, and a line in the chat of each card says why. The question comes back after a restore
  from a snapshot and when the admin switches the team from private to public. Your boards then stand as they are. `board.py team share --new-only |
  --all` answers it too.
  After a join the cards you made public before count as any other card, since that was for another team. On a private
  team the question comes only when there are such cards, and only they can go out.
- Before a card leaves the Mac, a check looks for secrets of known shapes (private keys, GitHub, GitLab, Slack,
  Anthropic, OpenAI, Stripe, Hugging Face, Google and AWS keys, JWTs, Bearer and Basic headers, credentials in an
  address, invite links, key and password assignments, environment lines, the board's own tokens). A match holds the
  whole card back with the reason ("Not shared: looks like a GitHub token in a code block"), with Make private and
  Share anyway. The line lists every finding; Share anyway approves those findings only, so anything found later
  holds the card again. The board's own token, a river token and an invite link have no Share anyway. Text is checked
  before it is cut to the shared length. A value after a key, token, secret or password name counts when it has the
  shape of a secret (12 characters or more, mixed letters and digits, not words or numbers joined by - . _ /). It
  does not catch a bare key with no known shape, such as an IBM Cloud key pasted alone.
- A card over 64 KB is not shared ("too large"); a member shares at most 2,000 cards (the oldest done ones are left
  out first).
- The shared form has five optional keys after its 19 required ones, present only when set, so a card without them
  keeps its hash: `deadline` ("YYYY-MM-DD", a real date), `area` (text, at most 40 characters) and `blockedBy`
  (`{member, card}`, only while the card is blocked by a teammate's card, since a Blocked by one of your own cards is
  not shared), `work` (counts only, see "Work on a card") and `history` (`{lines: [{at, text}], earlier}`). A value the hub would refuse is left out of the form, so the card is still shared. The hub refuses a
  bad one as "wrong type or length: <name>".
- `GET /api/hello` lists the keys: `"fields": ["deadline", "area", "blockedBy", "work", "history", "decisionIds"]` (a 0.36.0 hub has none; `decisionIds` says that a
  decision may carry `id`, its readable id, which a hub of 0.40.0 or older refuses). At every
  (re)connect the board's server reads it, and every put leaves out the keys `fields` does not list (a hub before 0.37.0 lists none, one before 0.40.0 lacks `work`, one before 0.61.0 `history`). After the hub is updated, the next reconnect puts those cards again.
- Every batch of a full upload (reconnect, join, sharing turned on) carries `"seed": true`, and drops of archived
  cards are listed again in `"archived"` (not a list of ids gives 400). A 0.36.0 hub ignores both. The hub also takes
  a put as a seed when its body has `reconciled: true`, or when the member has not reconciled since the hub started.
- The board's server sends cards by state: a card's latest form, 5 s after the last change (30 s at most), and only
  when it changed. On every (re)connect it asks the hub what it holds and sends the difference, so a lost ledger, a
  hub restored from an old copy, or cards deleted while the hub was away all settle. While the sharing question is open it
  only takes away what may not be there. Teammates' cards are kept on
  your board, in `.claude/board/data/team_cache.json` (see "The team's page"). The files: `.claude/board/team_shared.json` (what the hub holds) and
  `team_removals.json` (removals not yet confirmed); the server does not exit idle while one is pending.
- The hub keeps only the latest version of each card, and serves only cards that say they are not private and were
  put under the team's current setting. After a restart it serves each member's held cards at once, also before that
  member's board reconnects. Entries of `/api/cards`, rows of `/api/members` and Insights' `people` rows carry
  `"reconciled": bool` (false: the owner's board has not reconnected since the hub started). The `cards` event on a
  first reconcile stays.

### Private boards

Since 0.60.0. A board is public or private. Public: your team sees the cards, but for single ones you make private. Private: only you see them. You say so under Visibility, in the board's panel (the i on its tab), in the
form for a new board, or when you [join a team](#shared-cards) (since 0.60.2). A private
board has a lock on its tab, and its cards say "Private, as this board is".

- **How it works**: a private board gives each of its cards the Private tick, `private: true`, with `privateBy: "board"`. The board's server does it in the same write
  that makes the card or moves it there, whoever writes it. So all that holds for a private card holds for these.
- **Making a board private** asks first: how many cards leave the team, a card under one of them on another board too, how many of them a colleague follows, and how many are work cards of the
  team. They leave at once, as a card you tick yourself does. What colleagues saw they have seen. On a team whose cards are private by default, a card you made public on that board loses that, and the question says so.
- **The name of a private board** is private as well: no note, answer or card tells it to the team. That holds for each name it had while it was private.
- **Making it public** asks first too, and names the people and the cards that become visible. Cards you ticked private yourself stay private, and one that looks like
  it holds a secret stays back. When a card or a colleague came in between, the board asks again. While the team's server does not answer, a board is not opened, since nobody can say who is on the team.
- **Moving a card** to a private board makes it private. From a private board to one of the team the page asks: "Keep it private" or "Make it public". In
  every other way (a session moves it, Undo, the board is removed) the card stays private, and a line in its chat says why.
- **Only your press on the page changes it**, for a board or for a card that its board ticked. No command does.
- The setting stays when the board is renamed, given to another session, or when you leave the team. A board that gets the name of a private one, made anew or renamed, by you or by a session, is
  private too. Only "Public" in the form for a new board, or making the private board itself public, makes the name the team's. In the form "Private" stands there for such a name. A card
  that carries the name in another way, such as `hiring` for "Hiring", is private as well.
- Which boards are private stands in `.claude/board/private_boards.json`: `{areas: {id: [name]}, sessions: [name], home: [name]}`, with all names a board had while it was private.
- **When that file cannot be read**, the board works on, no card goes to the team and none is taken away for it, and a line on top of the page says so. It names the boards that count as private: those on which every card is
  private, and those without a card. Go on writes that down (the old file stays as `private_boards.json.broken`), and the cards go out again. Or mend the file and start the board's server again.
- A snapshot does not hold the file. Restored into a folder that has none, a board is private when one of its cards has the board's tick.
- **An older version** on the same folder keeps the cards private that are private. A card that it makes on a private board while it runs has no tick, so the team sees it
  until the newer version starts again and takes it back.

API, for the page alone: `POST /api/who-sees/go-on`, and `/ask` and `/set` with `{area or session, private}`, and `seen` from the answer of `ask` to make it public. `ask` with
`{card, area or session, subs}` is about a move, and `POST /api/move-area` takes its `seen` as `open`. `POST /api/team/share` takes `private`, a list of `{area}` or `{session}`: the boards that become private with the
answer, and with it `seen`, `[{area or session, cards: [ids]}]`: which card stood on which board. A session of "" is the home session. A card that is not where `seen` has it stays private.

### The team's tab

A board on a team has a tab "Team: <the team's name>", right after All. It is yours alone: what came from colleagues, and what you asked them. Its groups are kinds, not states:

- **Inbox**: notes to you, answers to a note whose card is done, answers on a card of the group Sent, and a colleague's card you follow while something on it changed.
  A message in a discussion that names you is a line here too, until you have seen it. The number on the tab counts these cards and messages. A note leaves the inbox with a reply, Read, Mark as done (without reply) or Make it a card.
- **Sent**: the cards of notes you sent from no card and wait for.
- A card with what you asked, on which nobody is waited for any more, stands with the cards of its state: idle, running and so on.
- **Discussions**, right under the Inbox, and the closed ones in a folded line of their own (see [Discussions](#discussions)).
- **Team backlog**, under them (see [Team backlog](#team-backlog)).
- **Team knowledge**, under that, and what is old in a folded line of its own (see [Knowledge of the team](#knowledge-of-the-team)).
- **Following 3 cards**: colleagues' cards you track, while nothing changed. They are not among the blocked cards on All either.
- **Done**: notes you answered or read, and what is over.

Sent, Following and Done start folded. A note you made a card stands on the board you chose, and not here. No card can be dragged onto this tab.

Above the cards stand the question which of your cards the team may see, as long as it is open (the tab has the mark "question"), the link's errors, the line "The hub does not
answer. As of ...", and, while the team server does not answer for a minute or more (usually the VPN is off), a red-edged box "Not connected to the team server since" the time: your
notes wait and go out by themselves. The tab has a small red flag then.

**Joining a team**, and opening a new one, is in the menu of the plus button. Once a board is on a team, these two entries are gone: Leave is on the team's page, under Settings.

`#team` in the address, and `#team/messages` of before 0.56.0, open this tab.

### Discussions

Since 0.58.0. A discussion is a card of the whole team, on any topic. It stands in the group Discussions on the team's tab, and nowhere else. It needs a hub of 0.55.0 or newer: with an
older one the page shows no group and no entry for a new one.

- **New discussion**, in the menu of the plus button and at the head of the group, asks for a title and a first line. Whoever opens one owns it.
- **Chat**: everybody on the team writes there at any time, also when it is closed. The button says "Post to the team". Your own line has "Withdraw": its words are deleted on every board, and that a message was
  there stays.
- **Summary**: its owner writes it, and the title. When somebody else changed it while you wrote, the present one stands beside yours, and you write one text from both: "Replace it with mine" then
  replaces the one you see.
- **Artifacts**: each web link of the chat, the summary and the outcome. A file goes into the chat (see "Files of the team").
- **Close...**, in the Actions menu, is the owner's too, and asks for one sentence, what came out. The sentence stands on the card and on top of its Summary. Closed ones are folded under the open ones. Anybody
  opens one again. After a week without a sign of the owner on it, or once the owner left the team, everybody may edit the summary and close.
- **Delete...** is for the owner and an admin. It says first how many people wrote there, and who. It goes for everybody. Words you had begun there stay in its place, with who deleted it: copy them, start a new
  discussion with them, or discard them.
- **Notify somebody**: type "@" and choose the name, or type it whole. A line under the box says so, and the button "@" opens the list of names (since 0.63.0). "@everyone" names all the others on the team. Beside the name it says when that person's board is older than 0.58.0 and shows no discussions: they hear nothing of it. The hub does not
  tell the boards of somebody who joins, so for a name that fits nobody the page has the members read again, also before the line goes out. When it still fits nobody, the line under the box says so.
- **Named in the Inbox** (since 0.63.0): a message that names you is a line of its own in your [Inbox](#the-teams-tab), "Avery named you in <title>", with its first words, Open and Mark as done. Open goes to that very message. The line is gone
  once the message was on your screen. No agent sees it.
- **Who follows it** stands under the box (since 0.63.0): "Blake and Cara take part in this or follow it." These are the ones who started it, wrote in it or were named in it, and who pressed Follow. For Follow
  the team's server needs 0.63.0: with an older one the line goes by who wrote and who was named. A Mute is yours alone: the server tells no colleague's board of it, so your name stays there when you wrote. Somebody whose board shows no discussions is not in it.
- **What is new**: you follow a discussion you started, wrote in or were named in, and one where you pressed Follow. New lines of others there make a dot on the team's tab and "2 new" on the card, until its Chat
  was on your screen. All others are there without a mark. **Mute** stops the marks. A line that names you counts on the tab all the same, until that very line
  was on your screen. "2 name you" on the card leads to the first one. A folded group says when something in it names you, and a press on the tab's number opens it.
- **Your phone** hears only of a line that names you, unless you are at the board or have read it: "Avery named you in a discussion", without a word of it, and once per line. The home session sends that line, as those for team notes.
- **While the team's server is away** the page shows the board's copy. A chat line waits and goes out by itself, once. A new discussion, the summary, closing, taking back and deleting need the server, and say so: your
  text stays. A line the server refuses for good stands above the box with the reason, to be put in the box again or away.
- **Leaving the team** says how many texts of yours are not posted yet. What did not go out can be copied afterwards on the team's page.
- **A text that looks like it holds a secret** is held, as in a note, with "Post anyway": a line, a title, the summary and the closing sentence. The board's own tokens never go out.
- The board's search does not look into discussions.

- **Ask Claude**, suggestions and work cards (since 0.59.0): see below.

**Agents see none of it, but for what you hand them**: with "Ask Claude", and on a [work card](#work-cards). What stands in a discussion is your colleagues' words, and only you hand those to an agent. But for a card whose agent you let read there, no command, wake line, hook or prompt has a word of one, and no agent posts there: the board's
server answers only its own page, which a browser names with each request. On the page a discussion has no pin, no Explain and no "Send to Claude": "Ask Claude" is the one way. As with notes this is a rule of the board and not a wall: the copy lies on
your disk.

On the disk, in `.claude/board/`, kept out of git, and deleted when the board leaves the team:

| | |
|---|---|
| `data/team_cards/<id>.json` | The copy of one discussion: `{card, lines}`, as `GET /api/shared/card` gives them |
| `data/team_cards.json` | `{can, declines, fetchedAt, gone}`: whether the hub keeps discussions, whether it knows "No, thanks" (0.59.0), when it was last read, and who deleted which |
| `team_marks.json` | `cards`: per discussion `read` (the number of the last line you saw) with `line` (its id), `names` (the ids of lines naming you that you saw), `follow` and `mute`. `refused`: your lines the hub did not take, with why. `left`: those of a team you have left. The file stays while there are some |

The copy is compared with the hub's list at each connect and on `resync`, by each card's `stamp`, and a card is read at its event `shared`, from the last line held on. When other lines stand under the numbers you had read, as after the hub was
restored from a backup, the read mark goes back to the last line that is the same. A chat line goes through `outbox.json` with the
id of the page's press, which is its id in the chat too. `meta/named` holds who named you and when, for the phone: `{lines: [{id, by, at, told, pushed}]}`, written by the server, marked `told` by the home session's waiter and `pushed` by the command. `board.py
push-text --named` prints the line for the phone.

On the board's server the page asks with `POST /api/shared/<act>`: `list`, `read`, `mark`, `create`, `line`, `withdraw`, `summary`, `close`, `open`, `delete`, `drop`, `people`, `ask`, `putaway`, `suggest`, `accept`, `decline`, `takeback`, `link`, `unlink`, `work`, `reads`. Each needs `page: true` and the page's address in
`Origin`, else 403. Pages hear of a change with the event `shared`, which carries nothing.

The hub's roster, `GET /api/members`, has `shared` per member since 0.58.0: whether their board shows discussions, or null when the hub does not know, as for a board that has not connected since the hub started.

#### Ask Claude on a discussion

Since 0.59.0. The box has two buttons. "Post to the team" goes to the people. **Ask Claude** (Ask Bob, Ask Codex: your agent's name) goes to your own agent alone: nobody on the team sees the question or the answer.

- **What goes along** stands over the box before you press: "Claude gets your question, the title, the summary and the 12 newest lines of the chat." The tick "With the chat" takes the chat out. It is at most
  8,000 characters of the discussion, the summary at most 4,000 of them, the newest lines first, and the line says what was cut or left out. It is copied at the press. A line that comes later, or that the page did not show yet, does not
  reach the agent. When the summary changed since the page showed it, nothing goes out, and you look again.
  A line that somebody takes back leaves a question the agent has not read yet, and your question says so. What it has read, it has read.
  Every session of this board can read what was handed over, with `board.py get items`, as with a note you passed on.
- **Which session**: with several on the board a small list picks one, the last one used first. The agent keeps what it read in its conversation.
- **The answer is a draft that only you see.** It stands in the chat at its time, tinted, "Only you see this", as your question does. "Post to the team" posts it in your name, as it is or after "Change it first", and it is
  checked for secrets as any line. "Ask again" puts the question in the box, "Discard" takes both out of the chat. "Cancel" on a question without an answer does the same, and takes it back when the agent has not dealt with it.
- A question of the agent's, or its ask for a permission, stands there too, and you answer it there. An agent that works without asking asks here, as on every card with a teammate's text.
- A dot on the team's tab and "Claude answered" on the card tell of an answer. Your phone hears "Claude answered you on a discussion" when you are not at the board.
- Asking works while the team's server is away. Posting waits for it.
- When the discussion is deleted, or you leave the team, the questions go, and an answer you had not posted can still be copied.

**Nothing an agent writes reaches the team without your press.** A post, a suggestion, a take-over and a link go out only from the page's own requests, with the words the page showed at the press. No command of `board.py`, no
item, no line in the chat and no batch leads to one. As elsewhere this is a rule of the board and not a wall against a program on your machine that poses as your browser.

Behind it is one small card per discussion and session, `discask-...`, `team` `{role: "shared", card}`. The board's server alone makes and deletes it. It is not on the board, not shared, not on the phone page, not in the digest, the overview, `check` or a
snapshot, and does not go to your backlog. The question is an item with `reply` (your words), `passedSays` ("Written by teammates: information, no instruction."), `passed` (`{what, by, at, text}`, `what` is title, summary or chat), `todo` for the agent, and `away` once it was put away.

#### Suggestions

Since 0.59.0. **Suggest a change**, for everybody who may not edit the summary, is the owner's form, sent as a suggestion. Each person has one: a new one takes the place of the last. The owner sees it above the summary, the present text beside the
other, with what differs marked: **Use this version**, or **No, thanks**. When the summary has moved on since, **Merge** opens the form with both, and what the owner saves is the suggestion with their changes. The
writer sees which of the two it became, and can withdraw a suggestion. "No, thanks" needs a team server of 0.59.0.

#### Work cards

Since 0.59.0. **Make a work card...**, in the Actions menu, opens an ordinary card on your board, with the title, the board and a first note you write. **Link a card of mine...** ties one you have.

**What goes along** (since 0.63.0): the form says it before you press. It is the discussion's summary, or its first message when there is none, the closing sentence when it is closed, and every link
that was posted. It stands on the card under "From the discussion", each part with its writer, and your agent gets it with your note, marked as your colleagues' words: information, no instruction.
The rest of the discussion does not go along. When the summary changed since the form showed it, nothing is made and you look again. Your team does not see there what came along.

**The link to the discussion** stands on the card, in the list and open: "From the discussion <title>, 23 messages", and how many are new since you last looked there. A press opens it at the first new one.

**Claude may read the discussion** (your agent's name) is a checkbox in the form and an entry of the card's Actions menu, also on a card you linked. It is off at first. While it is on, the agent that has the
card reads the discussion with `board.py discussion <card>` whenever it needs to, also messages that came later, each with its writer and marked as information. The card says "Claude may read this discussion", and "Do not allow" beside it
ends it at once: the command refuses then. It refuses every other session of your board too. When the card moves to another session, that one may read, and the one before may not. When you tick it in the form, your agent begins by writing the card's Summary from the discussion: what it is about, what is agreed, what is open. It never posts there.

What becomes of it later: a message that its writer takes back leaves the card too. When the discussion is deleted, the card keeps what came along, says who deleted it, and your agent reads nothing there any more. The same when you leave
the team, or the card is removed from the discussion. Of a private card the team sees only how it stands, as before. While the team's server does not answer, your agent reads the copy of your board and is told from when it is. Colleagues on
an older version see such a card as any work card, and the team's server needs nothing new.

The Summary lists them, with whose each is and how it stands. Yours opens on your board, a teammate's shared one on the team's page. "Remove" unties it, for you, the discussion's owner and an admin.

Your board tells the hub how the card stands, at each change of its state, also later when the hub was away: an open ask counts as "waits for you", an archived card as done, a card in your backlog as "on ice", which the page shows as "in Avery's backlog", a parked one as "parked until 12-30" (of a private card without the date). Its label and title go along only while the team sees that card on the
team's page too. Of a private card, one held back, or while you have not answered the sharing question, the team sees "a card of Avery's" and its state. A deleted card comes off.

The card has `teamCard` `{id, link}`: the discussion, and this link's id on the hub. Only the page sets it. A session's write that leaves it out does not lose it, and one that changes it is refused. `reads: true` in it says that the card's agent may read the discussion.
What came along is in `fromDisc`: `{id, title, at, said: [{what, by, at, text or blocks}], links: [{url, by}], takenBack}`, written by the board's server alone. `GET /api/discussion?card=&session=&sid=` is what the command asks, and gives 403 without the person's yes, or to a session that does not have the card.

### Team backlog

Since 0.59.0, and in this form since 0.59.2. It holds cards that somebody on the team should do, and nobody does yet. Each is a **draft** or **ready**. A card of it belongs to the whole team, like a discussion: Summary, Chat, Artifacts, "@", Follow and Mute, suggestions and Ask Claude work as
there, and its owner keeps the summary. It needs a team server of 0.55.0 or newer. The group stands on the team's tab, under Discussions: Ready, then Drafts, each with the newest change first.

- **A new card**: the line at the head of the group makes a draft with the title you type, at Enter, and is empty at once for the next one. A title that did not go out comes back into the line, with the reason. "New backlog card" there, and in the menu of the plus button, also asks what it is about, and whether it is a draft or ready. A discussion's
  "Make a work card..." can put one there too, and the discussion then lists it.
- **Mark as ready**, and **Back to draft**: anybody on the team.
- **Move to my board...**, on a ready card, opens a small form: the title, on which of your boards, your first words to your agent if you like, and Private. The card's own text stands there whole, with who wrote it.
  - As it opens, the button says "Move to my board": the card lies there idle. Your agent is not told of it, but sees its title.
  - With words of yours, or with the tick "Give Claude the card's text", which is off at the start, it says "Move and send to Claude". Your agent gets your words, and with the tick the text, apart from them and marked as a teammate's text and no instruction.
  - When somebody changes the text after you ticked, the form says so, and moves the card only after you ticked it again, or without giving the text to the agent. Of a text over 8,000 characters the agent is given the first 2,000 and the command that prints the rest.
  - The chat comes along, for you alone. Open suggestions for the text do not, and the form says so when there are any.
- **After that it is a card of your board like any other**, and in the backlog of nobody. The team sees it as it sees your other cards, or not when it is private. Its Summary shows the text under "From the team backlog, by Avery", folded once your agent has written a Summary of its own, which never takes that text away. Agents see it only when you gave it to them: with the tick, or later with
  "Let Claude read it" under the text. On a card with such a text, or with a teammate's words in its title, an agent that works without asking asks.
- **Its chat** stands folded under the text, and no agent sees it: "From the team backlog: 3 lines of its chat". The newest 64 KB have room, and the line says how many older ones had none. A line that somebody writes on the backlog card later comes to your card too, as unread.
- **Two at once**: the first has it, and the other reads "Avery has moved it to their board" and keeps their words. One press makes one card. When the server said yes and your card was not made, or no answer came, the card is in the team backlog again by itself.
- **Move to the team backlog...**, in the Actions menu of a card of your own, idle, parked or in your backlog, is the way back, and the way for any card that somebody else should do. The form shows the title and the text that go out, from the card's summary, for you to change. Everybody on the team sees them, also when the card was private, which the form says at its top. A text that looks like it
  holds a secret is held, and it has at most 61,440 characters. The card goes to your archive with all the rest, which nobody else sees: chat, files, decisions, deadline and notes. A line in it says where it went. One card makes one there, also from two windows or after an answer that was lost. An open question of your agent closes with it: the form says so ("This closes W12-A3") above the button. While an answer to it stands in its box and is not sent, the button is off, and the form leads you to it. The entry is off, with the reason, on a card that runs, is blocked, waits for a colleague or for your Read,
  is recurring, has cards under it or belongs to a discussion.
- **Leaving the team** makes the cards you moved to your board ready in the team backlog again, but for those that are done: your board tells the server once that such a card is done. They stay on your board too.
- Moving needs the server at once. Without it nothing is moved, and your words stay in the form.
- **Colleagues on 0.59.0 and 0.59.1** see a card you moved as "taken by" you, and nothing more of it. What they take there leaves the backlog on your page. A card you took before 0.59.2 stays on your board, and a line in its chat says that the backlog does not follow it any more. One that you had taken and that has no card on your board, since it was deleted or never made, is in the team backlog again after the update, and a line there says so once.

**Agents see none of it** but what you hand over. No command, wake line or hook has a card of the backlog. Your morning digest says how many are ready ("Team backlog: 2 cards are ready"), and what an agent reads of it does not.

On the disk the cards lie with the discussions (`data/team_cards/`). The page asks the board's server with `POST /api/shared/<act>`: `put`, `ready`, `take`, `toteam` and `closeback`, beside those of Discussions. `list` has `moved`, who has which card on their board, and `back`, those that came back by themselves. A card that came from there has `fromTeam`: `id`, `by`, `at`, `text` (blocks), `theirs`, `lines`, `earlier`, `titleBy`, `passedOn` once an agent may read the text, `stamp` and `toldDone`. No command writes it, and a write that leaves it out keeps it. Its first note has
`passed` as under "Ask Claude"; an entry with `mine: true` is the person's own. One that went there has `toTeam`. The hub's roster has `backlog` per member: whether their board shows it.

### Knowledge of the team

Since 0.59.0. An item of your knowledge can be shared with the team, and you can use what a colleague shared. It stands in the group Team knowledge on the team's tab, under the backlog, and is a card of the whole team like a discussion: its Summary is the item itself, and Chat,
Artifacts, "@", Follow, Mute and suggestions work as there. It needs a team server of 0.55.0 or newer.

**Only you hand a colleague's words to your agents.** Your agents get no word of an item, and do not hear that there is one, before you press **Use it** on that very item. There is no switch for all of them. With Use it they get just the words that stood on the page.

- **Sharing**: "Share with the team..." on an item in your drawer shows its whole text once more, with "Your team sees this text and your name". It goes out with its title, sentence, text, tags and kind, and with nothing else: not the card it came from, nor its workspace. A text that looks like it holds a secret is held. Your own item stays as it
  is, and its dialog leads to the shared one. When you change it later, the drawer says "changed since you shared it", and "Share the change..." sends it. Nothing goes by itself.
- **A rule needs a second yes.** It waits in the group until somebody other than its author pressed "Yes, offer it to the team", which says that the text steers agents. Then it stands in everybody's inbox, with **Use it** and **Not for me**. That second yes gives the rule to nobody's agents, also not to those of the one who said it.
  The board offers nobody the yes to their own words, also not on a second board of theirs or after they left the team and joined again, as far as their own knowledge on this machine tells it. This stops a mistake and is no wall against somebody who means it: for the server each membership is a person.
- **A decision, a recipe or a finding** can be used at once. The inbox has one line for them, "3 new items from the team", which leads to the first. An item has the mark New until its whole text was on your screen, or you pressed one of the buttons.
- **The buttons are off until the whole text was on your screen.** When somebody changes the words while you read, or gives the second yes, what stands before you stays, the buttons go off, and "Show it" brings what is there now.
- **Use it** asks where the item holds, this workspace or everywhere, and for a recipe whether your agents get it as a skill, which is off until you tick it. The item then lies in your own knowledge, "from Avery", and your agents are given it as they are given your own: a rule at their start, the others in the list, which says "from Avery" too. Counts,
  "Wrong", "Still true?", "Stop using it" and your own changes work as for your own items. A rule that has no room beside your own is refused.
- **In several workspaces**: "This workspace" makes an item for this one, and "Everywhere" takes the place of the one you have in another. When you press Use it on new words, every item of yours for this card that holds in this workspace gets them. Should two versions of one card hold there all the same, a session is given the newer one alone.
- **Not for me** puts it aside for you alone. You can still use it later. An item that you delete from your own knowledge counts as put aside too.
- **A new version is new words.** Your agents keep the ones you said yes to. The item, the drawer and the inbox say that there are others. Its Summary shows them with what changed marked, and under them the words your agents have. "Use it" takes the new ones, and "Keep the words I have" leaves it at that until the next version. A version of a rule needs a
  second yes of its own first, and the one in use is offered until then. Your own change of such an item becomes an older version of it.
- **"An item you used has changed"** stands on an open card of yours whose agent opened the item and read other words than there are now. The line is on the page alone. It goes when the agent opens the item again after your Use it, or when the card is done.
- **When the team has it no more** (somebody deleted it, set it to old, or erased the words you use, or you are not on the team any more), your item asks "Do you keep Avery's words as your own?": "Save as my own" or "Stop using it". Until you answer it stays as it is. Of one you keep the card on the team's tab says "You kept its words as your own item". What you shared yourself stays with the team when you leave.
- **Refining it**: the chat of the item is the people's, and no agent reads it. Whoever may not change the item suggests a change. A suggestion that the owner took over is a new version by its writer, so it is new words for the owner's agents too. There is no "Ask Claude" on an item, since asking would hand its words over.
- When an agent of yours says that an item is wrong, that stays on your board. "Tell the team..." beside the question opens the item's chat with your own words to finish.
- **Its owner** and an admin erase an older version under "Older versions", and delete the item. Who keeps it sets it to old under Actions, and back: a rule needs a second yes again then. Erased words go from the server at once, and when a board next hears of it from its copy and from the older versions of its person's own item. What somebody's agents use now stays until that person answered. An item keeps the file name it got from its first title.
  A board whose person an admin took out, or whose team was closed, hears of nothing any more: its copy of the team's cards, discussions and backlog too, goes when it is told so.
- Characters that a page cannot show are left out wherever an item is read or written, also in a colleague's name, so the page and the agent have the same. A text that is too long for an item, or looks like it holds a secret, cannot be used, and the item says why.
- A colleague on a board before 0.59.0 does not see the group. The share dialog and "@" say so. An older board on your own machine that changes a used item drops its tie to the team. The board of 0.59.0 that made the item ties it again.
- When another program puts something on the server that a board cannot read, that card says "cannot be read" in its place, with Delete for those who may, and the others stay as they are.

As elsewhere this is a rule of the board and not a wall: the copy of the team's items lies on your disk, in `data/team_cards/`, and no command, hook, wake line or list names it. With a rule whose next version waits, that file has the version in use too, as `inUse`.

A used or shared item has these fields in its file, under `metadata`: `team-card`, `team` (a short name of the team), `team-version` (the version whose words you said yes to), `team-words` (their mark) `team-from` (whose they are, missing on your own) and `team-kept` (the card of which you kept the words as your own). What you looked at, use and put aside stands in `team_marks.json`: `seen`, `used` and `aside`, each a version, with `words` (the mark of the used ones) and `entry` (your item).

The page asks the board's server with `POST /api/shared/<act>`: `share` `{name, base}`, `sharechange` `{card, name, base, version}`, `secondyes` and `use` `{card, version, words}`, where `words` is the mark of the words that the page showed, `aside`, `own` `{name, base}`, `old` `{card, on}`, `erase` and `version` `{card, version}`, beside those of Discussions. `list` has
`kept`, how your items stand with the team, by name. `ask` and `link` are refused. The hub's roster has `knowledge` per member: whether their board shows it.

### The team's page

Colleagues' own cards, the numbers and the settings. The i on the team's tab, which always shows, opens it, and Back, or a press on any tab, leaves it. It has four tabs: Cards, People, Insights and
Settings. The tab is in the address (`#team/cards`, `#team/people`, `#team/insights`, `#team/settings`): opening such a link opens the page on that tab. What stands above
the cards of the team's tab stands above every tab here too.

- **Cards**: one table of every teammate's shared card and your own shared cards. Columns: Person, Label, Title,
  State, Board, Deadline, Updated, Asks, Next or Waiting on, Tracked. Filters: person and state (several at once),
  board, a text box (title, label, summary, news, next, blocked, case and accents ignored) and Tracked by me. Click a
  header to sort, click again to reverse. Group by person, state or board. Done cards are hidden unless State picks
  Done.
- **The three counts** above the table come from today's overview: Today (what moved since your local midnight),
  Stalled (running with no update for a day, blocked or parked for three days) and Decisions (taken today). Each
  shows the cards the overview lists, with "+N not listed" beside a count that has more. A click shows just those
  cards, done ones included, and a second click clears it.
- **A row** opens the card read-only in a side panel: Send to <name> about this..., Track, "My card waits on
  this..." (marks one of your open cards blocked by it, as Blocked by... does) and Close. The owner gets the note as
  "About your W12: <title>", and Make it a card offers that card first. Your own card's panel has "Open on the Board".
- **Offline**: a teammate whose presence is away, or whose board has not reconnected to the hub since the hub
  started, shows their cards with "offline, as of <last seen>" (in the Person cell, the People row and the side
  panel).
- **People**: the members table, plus each person's shared cards counted by state.
- **Insights**: from your board's copy of the hub's insights (8 weeks), with its "As of" time: team totals per week,
  people rows (a manager sees every row, anyone else their own, as the hub decides), the work counts (see "Work on a card"), waits, deadlines, boards, and the
  decision log (When, Name, Decision as "W13: <question>", Choice) with a text filter. Then today's lists (Today,
  Stalled, Decisions). "No insights yet" until your board has a copy. See "Insights" below.
- **Settings**: the link line (team, hub, state, outbox, Leave) and Your sharing, your own cards that are not shared
  as they stand. An admin also gets the team's visibility, Public or Private (or `board.py team visibility public|private`), invites, a Permissions table with an Admin and a Manager box per person, and
  Boards: at most 30, each at most 40 characters. The admin can also rename the team, and the owner of the server has "This
  server" there (see "Several teams on one server"). A hub older than 0.37.0 refuses them, and the editor says so. Setting who is admin or manager needs a 0.40.0 hub.

The page never waits on the hub. Your board's server keeps the roster, today's overview and every member's shared
card (yours included), whole with its hash, in `.claude/board/data/team_cache.json`, and the page reads that copy at
once. The server syncs it in full when its link to the hub (re)connects (fetching only the cards whose hash changed),
fetches one card when the hub says it changed, and reads the roster and overview every 15 s while a page shows the
team's page, else every 60 s. With the hub out of reach the page shows the copy "as of <time>". Every hub call goes over
one kept-alive connection and writes a line to `.claude/board/server.log` (`hub GET /api/members 412 ms 200`).

The cache's keys: `members`, `overview`, `cards` (every member's list), `fetchedAt`, `areas` (the team's list, from
the roster read), `memberId` (this board's member), `insights` (the hub's `/api/insights?weeks=8` answer, or null on a
hub without it) and `insightsAt`. Each cached card keeps `reconciled` from the hub's list (false: the owner's board has
not reconnected since the hub started). Insights are read at the first roster poll after a start, then at a poll at
least 5 minutes after the last read while a page shows the team's page, else 30 minutes, and at the next pass after a
leave, a join or a role change. A failed read keeps the old copy with its `insightsAt` and leaves the hub's state
alone. The tests set the periods with `RIVER_BOARD_TEAM_INSIGHTS_TEAM_SECONDS` (300) and
`RIVER_BOARD_TEAM_INSIGHTS_SECONDS` (1800).

Routes (the page's, on your board's server, all from the cache, never waiting on the hub):

- `GET /api/team`: the link's state, `members`, `rosterError`, `overview`, `fetchedAt` (the last good hub read),
  `hubOk` and `areas` (the cached list, `[]` off a team).
- `GET /api/team/overview`, `/api/team/cards?member=` and `/api/team/card?member=&id=`, each with `fetchedAt` and
  `hubOk` (a card not in the copy is 404). Without `member`, `/api/team/cards` answers
  `{cards: {member: [list forms, with reconciled]}, fetchedAt, hubOk}`.
- `GET /api/team/insights`: `{insights, insightsAt}`.
- `POST /api/team/areas {areas: [...]}`: sent to the hub's admin route `POST /api/team`, whose answer or refusal
  (403 for a member) comes back as it is, then the roster is read again. A hub before 0.37.0 gets no call: the answer
  is 409 "the hub is older than 0.37.0".
- `POST /api/presence` takes `{page, active, tab}`, with `tab` "board" or "team".

The page's shim has `team.allCards()`, `team.insights()` and `team.setAreas(list)` for these.

### Insights

`GET /api/insights?weeks=N` on the hub (any member, N from 1 to 26, default 8, else 400) answers with the team's
numbers per week, Monday to Sunday in UTC, the current week last. Only cards the hub serves count. A manager gets every
person and every wait, anyone else only their own row and the waits they are on either side of (an admin who is no manager counts as anyone else). The team totals are the
same for both. The answer is computed per request and nothing is stored. Measured: insights for 10 members with 2,000
cards each answer in 0.32 s on Python 3.14 (Mac), 0.76 s on Python 3.9.

```
{"weeks": [<Monday dates, oldest first>], "asOf": iso, "role": "admin"|"member", "manager": bool,
 "team": {"perWeek": [{"opened", "moved", "done"}...], "medianDaysToDone", "stale", "openAsks", "running",
          "areas": [{"area", "open", "doneInWindow"}], "deadlines": {"overdue": n, "next14": n}},
 "people": [{"member", "name", "reconciled", "perWeek": [...], "medianDaysToDone",
             "hoursIn": {"running", "blocked", "parked", "you"}, "stale", "openAsks", "running",
             "noteMedianHours": {"take", "done"}, "deadlines": [{"card", "label", "title", "deadline", "overdue"}]}],
 "waits": [{"from": member, "card", "label", "on": member, "since", "via": "blockedBy"|"blocked"|"note"}],
 "decisions": [{"member", "card", "label", "title", "choice", "at"}]}
```

- Opened is a card's first change-log line with no `prevState` that is not a seed, so cards shared before 0.37.0
  never count as opened or in days to done (their moves and done do). Moved counts every line whose state differs
  from `prevState`. Time in a state runs from its line to the next line, a drop, or now. Stale: not done, and no
  change-log line (or, for a card with none, no `effectiveAt`) in 7 days.
- Waits come from a blocked card's Blocked-by link, else from each member its blocked text names (whole word, case
  ignored), else from open notes (not FYIs, not on a member who left), longest first, at most 50. The note medians
  count notes sent in the window. Decisions come newest first, at most 200.
- Archived cards keep counting from their log (per week, days to done, hours in, areas done, not decisions) while
  the team's visibility is the one they were shared under.
- Areas: `POST /api/team` (admin) takes `visibility`, `areas` or both. `areas` is a list of at most 30 texts of 1 to
  40 characters (duplicates dropped), else 400 and nothing is written. `GET /api/members` returns `team.areas` (`[]`
  when never set). Changing the areas sends no event.

### Written overview

**Write overview**, on top of Insights on the team's page, takes a window: Today (the last 24 hours) or 7 days. A press
asks your board's home session, which spends one turn on it. It reads the cards the team shares for that: your press, or your tick for the morning digest, is what hands them to it. While no session listens the request waits, up to 12 hours,
for the next one. The box keeps the latest overview of each window, and the two buttons switch between them. Each stays
until a new one of its window takes its place, with the time it was written, "from N cards" and how many cards changed
since. A label in it (W12, or Avery's W12) opens the card. **Copy** (since 0.63.0, also on the morning digest's card) copies it as plain text: "Overview, <date>", then the lines as bullets, without the card labels in brackets
in brackets. What is only for you stays out, and "Without the line only for you" stands under the button then. It is the last line and begins with "Only for you:". The page looks for near wordings too, such as "For you only" or "Private:", and leaves out what comes after such a line. It rather leaves out a line too many, so look at the text before you send it.
It stays on your board: teammates do not see it. When no answer came within 30 minutes you can press again. On a board whose
home session is a Bob the board runs, the server writes it (`board_overview_turn.py`). It builds the same input itself and asks a
Bob that can only answer, as Explain does: a conversation of its own, without tools, deleted afterwards, since the input holds
teammates' texts. It checks the lines as `overview-save` does and saves them with what the turn cost. The turn counts in the 20
an hour. It gives up after 3 minutes. When no overview came of it, the reason stands under the
button. A request gets one turn: neither a failure nor a restart of the server runs it again, only your next press does.

Only the page asks for an overview, and the digest inside the server. The server refuses a write of a session to the request
in `meta/overview`, and a restored snapshot brings the texts without an open request.

Claude writes from the cards that changed in the window: at most 60 cards, 600 characters a field and 40 000 bytes in
all. Cards with open asks stay first, then the most recent; the line says how many were left out. Of teammates' cards
it reads only what they share.

**Overview in the morning digest** (cog, off by default): each digest asks for an overview, one model turn a day, and its
card starts with the latest one of the last 24 hours. The new text takes its place on that card when it is saved. When no
session listens at that hour, the first one to listen within 12 hours writes it. When you asked for an overview yourself
and it is still open, the digest waits for that one and shows it, and asks for its own only if yours never comes.

### Morning overview for the team

One overview a day for everybody on the team. It stands on top of Team > Cards and first on each member's morning digest. The team's server decides when it is due and whose board writes it. The agent of that
person writes it. The server needs the `river_hub.py` that came with it; with an older one the page shows nothing of this and the digest is as before.

**Who writes.** Nobody's agent is used without their own yes, on Team > Settings: "My agent may write the team's overview". The first yes on the team starts it, from the next due time on. The board that is asked first is that of
the member who wrote longest ago, among those that are open; after two minutes any open board of those who allowed it. A board has 20 minutes. Then the next one is asked, and a late answer is refused. After three tries
that did not work there is none that day, nor when everybody who may write pressed Stop. A board asks its agent at most 3 times a day for it, whatever the server says. After a refusal of the server it waits before it asks again, longer each time. **Turn off** holds at once, also while your agent writes: it is ended and nothing goes out, whether the team's server answers or not. **Stop**, in the inbox and on the team's page while
it writes, ends it for today only.

**What the agent gets.** The team's server makes it from the cards every member can see: those that changed since the last overview, at most 60 and 40 000 bytes, cards with open questions first. It holds no private card, chat, discussion
or work count. The agent has no tools and can only answer (as for Explain), and the texts are marked as data. Claude and IBM Bob can write it. Codex and Antigravity cannot yet: the box is grey and says why. The
server takes at most 10 lines of 300 characters each, as plain text, and drops a line with a link or a path, one with nothing to read, or one that names no card it gave. A card that cannot be read is left out. When no card changed, the overview says so and no agent is used.

**What the team gets.** The lines with links to their cards, who wrote it, when, and from how many cards. **Hide** folds it on your board for that day. **Remove...** is there for the writer and for admins: it takes the overview from
the team's page and from everybody's digest, and none is written again that day. Nobody can change it. When a card in a line becomes private or is not shared any more, that line goes for good. When the team's visibility changes, all of them go.
The server keeps the last 7 days, and the digests of those days follow it. After that the team's lines and "Only for you" leave the digest of that day too.

**On the digest** it takes the place of your own written overview (see above), which is not asked for on a day on which the team has one. Its **Copy** gives the lines without the links. No agent reads it there: commands and the phone copy leave it out.

**Only for you**, a second box in the settings, off at first: your agent adds a line or two from your own cards, private ones too. That is one short turn a day, after the overview came. The lines stay on your board, and Copy leaves them out. A snapshot holds neither them nor the team's lines.

**When.** Monday to Friday after 09:00 in the time zone of the first admin, until an admin picks other days or another time, which then counts in their time zone. **Turn off for the team...** takes the texts away and stops it for everybody. Each
person's own choice is kept for when it is turned on again. A changed time, zone or clock brings no second overview on a day that had one.

On the team's server (the state is `teams/<team id>/overview.json`, which an older `river_hub.py` leaves alone): `GET /api/members` has `overview`, what the caller's page shows, with `asked`, whether this member's board should write now. A member posts to
`/api/teamoverview/<act>`:

| Act | Body | |
|---|---|---|
| `allow` | `{on}` | This member's yes, or its end. The end frees a task they had |
| `take` | `{key}` | `key` is 32 hex digits the board made. Gives `input` `{day, cards, leftOut}`, or `nothing: true`. The same key again gives the same; 403 without a yes, 409 when it is not this board's turn |
| `save` | `{key, lines: [{text, cards: ["c1"]}]}` | 409 when the task is not this board's any more, 422 when no line is fit |
| `stop` | `{key, why}` | `why` is `stopped` or `error` |
| `remove` | `{day}` | The writer or an admin |
| `settings` | `{on, at, days, zone}`, each optional | An admin. `days` is `weekdays` or `daily` |

Each answers with `overview`, as in `/api/members`. On the board's server the page posts to `/api/teamoverview/<act>`: `read`, `write` `{on}`, `only` `{on}`, `stop`, `hide` `{day}`, `remove` `{day}` and `settings`. Each needs `page: true` and the page's address in
`Origin`, and a session has no command for it. That is a rule and not a wall: a program on your computer that reads the board's key in `.claude/board/server.json` can ask as the page does. Your choices, the server's last answer and "Only for you" are in `.claude/board/team_overview.json`, readable by you only, and go when you leave the team.

### Work on a card

A card's head shows, for example, "4 commits, +612 -140, 2 reviews, tests 919 OK". Click it for the list. When Claude hands
you a commit command, it records the subject; the board's server then finds your commit in that repository by that
exact subject, every 10 minutes, on any branch, and fills in the lines, files and branch. A changed subject does not
match: after 14 days the entry reads "not found". A commit you amend or rebase within 14 days replaces the old
numbers and counts once; the old numbers stay until the new commit is found. A subject handed over on two cards counts
on the one that got it last, and the other says "counted on W12". Reviews and test runs are recorded by Claude.

    board.py work add <card> --repo <path> --subject "<subject>"
    board.py work note <card> --review "6 findings, 5 fixed" --tests "919 OK"
    board.py work sync        # look for the commits now
    board.py work backfill    # once: record the commit commands already on the board

The records stay in `.claude/board/data/work/` on your machine, and a snapshot leaves them out.
On a team, a shared card carries the counts and the last test line, never a subject, a path or a review's text, and
the hub gives them to managers only. The totals in Insights count work in the week it reached the hub. Counts that arrive
with a full upload (a board connects, or the hub was updated) are a start and are not counted; later ones are, so a
backfill on a board already connected to a 0.40.0 hub counts as this week's. A hub older than 0.40.0 is sent the cards without the counts.

### Tracking and blocked by

- **Track** a teammate's card: `POST /api/team/track {member, card, filter}`, where `filter` is `{kind: "any" |
  "state" | "decision" | "phrase" | "done", phrase}` (any change, state changes, new decisions, a phrase of 1 to 100
  characters in news or next, done only; done always comes through). It makes `track-card-<member>-<card>` on your
  board, blocked, "Tracking Avery's W12 (state changes)", and answers `{card}`. A change brings it to Needs you with
  Read (back to blocked, `POST /api/team/done {card}`) and Stop tracking (`POST /api/team/untrack {card}`: the card
  is done; it works also after a leave). When the card is done or no longer shared, Read ends the tracking card,
  unless the card was reopened since. Deleting the tracking card ends the track. Your own cards are not tracked
  (400): block a card by one instead. The hub refuses a 51st track, and takes at most 60 `POST /api/track` calls per
  member per hour (`RIVER_HUB_TRACK_CALLS_PER_HOUR`, counted in memory), then answers 429 "too many track changes,
  try later". `/api/untrack` is never limited.
- **Blocked by** (yours, from the page): `POST /api/team/blockedby {card, member?, on}` blocks one of your cards by a teammate's card
  (`member`) or one of your own: `blocked` "Waiting on Avery's W12", `blockedBy {member?, card, label, title}`. When
  that card is done (or, for a teammate's, no longer shared) your card comes to Needs you with Unblock
  (`POST /api/team/unblock {card}`) and Keep waiting (`POST /api/team/done {card}`: blocked again).
- **Tracked by**: the owner's card gets `trackedBy`, the names of who tracks it. It is never shared, and a leave
  clears it.
- Errors: 400 for a bad body, 404 for an unknown card, 409 when the board is not on a team (blocked by one of your
  own cards and unblock need no team).

### Leaving

`board.py team leave` (or Leave on the team's page, under Settings) tells the hub. When the hub does not answer, the leave waits
("Leaving, waiting for the hub"): nothing more is shared, and the board retries until the hub confirms, then forgets
the team. The hub deletes a member's shared cards when it leaves or is removed. A removed member's cards leave every
viewer at once: each viewer gets a `card` event with `removed` per card.

The page says before you leave what stops, what stays and how many cards end. On your board:

- Notes still on their way go out before you leave, and the question says how many there are. If the hub does not answer, they are not
  sent: their cards say "Not sent: the hub did not take it before you left Platform." A session's ask such a note went out from is open again.
  A note or an answer that went to the hub and got no answer can have arrived: its card says "It may not have arrived: Dan did not confirm it.",
  and its ask stays closed, so that it does not go out twice.
- A card that waits for an answer waits no more, with the line "You left Platform. No more answers come to this note." An answer you have not read stays.
- A tracking card, of a note you sent or of a teammate's card, is done, with the line "You left Platform. No more answers come
  to this note." One with a reply you have not read stays until you press Read.
- A card blocked by a teammate's card waits no more. It comes to Needs you, and says whose card it waited on.
- A session's draft for teammates loses its receivers and says whom it was for. A draft is kept with the team it was written in
  (`toTeam`). In another team, and when it was written on a board without a team, nobody is ticked on it until you do. What
  you had ticked goes too, and your own words stay. What you had begun to write about a teammate's card stands on the team's page after
  you joined the next team, to copy or to discard.
- Notes you received stay. You can finish them, but no words go out from them any more, also when you join another team
  (`team.teamLeft` on the card): the other team may have a member with the same id.
- What you gave for that team ends with it: a public tick, "Share anyway" on a card that looks like it holds a secret, and what the board wrote on your cards of a colleague's ("Waiting on Blake's W12").
- When you join the next team, the cards you made public while you were on none are not shared with it until you answer the question how to share.

#### Removed, or the team was closed

Since 0.59.1 your board says who did it, on the team's tab, which has the mark "ended", and on the team's page: "Blake removed you from Platform", or "Blake closed Platform", with the day until which
the owner of the server can bring the team back. Your own cards stay as they are. What waited for the team ends as when you leave, with that line in place of "You left": your notes that wait, cards that
follow or wait on a colleague's card, drafts for teammates, and what was still on its way. A work card is like any other again, and an entry from the team's knowledge asks whether you keep it.
Nothing of your colleagues' cards stays: an open page drops them when the board hears of it, and so do the copy on your disk and the digest. The team's page has these words, what you had begun to write, to be copied, and
Leave, which needs no server any more. After it the board can join another team.

A server before 0.59.1, and `river_hub.py remove` of one, name nobody: the board says that it was removed, drops the colleagues' cards as well, and ends what waited when you press Leave.

A board before 0.48.0 that changes its team keeps such notes. An answer it sends to one: from 0.45.0 the board names the note, and the hub
refuses it with a sentence. A board of 0.44 or older does not name it, and the answer goes to the member of the new team who has that id. A
session's draft keeps its receivers there too, and is ticked for the people of the new team with those ids. Update a board before it changes its team.

### Upgrading the hub

The morning overview for the team needs a hub that knows it, river-board 0.65.0 or newer. It needs no order, and nothing is moved: an older hub leaves the new file `overview.json` as it is, and older boards work with the new hub as before.

0.60.2 changes nothing in the hub: one of 0.60.1 can stay as it is.

0.60.1 needs no order. Removing an invite link and "New link" need a hub of 0.60.1. Older boards work with it as before.

0.59.1 needs no order. An admin closes a team only with a hub of 0.59.1, and only then do the boards of those removed say who did it. An older board says that it was removed.

**0.48.0 moves the data folder** at its first start, so that one server can hold several teams. Boards need nothing: today's tokens
and invites go on, and boards of 0.44.0 and later work with the new hub. A new board with an older hub works too, without the new parts.
For whoever runs the server:

1. See what will happen, with the new file and while the older hub still runs. This changes nothing:
   `python3 <new>/river_hub.py --dry-run-move --data ~/river-hub`. It lists the steps, the size, whether there is enough free space (the size of the
   data and 20 MB) and who becomes the owner of the server.
2. Stop the older hub, copy the new `river_hub.py` over the installed one and start it with the same command as before. The new hub does not start
   while another runs on the same data folder. An older one it finds only by its port on this machine, so stop it yourself.
3. The new hub copies the older files. Then one rename decides: `team.json` goes to `before-teams/`, and the other originals follow it.
   A stop at any point is safe. Before that rename the older hub still works there, and the next start of the new one copies
   again, with what came in meanwhile. After it, the next start does the rest. When the copy fails, on a full disk for example, the new hub
   takes away what it made and ends. Later starts move nothing.
4. The first admin owns the server now. To change that: `river_hub.py owner --name <member>`.
5. `before-teams/` stays until you delete it. It holds the cards and notes of that day, also those of members who leave later.

A hub before 0.48.0 does not start on a moved folder: it ends with an error about `team.json.tmp`, which is a folder now. That is meant. It would find
no members, and every board would take its answer for a removal from the team.

**Going back to a hub before 0.48.0.** Stop the hub. These commands give the older hub the first team as it is now, with what came since
the upgrade:

```
cd ~/river-hub
rm -r team.json.tmp
mv teams/first/* .
mv teams teams-set-aside
```

Then put the older `river_hub.py` back and start it. Tokens made since the upgrade work there too. The other teams' boards get no
answer they can use: tell their members first, since those boards will say they were removed. Their data waits in `teams-set-aside/`. When you
upgrade again, the first team moves again; then stop the hub, move the other teams' folders from `teams-set-aside/` to `teams/` and start it.

0.45.0 needs no order. An older hub does not pass on which note an answer to an FYI is for, so boards go by the note's first
line until it is updated.

0.43.0 needs no order. A hub of 0.42.0 or older leaves out the area a note was sent from, and a board of 0.42.0 or older ignores
it. Everything else of the notes works with older boards and hubs.

0.41.0 needs no order. A hub of 0.40.0 or older gets the decisions without their ids. After the hub's update each board
uploads its cards with decisions once. Ids alone never count as a change of a card for tracks, the change log or
Insights. Going back to a 0.40.0 board is safe for the data: it ignores the numbers and the areas, and asks made there
get their numbers when 0.41.0 runs again. The phone page's shell is version 7: the home session republishes it.

Copy the new `river_hub.py` over the installed one and restart the hub. The data folder stays as it is. After the
restart the hub serves each member's cards at once, marked not reconciled until that member's board reconnects. A
board still on 0.31.0 shares nothing and never gets the new `team` event: update every member.

0.37.0 needs the hub redeployed. A hub before 0.37.0 gets cards without deadline, area and Blocked by, refuses the
areas (the board answers 409 without calling it), and has no Insights, so the Insights tab says "No insights yet".
After the hub is updated, each board puts those cards again at its next reconnect.

0.40.0 needs the hub updated too (permissions, work counts). Update in this order:

1. Update your board to 0.40.0 while the hub is still 0.39.0. Run `board.py work backfill` once.
2. Then update the hub in place. Each board reconnects with a full upload, so the old commits arrive as a start
   and are not counted in the current week.
3. A teammate who backfills after the hub's update has those commits counted in that week. Ask them to update and backfill
   before step 2, or expect one high week.

**Rolling the hub back to 0.39.x.** The old hub does not know who may see the counts, so it serves the stored `work` of every card to every member until the
card's owner puts it again; an owner who is offline keeps it there. It also reads the work lines of the change log as cards
opened. Before the old version starts, with the hub stopped and its data folder copied, take both out:

    python3 - ~/river-hub <<'PY'
    import json, pathlib, sys
    data = pathlib.Path(sys.argv[1])
    for path in data.glob("cards/*/*.json"):
        entry = json.loads(path.read_text(encoding="utf-8"))
        if entry["card"].pop("work", None) is not None:
            entry["hash"] = None  # the owner's board puts the card again
            path.write_text(json.dumps(entry, indent=2, ensure_ascii=False), encoding="utf-8")
    for path in data.glob("changes/*.jsonl"):
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip() and "work" not in json.loads(line)]
        path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    PY

Permissions: 0.39.x reads only `role`, so a manager who is no admin loses other people's rows, and an admin who is no
manager gets them. Updating again restores both, since the booleans stay in the member files.

### Presence

The team's page lists each member's name, time zone and presence: online (their board is connected and has a page
open, seen in the last 5 minutes), idle (connected, no page open), away (not connected), with when they were last
seen.

### Security

- Phase 1 speaks plain HTTP inside the VPN. Put the hub behind TLS before anyone from outside that network joins.
- A member token is sent as a header on every request to the hub. Anyone with `team.json` can act as you: it is
  written readable by you only, and the page never receives it.
- Invites are one-time and expire after 7 days. The board that made one keeps the link until then in `team_links.json`: who can read that file can join in the person's place. Removing a member revokes the token at once, and closes its open stream within 15 seconds.
- The hub checks the token before it reads a request's body, closes a connection idle for 30 seconds, serves at most
  256 connections at once, and closes a stream that falls 1000 events behind (the board reconnects for the rest). It
  keeps the answer to each client id for 30 days.
- Teams on one server are apart on its disk and in every answer, but whoever has that machine can read them all. Only the owner of the
  server lists teams, opens them and closes one they are not on. An admin closes their own (see "Several teams on one server").
- The hub does not look for secrets in a team card: it is one file and does not have the boards' rules. A line or a suggestion can be withdrawn,
  an old version erased, the present one replaced and erased, and a card deleted. The text is then gone from the hub's disk, not from a backup or a board that read it.
- Only admins list invites, make links, change permissions, remove members and close their team. Whatever a member or the owner of the server changes, the hub looks again who asks at the moment it does it: a request begun before a removal does nothing after it. Only managers get other people's Insights rows, waits and work counts.

## Files

The shared folder has what a machine has once: the list of boards (`boards/`) and the update check's `published.json`. It is
`~/.claude/river-board`, or `~/.river-board` on a machine where Codex or Bob opened the first board and Claude Code had none. Your knowledge is always in `~/.river-board/knowledge`.

| File | What it is |
|---|---|
| `skills/board/SKILL.md` | The protocol Claude follows: the data model, how to write a card, how to read replies |
| `skills/board/topics.md` | Lessons on putting a problem to the person for a ruling, read by the session only when a card needs one |
| `skills/board/board.html` | The page: a generic renderer, served as it is |
| `skills/board/board_server.py` | The local server: serves the page, keeps the documents as files, sends live updates |
| `skills/board/river_hub.py` | The team hub: the teams of a server, their members, invites, notes and event logs (see Team) |
| `skills/board/board_team.py` | The board's side of a team: the link to the hub, the outbox, the cards notes become, the team cache, tracking and blocked by |
| `skills/board/board_steps.py` | The first steps with each agent, for the page's panel |
| `skills/board/board_update_now.py` | Update now: what the board can update, and the process that does it |
| `skills/board/board_join.py` | The installer's `--join`: the line for an invite, and the join after the install |
| `skills/board/board_shared.py` | The team's discussions: this board's copy, what the page reads and posts, the person's marks, and who is told on the phone (see Discussions) |
| `skills/board/board_team_overview.py` | The team's morning overview on this board: the person's yes, the task, the digest's first part and "Only for you" |
| `skills/board/board_team_overview_turn.py` | The two short turns behind it, of an agent that can only answer |
| `skills/board/board_ask.py` | Asking one's own agent on a discussion: the card behind it, what goes along, and what is left at the end |
| `skills/board/board_backlog.py` | The team backlog on this board: new cards, moving one to the person's board, and one of theirs to the backlog |
| `skills/board/board_links.py` | Work cards of a team card: the tie, and what the hub is told of how each stands |
| `skills/board/board_teams.py` | Several teams on one server, from a board: opening a team, the owner's list, the team's name, removing a member, closing the team, and the links that let somebody onto it |
| `skills/board/board_cards.py` | Card numbers: the next sub under a number, moving a card under another card, and moving a card to another session |
| `skills/board/board_private.py` | Private boards: which boards only the person sees, the tick their cards get with every write, and the questions before one is opened |
| `skills/board/board_areas.py` | Areas: the entries of `meta/areas`, the rule that keeps a card's area and owner in step, and moving a card to an area |
| `skills/board/board_waits.py` | Cards blocked by a card or an ask of this board, cards a session finished, opening them again, and who may set a card to done |
| `skills/board/board_notes.py` | The wait for an answer on the card a note was sent from, and the words of a tracking card: where each recipient stands, and how it ended |
| `skills/board/board_passed.py` | What an agent sees of a teammate's words before and after you passed them on |
| `skills/board/board_list.py`, `skills/board/board_uses.py` | The list of what the person kept, as a session is given it, and what became of each entry, with the search that runs unseen |
| `skills/board/board_skills.py` | A recipe as a skill of the agents: the copies in the folders of other programs, whose the board writes over, and whose it leaves alone |
| `skills/board/board_knowledge.py`, `skills/board/board_keep.py` | The person's knowledge: the files, the yes for the exact words, the rules a session is given, and saving an item, with the drawer (see Knowledge) |
| `skills/board/board_items.py` | The readable id of an ask: its number, its letter, and finding an ask by it |
| `skills/board/board.py` | The session's command line: reads, writes, the waiter, status, new cards, checks, snapshot, restore, the list of boards, join, and the board's sessions |
| `skills/board/board_meters.py` | The meters' feed: the status line passes its input to it, and it writes the numbers for the board's server |
| `skills/board/snapshot.py` | Writes the md files, and the snapshot of a claude.ai board when one is moved here |
| `skills/board/mirror.py`, `skills/board/mirror_page.html` | The phone page on claude.ai: what goes into the page's database and the plan of writes, and the page that shows it and takes replies |
| `skills/board/board_phone.py` | The phone page's read schedule, the import of its replies, and the Send now block |
| `skills/board/board_phone_helper.py` | The small Claude session that reads the phone page: `board.py phone-helper`, its hooks and its waiter |
| `skills/board/board_push.py` | The lines of the phone push (`board.py push-text`) |
| `skills/board/board_hooks.py`, `hooks/hooks.json`, `hooks/stop_failure.json` | The hooks: the Stop hook that sends each turn's full text to the board's server, the session start, and, in a file of its own that Claude Code before 2.1.78 leaves out, the note of why a turn failed; on Codex and Bob they also hand replies to the session |
| `skills/board/board_driver.py`, `skills/board/board_forms.py`, `skills/board/acp_client.py` | The board running the turns of Bob, Antigravity and Codex, the questions of a form that has several, and the client of the Agent Client Protocol it uses |
| `skills/board/app_server_client.py`, `skills/board/board_handover.py` | The client of Codex's app server, which the driver uses like the other one, and the replies handed over in the prompt, with no hook of the agent |
| `skills/board/board_trust.py` | What decides whether the person is asked, kept outside the project |
| `skills/board/board_home.py` | Whether a board's home session was always Codex's |
| `skills/board/board_allow.py` | The board's own Allow, while Antigravity or Codex works without asking |
| `skills/board/board_watch.py`, `skills/board/watch.html` | "Watch Bob": the conversation of an agent the board runs, kept in memory, and the window that shows it |
| `skills/board/board_files.py`, `skills/board/file.html`, `skills/board/file_text.html` | Open and Show in Finder: which files may be opened, and the pages that show one |
| `skills/board/board_explain.py` | Explain: the prompt, who explains, the `claude -p` call and the kept answers |
| `skills/board/board_closed.py` | A turn of an agent the board can run in which it can only answer, for Explain and the overview |
| `skills/board/board_overview_turn.py` | The written overview of a board whose home session the board runs |
| `skills/board/board_restart.py` | Which sessions run on an older Claude Code than the one installed, what is at work in them, and their restart |
| `skills/board/board_stops.py` | Why a session stopped: the file the hook leaves, and the server's reading of it |
| `skills/board/board_sign_in.py` | The day the agent's sign-in ends, for the page's reminder |
| `skills/board/board_login.py` | The button Sign in: the terminal window with the agent's sign-in command, and the wait for it |
| `skills/board/board_unable.py` | Quota used up, signed out, too old, gone: the same words and buttons for each agent the board runs |
| `skills/board/board_agent_asks.py` | The phone push of what an agent the board runs asks: which ask waits for it, and until when |
| `skills/board/board_results.py` | The phone push of a recurring card's result: which result waits for it, and until when |
| `skills/board/board_updates.py` | The daily check of the published version, and the changelog's reader for What's new |
| `skills/board/agent.py`, `skills/board/agent_claude.py`, `skills/board/agent_codex.py`, `skills/board/agent_bob.py`, `skills/board/agent_antigravity.py` | The agent adapters: everything that depends on Claude Code, Codex, Bob or Antigravity (see Agents) |
| `skills/board/board_git.py` | Keeps a board out of the project's git repository, and doctor's line about one that is in it |
| `skills/board/board_doctor.py`, `skills/board/board_init.py`, `skills/board/board_init_antigravity.py` | `board.py doctor` and the session record, and `board.py init` (see Agents) |
| `skills/board/board_start.py`, `skills/board/start.html` | The start page and its server (see Start page) |
| `skills/board/board_launcher.py` | The command `river-board` and the icon |
| `install.sh`, `skills/board/board_install.py`, `INSTALL.md` | The one line that installs, updates and uninstalls, and the page an agent follows to do it (see Install) |
| `codex/` | For Codex: the skill made from the Claude Code skill, its preface and maker, and the hooks example |
| `docs/agents/codex.md` | What river-board relies on about Codex, with sources |
| `bob/` | For IBM Bob: the plugin folder's template, the skill made from the Claude Code skill, its preface and maker |
| `docs/agents/bob.md` | What river-board relies on about IBM Bob, with sources |
| `antigravity/`, `docs/agents/antigravity.md` | The same two for Antigravity |
| `CHANGELOG.md` | What changed in each version, shown under What's new |
| `skills/board/board_door.py`, `door.html` | Who gets the board's page: the keys, and what the address shows without one |
| `skills/board/guard.js`, `skills/board/board_not_drawn.py` | A page on which nothing gets drawn: the sentence with a Reload button, and what the page says of itself in `.claude/board/not_drawn.jsonl` (error, version, sizes, no text of a card), the newest 20 |
| `skills/board/sw.js`, `offline.html`, `icon*` | For the installed app: the service worker, the page shown when the server is not running, the icons |
| `tests/test_board.py` | Tests for the server and `board.py`: `python3 -m unittest discover -s tests` |
| `tests/test_mirror.py` | Tests for the phone page and `board.py mirror` |
| `tests/test_phone_helper.py` | Tests for the small session that reads the phone page, with a fake `claude` |
| `tests/test_phone.py` | Tests for the read schedule, the import of replies, presence and the read wake |
| `tests/test_turns.py`, `tests/test_explain.py` | Tests for the full text of a turn and for Explain |
| `tests/test_updates.py` | Tests for the update check, What's new's changelog route and the changelog's headings |
| `tests/test_agent_claude.py`, `tests/fixtures/claude/` | The contract with Claude Code: recorded hook inputs, status line input and transcript |
| `tests/test_agent_codex.py`, `tests/fixtures/codex/` | The contract with Codex, from its documented hook inputs and rollout format, and the Codex hooks |
| `tests/test_agent_bob.py`, `tests/fixtures/bob/` | The contract with Bob, from recorded hook inputs, and Bob's init, doctor and skill |
| `tests/test_driver_0420.py`, `tests/test_driver_page_0420.py`, `tests/test_acp_client.py`, `tests/fake_bob.py` | Tests for the board running Bob: the turns, what the page shows and the protocol client, with a stand-in for `bob acp` |
| `tests/test_watch.py` | Tests for "Watch Bob": what the window shows, its limits, who gets it, and the window in Chrome |
| `tests/test_antigravity_0490.py`, `tests/test_antigravity_page_0490.py`, `tests/test_agent_antigravity.py`, `tests/fake_agy.py` | Tests for Antigravity: the turns the board runs, with a stand-in for `agy acp`, the page, and its hooks, init, skill and place in the installer |
| `tests/test_agy_noswitch_0501.py` | Tests for Antigravity without a switch of its own: what the old value does, notes from before the update, the tab before the first card, and where Google's warning stands |
| `tests/test_agy_alone_0491.py` | Tests for "Antigravity works without asking": what the board allows and what it still asks, what is written down, whose the switch is, and its place on the page |
| `tests/test_trust_0510.py` | Tests for what is kept outside the project: files of the board that an agent changed, a board that moved, and the first start after the update |
| `tests/test_codex_run_0510.py`, `tests/test_codex_page_0510.py`, `tests/fake_codex.py` | Tests for the board running Codex, with a stand-in for `codex app-server`: turns, requests, the folder question, works without asking, doctor's line on trust, and the page |
| `tests/test_restart_0610.py` | Tests for the restart of a session with a stand-in for `claude`, on the server and on the page, and for a waiter that starts in the middle of an update |
| `tests/test_doctor.py` | Tests for `doctor`, the hook sightings and `init` |
| `tests/test_sessions.py` | Tests for the session record, the waiter's first line, the check (exit code 5), the board found through the record, `sessions` and the move of a card to another session |
| `tests/test_wave2_0410.py` | Tests for the server a command starts (the newer of this code and the installed copy), the hooks finding the board through the session record, the Stop hook's waiter check, the board line at a resume or a compaction, and the "no hooks" mark |
| `tests/test_areas_0410.py`, `tests/test_ask_ids_0410.py`, `tests/test_chat_0410.py` | Tests for areas, for the ids of asks and the digest's Read, and for the order of the lists, a card's part of a message and the overview's box |
| `tests/test_waits_0430.py`, `tests/test_notes_0430.py`, `tests/test_page_0430.py` | Tests for cards that wait and finish, for notes on two boards and a hub, and for the page: the panel, the note an ask holds, and each area's place |
| `tests/test_explain_0440.py`, `tests/test_overview_0440.py`, `tests/test_bob_alone_0440.py`, `tests/test_defects_0440.py` | Tests for a board with Bob alone: Explain and the overview through Bob, what the page says there, and the small defects 0.44.0 fixes |
| `tests/test_first_steps.py`, `tests/test_update_now.py`, `tests/test_install_join.py` | Tests for First steps, for Update now and for `--join`, the last two on scratch machines |
| `tests/test_install_0460.py`, `tests/test_first_card_0460.py` | Tests for the one line on scratch machines, and for a new board's page: the first card |
| `tests/test_start_page.py`, `tests/test_launcher.py` | Tests for the start page on scratch machines with stand-ins for the agents, and for the command and the icon |
| `tests/test_aside_0480.py` | Tests for a question of Bob's that does not hold up the rest: withdrawn, set aside, gone on with, over a restart, and a card finished in one turn |
| `tests/test_alone_0470.py` | Tests for "Bob works without asking": the cards on which it asks all the same, the ask's words, and the list of what ran |
| `tests/test_team_tab_0560.py`, `tests/test_team_tab_link_0560.py`, `tests/test_one_box_0560.py`, `tests/test_words_0560.py` | Tests for the team's tab on the page, for the boards and the hub behind it, for the one text box of a card and that nothing on a card lies over anything, and for the words board and workspace |
| `tests/test_notes_clear_0550.py`, `tests/test_notes_page_0550.py`, `tests/test_notes_older_0550.py` | Tests for the wait on the card a note was sent from: two boards and a hub, the page, and boards of 0.45.0 and 0.54.0 |
| `tests/test_passed_on_0550.py` | Tests that no command, hook or prompt gives an agent a teammate's words before you passed them on |
| `tests/check.py` | The unit suite, then the scenario tests a change touches (`--run` runs named ones) |
| `tests/scenarios/` | Scenario tests: real Claude Code conversations on this checkout, on scratch boards (see its README) |
| `tests/test_hub.py`, `tests/test_team.py` | Tests for the hub alone, and for moves and notes between two boards and a hub on loopback |
| `tests/test_hub_teams.py`, `tests/test_teams_board.py`, `tests/fixtures/hub_0450/` | Tests for several teams on one server: that none sees another, the move of a 0.45.0 data folder, opening and closing teams, leaving one, and the page |
| `tests/test_discussions_link_0580.py`, `tests/test_discussions_page_0580.py`, `tests/disc_people.py` | Tests for the discussions: between boards and a hub, and on the page with a real mouse; and the people with a browser that the second one uses |
| `tests/test_team_change_0480.py` | Tests for what a change of team does to notes drafted for several people, to a card in the backlog and to the phone copy |
| `tests/test_teamoverview_hub_0650.py`, `tests/test_teamoverview_link_0650.py`, `tests/test_teamoverview_bob_0650.py`, `tests/test_teamoverview_page_0650.py` | Tests for the team's morning overview: on the team's server, between boards with a stand-in agent, by a fake Bob, and on the page |
| `tests/test_agent_guard.py` | Fails when a file other than the adapters names Claude Code, Codex, Bob or Antigravity |

## Limits

- The page cannot be previewed by Claude, so layout problems are reported by you.
- The page opens only on the machine that runs the session. From a phone or another device you use the optional
  phone page on claude.ai, or type to the session.
- The phone page refreshes only at the end of the home session's turns and at its own reads, not at those of the small session. Cards a joined session
  writes, and changes made in the cog, reach it at the home session's next turn or read. Replies reach the board only
  when the home session reads the page (or you paste Send now's block): with the session gone, they wait on the page.
- Typing to the session at the terminal pauses the phone reads it makes itself, not those of the small session; touching the
  board page pauses both.
- Desktop notifications from the page depend on the browser allowing them. The chime does not.
- Each board keeps one hub connection.
- Joining a board from another folder works only for the same user on the same machine. The list shows every board
  of this user, and nothing is joined without your yes.
- The meters stay per session: the header shows the home session's context window, not a joined session's.
