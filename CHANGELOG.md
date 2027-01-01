# Changelog

What changed in each version of river-board, newest first. The board shows this list under What's new.

A pull request adds its lines under `## Unreleased` at the top. Whoever merges it and bumps the version in
`.claude-plugin/plugin.json` renames that heading to `## <version> (<date>)`. A test fails when the version in
plugin.json has no heading here.

## 0.65.0 (2027-01-01)

- **One morning overview for the whole team.** Monday to Friday after 09:00 the agent of one person writes about eight lines from the cards the team shares: what the team works on, what moved and who waits for whom. It stands on top of Cards on the team's page and first on everybody's morning digest, with who wrote it and links to the cards.
- **Your agent writes it only when you allow it**, on Team > Settings: "My agent may write the team's overview". It is off at first. The overview goes to the team without asking you first, with your name on it. It uses one turn, only on days when your board writes, and at most 3 when it does not work at once. The page says so while it happens, with Stop, and Turn off holds at once.
- **The agent that writes it has no tools** and gets only what every member can see already. Private cards, chats and discussions are never in it.
- **"Only for you" in your morning digest**, if you want it: a line or two from your own cards. They stay on your board, and Copy leaves them out.
- **An admin sets the days and the time, and can turn it off for the team.** Anyone who is an admin, and the person whose agent wrote it, can remove an overview for everybody. The team's server needs 0.65.0 for all of this, and with an older one everything works as before.
- **Fixed: a file is not copied twice into the team's folder** when its copy took too long and ended just before you pressed Send again.

## 0.64.0 (2027-01-01)

- **Files on notes to colleagues and in discussions.** The paper clip is there too now, for up to 100 MB. When you send, River Board copies the file into a folder that your team shares through Box, OneDrive, Google Drive or a network drive. The note carries the file's name and its place in that folder, never a path of your computer, and River Board signs in nowhere.
- **An admin sets the folder** in the team's settings, or while they open a new team: the folder itself, and its link on the web for those who do not have it yet. Without one, the paper clip offers to ask the admin. An admin can change or remove it: nothing in it is moved or deleted, and the files sent before still open.
- **You show once where the folder lies on your computer.** River Board looks for it where Box, OneDrive and Google Drive show their folders, and asks before it takes it. Only your board keeps the path.
- **Open gives a file to your computer's own program for it**, at your press alone. That is for PDF, pictures, text, Markdown, CSV, Word, Excel and PowerPoint, when it is a plain document: one with macros, formulas in a CSV, or anything that it loads from another place is only shown, and the page says why. Any other file has "Show in Finder" or "Show in Explorer". Programs, scripts and shortcuts are not sent, which the page says as soon as you choose one, and have no button when they come.
- **A file that is not there says why**: not on your computer yet, deleted or moved, or the folder is away. A press asks the sender for it again.
- **Claude sees a colleague's file only with a tick of its own**, "And a copy of prices.pdf", under "With Blake's note". It gets a copy, and does not hear where the folder lies.
- Anyone who can open the shared folder can open every file in it, also one on a note to one person. The page says so before you send. The team's server needs this version. A colleague on an older version sees a line with the file's name.
- **Fixed: the installed app stayed empty after a reload**, also after the one an update makes by itself, until its window was closed and opened again. It happened once you had gone from one open card to another in that window.
- **A board that cannot be shown says so**, with a Reload button that opens it again at the start and keeps what you typed. What went wrong is noted in `.claude/board/not_drawn.jsonl`, without any text of your cards.

## 0.63.0 (2026-12-31)

- **A card on which nothing waits for you does not say "your move".** When you closed its last question by sending a note to a colleague, the card stayed under Needs you until your agent wrote to it again. Now it stands under Idle, or under Parked while it waits for the colleague's answer, on the page, on the phone, in the digest and for your team.
- **A card made from a discussion takes along what matters.** "Make a work card..." brings the discussion's summary, or its first message when there is none, the closing sentence, and all links that were posted. The form says so before you press, and the card marks them as your colleagues' words.
- **The card has a link to its discussion**: "From the discussion <title>, 23 messages, 2 new". A press opens it at the first new one.
- **"Claude may read the discussion"**, a checkbox in that form and in the card's Actions menu, off at first. While it is on, the agent that has the card, and no other, reads the discussion whenever it needs to, also messages that come later, and the card says so. One press ends it. Ticked in the form, your agent writes the card's Summary from the discussion. It never posts there.
- **Notify somebody in a discussion.** "Type @ to notify somebody" stands under the box, with a button "@" that opens the list of names. "@everyone" names all the others. Naming was there before, and nothing on the page said so.
- **A message that names you stands in your Inbox**: "Avery named you in <title>", with its first words, Open and Mark as done. It goes when you have seen the message.
- **A discussion says who takes part in it or follows it.** The team's server needs 0.63.0 for Follow, and an older one goes by who wrote and who was named. That you muted one, no colleague's board hears.
- **Plain words on the buttons.** "Take it off" is Remove, "Take it back" is Withdraw, "Take it over" is Use this version, "Put them together" is Merge, "Take it out of the backlog" is Move to the board, "Take it into use again" is Restore, "Got it" is Read, "Leave it" is Cancel, and "Mark done" is Mark as done. One word means one thing on the whole page, and the messages follow.
- **Copy the written overview**, on Insights and on the morning digest's card, to paste it where your team talks. It is plain text: the title with the date, then the lines as bullets, without the card labels in brackets. A line that is only for you does not go along, and the page says so under the button.
- **Fixed: an answer to all right after somebody joined** was refused with "not on the team any more" for up to a minute. The board reads the members again before it says so.
- **Fixed: one member on two boards.** With a copied project folder, the two boards told the team's server in turns how a linked card stands, without end. A board tells it now only what changed on itself.

## 0.62.0 (2026-12-31)

- **One conversation with a colleague stays on one card.** A second word, an answer to an answer and a draft of your agent come to the card that holds the conversation, on your board and on theirs. Before, each made a new card with "Re: " in its title. What you have not read stands under "New from <name>", with Read, Reply and Send to Claude.
- **Nobody asks you about a further word.** The tick "Send as a new note" is gone, and "I wait for an answer" or "Just so you know" stands on a first note alone.
- **The card says who wrote last**, and whether your colleague has read it: "You wrote last, 14:52. Blake has read it." They have read it when they press Read. Opening a card tells nobody anything.
- **A finished, archived or read card comes back when somebody writes**, and is finished again once you have read or answered it. A card in your backlog stays there and says "New from <name>".
- **Add to a card.** A note in the inbox on a matter that has a card already goes there with one press, "Add to W149", or to any other with "Add to another card...". What comes later goes there too. Undo brings it back.
- **With several people, a word goes to all of them**, unless you choose fewer. So does your answer in the inbox. A word that went to fewer says so, "Only to you", and your answer starts with those alone. Your words go to the names on the button and to nobody else: when one of them has left, they stay in the box and a line says who.
- **A card you make private says who saw the earlier messages.**
- **Less on a note.** "Make it a card" makes a plain card at once. "Under a card" and "On another board" are ticks beside it. "All replied." is gone where the card says who wrote last. "Took it", "Done", "Made it a card" and "Read." stand in the Chat only under Full.
- **"Mark as done" on every card, in the same place of the Actions menu.** On a card made from a colleague's note it said "Got it" or "Done, tell <name>...", on others "Mark this card done". While the colleague waits for your answer it says "Mark as done, tell <name>...".
- A colleague on an older version gets your further words as notes of their own, as before, and their answers come to your card. The team's server needs 0.55.0.
- **The dot for a newer Claude Code stands once.** It is on the session's tab, and in the header only on a board without tabs.
- **The restart panel says that a terminal window has a Claude Code of its own**: its notice about an update goes once that window's claude is closed and opened.

## 0.61.0 (2026-12-30)

- **Restart a session for a newer Claude Code.** A session that still runs on an older Claude Code than the one installed has a dot on its tab and in the header. Press it: the board says what is at work in the session, what goes on and what stops, and restarts it at your press. For a session in a terminal window, and for one that runs since before this version, it gives the line to type.
- **A colleague's note no longer wakes your session while you are at the board.** Your phone hears of it when you leave the page.
- **A session's listener that starts in the middle of an update tries again.** It no longer ends with an error when it finds files of two versions.
- **A History on each card.** Under the Summary, folded: what was decided and what was learned, one line each. It stays when your agent writes the Summary anew. When you choose an option of a question, the line comes by itself, with the question and the option and without the words you typed. Another choice, or one you take back, is a line too. Agents only add lines, and you can delete one. Your team sees the History as it sees the Summary. What was written while a card was private stays with you, also when you make the card public, and has a small lock. The team's server needs 0.61.0 for it, and gets the cards without it until then.
- **A new session knows the card it takes up.** `board.py read <card>` gives your agent the Summary, the History, the open questions, the last chat lines and the files of a card in one text. It says which words you wrote to a colleague, and which are a colleague's.
- **"Move to the team backlog..." also with an open question of your agent.** The form says which question closes with it, and one press does both. While an answer to it is typed and not sent, the button waits. Before, the entry was grey.
- **An invite link opened in a browser says what to do with it**: paste it on your board, under the plus button, "Join a team". Before, it said "no such address". The team's server needs 0.61.0 for this.
- **Close a colleague's note without a reply.** A note that waits for your answer has "Mark as done (without reply)" beside "Make it a card". The note leaves your inbox, no words go out, and your colleague waits no more: their card says "Blake marked it as done, without a reply". With several receivers it ends your part only.
- **"Reply to" on a note.** The button in the box, and the text field, say "Reply to" with the name while your words go to the one who wrote. For anybody else, and for your agent, the button says "Send to" as before.
- **The line of a wait tells a reply from a "done" without one.** Before, somebody who had marked the note as done counted as one who replied.
- **Fixed: "Write again" always asked for an answer.** While nobody had answered your note, a further word went out as one that waits, and the page did not say so. Now "I wait for an answer" and "Just so you know (FYI)" stand above the box there too. With the second, your card stops waiting for them.
- **Fixed: a "done" for your first note ended the wait for your second.** When you had written again and your colleague closes the first note without a reply, your card goes on waiting for the answer to the second. The chat says that the first is done.
- **Fixed: the divider of the split view jumped after a quick second drag.** Press it, let go, and drag it within half a second: the list went back to a third of the page. Now only a double-click without a drag does that.
- **Fixed: the divider followed the mouse with no button pressed.** In the browser inside VS Code the page did not hear that you let go, so each pass over the divider moved it. A move without a button ends the drag now. The same holds for a card you drag by its grip: a drag whose end was not heard moves nothing.

## 0.60.3 (2026-12-29)

- **A card stands where its label says.** When your agent has read your answer and works on it, the card says "running" and now stands under Running too, with its colour and in the number of that group, in both views and on every board. When the agent closes your answer, the card goes back or to where the agent puts it. A card that asks you something else stays under Needs you. The digest, the phone page and what your team sees go by the same rule. In the split view the row moves at once, also that of the card you have open. In the stacked view an open card stays in its place while the agent works on your answer, until you go to another one.
- **Your agent's draft for a colleague is the answer to their note.** On a card made from a note, a draft for the one who wrote it says "Your answer to <name>'s note", and "Send to" puts it at their note: their wait ends, and your card goes on. Tick "Send as a new note" for a note of its own, as before.
- **The number beside a group is that of the cards in it.** Needs you left out the cards you had answered. Its tooltip says how many those are.
- **Fixed: a finished card could stay under Needs you** after you had gone on to another card, when Done is folded and you had once begun an answer on it that could not be sent any more.
- **Fixed: a card stayed in its old group** when a search had brought another card into the split view.

## 0.60.2 (2026-12-29)

- **Public or Private for each board when you join a team.** The question lists your boards, and one press answers it. Nothing is shared before that, and nothing of a private board goes to the team. A card that is made or moved while you choose stays private, and its chat says why.
- **"Visibility: Public / Private"** in place of "Who sees the cards on this board". Public means that your own team sees the cards, and nobody else.
- **"Share new cards only" makes every card that is there private,** also one you made public before. So does a card you leave unticked under "Choose...".
- **Forward** stands beside Back in the installed app. The one that leads nowhere is grey.
- **The pencil shows at once**: with the first letter or a chosen option, also on the open card, until you send it or empty the box.
- **Installing River Board does not start Bob.** The installer and the board read Bob's version from its files. When Bob is too old or missing, the installer says so in a sentence, without a command.
- **On Windows the installation is three lines**: download the script, look at it, run it. The page gives these three for an update there too.

## 0.60.1 (2026-12-29)

- **A note "just so you know" is a card like the others.** It has the text box with "Send to", which starts with the one who wrote, and "Make it a card" beside Read. Choose your agent in the box, and one press makes the note a card and gives your words to the agent. The colleague's words go along only when you tick them. An answer to a note whose card is finished has the box too, for colleagues.
- **A note that waits for your answer has the same box.** The button "Answer" is now "Send to" with the name, and Enter sends.
- **Copy an invite link again, or remove it.** On Team > Settings each invite that nobody used has "Copy link", when your board made it, and "Remove...". A removed link stops at once, and whoever opens it reads that it was taken back. For a link that was made elsewhere, "New link" makes a new one with the same name and role, and the old one stops. The links that open a new team have the same, for the owner of the server. The team's server needs 0.60.1 for "Remove..." and "New link".
- **Fixed: two lines about the team's server stayed for good.** "Events of a newer version skipped" goes after the update, and the board gets what it had skipped. Beside "could not be applied" there are now "Try again" and "Dismiss".
- **Fixed: a colleague's answer to your words on a note "just so you know"** comes to the card you wrote from. Before, it got a card of its own when the colleague's card was finished.

## 0.60.0 (2026-12-29)

- **Private boards.** In a board's panel (the i on its tab), and in the form for a new board, you choose who sees its cards: the team, or only you. A private board has a lock on its tab, its name stays private too, and every card on it is private from its first moment, whoever makes it. When you move a card from it to a board of the team, or let the team see the board, the page asks first and names who will see what.
- **Names are links.** W20.45 and W110-D1 in a text open that card or that ask: in the chat, the summary, the asks, the log, the digest, discussions and knowledge. Archived and settled ones open too. `#W20.45` in the address opens the card.
- **Back and Forward.** These buttons of the browser lead through the places you were at on the board, each as you left it. The installed app has an arrow for Back beside the search.
- **Text you have not sent shows.** A closed card has a small pencil while one of its boxes holds text or files of yours, and a press on the card opens it there. Discussions, cards of the team backlog and the team's knowledge have it too.
- **Bold and code show in the text of cards and asks**, as in the Chat. A `**` in a path stays. The phone page shows them too, once your session has published it again.
- **The board's address alone shows nothing of the board any more.** Before, another user of the same computer who found the address had the whole board. Now your browser has a key: `board.py start` opens the board there, and from then on it opens by itself, also from a bookmark, in a second tab, in the installed app and after an update.
- **A new address when the old one is taken.** When another program took the board's address while the board was not running, the board opens at a new address with a new key. Make bookmarks and installed apps again then.
- **Fixed: the board could stand still** when a discussion or a backlog card ended in the moment the page asked for the list, for somebody who uses a colleague's item of knowledge. It gave no answer then until its server was started again. This was so since 0.59.0.
- **Fixed: a press on a discussion, a backlog card or an item of the team's knowledge** no longer waits while the board reads all cards of the team.
- **Fixed: a card no longer stands still when its wait ended while it asked you something.** After your last press it goes on by itself, and one whose date has passed falls due. It asks "Go on with this card?" first when you blocked it yourself, when the board runs the agent, or when the card it waited for is gone.
- **Fixed: a scroll in Session stays.** The page undid it when something new was drawn at that moment, or while older turns were read.
- **Fixed: an old reminder stays gone.** A card that left parking early does not come back as overdue.
- **Good to know when you update.** Keep the board open while you update, and the page goes on by itself: a browser that was closed says once what to do, and an app that Safari put in the Dock has to be added again. For another browser, and each time for a private window, `board.py start --link` prints an address that works once and for two minutes. If others use this computer too, run `board.py start --new-key` once: it ends the access of all browsers, and your sessions and agents go on.
- **Known limit of private boards.** An older River Board on the same folder keeps these cards private. But the team sees a new card that it makes on a private board, until 0.60.0 runs there again.

## 0.59.2 (2026-12-29)

- **The team backlog is simpler: Draft or Ready.** Anybody marks a card as ready. "Move to my board..." makes it a card of yours like any other, and it leaves the backlog for everybody. It lies there idle, unless you write first words for your agent or let it read the card's text. "Give it back", "It is done" and "taken by" are gone.
- **"Move to the team backlog..."** in the Actions menu gives a card of yours to the team. You see and change the title and the text before they go out.
- **Add a draft with one line** at the head of the team backlog: type a title and press Enter.
- **Cards you took from the backlog before** stay on your board, and are like any other. One that has no card on your board is in the team backlog again. Lines that somebody writes on a card after you moved it come to your card, as unread.
- **"On ice" is called "Your backlog".** "Move to my backlog", "Take it out of the backlog". `board.py backlog <card>` does what `board.py ice` does.
- **Simpler words.** "Cancel" and "Discard" in place of "Put away". "Save a knowledge item", "Save as knowledge..." and "New knowledge item" in place of "Keep it", "Keep this" and "New entry". "Stop using it" in place of "Old". "Team knowledge" and "Your knowledge" are the names of the two.
- **A private card stays private.** Only you take the lock off or tick a card public, on the page. What an agent, a command, a snapshot or the phone page writes does not. Before, an agent that wrote a private card anew as a whole made it visible to the team.
- **What you gave one team ends with it.** "Share anyway", a public tick, and lines such as "Blake's W12 is done" on your cards do not reach the next team.
- **Fixed: Open and the paper clip** no longer depend on a script of the page, which some browser extensions block. Where the browser still does not take the press, a line beside the button says so.
- **Fixed: an idea typed on the team's tab** went to your own drawer, out of sight. That drawer is on your own tabs only now.
- **Fixed: words typed while a discussion, a backlog card, a summary or an answer is being sent** stay in the form. Enter in the empty text of a new backlog card makes the card when it has a title.
- **Fixed: leaving a team is finished after a stop** of the server, and a followed card's change is not lost after a change to a team on another server.

## 0.59.1 (2026-12-28)

- **The Chat has a switch: Short, Full, Session.** Short shows what stands on the card, Full adds all that the agent said, as the tick "Full text" did. Your choice is kept. A new browser starts with Short. One you used before keeps Full, or Short if you had taken off the tick.
- **Session shows the conversation nearly as the terminal does**, live: your words, the agent's text and a line for each command or file, only the turns on this card. The newest is at the bottom, where the text box is then.
- **You keep your place.** Changing the position leaves the turn you read in view, and new text does not pull you down: "New below" takes you there.
- **Session stays on your computer.** It leaves out the output of commands, lines that look like a password or a key, and commands that could hold one. For IBM Bob and Antigravity it shows the turns the board ran since its start. Where there is nothing to show it is grey and says why.
- **Full keeps other cards apart.** In a turn on several cards the text on another card no longer runs into this one. It stands under "Rest of this message".
- **An admin removes somebody from the team** under Team > Settings: "Remove..." beside the name. It says first what goes and what stays.
- **An admin closes their team** there, with its name typed. The server keeps it for 30 days.
- **Your board says who removed you or closed the team.** What waited for the team ends with a line, and nothing of your colleagues' cards stays on it.
- **An invite link works as long as the admin who made it is one.** Links made before the server's update go on until they expire.
- **A card goes back to its wait.** One that waits for another card or a date is blocked or parked again after its last question, not idle, also when its session blocked it.
- **Fixed: a second window** no longer asks "Give it back?" for a moment after "I take it".
- **Your team's server needs 0.59.1 for**: closing a team, the name of the one who removed you, and invite links that end with their admin.

## 0.59.0 (2026-12-28)

- **Ask Claude on a discussion** (Ask Bob, Ask Codex). Your question goes to your own agent, with the summary and the newest lines of the chat, and the page says what goes along before you press. The answer is a draft that only you see. You can change it,
  and it reaches the others when you press "Post to the team".
- **An answer on your phone.** When you are away from the board, your phone tells you that your agent answered on a discussion, without a word of the answer.
- **Suggest a change** to the summary of a discussion that somebody else keeps. The owner sees what differs, and takes it over with one press or says "No, thanks", and you see which. The owner's board needs 0.59.0 too.
- **Work cards.** Make a card on your board out of a discussion, or link one you have. The discussion shows whose it is and how it stands. Of a private card the team sees only that.
- **The team's backlog** stands on the team's tab, under Discussions. Anybody adds a card and makes it ready, and a discussion can put one there too. "I take it" makes a work card on your board, and the team sees who has it, how it stands and when it is done.
- **Taking a card and giving it back.** The card's text goes to your agent only with the tick under it, and marked as a teammate's. "Give it back" makes the card ready for others again.
- **Ready cards in your morning digest.** It says how many cards of the backlog are ready.
- **Knowledge of the team.** "Share with the team..." on an entry you keep puts it into the group Knowledge on the team's tab, with a chat, suggestions and its older versions. A rule needs a yes from one more person first. Then it stands in everybody's inbox.
- **Your agents get a colleague's entry only when you press "Use it" on it**, after its whole text was on your screen, and in just those words. "Not for me" puts it aside. There is no switch for all.
- **A changed entry is offered anew**, with what changed marked. Until you say yes, your agents keep the words they have, and an open card says "An entry you used has changed". When the team no longer has an entry, or you leave the team, it asks whether you keep it.
- **Colleagues on an older board** see neither the backlog nor the team's knowledge. The page says so when you name one of them there.
- **Your recipes become skills of all your agents.** Tick "All my agents get it as a skill" on a recipe, and the board writes a copy where Claude Code, Codex, Bob and Antigravity look for skills, everywhere or in this project only. The form names the
  folders first.
- **The board touches only the skills it wrote.** A copy that somebody changed stays, and the entry offers "Put mine back" and "Take the change over". The copies go when you take the tick off, put the recipe on ice, delete it or uninstall River Board.
- **Old entries ask whether they are still true**, in the drawer and with a line in the morning digest, at most three at a time. You answer "Still true", "Change it" or "Old". The list that your agents are given shows the day of your last yes.
- **Keeping something is two short screens now**: a title and one sentence, then the rest. The board guesses the type and the tags at once, and your agent fills in what you leave, with its name beside it. You can save at any time, and Cancel keeps nothing.
- **What an agent proposes on its own** lies in the drawer with "Look at it" and "Delete".
- **Open a file from the card that names it.** Beside "Copy path" stands Open: text, Markdown, pictures and PDF show in a new tab, to read only. HTML and scripts show as text and do not run, and any other file has "Show in Finder".
- **Files on the Artifacts tab.** The files your agent names stand there too, the ten newest first.
- **Which files the board opens.** Those in the project's folder, and only when you press. For a file in the folder of another session it asks once, and the settings list the folders you said yes to. It leaves out names that look like they hold a secret,
  and a path in a teammate's words has "Copy path" alone.
- **More paths have buttons**: those of pictures, PDF and office files, and a path between backticks in your words and your agent's.
- **Sign in with a button.** When Antigravity, Codex or Bob is signed out, the ask on the card, the first steps and the start page have the button "Sign in", which opens a terminal window with the sign-in running. Antigravity and Codex go on by themselves
  once you are signed in. For Bob choose "Try again".
- **No login page by itself.** Signed out, Antigravity could open the browser whenever the board started it. The board now asks it first, and then asks you on the card.
- **Attach files.** A paper clip beside the box opens your system's choice of files, several at once. It is on a card's box, on the answer to an ask and on the form of a new card. Pasting and dropping work as before.
- **Buttons look like buttons.** Every plain button has a slight tint and a clearer line, on the board and on the start page. The button inside "Send to" has a stronger one, and a chosen option has a line twice as thick.
- **Windows, for IBM Bob.** The one line that installs River Board works there in Git Bash: it asks, updates and uninstalls. Before, it stopped with an error at its start. It was tried with a stand-in for Bob, not with Bob itself.
- **Fixed: a card you tick private leaves the team at once**, also while its last change is on the way or the board asks you about sharing. When a private card is deleted, or a card is moved
  away from under it, what was private stays private: it gets its own tick, and a line in its chat says so.
- **Fixed: a card ticked private and back at once** no longer vanishes from the team.
- **Fixed: a press is no longer lost** when something on the board changed while the mouse button was down.
- **Fixed: an ask that only holds a note closes when you send the note**, whatever answers your agent added to it.
- **Your team's server needs 0.59.0 for**: "No, thanks" to a suggestion, a private card that leaves the team at once, also after a restart of the server, hiding the titles of work cards of somebody who left, and the word that a colleague's older board
  does not show the backlog or the team's knowledge. The rest works with 0.55.0 or newer.

## 0.58.0 (2026-12-28)

- **Discussions.** The team's tab has a group for cards that belong to the whole team, on any topic. Everybody writes in the chat, whoever opened one keeps its summary and closes it with one sentence, and anybody opens it again. New discussion is in the
  menu of the plus button. Your team's server needs 0.55.0 or newer.
- Type "@" to name somebody, also somebody who has just joined. They see it on the team's tab, and on their phone when they are away: who named them, and no word of it. The board says when a name fits nobody, and when a person's board is too old to show
  it (this needs a 0.58.0 team server).
- New lines show on discussions you started, wrote in, were named in or follow. Mute stops that.
- What you write while the team's server is away goes out by itself later. Words you began on a discussion that somebody deletes stay in its place. When you leave the team, the page says what was not posted, and you can copy it.
- **Your agent sees nothing of a discussion.**
- **Every session is given the list of what you kept**: your decisions, recipes and findings, a line each, once, right after your rules, whatever agent it is. It opens what it needs. What you keep or change meanwhile comes with its next wake, and an entry
  that you put on ice or deleted is taken back. The drawer says how much of the list has room.
- The drawer shows for each entry how often agents opened it, whether it helped or was wrong, and when it was last used. Your own word, "Helped" or "Wrong", stands apart. When an agent says that an entry is wrong, the entry asks you: "Change it", "Old"
  or "It is right". No card gets an ask for it, and the question stays until you answer it.
- What an agent writes while you have an entry or a draft open shows as one line above it, with Show. Nothing moves under your finger any more.
- An emoji in a rule or an entry counts as two characters, as Claude Code counts it. So nothing is cut there.
- `board.py knowledge used <name> --helped` or `--wrong --why "..."` is the agent's word. `board.py knowledge compare` shows what a search by words would have offered in the last two weeks beside what agents opened. Nobody is shown the offers.
- A menu or a panel of a card stays under the page's header in a low window, and scrolls when it is higher than the room.

## 0.57.0 (2026-12-27)

- **Your own rules, for every agent.** A rule you keep is given to each session at its start, for Claude Code, Codex, Bob and Antigravity alike, for this workspace or everywhere, and again after its conversation
  was shortened. A file of the project wins where both speak. A rule holds only in exactly the words you said yes to.
- **Keep this** stands beside an answered decision, on a finished card and at a line of the chat. Your agent proposes a title, a sentence and tags, you change what you like, and nothing is kept without your yes.
- **A drawer "Knowledge"** at the bottom of the board holds your rules, decisions, recipes and findings, with older versions and the card each came from. They lie outside the project, in `~/.river-board/knowledge`, one file each, and
  serve all your workspaces. A text that looks like it holds a secret is refused. An old entry goes on ice, and one kept by mistake can be deleted for good.
- Sessions look things up with `board.py knowledge list`, `find` and `get`, and propose with `knowledge draft`.
- Bob has one more hook, PostCompact. The one line that installs River Board, or `board.py init --agent bob --yes`, adds it.
- **One button at the foot of a card: "Send to", with who gets the words in it.** The outer part sends. The framed, tinted part with the name opens the list, which lies over the page and moves nothing. It takes the
  place of "To" and the button beside it.
- **A note to anybody on the team starts there.** The list holds your agent, the people of this card, alone and together, the others of the team, Everyone, and Several people. "Send to..." in the Actions menu is
  gone, since the box does the same. A note you had begun there stands in the box.
- A draft your agent wrote and a note about a teammate's card have the same button in place of the row of names.
- The line that says what was sent stands above the card's box, no longer over its button.

## 0.56.0 (2026-12-27)

- **The team has a tab of its own**, "Team: <its name>", right after All. Every note from a colleague lands in its **Inbox**, and on no session's tab any more. The number on the tab says how many wait for you.
  Making a note a card, you choose the board it goes to.
- The **Board and Team switch is gone**. The team's page, with colleagues' cards, people, insights and settings, opens from the i on that tab. Its Messages are the inbox now. A link to `#team/messages` leads there.
- **Joining a team, or opening a new one, is in the menu of the plus button.** The question which cards the team may see, and "Not connected to the team server", show on the team's tab.
- **A card has one text box**, at its foot, and beside it stands who gets the words: Claude, or the colleagues this card has to do with. The button says it too: "Send to Claude", "Answer Alice". With a colleague chosen the
  box changes its colour. To hand a colleague's note or answer to Claude, tick "With Alice's note". Buttons no longer lie over each other in the split view.
- What you typed belongs to the one you wrote it for, also over a reload. When that exchange ends meanwhile, your words stay and wait until you choose who gets them.
- "Reply to all" is a choice of that box, and "Done, tell Alice..." is in the Actions menu. Claude's result is offered there by its name, and is no longer put in the box as your words.
- **What was called an area is a board now**: New board, Move to board... The whole page of a project is a workspace, a word that only the start page and the settings use. Commands and files keep their names, and `new-card --board` is
  a second name of `--area`.
- A note you wait for that went out from no card gets a small private card, "Ask Alice: ...", under Sent on the team's tab. An answer to a finished card links to that card.
- A colleague's card you follow is no longer among the blocked ones. It stands in the line "Following 3 cards", and comes up in the inbox when something changed on it.
- A Connect pressed within a second of the one before it reaches the session too.
- A restore on a private team could share a card once before you had answered the question what to share. Each card is now decided right before it goes out.

## 0.55.0 (2026-12-27)

- **The answer to a note comes back to the card you asked from.** No second card any more. The card shows "Waits on Alice: no answer yet", or "works on it since 12:40",
  beside its state, and goes on meanwhile. When nothing else is to do on it, it stands under Parked. For several people the line counts: "Alice replied, Cara not yet".
- An answer has **That is all** and **Write back**. At the line of a wait stand Write again and Stop waiting. After three days without a word the card asks: "No reply so far from Alice".
- A note to you has **Answer** and **Make it a card**. A note for information has only Read, and its sender hears nothing.
- **Your agent sees what a teammate wrote only when you send it on.** "Send to Claude" stands under the answer, on a card made from a note and beside a teammate's line in the chat. Before that Claude Code, Codex,
  Bob and Antigravity read "Alice answered. Not passed on to you." On a card you took over before this version, press "Send the note to Claude" once.
- The push to your phone for a teammate's note says who wrote and the card's number, "Alice wrote to you (W21)" or "Alice answered (W13)", and no word of the note or its title.
- A session cannot close or change a wait, or an answer you have not read. After three days without a word the phone page has the card under Needs you too.
- An agent that works without asking asks on a card with a teammate's text once you sent that text on, no longer before.
- A note that looks like it holds a secret is held, with "Send anyway". The board's own tokens never go out.
- The phone page says who gets your answer: "Send to Claude".
- The team's server is ready for cards that belong to the whole team. Nothing of it shows on the board yet.
- Teammates with an older board notice nothing, and notes work with a team's server that was not updated. Cards that follow a note sent before go on as they were.

## 0.54.0 (2026-12-27)

- **A new tab, Artifacts, on every card where something came up that you can open**: links to claude.ai artifacts, files and pictures, and other
  links, each once, the newest first, with the words around a bare address, who brought it and when. A press goes to the chat line, the ask or the Summary it came from.
- **"Updates and findings" is now called Summary.** The left and right arrow keys go from tab to tab.
- **The buttons say who gets your text**: "Send to Claude", "Send to Bob", and in a note to the team "Send to Avery", "Send to 2 people" or
  "Send to everyone". On a narrow card the note box has a line of its own, with the buttons under it.
- **A Connect at work shows a turning wheel.** From the press until the board answered, the button is off and says "Connecting". The line of a
  session being connected, and the box under its i, show the wheel and "This takes up to 20 seconds." until it listens, also when the page changes meanwhile. Not shown with reduced motion.
- A web address ends before "。", "，" and an invisible mark for the direction of the text. These were taken for a part of it.
- The "changed" mark is gone from the session chips and tabs. It showed at every normal Connect of a new session. "Before it" under the i stays.

## 0.53.1 (2026-12-27)

- **A session's name is free as soon as the session is gone.** Close its tab or end the session, and Connect proposes and takes the same name for a new
  one at once, which then has the cards. The new session is never ended for the tab you closed, and the old one cannot take the name back from it.
- A connected session listens under the name you gave it. One that tries another name, such as the home session's, is told the right command.
- An open session keeps its name, however long it is silent, until you close it or remove it from the board. Where the board cannot know whether
  a session still runs, the name stays taken for a while after it was heard, and the board says for how long.
- **An open session is always somewhere**: in its tab, in a line that says it connects, or under Find running sessions, also after you removed its tab.
  The tab of a session that stopped listening says so, and its i has Connect again.

## 0.53.0 (2026-12-27)

- **"Find running sessions" looks on the whole machine**, not only in the board's folder. Connect for a Claude Code session elsewhere joins its folder to
  this board, and the line says first which folders below come with it. Write any message in that session once, then it joins. Until then you can cancel.
- It also shows Codex, Bob and Antigravity in a terminal, with a line to copy that puts their folder on this board. Nothing is looked for before you press.
- The card of a note you sent offers Stop waiting only while somebody owes an answer. After that it has Mark this card done, like any card.

## 0.52.2 (2026-12-25)

- **A note you take keeps its words on its card.** Take it used to close the note and leave an empty card, with the note only in the transcript.
  The card now shows the note under Updates (who sent it and when, then its paragraphs), with a summary, the news "Taken from Alice's note." and a next
  step. What the card already said stays as it was.

## 0.52.1 (2026-12-25)

- The header shows how much of its week, or of its month, each agent has used. The 5 hours are in the panel.
- The panel of a tab has an x, and says "Remove area" and "Remove session" in place of Close.

## 0.52.0 (2026-12-25)

- **Calmer cards**: the title comes first, on one line, with the number at the right, then one row of chips, then the parent. A dot says that there is
  news, and one yellow pill counts your open questions ("your move · 2"). A card's session shows only when it does not listen.
- **Calmer tabs**: a name and a count. The i, which shows when you point at a tab, opens a panel with who runs it, its cards, Rename, Give and Close.
- The header names the agents while there is room, with a thin line between them. Less empty space on top, the same on Board and Team.

## 0.51.1 (2026-12-25)

- The short usage strip keeps the agent that is fullest. It showed one at 0 percent beside one at 95. The panel names Antigravity's groups in
  full ("Claude and GPT, 5 hours"), and an update renews the copied status line scripts at once, so the week keeps its reset and forecast.
- A slimmer header: each agent by two letters, a small phone for the phone page, a clock for the last change, the search beside the +. On a
  short row the chips become a number and a dot, with their words on hover, so four agents fit on half a screen.

## 0.51.0 (2026-12-24)

- **The board runs Codex.** What you write on a card of the session `codex` starts it, from Codex 0.180 on, and each turn uses up some of your plan's
  limits. Its requests and questions come to the card as asks, with "Allow once" and "Deny", and "Watch Codex" shows what it says and does. It keeps
  its own sandbox. What you wrote before this update starts nothing by itself: it goes along with your next note there.
- In a folder Codex does not know, the board asks you once, "May Codex work in this folder?", names the whole repository that Codex then trusts, and starts nothing before.
- By itself Codex lets a model answer its requests when it may write files. In a turn the board runs, they come to you, also when you told Codex in a terminal, or in its settings, never to ask.
- In a turn of the board Codex never has the network open, also when your Codex settings open it: it asks you for each request.
- What decides whether an agent asks you is now kept outside the project too, where no agent's sandbox can write: the "works without asking" switches, what you
  said no to, the folders you allowed, and your answers to requests set aside. After you move a board to another folder or machine these switches are off, and
  the page says so once. This update takes over what your board has. A board that comes with a clone brings no switch along.
- A no to a request holds more widely while an agent works without asking, for Codex and Antigravity: for the same command in another folder, and for each file of a change.
- "Codex works without asking (risky)" in the settings menu, off by default, as for Antigravity: the board allows each request once, and still asks on a card with a
  teammate's text and about what you said no to.
- River Board's hooks need no trust for these turns: the board hands over your words itself. The hooks are for the sessions you type in.
- A Codex session works as the session `codex` on a board, as Bob works as `bob`. Where the home session was always
  Codex's, it stays that. A note on a card of Claude Code's never starts Codex.
- When Codex's sandbox keeps `board.py` from the board, it says that, with the two ways you have. It said that the server did not start.
- `doctor` asks Codex whether you trust river-board's hooks. The first steps say what Codex really asks, and the page gives `codex resume <id>` for a Codex session.
- **A new session connects with one press.** A Claude Code session you start in the board's folder shows in a line above the cards, with
  Connect and "Not this one". After Connect it wakes, joins the board under the name you see in the box, and listens. You type nothing,
  and it spends nothing before that. `/board` works as before.
- "Find running sessions" in the + menu shows the sessions that run in this folder already and are not on the board. A session that does not
  know this version yet needs `/reload-plugins` typed in it once.
- A session on the board that has stopped listening is woken when something waits for it, also after you resumed it.
- Codex, Bob and Antigravity sessions show there too. Connect gives them their name on the board; they read what you write at their next turn, as before.
- To turn all of this off, clear "Offer new sessions to connect" in the settings menu.
- **A start page with all your boards.** Type `river-board` in a terminal: a page opens with each board of this machine, how many asks
  need you there, whether it runs and when it changed last. A press opens a board and wakes it when it sleeps. A board whose folder is
  gone can be taken off the list, which deletes no file.
- The start page also shows the agents on this machine: the version, whether you are signed in, and whether River Board is connected.
  Connect shows the lines first, and a second press writes them. On a press it lists the Claude Code sessions that run, by board or folder.
- A new board from the start page: name a folder in your home folder and a title.
- The installer makes the command `river-board`, and offers an icon once: an app on a Mac, an entry of the applications menu on Linux.
  With `--yes` it makes no icon, with `--icon` it does. `--uninstall` takes both away. If you have River Board already, run the install line
  again to get them.
- **The header shows the usage of all agents, and a click opens the panel**: each quota with its reset, a mark where an even pace would stand,
  and whether it lasts until then. The burn rate of your Claude sessions and their helpers by the hour. Each session's context window, tokens
  and share of today. It takes the place of the three meters and the Compact button. Compact is now a menu beside the home session in the panel.
- IBM Bob's coins of today and of the month are counted, for the turns the board runs. Type your coins a month with the small cog in Bob's
  row to see them as a quota.
- Antigravity's quota and the limits of Codex's plan come from their own commands, every 15 minutes while a page is open.
- When a quota will be used up at least 30 minutes before its reset, the log and the morning digest say so. "A quota that will not last until its
  reset" in the cog, under Phone, sends it to your phone too. It is off by default.
- **First steps.** A new board shows what to do first, for its agent, in place of the empty page: what to start and what to
  type, each with a Copy button. A step gets its tick by itself once the board noticed it, and the
  panel goes when all are done. The settings menu opens it again, and an agent you add to a board later brings its own.
- **Update now** in What's new. The board shows what the update does, and one press does it: it runs the installer again for the agents that
  use its copy, or Claude Code's own two commands, then restarts, and the page reloads. It waits while an agent the board runs is at work.
  An update that fails says why, and the version you had goes on. Where the board cannot do it, it shows the command once.
- **One line that installs and joins a team**: `... install.sh | sh -s -- --join <link>`. It asks once, with everything it will do. The
  invite on the Team page shows that line beside the link.
- `--agent` of the installer can be given more than once.
- **What Bob and Antigravity ask reaches your phone**, when the home session is one of Claude Code's: a permission, a question, or why the
  board stopped, and a card they finished when you ticked "Cards done". The home session wakes for it after 20 seconds, once for all that
  waits, and not while you are at the board's page. You can answer on the phone page. It costs a turn of the home session, and none where you switched
  Claude's phone push off.
- A turn's list of what ran without a question names the files Bob changed too, such as "changed auth/a.txt", as Antigravity's does.
- Quota used up, signed out, too old or gone: the same words and the same two buttons, "Try again" and "Leave it", for Bob and for Antigravity.
  A used-up quota is told as such, with what the agent says, and no longer as "could not finish" with a line of code. While an agent is
  too old or gone, the line under your reply says that the board looks again every 2 minutes.
- When a conversation of Bob or Antigravity is in use in another window, the card says since when and what to do there. The board goes on by itself.
- The i of a Bob tab and the connection check have the line that opens Bob's conversation again in a terminal, as for the other agents.
- The i of an Antigravity tab says why Explain and the written overview do not run through it: it has no mode without tools.
- The page names the agent it means, or fits all of them. A card the board runs with Bob or Antigravity says so, and no longer that a
  session listens. A due run waits for its agent by name. Compact shows only with Claude Code at home, and Claude Code's meters
  say whose they are beside another agent.
- The phone page's button on a card is "Write a note", since the note goes to whichever agent works on the card. The session publishes the
  page once more for it.
- Fixed: the log of the board's server (`.claude/board/server.log`) had the invite link of a team in it. It no longer writes it.

## 0.50.1 (2026-12-24)

- **The board runs Antigravity as it runs Bob, without a switch of its own.** "Let the board run Antigravity" is gone from the settings menu:
  what you write on a card of the session `antigravity` starts it, and each turn uses up some of your quota. Where that switch was off,
  what you wrote before this update starts nothing by itself. It goes along with your next note there.
- Where Antigravity's hooks are in the project, its session has a tab before its first card. You can close the tab.
- "Antigravity works without asking (risky)" is a line of its own beside Bob's, on a board with an Antigravity session. Its question now has
  Google's sentence about private accounts, with the link to turn that use off. The sentence is also in the i of the tab, in the connection check
  and above the installer's question, and nowhere else on the way to a first note.
- The installer connects Antigravity with the same yes as the other agents, also with `--yes`. To leave it out, name the agent you want
  with `--agent`.
- Antigravity's skill no longer tells it to warn you about company work.
- **What you send leaves its box at the press**, and stands below it as "You, sending" until the board has it. Before, the text stayed in the
  box until the board had answered and the page was drawn again, a quarter of a second to a second on a large board, so a second press or
  a corrected word could send it twice. It is so for the note under a card, also in the split view, for an answer to an ask, and for notes and replies to
  a teammate. When saving fails, the text is back in its box with the reason. A note or a reply for which the box has no room, since you typed on or another
  one failed too, stands above it as "You, not sent", with "Send again" and "Change". Sent again as it is, it cannot arrive twice.
- Words you type on an ask while your answer to it goes out are added to that answer. They do not take its place. Its options are locked until
  the answer is there. When the ask is asked again or changed, the old answer is not part of the new one.
- A note and its line in the chat are saved together, and the page draws once for them, not three times.
- After the board's server was replaced by a newer version, an open page hears from it again within about a second, not three.

## 0.50.0 (2026-12-24)

- River Board has a repository of its own: https://github.com/roy651/river-board. Nothing else is new in this version.
- You have it already: there is nothing to do. The line you installed it with, the update dot and Claude Code's update go on from
  there. Your boards, hooks and settings stay where they are, and in Claude Code it is still `river-board@cc-plugins`.
- To install it new: `curl -fsSL https://raw.githubusercontent.com/roy651/river-board/main/install.sh | sh`, or for Claude Code alone
  `claude plugin install river-board --marketplace roy651/river-board`.

## 0.49.1 (2026-12-24)

- **Antigravity works without asking (risky)**, a second switch under "Let the board run Antigravity", off by default. Antigravity then runs
  commands and changes files without a question: the board answers each of its requests with Allow, once, and lists the commands on the turn's
  line and in "Watch Antigravity". Its own questions still come to you, and so does everything on a card with a teammate's text, a request the board does not know
  whole, the rest of a turn in which you said no, and what you said no to before, until you allow it. Turned off, it ends at the next request. Only you can set it, on the page, and it goes off
  with the first switch. An ask of Antigravity's for a permission has the link "Let Antigravity work without asking".
- An answer you change from Allow to Deny while the board starts the turn that goes on with it no longer counts as Allow, for Bob and for
  Antigravity: the agent has to ask again.
- While the team server does not answer, the Team button shows a small red flag instead of the amber dot, and the Team page has a red-edged
  warning box on top of every tab: "Not connected to the team server since 14:05", and below it that the VPN is usually off and your notes wait.
- Where the board warns that Google may read what is written in Antigravity (the question at the switch, its i, the check, the installer),
  it now says how to turn that off (Enable Telemetry, in the app under Settings, Account, in a terminal under /config) and links Google's page on the setting.
- A card whose session the board runs (Bob, Antigravity) has a small speech-bubble button in its head, always: "Read Bob's conversation".
  It opens the window of "Watch Bob" at that card's last part, and a second press brings the same window forward. In the split view it is
  in the pane's line of tags, not in the list's rows. When the board's server has just started and holds nothing of the conversation yet,
  the window says that the earlier part comes with the next turn.
- Fixed on Windows: a file of the team that was in use for a moment ended the connection with "the hub did not answer ... Access is
  denied", and one such failed read could ask the sharing question again or lose notes that waited to go out. The board now tries
  again, and never takes a file it cannot read for a missing one.
- When a file of the board cannot be written or read, the Team page says so and names the file. It no longer says that the hub did not answer.
- A team event that failed on such a file is tried once more before it is put aside. When it cannot even be put aside, as on a full disk,
  it stays with the team server and comes again.

## 0.49.0 (2026-12-24)

- The board can run Google's Antigravity (`agy`, 1.6 or later) as it runs Bob, once you tick "Let the board run Antigravity" in the
  settings menu. On a private Google account Google may read what you write there and use it for training, so no company work.
- "Watch Bob" opens a window with Bob's conversation while he works: what you wrote, his words, each command with its output, what he
  asked and what you answered, and what the turn cost. It is in the i beside Bob's tab, and on a card beside "Bob is working on
  this". The window only shows. Nothing of it is written to a file or leaves your machine, and it is gone when the board's
  server ends. "Watch Antigravity" does the same for Antigravity.
- An answer stays on its card after "Mark read". Updates and findings has a part "Answers you have read" with the newest five, a line
  each: the time and what you had asked. A click opens one. The newest stands open when it is long, until the findings are written again.
- What is running, blocked and next and the findings stand under the heading "Where it stands".
- What you open or fold there stays so when the page reloads by itself.
- "Stop waiting" in the Actions menu of a card that waits for the answers to a note you sent: the card is done, and an answer that still
  comes brings it back to you. Until now you could not close such a card yourself.
- Fixed: half a character in a command of Bob's, such as a cut emoji, stopped the board from writing down what he ran.
- For the sessions: a report you asked for goes into the card's findings too, in short.
- In the split view the title has a line of its own: in the list under the number, the pills and the date, two lines at most; in the card at the right under its first line of number, state, session, area and date. A row's tooltip still gives the summary and what comes next.
- When the team server does not answer for a minute (usually the VPN is off), the Team button has a mark with the time since when, and the Team page says so on top: your notes wait and go out by themselves. A hub that is back within a minute is not told.

## 0.48.0 (2026-12-24)

- One server can hold several teams. Each has its own people, notes and cards, and none sees anything of another. A board is on
  one team at a time.
- On no team, the Team page has two ways: "Join with a link", and "Open a new team" with a link from the owner of the server.
  Whoever opens a team is its admin and invites the others.
- The owner of the server has a section "This server" on Team > Settings: the teams, with their size and last use but not
  their cards, a link that lets someone open a team, and Close, which asks for the team's name and keeps its files for 30 days.
- An admin can rename the team.
- Leaving a team says first what happens. Cards that follow a note or a teammate's card end with a line that says so. Before,
  they stayed blocked for ever. A card of yours that waited on a teammate's card comes to Needs you. Notes still on their way go
  out first, or their cards say that they were not sent.
- What belongs to one team does not go to the next: a draft or a reply for a person of the team you left, and cards you
  ticked public there, for which the page asks first.
- A draft for several people loses all its receivers when you leave their team, and says whom it was for. One that was written before you
  joined a team ticks nobody there. Your own words stay in the box. A note that never went out before you left leaves its ask open again.
  One that went to the server without an answer says "It may not have arrived", and its ask stays closed.
- Two notes on one ask with the same words go out one by one. Until now the first press counted for both.
- A page that was open during the update sends no note: "This page is older than the board. Reload it, then send again." Who was ticked on it
  has to be ticked again. What you typed stays.
- The board's token for its team is not copied to the phone, also when it stands in a card's text without a word like "token" before it.
- For whoever runs the server: the first start with this version moves the data folder and keeps a copy. Members and
  their boards need nothing. An older `river_hub.py` does not start on the moved folder. "Upgrading the hub" in the reference has a dry run
  and the way back.
- Fixed: a teammate's reply that came within the same moment as your note went out could leave its card blocked, or done, with the reply on it
  unread. The card comes to you now.
- Fixed: each time the connection to the team's server broke off, the board waited twice as long before it connected again, up to a
  minute, and what teammates sent came that much later. It is back after a second now. Nothing was lost in between.
- Fixed: a board that had joined a team asked the server about seven times a second for as long as the question how to share your cards was
  not answered.
- Fixed: a note to Bob written in the same millisecond in which the board's server started never began a turn.
- Codex was tried for the first time. Its sandbox blocks the board's address, so a Codex session cannot use the board unless you start it with
  `codex -c sandbox_workspace_write.network_access=true`, which opens the whole network to its commands. The README says how.
- Fixed: "Full text" of a Codex turn held only its last message with Codex 0.180.
- The hub serves 256 connections at once (64 before), and refuses an address that sends many unknown tokens.
- "Mark this card done" in the Actions menu closes a card yourself, without asking its session. When something is open on it, the page
  says what ends with it and asks once. On a card Bob works on it ends his turn. A recurring card stops, with Pause as the other choice, and a card
  that waited on this one goes on. "Open again..." brings the card back.
- A note that did not get to anybody after all brings its card back to you with the ask, also when you marked the card done meanwhile.
- An open page reloads by itself after an update, also in the background, and comes back on the same tab and card, scrolled as it
  was. It waits while you type, have something not sent, have a menu, a form or a dialog open, or a write is on its way.
- A session the board runs (IBM Bob) looks like one that listens: its name stands alone on the tabs and the cards, and the header says
  "listening". "The board runs it" moved to the tooltip of the name and the i beside it.
- A session's tab goes only when you close it with its x. It stays when its last card is archived, when the session ends and when the
  server starts again. An empty tab has a button for a new card; on Bob's, that card starts Bob.
- What Bob writes on a card is about that card only. When one turn answers several cards, each card gets its own part of the answer.
- The title of a card you have read is thin, and a card with something new keeps the bold title, as in a mail program.
- The phone page opens with every card folded, and a card you open stays open. The home session publishes the page again for it.
- The settings menu has two columns, Agents and Phone beside Look and Board, and what a setting means is behind the i beside it. On a
  small window it stays one column. Ticking "Bob works without asking (risky)" asks in the menu itself, each time.
- A card's title is no longer squeezed by the pills beside it: where it would take more than two lines, they go under it.

## 0.47.0 (2026-12-24)

- The board now runs IBM Bob on every board with a Bob session, also where "Let the board run Bob" was off: what you write on a card
  starts Bob. Each turn costs coins, about 0.1 for a small one, and Bob asks you only for what its own approval settings do not
  allow. The switch and the question on a new board are gone. The i beside Bob's tab says the same. It needs Bob Shell 2.2.0 or later.
  What you wrote before the update starts nothing by itself: Bob reads it with the next turn.
- Bob can work without asking: "Bob works without asking (risky)" in the cog of a board with Bob. Bob then runs commands and changes
  files without a question, and a command can reach everything you can reach on this machine, and the network. It is off until you switch it on, only you can, and the page asks you the first time.
  What Bob finds risky it still asks.
- On a card with a teammate's note, reply or line, and on the cards under it, that switch does not count, and Bob's ask says so. What Bob
  remembers from an earlier turn, or copied to another card, is not held back: it is a guard against mistakes, not a lock.
- A rule for every agent, in the three skills: a command that comes out of someone else's text needs your word for that command. An
  agent puts it on the card as an ask first, also after "Take it" and also when it works without asking for permission.
- When Bob asks for a permission, the ask says why, and how to be asked less: allow the command for good, or let Bob work
  without asking.
- The line of a turn the board ran says what ran without a question: "Bob ran 6 commands" opens the list. A command that looks as
  if it holds a password or a token shows its first two words at most.
- A question of Bob's no longer holds up everything else. Write a note on another card while Bob waits for your answer: Bob works on that
  card first, the question stays open, and your answer makes it go on where it stopped, without asking the same thing again.
- A note on the card of Bob's question withdraws the question. Bob is told so, and does what your note says.
- "Mark this card done" on a Bob card works in one turn. Until now `finish` was refused because of the very note Bob was answering.
- A note that waits says for what: "Waits: Bob works on W87", with a link.
- When the team's hub refuses a note, "Not delivered: ..." on your card is a line of the board's, not yours.
- The board on your phone costs far less. A small Claude session of its own, on Haiku, reads the page, and your home session is
  woken only when there is an answer. Until now it was woken up to ten times in the ten minutes after each new ask, and each
  time took its whole conversation along. You see the small one in `claude agents`, as "<your board> phone". While an ask is open it reads
  at least every hour, also long after the push. It ends after 60 reads, 12 hours, or half an hour without an ask, until the next ask.
- It cannot write to the page. A reply is on your board at once, and the phone says "Received" after the home session's next turn.
- When it cannot run, the home session reads the page as before, less often, and not while you type in its terminal.
- The tooltip of the "published" chip says who read the page last and when, or why not. `board.py doctor` has a line for it.
- When you stop it in `claude agents`, no other is started for 6 hours. At most 3 are started in an hour and 12 in a day.
- A phone page that is shared, so that no reply on it is read, says so: on the chip, in `board.py doctor`, in the log, and your home
  session tells you once.
- A line that seems to hold a key, a token or a password is not copied to the phone. The page says so in its place.
- The check for secrets, also before a card is shared with a team, now finds "password: ..." and "password is ..." from 8 characters,
  and no longer takes a cache_key or an idempotency_key for one.
- A card that asks you something is under You and says "your move", also while its session goes on with it, or while it is
  blocked, idle or parked. A small second pill says what it does meanwhile: "running", "blocked by W81" or "parked". It is the
  same in the split view, the tabs, a search and on the phone. The card goes back to its place after your answer, once you click
  outside it. A card you type in or have the focus in stays where it is until you leave it, or until the page was not
  touched for a minute. None with words you did not send goes into a folded group. Before, such a card stood under Run with only the small "1 needs you". The phone page is published again at the
  next copy.
- A new ask on a card that runs, is blocked, idle or parked is pushed to your phone too. Before, only one on a card in state `you` was.
- `board.py status` and the snapshot say "running (the person's move)" for such a card.
- Fixed: `board.py doctor` named the version river-board had when it was installed, although a marketplace that is a folder on
  your machine is loaded as it is now. It names the version in that folder.
- An ice box for what has no date. "Put on ice" in the Actions menu of an idle or a parked card takes it off the board, into a drawer at
  the bottom, "On ice 7". "Take off ice" brings it back as idle, with all its text. A card on ice wakes no session, is pushed to no
  phone, counts nowhere and is not shared with your team. The search finds it with "Include archived".
- Write an idea in that drawer and press Enter: a card lies on ice, and no session hears of it.
- Once a month the morning digest names the three cards longest on ice, with links, and asks "Keep or drop?".
- Every note a session drafted can go out from its ask, also from a question or a decision, and to several teammates at once: tick who
  gets it, or Everyone. One card follows the answers of all. Until now the box came only when the session had named one teammate.
- An ask with several notes has a box for each. Until now only the first could go out.
- Sending a note keeps your answer: an ask with options stays open for your choice, and so does one with an answer you have begun.
  Until now it closed, and the option you had picked was lost.
- When a session changes a draft you have worked on, the page says so, and nothing goes out that you did not see.
- A note to several goes to the others when one of them has left the team, and the ask says who did not get it. When nobody is
  left, the ask is open again.
- A draft for somebody who is not on your team says so, with a Copy button.
- `board.py check` tells a session when a drafted note names no receiver, and when a text to send stands in a code block.

## 0.46.0 (2026-12-23)

- One line installs River Board for IBM Bob, Codex and Claude Code, and the same line updates it:
  `curl -fsSL https://raw.githubusercontent.com/roy651/river-board/main/install.sh | sh`. It says what it will write and asks once.
  Then the board of the folder you are in opens in your browser. Options to look first, to answer for one agent and to take it out
  again are in the reference, under Install.
- Or tell Bob: "Install River Board: read https://raw.githubusercontent.com/roy651/river-board/main/INSTALL.md and
  follow it." Bob shows you what would be written and waits for your yes.
- A new board of an IBM Bob it can run asks once, at the top: "Let the board run Bob?" Not now ends the question, and the settings menu
  keeps the switch. A board you have already asks once too, when you never set the switch.
- A new board of such a Bob has the form for the first card open, and says what to write.
- The form for a new card says which box is still empty. Until now Send did nothing then, without a word.
- Hooks of Bob or Codex that run another copy of River Board, such as a clone, move to the new one only after the installer has named
  that copy. Your clone stays. If you keep updating by hand, nothing changes for you.
- A board stays out of your git repository. Until now `git add -A` took the cards and `server.json`, which holds the token to write to
  the board. Boards that git tracks nothing of are hidden from it at their next start. When yours is in git already, nothing changes,
  and `board.py doctor` says how to take it out.
- An update or an uninstall while the board runs Bob says so and offers to wait.
- Fixed: the hooks of Bob and Codex did not run from a folder with letters such as é, or a `$`, in its path. The installer or
  `board.py init --agent <agent> --yes` writes them anew.
- Codex's hooks file is replaced whole, so a power cut cannot leave half of it.
- Fixed: a card you ticked public could stay hidden from your team until the next connection, when the team's default was
  switched at the same moment.
- The update dot gives that one line on a board installed with it.

## 0.45.0 (2026-12-23)

- The page says why a session stopped. When a turn of Claude Code ends with an error of its service, the session's chip and tab
  say "stopped at 07:09", and a line under the tabs says why and what to do: "its sign-in has run out. Type /login in its
  terminal". A usage limit shows when it resets. It goes away when the session is heard again, and the line has a Hide. Sessions
  that are running at the update need /reload-plugins for it. It needs Claude Code 2.1.78 or later.
- From three days before your Claude sign-in ends, the page says when. The board reads that one line of `claude auth status`
  once a day, and nothing else of it.
- One choice wherever a note to a teammate goes out: "I wait for an answer", with a card that follows the note until they answer
  or mark it done, or "Just so you know (FYI)", where nothing waits. It replaces the boxes FYI and "Keep a tracking card". A
  session's draft starts with its own choice, and you can change it before you press. The line after sending says which it was.
- An answer to your FYI note comes to the card you sent it from. Before, it made a card of its own, or was dropped when the
  teammate's board was older than 0.43.0.
- A tracking card is in the same area as the card its note was sent from.
- When a teammate replies twice before you look, the card shows both replies, oldest first. Before, the second took the place of
  the first. Got it reads only what the page showed: a reply that comes just before your press stays.
- Tell my phone when a run has something for me: a tick in a recurring card's schedule form. Each result is one push, "W63.6
  result: <title>", also of the morning digest. It needs a Claude session that listens; without one it waits for up to 12 hours.
- A session can no longer give a card a state the board does not know. It is told which one to use. A card that has one shows as
  "unknown state".
- Fixed: a note to Claude could be made twice by a double press, or by Enter and a click. Every Send on the page is off until the
  board has answered, and the same press makes one note, one answer or one card, also when an answer was lost and you press again.
  Without an answer for 20 seconds the button comes back, with your text and a line that says so.
- Fixed: words typed into an ask's box while its answer was on the way were lost.
- Fixed: while a card's title was renamed, its date stood over the card's right edge.
- Fixed: the morning digest said "updated 12-22 17:42" for a card without news. It says what changed.
- Fixed: a card made under another one pushed as "result" when it was done. Only a run's card is a result.
- Fixed: `board.py snapshot` wrote "Claude" for every agent, and "You" for a teammate.
- Fixed: `board.py check` cut the words it quotes at the first dot of a version number.

## 0.44.1 (2026-12-23)

- Work you ask for in the chat reaches the board. When you write in the chat and the session acts on it, it puts the
  gist on the card it belongs to (the card you name, else the one that matches, else it asks or opens one) and
  refreshes that card, as it does for a reply on the board.
- On Claude Code, a turn that answered your message and wrote nothing on the board is reminded once by the Stop hook
  to do so. A turn a waiter or another task started is not.

## 0.44.0 (2026-12-23)

- Explain works without Claude Code: IBM Bob explains (Bob Shell 2.2.0 or later). It runs one turn in a conversation of its
  own, in a mode with no tools, so a text from a teammate cannot make it do anything. It costs coins, about 0.02, which the
  dialog says, and counts in the 20 turns an hour. With both installed, "Explain with" in the settings menu chooses. When the
  chosen one is not installed any more, the dialog says so and offers the other: none takes its place by itself.
- "Write overview", and the overview in the morning digest, work on a board whose home session is a Bob the board runs. Your
  press or your tick starts one turn without tools, outside your own conversation. What went wrong stands at the button, and
  no turn is run again by itself. A session cannot ask for an overview, only you can.
- The settings that cost money are yours alone: a session cannot change "Let the board run Bob", "Explain with" or "Overview in
  the morning digest", and a restored snapshot keeps the values your board has.
- A board that runs from a git clone (Codex, Bob) shows the update dot too, with the two commands that update it. Nothing is
  pulled by itself.
- The page names the agent you work with everywhere: the new card's form, the empty board, the session chip, the messages
  when the server is down. What only Claude Code has, the phone page, its pushes and the meters, is not offered on others.
- `board.py doctor` and the switch "Let the board run Bob" say where you set what Bob does without asking.
- Fixed: after your answer a card dropped to the end of Needs you. It keeps its place until its session takes it up, and
  the group's number counts the cards that still need you.
- Fixed: the pill stayed at "sent to Claude" when the session read a reply within its second. Sessions now stamp the time of
  the reply they read, so a reply you change within the same second is still read.
- Fixed: a new card disappeared in the folded Idle group. The group opens for it, and when it is the only one with cards.
- Fixed: the lock could wrap alone onto a line under a title.
- The list's row of a blocked card says on whom or what it waits. The phone page goes along to Sent when your reply empties
  Needs you. The New work stream form keeps its text, its area and
  its Private tick over a reload. Insights says when no card finished yet.

## 0.43.0 (2026-12-22)

- You finish the cards. When its work is done, a session puts the result on the card with one button, Read, and your press
  makes it done. Such cards wait as "finished, unread", below the cards that ask something, and open on what there is to
  read, with the button under it. The morning digest does too. "Open again..." in the Actions
  menu brings a done or archived card back, with a note to its session when you type one.
- A card that waits says on what: "blocked by W20.10", a link, and that card says "W20.11 waits on this". A card a session
  blocked by another card, or by a question to you, goes on by itself when that is finished or answered. A card of a Bob the
  board runs asks you first: only your own words or press start one of its turns.
- Fixed: the full text of a turn of Bob the board ran was often lost when Bob worked in a folder of its own.
- `board.py check` names an idle card that waits on something, and a running card that only waits.
- A draft for a teammate has a box to edit it and two buttons, "Send through the board" and "I send it myself". Nothing goes
  out without your press. The button that answers the session is named for it, "Answer Claude".
- The card that follows a note you sent shows where each person stands, and how it ended.
- An FYI note can be answered. A note shows the area it came from. "Take it" opens the card in the area you choose.
- Finishing a teammate's note asks what to tell them. Until now the last answer on the card went along, also one that
  was meant for you.
- Fixed: a reply to a teammate could go out again at each press, since the box kept its text and its button after the first.
- Each area comes back to the card, the tab and the scroll you left, also after a reload. Two windows do not disturb each
  other. A text you typed and did not send survives a reload.
- Send to, Move under and Move to area open in a small panel that closes on a click outside or Escape. A note you began
  stays in it.
- Beside "Let the board run Bob": Bob asks you only for what its own approval settings do not allow already.
- The README has steps for Codex and for IBM Bob, for a machine without Claude Code.
- After you update river-board, run `board.py init --agent bob --yes` once more, so that Bob has the new skill.

## 0.42.0 (2026-12-22)

- The board runs IBM Bob. What you write on a card of a Bob session starts a turn of Bob at once, and Bob's answer
  comes to the card, with what the turn cost. Bob's permission requests and questions show on the card as asks, and
  your answer goes back to Bob. Switch it on in the cog, "Let the board run Bob", or with the button under a reply. It
  is off by default, since each turn costs coins, and it stops at 20 turns an hour and asks. It needs Bob Shell 2.2.0
  or later.
- Bob is allowed something only when you press that button on that ask and say nothing else. No session can answer it, Bob
  included, and teammates do not see it.
- On a card of a Bob or Codex session the page says Bob or Codex where it said Claude.
- When Bob is signed out, busy in another window, too old, or stops, the card says so, with what to do.
- After you update river-board, run `board.py init --agent bob --yes` once more, so that Bob has the new skill.

## 0.41.1 (2026-12-22)

- A session whose waiter ended while it kept working, after a server restart or `/reload-plugins`, is told at the end
  of its turn to start it again, so replies on its cards do not wait unread.
- A session resumed or compacted is told which board and session it is on, and the command that starts its waiter.
- Turns of a session started in a folder without the board, such as a sibling worktree, reach the board its waiter
  listens on. A session whose hooks do not run is marked "no hooks" on the page and in `board.py sessions`.
- A board server brought back by a waiter that outlived an update runs the installed version, not the waiter's.

## 0.41.0 (2026-12-22)

- Tabs are areas. Every tab is an area with one session behind it: a session's own area, or one you add with + (New
  area). Move a card with Actions, "Move to area...", or by dropping it on a tab. When another session runs that area,
  the page says that it wakes, and a drop has Undo. The setting Tabs is gone.
- Every ask has a readable id, such as W20.10-D23: D for a decision, A for an action, Q for a question. It stands
  before the ask's title, a click copies it, and the search box and the page's address open it. Claude names asks by it.
- Newest first everywhere on a card: New since you last read, the Chat (its reply box is above it now), sent and settled
  items. A line that comes in moves neither the box you type in nor the text you read.
- The Chat's Full text shows each card only its own part of a message that covers several cards, with "Rest of this
  message" folded under it.
- The morning digest waits for you with one button, Read. A new digest finishes one you did not read. Its copy on the
  phone page leaves out what it says of the team.
- The written overview keeps one text for the last 24 hours and one for the last 7 days, says how many cards changed
  since, and can be asked for while no session listens. The Team page keeps the board's width.
- A search keeps the board's title in view: the count and "Include archived" are in a row under the box.

## 0.40.1 (2026-12-22)

- Fixed: an IBM Bob session on the board stopped the page's updates and every session's waiter. No session could
  listen until the board's server was restarted without the Bob session.

## 0.40.0 (2026-12-22)

- Insights has Write overview: your session reads the cards that changed today or in the last 7 days, yours and your
  teammates', and writes 5 to 10 lines on what the team works on, what moved, what is stuck and who waits. The card
  names in it are links. A setting in the cog adds it to the morning digest (off by default).
- A card shows the work on it: commits, lines, reviews and the last test run, in one line that opens the list.
- Two permissions on the team hub in place of one role. An admin keeps the settings, a manager sees the numbers per
  person. The admins you have today get both. Admins change them on Team > Settings, or with `river_hub.py role`.
  Everyone still sees the team's totals and their own row in Insights. Other people's rows and the work on teammates'
  cards are for managers.
- `--role admin` on an invite no longer includes the per-person numbers. Use `--role manager,admin` for both.
- The search box in the header no longer flickers while it has the focus.
- The line above a sub-card's title says "Parent: W57 <title>".
- Update your board before the hub and run `board.py work backfill` once. The reference has the order and how to roll
  the hub back.

## 0.39.0 (2026-12-21)

- The board groups its cards by state: Incoming, Needs you, Running, Blocked, Idle, Parked and Done. Each group has a
  band at its left that names the state, counts its cards and folds or opens the group on a click. Idle and Parked
  start folded, and what you fold is kept per viewer. The split view's list uses the same groups.
- Sub-cards no longer sit beside their parent. A sub-card sits in its own state's group with a line above its title,
  "under W57 <title>", and its parent shows a line of the children still in play. Each name in those lines opens that
  card, also when another tab or a folded group hides it.
- Drag order works within a group. On the dots, Arrow Left moves a card out one level and it keeps its place.
- The search box moved into the header ("Search (press /)"). It widens while you use it, and on a narrow window it
  folds to a magnifier. Matches show in their state's groups, and each match is a link that opens the card at that
  place. With more than one place, the previous and next buttons step through them.
- The cog's "Group sessions in tabs" is now "Tabs": None, By session or By area. By area gives a tab per area and one
  for No area. Drop a card on a tab to set its area. The plus button offers New card and New area.
- Remind me, the recurring card's controls, Send to..., Move under..., Move to session..., Blocked by..., Unblock,
  Deadline..., Area... and Move to archive are in an Actions menu beside Send. Deadline... and Area... open a small
  form, where they used to be fields on the card.
- Drag the corner of a text box to size it. The size is kept while the page is open.

## 0.38.1 (2026-12-21)

- An IBM Bob session works as the session `bob`. With no `--session` or `--owner`, `new-card` writes `owner: "bob"` (a
  result card made with `--parent` keeps its parent's owner), and `status`, `check` and `push-text` default to `bob`.
  A joined folder keeps its joined name, and `RIVER_BOARD_SESSION` names another session. Bob's session-start hook,
  and its prompt hook when it hands something over, say "You work on this board as the session bob." A board Bob
  opens names its home session `bob`, so there Bob is the home session. A Claude Code or Codex session started from
  inside a Bob command still inherits `BOB_SESSION=1` and acts as `bob` until you set `RIVER_BOARD_SESSION` or pass
  `--session`.
- `doctor --agent <name>` counts only that agent's hooks in its session-start and end-of-turn lines. With none seen it
  says "no IBM Bob hook seen yet", and when the folder is not trusted the fix names folder trust first. Doctor with no
  `--agent`, and the page's check, count any agent's hooks as before.
- The Bob skill no longer says each session runs its own waiter.

## 0.38.0 (2026-12-21)

- The board records which conversation is behind each session name. Hover a session chip or tab for it, or click the
  i beside it for the conversation and the command that resumes it. A "two names" or "changed" mark shows when one
  conversation listens under two names, or the conversation behind a name changed while the previous one was active.
- A command run from a folder whose board is not the conversation's own now stops with exit code 5 and prints the
  command for each board, in place of listening or writing on the wrong board. From a folder with no board, it uses
  the one board on which the conversation's waiter listened, and says so.
- The waiter's first line says which board and name it listens on. `board.py sessions` and the Sessions table in
  Connection check list each session, the home session first, with its resume command.
- "Move to session..." on any card gives the card to another session and wakes that session for it.
- `/river-board:board` now loads the board skill itself, from the plugin version that is enabled. Before, a command
  file of the same name took its place, and Claude looked for the skill on disk, where older versions are kept too.

## 0.37.0 (2026-12-21)

- The Team page has five tabs: Cards, Messages, People, Insights and Settings, each with its own address
  (`#team/cards` and so on). Cards is one table of every teammate's shared card and your own, with filters by person,
  state, area, text and Tracked by me, a sort on every column and grouping by person, state or area. A row opens the
  card read-only in a side panel with Send to, Track and "My card waits on this...". It replaces the member view and
  its Open buttons. Messages lists your notes, answers and tracking cards with their status. People counts each
  person's cards by state.
- Insights: the team's numbers per week over the last 8 weeks (cards opened, moved and done, days to done, stale
  cards, open asks, waits between people, deadlines, areas and the decision log), computed by the hub. An admin sees
  every person, a member the team totals and their own row. Cards that existed before this version never count as
  opened. Archived cards keep counting in the weeks they were worked on.
- Cards can carry a deadline and an area, shared with the team. A deadline shows as "due <date>", red once past. The
  admin keeps the team's list of areas in Settings. `board.py check` names a deadline that is not a date and an area
  over 40 characters, and such a value is not shared. A hub before this version gets cards without them.
- The morning digest has a Team part on a team: your cards with a deadline overdue or within 3 days, then teammates'
  cards that changed since the last digest. Its card shows 3 entries per part when the Team part is there, 4
  otherwise.
- Offline teammates' cards now show, with an "offline, as of <last seen>" marker, also after the hub restarts and
  before their board reconnects.
- IBM Bob support: `board.py init --agent bob` installs a Bob plugin folder, and replies reach a Bob session on its
  next prompt. Bob runs the hooks only in trusted folders, and `board.py doctor` says whether this one is. Two Bob
  sessions in different folders of one board keep their own session ids. `init --undo --agent <agent>` now undoes
  only that agent.
- The search box's placeholder reads "Search the board (press / to jump here)".
- The Area and Deadline boxes keep what you type while the page redraws. The counts on the Cards tab show the number
  of cards they list, with "+N not listed" when the overview has more. The hub takes at most 60 tracks per member per
  hour, and never limits stopping a track. A note or reply the hub asks to send later stays in the outbox for the
  next try instead of being dropped. A failed read of the insights keeps the last copy and leaves the link's state
  alone.
- The hub must be redeployed: copy the new river_hub.py over the installed one and restart the hub. Its data stays.
  Until then boards share cards without deadline and area, the areas editor says the hub is too old, and Insights
  stay empty.

## 0.36.0 (2026-12-21)

- The Team page answers at once. Your board's server keeps a copy of the roster, today's overview and every
  teammate's shared card in `.claude/board/data/team_cache.json`, fed by the hub's events, and the page reads that
  copy. It refreshes every 15 s while the Team tab is open, else every 60 s. With the hub out of reach the page shows
  the copy "as of <time>", and a real error (removed from the team, a refusal) shows over it.
- Blocked is a defined state. A blocked card says who or what it waits on (the server refuses one without it), may
  name the card it waits on, and may carry a date on which its session gets a nudge. `board.py check` names a blocked
  card with an open ask, and one with no change for 7 days. When the card it waits on is done, the card comes back to
  Needs you with Unblock and Keep waiting.
- Track on a teammate's card follows it with a filter: any change, state changes, new decisions, a phrase in its news
  or next, or done only. A tracking card waits on your board, blocked, and comes to Needs you with Got it and Stop
  tracking when the card changes as the filter says. Stop tracking works also after you leave the team. The owner's
  card says who tracks it.
- Blocked by... on a card blocks it by a teammate's card or one of your own, and the card wakes when that card is
  done. On a parked card it ends the park. Deleting the card, or moving it out of blocked another way, ends the wait.
- Board search: a search box under the header (`/` focuses it, Esc clears it) shows only the cards whose label,
  title, summary, blocks, items or talk lines hold every word, case and accents ignored, children under their parent,
  each with where it matched. Include archived adds the archive's matches.
- The hub must be redeployed for tracks: copy the new river_hub.py over the installed one and restart the hub. Its
  data stays. A board on an older hub keeps working and reads the Team page every 60 s. A board older than this
  version no longer gets the hub's new events, which it cannot read.

## 0.35.5 (2026-12-21)

- The morning digest card says what it does: its summary is the task and schedule in one line, and its blocks start
  with a "What it does" section above the Runs list. A run no longer rewrites them with the last run; that goes in
  the card's news ("Last digest: W63.4 (12-21): 2 waiting on you."). Edit schedule updates the summary at once. A
  digest card made before this version gains the section at its next run and keeps its run lines.
- A digest result card's summary names the task, then how the run went ("Morning digest since your last read: 17
  changes, 2 waiting on you, 10 today, 3 stalled."). A digest that covers missed runs says so in its first line.
- The skill says the same for the recurring cards a session runs: the summary and "What it does" say the task, a
  quiet run changes only the Runs list (news changes only on a run with findings), and a result card's summary
  starts with the task.

## 0.35.4 (2026-12-21)

- Four timings can be set in the environment for the tests (`RIVER_BOARD_TEAM_QUIET_SECONDS`,
  `RIVER_HUB_PING_SECONDS`, `RIVER_BOARD_NAME_TAKEN_SECONDS`, `RIVER_BOARD_RECONNECT_SECONDS`), so the slowest tests
  wait less. Left unset, the board behaves as before.
- The phone page's Send now no longer freezes the page: it opened a dialog that blocked every tap and, in a frame
  taller than the screen, sat out of sight. Its block now shows in a panel where the bar is, with Copy and Close, and
  the rest of the page keeps working. A tap after typing in a reply or note box no longer waits for the box to lose
  focus, which on an iPhone could leave every tap unanswered after Reply.
- Every card on the phone page has a "Note to Claude" button: a text box and Send for a note to that card's session,
  which the session puts on the card as your note. It shows on the card and in Send now's block like a reply.
- While a read is scheduled, replies copied with Send now's Copy leave the bar at once and say "Copied, waiting for the
  session" until the session receives them. They still wait on the page, so that read takes any that were never
  pasted. With no read scheduled they stay on the bar and say to paste them.

## 0.35.3 (2026-12-20)

- The phone page moves a card whose asks you all answered from Needs you to a new Sent group, marked "Sent, with
  Claude", until the session changes the ask or the card.
- The phone page has a Sound switch (off by default): a chime for a new ask, one for a reply the session picked up,
  and one for a new team note. The board at the Mac plays that team note chime too, also with the tab in front.

## 0.35.2 (2026-12-20)

- Two replies to one ask sent from the phone before the session copied the first back are both taken, and the later
  one is the answer, instead of the second coming in as a note asking which one stands.
- The phone page says how often the session reads and until when ("Reads every 10 min until 21:22."), not "Reading
  soon.". While the board is open at the Mac it says the next read comes soon after you leave it, and leaving it reads
  within about a minute.
- The phone page's bar no longer counts a reply as waiting after the session has received it.

## 0.35.1 (2026-12-20)

- A read of the phone page that cannot make sense of the replies it fetched now fails and says so on the "published"
  chip, instead of reporting no reply while one waits.
- The phone page says when it was read and when it reads next in minutes ("2 min ago", "in about 4 min", "Reading
  soon."), so the two no longer show the same clock time.

## 0.35.0 (2026-12-20)

- The read-only copy is now the board on your phone: "Board on my phone (private claude.ai page)" in the cog makes a
  private claude.ai page with the open cards in tabs by state, each folding open, and every ask with its options.
- Reply from the phone: tap an option, add words, tap Reply. The home session reads the page after each push for new
  asks (every minute for 10 minutes, every 10 minutes to the hour, then hourly for 8 hours) and puts the reply on the
  board as your answer, or as a note when the ask closed or changed in between. The page shows Waiting, then Received.
- Send now gives your waiting replies as one block to paste into the session, for when a read is late.
- Reads pause while you use the board page at the Mac, and the cog sets the hours of reads and quiet hours.
- The page's database is owner-only: when the page is shared with anyone, no reply is read.
- Phone pushes carry the page's link, and the cog can turn on pushes for done cards, results and due cards.
- Pages from before this version are not reused: the next tick of the box makes a new page. Delete the old one.
- The waiter restarts before the session acts on replies, and `board.py doctor` no longer reports a waiter that is
  between replies, or a session seen only at the end of its turn, as a problem.

## 0.34.3 (2026-12-20)

- A teammate's reply, or a done with an answer, brings your tracking card back to Needs you with the text and Got it;
  Got it returns it to blocked, or to done when everyone is done.
- A teammate's FYI note about one of your cards lands on your open note to them under that card, as their reply,
  when exactly one such note waits on them.
- Take it under a card gives the note that card's session, and so does Move under for a team note's card.
- Take it and Move under no longer offer the card the note is under already, and a refused move says why in the form.
- Reply to the sender or to all with an empty box says "Write the reply first".
- Every new team note, FYI included, pushes to your phone once through the home session ("W5 needs you: Note from
  Bob"); notes from before this version do not.
- A reply, take or done the hub refuses shows on the note card as "Not delivered: <why>".

## 0.34.2 (2026-12-20)

- Times a session writes: `board.py` writes the clock time in place of an `at`, `updatedAt`, `seenAt` or
  `handledAt` more than 2 minutes ahead of the clock, and prints what it replaced. A guessed time no longer keeps a
  read answer listed as new, or hides the person's next reply from the waiter.
- A card counts as unread when Claude wrote a transcript line after the read mark, not only when its `updatedAt` is
  after it, on the page and in the morning digest. Mark read stores the latest of the clock, `updatedAt` and that
  line.

## 0.34.1 (2026-12-20)

- topics.md: how several topics toward one goal are laid out. A few stay on one card; more become sub-cards of a
  main card that holds the tracker (Topic, Subject, Card, Status, PR) and the status words. Topics recorded in a
  design folder keep its ids, and one item may ask for a batch of them. They stay together by goal, not by pull
  request.

## 0.34.0 (2026-12-20)

- Team boards, phase 2: teammates see each other's cards, read-only, on the new Team page (the Board and Team switch
  in the header), with an overview of what moved today, what is stalled and the decisions taken today. Cards are
  public by default; a Private tick on the new-card form and a lock on each card keep one off the hub, with its
  children. Nothing is shared until you answer once on the Team page (or `board.py team share --new-only | --all`).
- A card that looks like it holds a secret (a token, a key, a password) is held back whole before it leaves the Mac,
  with every finding listed, Make private, and Share anyway for each finding on its own (never for a token that signs
  in to the hub). Result cards of the morning digest are never shared.
- "Send to <name> about this..." on a teammate's card: the note lands on their board as "About your W12".
- Leave waits for the hub when it does not answer, and the hub deletes a member's shared cards when it leaves.
  An admin changes the team's default with `board.py team visibility public|private`.
- A team board skips a hub event of a newer kind and says so, instead of quarantining it.
- The hub needs the new river_hub.py: copy it over the installed one and restart the hub; its data stays.

## 0.33.0 (2026-12-20)

- river-board works with OpenAI's Codex CLI. `board.py init --agent codex` adds its hooks to Codex and links the
  skill; replies reach a Codex session through its hooks, at the end of a turn and when you type. No meters, update
  dot or idle wake on Codex. Details in docs/reference.md, Agents.
- `board.py doctor` says whether this session's agent is wired up to the board, one line per check with its fix.
  The settings menu's Connection check shows the same per session.
- `board.py init` finds Claude Code and Codex on this machine and connects them, showing each change first.
- On a board removed from its team, the Team view now says "This board was removed from the team."; a hub that
  answers with a refusal shows "The hub refused (<status>): <message>".
- The read-only copy on claude.ai is now one page published once, whose card text sits in the page's database and
  is refreshed after each turn. Clearing the box deletes that text. Tap an option on the copy to copy its answer,
  such as W35 A, for pasting into the Claude app.
- Claude Code pushes one notification to your phone when a turn leaves a new ask for you. "Phone push shows card
  numbers only" in the cog leaves the ask's title out.

## 0.32.1 (2026-12-18)

- A card moved out with Arrow Left stays right after the family it left in manual order. Before, it went back to its
  own stored place, which could be above its old parent.
- A card that comes back under the card it was moved away from takes back its old label (W9.1 → W10 → W9.1), when no
  card holds it. Before, it took the next sub (W9.2).

## 0.32.0 (2026-12-18)

- Move a card out one level: `board.py move-out <card>`, or Arrow Left on its grip. A card moved under a top card
  gets its old number back (W20.7 "was W57" becomes W57), or the next number when it had none; its children follow.
- Keys on a card's grip (manual order): Arrow Right moves the card under the nearest card above it at its own level,
  Arrow Left moves it out one level, Enter opens "Move under...".

## 0.31.1 (2026-12-18)

- A sub-card stays under its parent in the card list and the split view's list: a family takes the place of its most
  urgent card. Before, a sub-card that needed you sorted away from its parent and its indent put it under another card.

## 0.31.0 (2026-12-17)

- Move a card under another card: "Move under..." on a card, or `board.py move-under <card> <parent>`. The card takes
  the parent's number (W57 becomes W20.7) and shows "was W57"; its children move with it.
- Team boards, phase 1. A team hub (`river_hub.py`, run on a shared machine) knows the team's members and carries
  notes between their boards. Join with an invite link (`board.py team join <link>`, or on the new Team view).
- A note from a teammate lands on your board as a card in a new state, incoming, at the top with the cards that
  need you. Take it (optionally under one of your cards), reply to the sender or to all, or finish it with an
  answer; an FYI note has Got it.
- Send to... on any card sends a note to teammates. A tracking card under it waits on them, shows their replies and
  who has taken and finished it, and moves to done when everyone is done.
- The Team view (the people button in the header) lists the members with their time zone and whether they are
  online, idle or away. An admin makes invite links there.
- A card numbered under any parent now keeps that parent's highest sub (`lastSub`), so a deleted child's number is
  never given again, also on parents that do not repeat.

## 0.30.1 (2026-12-17)

- A done card's archive button shows at all times, not only on hover, and also in the split view's list.

## 0.30.0 (2026-12-17)

- No change in what the board does. Everything that depends on Claude Code (its environment variables, files, hook
  input, status line and the `claude` command of Explain) now goes through one module, `agent_claude.py`, so another
  agent can be added beside it.
- A done card shows an archive button in its title row, so it can be archived without opening it.
- A morning digest of the board: a recurring card "Morning digest", made once on every board, gets a card under it
  each morning with what you have not read, the asks waiting on you, what is due today and what has stalled. The
  board's server writes it, so it comes with no session open. Pause or archive the card to stop it; Edit schedule
  changes the time (09:00 in your machine's zone at first).
- `board.py digest [--since <ISO>] [--format md|json]` prints the same digest.

## 0.29.0 (2026-12-17)

- A dot by the settings button says when an update waits: reload this page, type /reload-plugins in your sessions,
  or a newer version is published. It replaces the text note in the header.
- What's new, from the dot or the settings menu, lists what each version brought and marks the ones you do not run yet.
- Once a day the board checks GitHub for a newer published version. Turn it off with the plugin option "Check GitHub
  daily for a newer river-board".
- Explain opens wider and asks nothing until you choose Explain this or ask your own question. Select a few words in a
  block and a ? beside them explains just those.

## 0.28.0 (2026-12-17)

- Sub-cards show under their parent card's chips.
- The split view's card list narrows in three steps, down to the card numbers alone.
- Parked cards are dimmed, and a turn's full text opens in place.

## 0.27.2 (2026-12-17)

- A pinned table shows as a table in the Pins tab.

## 0.27.1 (2026-12-17)

- /river-board:board meters runs at once when you type it, and meters on works too.

## 0.27.0 (2026-12-17)

- Turn the session meters on from an install option or with /river-board:board meters. They stay current after
  updates.
- A card spun off from another is numbered under it, as W12.1.

## 0.26.5 (2026-12-17)

- Install in one command, and stay current with auto-update.
- The header notes when a newer version is installed than the board's server runs.

## 0.26.3 to 0.26.4 (2026-12-17)

- Claude puts a topic to you as one decision, and keeps a card that asks for a ruling as short as the ruling needs.

## 0.26.2 (2026-12-16)

- The board is found from a subfolder of the project, and a session in a folder with no board is told so.
- A session that stopped listening is marked on its card.

## 0.26.1 (2026-12-16)

- In the split view the header stays put, and the list and the card scroll apart. A session tab can be closed.

## 0.26.0 (2026-12-16)

- A split view: the list of cards on the left, the chosen card beside it.

## 0.25.2 (2026-12-16)

- Recurring cards show as scheduled, and parked cards are ordered by when they are due.

## 0.25.1 (2026-12-16)

- Claude is warned when it writes long unbroken text that would not wrap on the page.

## 0.25.0 (2026-12-16)

- Recurring cards: Claude runs the card on a schedule, and each run opens a numbered result card.

## 0.24.4 (2026-12-16)

- Pins look like the blocks they came from, and inline code has its own colour.

## 0.24.3 (2026-12-16)

- The page says when the board's server is down, and a failed-send banner clears once a write succeeds.

## 0.24.2 (2026-12-16)

- When sessions share a board, every card shows the chip of its session.

## 0.24.1 (2026-12-16)

- Card text shows bold, headings, tables and written links.

## 0.24.0 (2026-12-15)

- Rename session tabs, and park a card from the page.
- Ask Explain your own question about a block. Enter sends a reply.

## 0.23.2 (2026-12-15)

- Explain says why it failed, and answers faster.

## 0.23.1 (2026-12-15)

- An Install button in the settings menu, and the full text checkbox sits with the chat search.

## 0.23.0 (2026-12-15)

- See the full text of the turn behind a chat line.
- Explain: the ? beside a block asks Claude what it says, in plain words.

## 0.22.1 (2026-12-15)

- A card's frame stays closed while its head sticks, and a long chat shows its last lines.

## 0.22.0 (2026-12-15)

- Session tabs, an order of cards you set by hand, and a chat box on every tab.

## 0.21.0 (2026-12-15)

- Install the board as a desktop app.

## 0.20.2 (2026-12-14)

- A card's news stays in its transcript.

## 0.20.1 (2026-12-14)

- What Claude wrote on a settled item stays readable.

## 0.20.0 (2026-12-14)

- The board runs on Windows.

## 0.19.2 (2026-12-14)

- A paragraph of several lines shows as structured text.

## 0.19.1 (2026-12-13)

- Paste or drop files and images into a reply.

## 0.18.2 (2026-12-13)

- Within its group, the card updated last comes first.

## 0.18.1 (2026-12-10)

- The pill of a read reply says running, as the session chip does.

## 0.18.0 (2026-12-10)

- A card shows Waiting while Claude works on a reply it read.
- Card titles stay current, and a card back from parking says so.

## 0.17.1 (2026-12-09)

- Rename a card with the pencil after its title.

## 0.17.0 (2026-12-09)

- Publish a read-only copy of the board to claude.ai on request.

## 0.16.1 (2026-12-08)

- Claude sees the board's check findings after every write.

## 0.16.0 (2026-12-08)

- A session in another folder can join a running board.

## 0.15.0 (2026-12-08)

- The header shows the last change time and a session chip.
- A reply shows "sent to Claude", and a new work stream can go to a chosen session.

## 0.14.0 (2026-12-08)

- Choose the page's size and width. The title row stays on one line.

## 0.13.1 (2026-12-08)

- The compact button explains itself in a popup.

## 0.13.0 (2026-12-08)

- Session meters read by the board's server, with a setup command.
- A header that stays in view, and a compact button.

## 0.12.0 (2026-12-08)

- Lists and line breaks in card text are kept.
- Cards are ordered by state, and findings that went stale are flagged.

## 0.11.0 (2026-12-08)

- A parked card says what it waits on, and wakes the session when it is due.

## 0.10.0 (2026-12-08)

- Times written in card text show in your time zone.

## 0.9.0 (2026-12-07)

- An older server is restarted after an update, and a second session cannot listen under a name already taken.

## 0.8.0 (2026-12-07)

- The board is served from a local page on your machine.

## 0.7.0 (2026-12-06)

- Choose the time zone times are shown in. The plugin is renamed river-board.

## 0.6.0 (2026-12-06)

- The log is a timeline built from the cards' transcripts.

## 0.5.0 (2026-12-06)

- Card numbers, and session meters in the header.

## 0.4.0 (2026-12-06)

- Colour palettes, a calmer light theme, and countdowns set from the menu.

## 0.3.0 (2026-12-06)

- Pins, links, and card owners. Restore a snapshot into an empty board.

## 0.2.0 (2026-12-06)

- Resume a board in a new session, snapshot it to files, and pick a theme in the settings menu.

## 0.1.0 (2026-12-03)

- A live board for a session with several work streams: one card per stream, the items that need you, and your
  replies.
