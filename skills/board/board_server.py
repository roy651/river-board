"""The board's local server: serves the page and keeps the board's documents as files.

Usage:
  python3 board_server.py --project <project folder> [--idle-seconds 1800]

One server per project. It binds 127.0.0.1 and writes <project>/.claude/board/server.json with its port, pid and
token. The file stays after the server ends, so the next server takes the same token, and the same port when it is
free, and an open page reconnects by itself. Every document is one file, <project>/.claude/board/data/<collection>/<id>.json, holding
{"id", "data", "version"}. The server is the only writer. A write with a stale `if_version` is refused.

At every start it also lists the board in the user's registry of boards, boards/ in the agent's river-board folder
(agent.shared_folder) or in $RIVER_BOARD_HOME when that is set, so a session in another folder can find
it and join it.

The page and board.py read the documents over HTTP and get every change on one event stream. The server ends by
itself after the idle time with no page open and no waiter connected. board.py starts it when it is not running,
and replaces it when the running server reports a version older than the plugin's: it asks it to stop with
POST /api/stop, and sends SIGTERM to a server older than 0.20.0, which does not know that request.
"""

import argparse
import atexit
import contextlib
import functools
import hashlib
import json
import os
import queue
import re
import secrets
import signal
import socket
import string
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import agent
import board_areas
import board_backlog
import board_close
import board_connect
import board_doctor
import board_door
import board_driver
import board_explain
import board_files
import board_git
import board_history
import board_hooks
import board_ice
import board_items
import board_late
import board_notes
import board_overview
import board_phone_helper
import board_platform
import board_private
import board_restart
import board_agent_asks
import board_passed
import board_results
import board_sign_in
import board_send
import board_steps
import board_stats
import board_stops
import board_tabs
import board_ask
import board_links
import board_session
import board_share
import board_shared
import board_team
import board_trust
import board_teams
import board_update_now
import board_updates
import board_usage
import board_uses
import board_waits
import board_watch
import board_work
import mirror
from board_areas import move_area_writes
from board_cards import Refused, is_on_ice, label_of, move_out_writes, move_session_writes, move_under_writes, state_problem, whole
from snapshot import COLLECTIONS as SNAPSHOT_COLLECTIONS, DOC_ID

# The server also keeps four collections that stay on this machine and off every generic channel: `turns` (the text of
# each turn, sent by the plugin's Stop hook to POST /api/turn), `explains` (the answers of Explain), `work` (the
# commits, reviews and test runs of each card, see board_work.py) and `knowledge_uses` (what became of what the person keeps, see board_uses.py). Only the server writes them; /api/write refuses
# them, /api/docs does not serve them and the `docs` events do not carry them (pages get `work` in an event of its
# own). Their files are readable by the owner only. Snapshots and the read-only copy use snapshot.COLLECTIONS, which
# leaves them out.
PRIVATE_COLLECTIONS = ["turns", "explains", board_work.COLLECTION, board_uses.COLLECTION]
COLLECTIONS = SNAPSHOT_COLLECTIONS + PRIVATE_COLLECTIONS
TURNS_KEPT = 300

PAGE = Path(__file__).with_name("board.html")
PING_SECONDS = 10
# A board page counts as in use for this long after it said so (it says so at most once a minute while touched).
PRESENCE_SECONDS = 180
PAGE_RETRY_MS = 1000
PRESS = re.compile(r"[0-9a-f]{24}")  # what the page's pressId makes
PAGE_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")
MAX_BODY = 20 * 1024 * 1024
MAX_COUNT_BODY = 16 * 1024  # of one POST /api/count
# How long a closed tab's session stays marked to end, when no waiter of it was connected at the close: its next
# waiter within this time ends at once. Kept in memory only, so a restart forgets it.
END_MARK_SECONDS = 600
ID_LETTERS = string.ascii_lowercase + string.digits
ISO_START = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")
# Files the person pastes or drops into a reply box. Each is one file in <project>/.claude/board/attachments/, named
# by a random id and an extension: the image's for the four image types, else the original name's when it is plain.
# Any type is kept, at most 25 MB each. Only the four image types are served inline. Every other file is served as a
# download, so nothing uploaded can run as a page on the board's address, where it could read the token.
INLINE_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}
MAX_ATTACHMENT = 25 * 1024 * 1024
ATTACHMENT_NAME = re.compile(r"[a-z0-9]{20}(\.[a-z0-9]{1,8})?")
PLAIN_EXTENSION = re.compile(r"\.([a-z0-9]{1,8})$")
# The files that let the browser install the page as an app, served without the token, since the browser fetches them
# itself and cannot send it. Each is a file of this skill's folder and holds nothing of the board. The manifest carries the
# board's title, so the page names it with a mark in its address (board_door.manifest_mark).
APP_FILES = {"/sw.js": "text/javascript", "/offline.html": "text/html; charset=utf-8", "/icon.svg": "image/svg+xml",
             "/icon-180.png": "image/png", "/icon-192.png": "image/png", "/icon-512.png": "image/png"}
MANIFEST_PATH = "/manifest.webmanifest"
# The Slate palette's light background, the page's default.
PAGE_BACKGROUND = "#f3f4f7"

# Put in front of board.html when it is served. It gives the page the same `window.claude.use("db")` it had on
# claude.ai, over this server, plus `window.board.onListening` for the header's listening state.
STAND_IN = """
(() => {
  const TOKEN = __TOKEN__;
  const HEADERS = { "Content-Type": "application/json", "X-Board-Token": TOKEN };

  // What a person's press waits for ends after WAIT_MS without an answer, so that their button comes back. A press has an id,
  // so the same one again writes nothing twice. Explain, and what asks the hub first, may take longer.
  const WAIT_MS = 20000, SENDS = ["write", "answer", "reopen", "close", "ice", "acquire", "team/send", "team/send-item", "team/reply", "team/take", "team/takeandsend", "team/done", "team/addto", "team/takeback", "team/writeback", "team/passon", "shared/list", "shared/read", "shared/mark", "shared/line", "shared/ask", "shared/putaway"].map(name => "/api/" + name);
  async function ask(path, options) {
    if (!SENDS.includes(path) && !path.startsWith("/api/docs/")) return fetch(path, options);
    const stop = new AbortController(), timer = setTimeout(() => stop.abort(), WAIT_MS);
    try { return await fetch(path, Object.assign({ signal: stop.signal }, options)); }
    catch (e) { throw stop.signal.aborted ? Object.assign(new Error("no answer"), { noAnswer: true }) : e; }
    finally { clearTimeout(timer); }
  }
  async function call(method, path, body) {
    const response = await ask(path, { method, headers: HEADERS, body: body ? JSON.stringify(body) : undefined });
    const answer = await response.json().catch(() => ({}));
    // `held`: what looks like a secret in a note, which Send anyway names (board_team.refuse_secret).
    if (response.status === 403 && answer.error === "wrong token") for (const callback of keyListeners) callback();
    if (!response.ok) throw Object.assign(new Error(answer.error || "the board's server answered " + response.status), answer.held ? { held: answer.held } : {}, answer.changed ? { changed: answer.changed } : {}, answer.present ? { present: answer.present } : {}, answer.taker ? { taker: answer.taker } : {});
    return answer;
  }
  // `page`: the person wrote it (board_waits.note_writer).
  async function write(op) { return (await call("POST", "/api/write", { writes: [op], page: true })).results[0]; }

  // One event stream carries every collection. The latest documents are kept for a late onSnapshot.
  // `listening` names the sessions whose waiter is connected, and the home session.
  const latest = {}, listeners = {}, errorListeners = [], listeningListeners = [], turnListeners = [], workListeners = [], knowledgeListeners = [], sharedListeners = [];
  let latestWork = {};
  let listening = { sessions: [], home: "" };
  const snapshotOf = (docs) => ({ docs: docs.map(d => ({ id: d.id, data: () => d.data })) });
  const events = new EventSource("/events?role=page&token=" + encodeURIComponent(TOKEN));
  events.addEventListener("docs", (event) => {
    const { collection, docs } = JSON.parse(event.data);
    latest[collection] = docs;
    for (const callback of listeners[collection] || []) callback(snapshotOf(docs));
  });
  // `turn` names the cards a newly kept turn wrote lines on.
  events.addEventListener("turn", (event) => {
    const { streams } = JSON.parse(event.data);
    for (const callback of turnListeners) callback(streams);
  });
  // `work`: every card's commits, reviews and test runs, as board_work.for_page gives them.
  events.addEventListener("work", (event) => {
    latestWork = JSON.parse(event.data).work;
    for (const callback of workListeners) callback(latestWork);
  });
  // `knowledge`: something the person keeps, or a draft of it, changed through this board's server.
  events.addEventListener("knowledge", () => { for (const callback of knowledgeListeners) callback(); });
  // `shared`: a discussion of the team changed, or what the person marked on one. The page reads them again.
  events.addEventListener("shared", () => { for (const callback of sharedListeners) callback(); });
  events.addEventListener("listening", (event) => {
    listening = JSON.parse(event.data);
    for (const callback of listeningListeners) callback(listening);
  });
  // Presence: the page says it is in use (touched in the last minute while visible) or no longer. The server keeps it
  // for 3 minutes. After a reconnect (a restarted server knows no page), the page says it again while still in use.
  // `tab` ("board" or "team") is the view the page shows: while one shows the Team tab, the team cache reads the hub
  // every 15 s instead of every 60 s.
  const PAGE_ID = Array.from(crypto.getRandomValues(new Uint8Array(12)), b => b.toString(16).padStart(2, "0")).join("");
  let presentAt = 0, presentTab;
  function presence(active, tab) {
    presentAt = active ? Date.now() : 0;
    if (tab !== undefined) presentTab = tab;
    const body = { page: PAGE_ID, active };
    if (presentTab) body.tab = presentTab;
    return fetch("/api/presence", { method: "POST", headers: HEADERS, body: JSON.stringify(body), keepalive: true }).catch(() => {});
  }
  // The page's key ended (`board.py start --new-key`): the server refuses it.
  const keyListeners = [];
  let connected = true;
  events.addEventListener("open", () => { connected = true; if (presentAt && Date.now() - presentAt < 60000) presence(true); });
  // The stream reconnects by itself. Until it does, no session counts as listening. The browser says so at every try, each second while
  // the server is away: who listens is told at the first one, after the error, so that the page draws both together.
  events.onerror = () => {
    const error = new Error("lost the connection to the board's server. Open the board again from your coding agent to start it");
    for (const callback of errorListeners) callback(error);
    if (events.readyState === 2) call("GET", "/api/ping").catch(() => {});  // refused, and not tried again: the ping says whether the key ended
    if (!connected) return;
    connected = false;
    listening = { sessions: [], home: listening.home, agent: listening.agent, drivable: listening.drivable };
    for (const callback of listeningListeners) callback(listening);
  };

  const db = {
    // Several writes in one batch, each {op, collection, doc_id, data}: the server applies all of them or none.
    batch(writes) { return call("POST", "/api/write", { writes, page: true }); },
    collection(name) {
      return {
        // `press`: the id of the person's press, which the new document takes. The same press again makes nothing, and
        // says so with `again`.
        async add(data, press) { const { id, again } = await write({ op: "add", collection: name, data, press }); return { id, again: again === true }; },
        onSnapshot(callback, onError) {
          (listeners[name] = listeners[name] || []).push(callback);
          if (onError) errorListeners.push(onError);
          if (latest[name]) callback(snapshotOf(latest[name]));
          return () => {};
        },
      };
    },
    doc(path) {
      const [collection, id] = path.split("/");
      return {
        async get() {
          const response = await ask("/api/docs/" + collection + "/" + encodeURIComponent(id) + "?whole=1", { headers: HEADERS });
          if (response.status === 404) return { exists: false, data: () => undefined };
          const answer = await response.json();
          if (!response.ok) throw new Error(answer.error || "the board's server answered " + response.status);
          return { exists: true, data: () => answer.data, version: answer.version };
        },
        set(data) { return write({ op: "set", collection, doc_id: id, data }); },
        // options.ifVersion pins the write: it is refused when the document has moved on.
        update(data, options) { return write({ op: "update", collection, doc_id: id, data, if_version: options && options.ifVersion }); },
        delete() { return write({ op: "delete", collection, doc_id: id }); },
        acquire({ holder, ttlMs }) { return call("POST", "/api/acquire", { collection, doc_id: id, holder, ttl_ms: ttlMs }); },
      };
    },
  };

  window.claude = { use: async (name) => (name === "db" ? db : null) };
  window.board = {
    onListening(callback) { listeningListeners.push(callback); callback(listening); },
    onKeyEnded(callback) { keyListeners.push(callback); },
    // Whether this browser has another key by now, from a page that was opened since.
    hasNewKey() { try { const kept = localStorage.getItem("river-board-key"); return !!kept && kept !== TOKEN; } catch (e) { return false; } },
    onTurn(callback) { turnListeners.push(callback); },
    onWork(callback) { workListeners.push(callback); callback(latestWork); },
    presence,
    meters: () => call("GET", "/api/meters"),
    // What the usage panel shows, with today as it began in this zone (see board_usage.py).
    usage: (zone) => call("GET", "/api/usage?zone=" + encodeURIComponent(zone)),
    // {stream, text, again} -> {terms, summary, at, cached}. A failure throws with the message for the dialog.
    explain: (body) => call("POST", "/api/explain", Object.assign({ page: true }, body)),
    // The turns that wrote lines on the card, for the Chat's position Full: [{id, sid, start, end, text, lines}].
    turns: async (stream) => (await call("GET", "/api/turns?stream=" + encodeURIComponent(stream))).turns,
    // The Chat's position Session (see board_session.py): {card, have: {turn id: mark}, turns, only} -> {why, turns, more, whole, since}.
    session: (body) => call("POST", "/api/session", Object.assign({ page: true }, body)),
    ping: () => call("GET", "/api/ping"),
    // The version of the server that served this page, to tell when a newer server runs and the page needs a reload.
    version: __VERSION__,
    // The changelog's released versions, newest first: [{title, version, date, lines}].
    changelog: async () => (await call("GET", "/api/changelog")).entries,
    // Update now (see board_update_now.py): what can be updated and how the last update went, and the press that starts one.
    update: { info: () => call("GET", "/api/update"), now: (version) => call("POST", "/api/update", { version }) },
    // board.py doctor's checks as this server sees them: {agent, lines: [{check, label, state, detail, fix}],
    // sessions: [{name, home, latest, sid, agent, agentName, folder, since, heard, start, stop, prompt, listening,
    // resume}]}, one per session name and conversation, the home session first.
    doctor: () => call("GET", "/api/doctor"),
    // The page's usage counts, [{stat, attrs, n}] (board_stats.py). keepalive: they also go while the page is hidden.
    count: (counts) => fetch("/api/count", { method: "POST", headers: HEADERS, body: JSON.stringify({ page: true, counts }), keepalive: true }),
    statistics: { info: () => call("GET", "/api/statistics"), change: (body) => call("POST", "/api/statistics", Object.assign({ page: true }, body)) },
    // The answer to an ask of an agent the board runs, {item, choice, reply} -> {passedOn}, with its line in the chat.
    answer: (body) => call("POST", "/api/answer", body),
    // Opens a terminal window that signs the person in to an agent, {agent, again} -> {state} (see board_login.py).
    signIn: (body) => call("POST", "/api/sign-in", Object.assign({ page: true }, body)),
    // {session, act}: what runs in a session, and its restart on the Claude Code installed since (board_restart.py).
    restart: (body) => call("POST", "/api/restart", Object.assign({ page: true }, body)),
    // Ends the waiter of the session whose tab the person closed, when one is connected.
    endWaiter: (session) => call("POST", "/api/end-waiter", { session }),
    // The sessions that are not on the board (board_connect.py), which come as `offers` with onListening.
    connect: {
      answer: (body) => call("POST", "/api/connect", Object.assign({ page: true }, body)),
      find: (body) => call("POST", "/api/connect/find", Object.assign({ page: true }, body)),
    },
    // The team (see board_team.py): the link's state and the roster, and the person's team actions. The member token
    // stays with the board's server.
    team: {
      info: () => call("GET", "/api/team"),
      invites: () => call("GET", "/api/team/invites"),
      join: (body) => call("POST", "/api/team/join", body),
      leave: () => call("POST", "/api/team/leave", {}),
      invite: (body) => call("POST", "/api/team/invite", body),
      send: (body) => call("POST", "/api/team/send", body),
      // An ask that holds a note for a teammate, {item, text, how: "board" or "self"} -> {sent}.
      sendItem: (body) => call("POST", "/api/team/send-item", body),
      reply: (body) => call("POST", "/api/team/reply", body),
      take: (body) => call("POST", "/api/team/take", body),
      // The same, and the card's agent gets the person's words with that press: {card, under or area or session, text, files, withNote, clientId}.
      takeAndSend: (body) => call("POST", "/api/team/takeandsend", Object.assign({ page: true }, body)),
      done: (body) => call("POST", "/api/team/done", body),
      // A note in the inbox goes to one of the person's cards, {card, to}, and is taken back from there, {card, item}, while nothing was done with it.
      addTo: (body) => call("POST", "/api/team/addto", Object.assign({ page: true }, body)),
      takeBack: (body) => call("POST", "/api/team/takeback", Object.assign({ page: true }, body)),
      // Team phase 2: the answer to the sharing question and the admin's default. Teammates' shared cards come from
      // the board's team cache (phase 3), each answer with fetchedAt and hubOk.
      share: (body) => call("POST", "/api/team/share", Object.assign({ page: true }, body)),
      visibility: (body) => call("POST", "/api/team/visibility", body),
      overview: (since) => call("GET", "/api/team/overview?since=" + encodeURIComponent(since)),
      cards: (member) => call("GET", "/api/team/cards?member=" + encodeURIComponent(member)),
      // Every member's list at once: {cards: {member: [list forms]}, fetchedAt, hubOk}.
      allCards: () => call("GET", "/api/team/cards"),
      card: (member, id) => call("GET", "/api/team/card?member=" + encodeURIComponent(member) + "&id=" + encodeURIComponent(id)),
      // Team phase 3: tracking a teammate's card ({member, card, filter} -> {card}), stopping it ({card}), blocking
      // one of my cards by a card ({card, member?, on}) and unblocking it ({card}).
      track: (body) => call("POST", "/api/team/track", body),
      untrack: (body) => call("POST", "/api/team/untrack", body),
      stopWaiting: (body) => call("POST", "/api/team/stopwaiting", body),  // the wait on a card ({card, item}) ends, or the card of a note I sent ({card}) is done
      keepWaiting: (body) => call("POST", "/api/team/keepwaiting", body),
      // A further note of the same exchange, {card, item: reply-<the conversation>, text, to, seen, clientId}.
      writeBack: (body) => call("POST", "/api/team/writeback", body),
      // The person hands a teammate's words to the card's agent, {card, item or line, text, seen}.
      passOn: (body) => call("POST", "/api/team/passon", Object.assign({ page: true }, body)),
      blockedby: (body) => call("POST", "/api/team/blockedby", body),
      unblock: (body) => call("POST", "/api/team/unblock", body),
      // Team phase 3, wave 2: the hub's insights as the cache last read them ({insights or null, insightsAt}), and
      // the admin's list of areas (the hub refuses anyone else).
      insights: () => call("GET", "/api/team/insights"),
      setAreas: (areas) => call("POST", "/api/team/areas", { areas }),
      // A person's permissions, {member, admin, manager} with either or both (admins only, and the hub keeps one admin).
      setRole: (body) => call("POST", "/api/team/role", body),
      // Several teams on one server (0.48.0): opening a team with the owner's link ({link, team, name, timeZone}), an admin's
      // rename ({name}), and for the server's owner the teams, a link that opens one, and closing one ({team, name}).
      open: (body) => call("POST", "/api/team/open", body),
      rename: (body) => call("POST", "/api/team/rename", body),
      server: () => call("GET", "/api/team/server"),
      pass: () => call("POST", "/api/team/pass", {}),
      passes: () => call("GET", "/api/team/passes"),
      // The links that let somebody onto the team (kind "invites") or open one ("passes"): one this board made, again ({id} -> {link, line}),
      // the end of one ({kind, id}), and a new one in its place ({kind, id}, answered as a new one is).
      copyLink: (body) => call("POST", "/api/team/copylink", Object.assign({ page: true }, body)),
      removeLink: (body) => call("POST", "/api/team/removelink", Object.assign({ page: true }, body)),
      renewLink: (body) => call("POST", "/api/team/renewlink", Object.assign({ page: true }, body)),
      close: (body) => call("POST", "/api/team/close", Object.assign({ page: true }, body)),
      // An admin takes a member out ({member}), and closes the team this board is on ({name}).
      remove: (body) => call("POST", "/api/team/remove", Object.assign({ page: true }, body)),
      closeOwn: (body) => call("POST", "/api/team/closeown", Object.assign({ page: true }, body)),
      // The hub's events that could not be applied: once more, or out of sight up to the newest one shown ({upTo}).
      eventsAgain: () => call("POST", "/api/team/eventsagain", { page: true }),
      eventsDismiss: (body) => call("POST", "/api/team/eventsdismiss", Object.assign({ page: true }, body)),
    },
    moveUnder: (card, parent) => call("POST", "/api/move-under", { card, parent }),
    // "Move to area...": {card, area (an entry's id) or session (its own area), subs} -> {moved, item}. A card that
    // changes session gets a `moved` item, which wakes that session's waiter.
    moveToArea: (body) => call("POST", "/api/move-area", Object.assign({ page: true }, body)),
    // The areas: {action: "add", name, session}, {action: "rename", id, name}, {action: "give", id, session} or
    // {action: "close", id}. The server moves the area's cards along.
    changeAreas: (body) => call("POST", "/api/areas", Object.assign({ page: true }, body)),
    // Who sees the cards of a board (board_private.py), {area or session, private}: `ask` gives what the question says, {cards, tracked,
    // linked, ticked} before it becomes private, and {why, people, cards, held, own, seen} before the team sees it. `ask` with {card, area or session,
    // subs} is about a move there, and moveToArea takes its `seen` as `open`. `set` is the press, with `seen` when the team sees it then.
    // `goOn` is the press when the file with the private boards could not be read.
    whoSees: { ask: (body) => call("POST", "/api/who-sees/ask", Object.assign({ page: true }, body)), set: (body) => call("POST", "/api/who-sees/set", Object.assign({ page: true }, body)), goOn: () => call("POST", "/api/who-sees/go-on", { page: true }) },
    moveOut: (card) => call("POST", "/api/move-out", { card }),
    // Open again on a done or archived card, {card, text}: idle, and a text wakes the card's session.
    reopen: (body) => call("POST", "/api/reopen", body),
    // The person marks a card done (board_close.py), {card, sure}: {card, stay}, or {card, asks, sure, pause} with what closes with
    // it, and nothing written until that `sure` comes back.
    closeCard: (body) => call("POST", "/api/close", Object.assign({ page: true }, body)),
    // The files a card names (board_files.py): which of these paths may be opened, the address that shows one, and Show in Finder.
    files: {
      look: (paths) => call("POST", "/api/files/look", { page: true, paths }),
      open: (path) => call("POST", "/api/files/open", { page: true, path }),
      show: (path) => call("POST", "/api/files/show", { page: true, path }),
      // The folders of sessions that the person said yes to: the yes for the folder of a file, all of them, and one taken away.
      allow: (path, folder) => call("POST", "/api/files/allow", { page: true, path, folder }),
      folders: () => call("POST", "/api/files/folders", { page: true }),
      takeAway: (folder) => call("POST", "/api/files/takeaway", { page: true, folder }),
    },
    // The person's backlog (board_ice.py): {action: "put", card}, or {action: "add", text, owner, area, press} for an idea. Taking a card
    // out is `reopen` without a text.
    ice: (body) => call("POST", "/api/ice", body),
    // The team's discussions (board_shared.py), one address per act: list, read, mark, create, line, withdraw, summary, close, open, delete, drop, people, ask, putaway
    // (board_ask.py), suggest, accept, decline, takeback, link, unlink (board_links.py), put, ready, take, toteam (board_backlog.py).
    shared: (act, body) => call("POST", "/api/shared/" + act, Object.assign({ page: true }, body)),
    onShared(callback) { sharedListeners.push(callback); },
    // What the person keeps (board_keep.py): the drawer, or one entry whole by its name, and {action: keep, draft, save, drop, ice, unice}.
    knowledge: (name) => call("GET", "/api/knowledge" + (name ? "?name=" + encodeURIComponent(name) : "?page=1")),
    keepKnowledge: (body) => call("POST", "/api/knowledge", Object.assign({ page: true }, body)),
    onKnowledge(callback) { knowledgeListeners.push(callback); },
    // Uploads a pasted or dropped file as it is, and gives back {id, name, type, size}. The server checks its size.
    async attach(file) {
      const headers = { "Content-Type": file.type || "application/octet-stream", "X-File-Name": encodeURIComponent(file.name || ""), "X-Board-Token": TOKEN };
      const response = await fetch("/api/attach", { method: "POST", headers, body: file });
      const answer = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(answer.error || "the board's server answered " + response.status);
      return answer;
    },
    // The window with the conversation of an agent the board runs (watch.html), one per session: a second press brings it to
    // the front. Its links find this page by its name. False when the browser blocked the window.
    // With a card's id the window shows that card's last part.
    watch(session, card) {
      if (!window.name) window.name = "river-board-" + location.port;
      const watching = window.open("", "river-board-watch-" + location.port + "-" + session, "popup,width=720,height=900");
      if (!watching) return false;
      let there = false;
      try { there = watching.location.pathname === "/watch"; } catch (e) {}  // it shows the browser's own error page
      if (!there) watching.location.href = location.origin + "/watch?session=" + encodeURIComponent(session) + (card ? "#card-" + encodeURIComponent(card) : "");
      else if (card && watching.showCard) watching.showCard(card);
      watching.focus();
      return true;
    },
    // An img tag sends no header, so the token goes in the query, as it does for the event stream.
    attachmentUrl: (id) => "/api/attachments/" + encodeURIComponent(id) + "?token=" + encodeURIComponent(TOKEN),
  };
})();
"""


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def merge(base, patch):
    """An update merges nested objects field by field. Any other value, lists included, replaces the old one."""
    result = dict(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge(result[key], value)
        else:
            result[key] = value
    return result


def event_text(name, payload):
    return "event: " + name + "\ndata: " + json.dumps(payload, ensure_ascii=False) + "\n\n"


def iso_utc(text):
    """An ISO time in UTC, such as 2026-12-09T08:00:00Z, as a datetime, or None. A time without a zone counts as UTC."""
    if not isinstance(text, str) or not ISO_START.match(text):
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.utcoffset() not in (None, timedelta(0)):
        return None
    return moment.replace(tzinfo=timezone.utc)


def blocked_ok(card):
    """A blocked card says who or what it waits on."""
    return isinstance(card.get("blocked"), str) and card["blocked"].strip() != ""


def parkable(card):
    """A parked card says what it waits on, when it is due, and what the session does then."""
    waiting_on = card.get("waitingOn")
    return isinstance(waiting_on, str) and waiting_on.strip() != "" and iso_utc(card.get("due")) is not None and card.get("atDue") in ("check", "ask")


HH_MM = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


@functools.lru_cache(maxsize=1)
def known_zones():
    """The zone names zoneinfo can load on this machine, spelled as it spells them, or None without zoneinfo or a zone
    database. A name must match one exactly, since a case-insensitive disk would also load a misspelled one."""
    try:
        import zoneinfo
        return zoneinfo.available_timezones() or None
    except ImportError:
        return None


def is_zone(name):
    """A zone name the session can turn into times: a known zone where the machine lists them, else any non-empty
    text."""
    zones = known_zones()
    return isinstance(name, str) and name.strip() != "" and (zones is None or name in zones)


# A recurring card's `repeat`: each known key with the test its value must pass when it is not null.
REPEAT_KEYS = {
    "every": lambda v: v in ("hours", "daily", "weekly"),
    "hours": lambda v: whole(v) and v >= 1,
    "at": lambda v: isinstance(v, str) and HH_MM.fullmatch(v) is not None,
    "day": lambda v: whole(v) and 0 <= v <= 6,
    "tz": is_zone,
    "instructions": lambda v: isinstance(v, str),
    "paused": lambda v: isinstance(v, bool),
    "lastRunAt": lambda v: iso_utc(v) is not None,
    "running": lambda v: isinstance(v, bool),
    "runStartedAt": lambda v: iso_utc(v) is not None,
    "missed": lambda v: whole(v) and v >= 0,
    "lastSub": lambda v: whole(v) and v >= 0,
    "push": lambda v: isinstance(v, bool),  # the phone hears of a run's result (board_results)
    "by": lambda v: v == "server",  # a card the server runs itself, not a session: the morning digest
}
# The keys each kind of schedule needs, besides every and tz.
REPEAT_NEEDS = {"hours": ["hours"], "daily": ["at"], "weekly": ["day", "at"]}


def repeat_problem(repeat):
    """What is wrong with a card's `repeat`, or None when it is a schedule the session can run."""
    if not isinstance(repeat, dict):
        return "repeat must be an object"
    unknown = sorted(key for key in repeat if key not in REPEAT_KEYS)
    if unknown:
        return "repeat has keys it does not know: " + ", ".join(unknown)
    bad = [key for key, value in repeat.items() if value is not None and not REPEAT_KEYS[key](value)]
    if bad:
        return "repeat has bad values for " + ", ".join(bad) + " (every: hours, daily or weekly; hours: a whole number from 1; at: HH:MM; day: 0 (Monday) to 6; tz: a zone name this machine knows, such as Europe/London; paused, running and push: true or false; lastRunAt and runStartedAt: ISO UTC; missed and lastSub: whole numbers from 0; by: server)"
    missing = [key for key in ["every", "tz"] + REPEAT_NEEDS.get(repeat.get("every"), []) if repeat.get(key) is None]
    if missing:
        return "repeat needs " + ", ".join(missing) + " for a schedule of every " + str(repeat.get("every"))
    return None


def child_problem(card, cards):
    """What is wrong with a result card's number, or None. A result card has `parent`, the id of a card with a number,
    the same `no` as that card, and `sub`, a whole number from 1."""
    parent_id, sub = card.get("parent"), card.get("sub")
    if parent_id is None and sub is None:
        return None
    parent = cards.get(parent_id) if isinstance(parent_id, str) else None
    if parent is None or not whole(parent["data"].get("no")):
        return "parent must name an existing card that has a number"
    if not whole(sub) or sub < 1:
        return "sub must be a whole number from 1"
    if card.get("no") != parent["data"]["no"]:
        return "no must be the parent's number, " + str(parent["data"]["no"])
    return None


def read_meters(board_dir, home_claude_id):
    """The meters for the page, from the files the status line feed writes in .claude/board/meters/, one per Claude
    Code session, and the older .claude/board/meters.json. The quotas belong to the account, so they come from the
    newest file by its `at`. The context window comes from the home session's file when the server knows that
    session's id and the file exists, else from the newest. A file that does not parse, or has no readable `at`, is
    skipped. No file gives {}."""
    found = []
    for path in sorted((board_dir / "meters").glob("*.json")) + [board_dir / "meters.json"]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and iso_utc(data.get("at")) is not None:
            found.append((path, data))
    if not found:
        return {}
    newest_entry = max(found, key=lambda entry: iso_utc(entry[1]["at"]))
    newest = newest_entry[1]
    home = next((entry for entry in found if home_claude_id and entry[0] == board_dir / "meters" / (home_claude_id + ".json")), None)
    ctx_path, ctx_data = home or newest_entry
    number = lambda value: value if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    reset = newest.get("h5reset")
    # `at` dates the quotas, `ctxAt` the context window. `ctxSession` says whether the context window is the home
    # session's own ("home") or the most recent session's ("newest").
    return {"ctx": number(ctx_data.get("ctx")), "h5": number(newest.get("h5")), "h5reset": reset if isinstance(reset, (str, int, float)) else None,
            "d7": number(newest.get("d7")), "at": newest["at"], "ctxAt": ctx_data["at"], "ctxSession": "home" if home else "newest",
            "source": str(ctx_path.relative_to(board_dir))}


def is_card_order(data):
    """True for meta/order's one shape: {"ids": [card id, ...]}."""
    ids = data.get("ids")
    return set(data) == {"ids"} and isinstance(ids, list) and all(isinstance(card_id, str) for card_id in ids)


def is_session_labels(data):
    """True for meta/sessionLabels's one shape: {"labels": {session name: label of 1 to 20 characters}}, at most 200
    labels."""
    labels = data.get("labels")
    return (set(data) == {"labels"} and isinstance(labels, dict) and len(labels) <= 200
            and all(isinstance(label, str) and 1 <= len(label) <= 20 for label in labels.values()))


PLUGIN_ROOT = Path(__file__).resolve().parents[2]


def plugin_version():
    """The plugin's version from .claude-plugin/plugin.json, two folders above this skill's folder, or None."""
    try:
        manifest = PLUGIN_ROOT / ".claude-plugin" / "plugin.json"
        return json.loads(manifest.read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError, AttributeError):
        return None


def version_key(text):
    """A version such as "0.26.5" as a tuple of numbers to compare, or None when it does not read as one."""
    try:
        return tuple(int(part) for part in text.split("."))
    except (AttributeError, ValueError):
        return None


def installed_version(project):
    """The highest river-board version the agent has installed for the sessions in this project folder (resolved), as
    the agent adapter lists the installs (agent_claude.installs), or None when it lists none. An install in another
    project does not count: the note would show on every board and never clear. The installs are read on every ask: an
    update or an auto-update rewrites them while this server runs. Any unexpected shape gives None, since the ping that
    carries this must always answer."""
    install = highest_install(project)
    return install[1]["version"] if install else None


def highest_install(project):
    """The install installed_version reads, as (marketplace name, entry), or None. The entry has `version`, and
    `installPath` when the agent wrote one."""
    reaching = [(market, entry) for market, entry in agent.current().installs(project) if version_key(entry.get("version")) is not None]
    return max(reaching, key=lambda install: version_key(install[1]["version"]), default=None)


def published_and_clone(project):
    """What the update check kept of the newest published river-board ({version, changelog} or None), and, for an agent that
    runs it from a git clone, {folder, version, commands}: the clone, the version in it now, and the two commands that
    update it, or what installed it: one line, and on Windows three, with `shell`, where they are typed. Else None."""
    adapter = agent.current()
    install = highest_install(project)
    if install or not adapter.RUNS_FROM_CLONE:
        return board_updates.published(install[0]) if install else None, None
    found = board_updates.clone_of(PLUGIN_ROOT)
    if found is None:
        return None, None
    folder, base = found
    script = PLUGIN_ROOT / "skills" / "board" / "board.py"
    if board_updates.install_record(PLUGIN_ROOT).get("source") == board_updates.SOURCE:
        commands, shell = board_updates.update_lines(Path(folder), project, adapter.NAME), "Git Bash" if board_platform.windows() else ""
    else:
        commands = ["git -C " + board_platform.typed(Path(folder)) + " pull", board_platform.command_line(script, "init", "--agent", adapter.NAME, "--yes")]
        shell = ""
    return board_updates.published_at(base), dict({"folder": folder, "version": plugin_version(), "commands": commands}, **({"shell": shell} if shell else {}))


def changelog(project, published):
    """The newest changelog this server can read, as board_updates.changelog_entries gives it: its own CHANGELOG.md,
    the installed copy's when Claude Code installed a newer one, or the published one the update check kept. Newest
    is the one whose first version is highest."""
    paths = [PLUGIN_ROOT / "CHANGELOG.md"]
    install = highest_install(project)
    if install and isinstance(install[1].get("installPath"), str):
        paths.append(Path(install[1]["installPath"]) / "CHANGELOG.md")
    texts = []
    for path in paths:
        try:
            texts.append(path.read_text(encoding="utf-8"))
        except OSError:
            pass
    if published and isinstance(published.get("changelog"), str):
        texts.append(published["changelog"])
    versions = [board_updates.changelog_entries(text) for text in texts]
    return max(versions, key=lambda entries: version_key(entries[0]["version"]) if entries else (), default=[])


class Store:
    """The documents in memory and on disk, the open event streams and the leases. One lock guards them all. It is
    re-entrant, so a write that holds it can list a collection for its broadcast."""

    def __init__(self, data_dir, pointer_file):
        self.data_dir = data_dir
        self.pointer_file = pointer_file
        self.lock = threading.RLock()
        self.docs = {name: {} for name in COLLECTIONS}
        self.private_gone = {}      # card id -> its tick, of the private cards deleted since the start: one made anew under that id is private too
        self.streams = []           # (role, session, queue) for every open event stream
        self.leases = {}            # "collection/id" -> (holder, expires)
        self.end_marks = {}         # session name -> (time.monotonic() until which the next waiter of a conversation ends at once, which one)
        # Presence: page id -> time.monotonic() until which that board page counts as in use (touched lately while
        # visible). In memory only: a restarted server reads every page as not in use until one says so again.
        self.presence = {}
        self.presence_tabs = {}     # page id -> the view it last said it shows: "board" or "team"
        self.in_use = False         # the last answer sent to the waiters: is any board page in use
        # Session name -> when its waiter was last connected (ISO UTC), for the doctor's "between replies".
        self.waiter_heard = {}
        # Session name -> the Claude Code session id its waiter sent. Kept in a file beside the data, so a restarted
        # server still knows the home session's meters file before its waiter reconnects.
        self.claude_ids_file = data_dir.parent / "claude_ids.json"
        try:
            self.claude_ids = json.loads(self.claude_ids_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.claude_ids = {}
        if not isinstance(self.claude_ids, dict):
            self.claude_ids = {}
        # Agent session id -> when each of the plugin's hooks last reached this server, for board.py doctor.
        self.hooks_seen = board_doctor.read_seen(data_dir.parent)
        # The session record (sessions.json, see board_doctor): per conversation id, its hooks, the folder and the
        # names its waiters listened under. Written beside claude_ids.json, which older servers still read.
        self.records = board_doctor.read_records(data_dir.parent)
        # Session name -> the conversation id of its waiter connected now, for a waiter that sent a plain id.
        self.waiter_ids = {}
        self.quiet_since = time.monotonic()
        # Called with each card a write moves into done (not a restore): the team link tells the hub (board_team.py).
        self.on_card_done = None
        self.teammates_end = lambda blocked_by: ""  # how a wait on a teammate's card ended (board_team.teammates_end)
        self.team_visibility = lambda: "public"  # the team's default (board_team.careful_visibility): what a card with no tick is
        self.team_key = lambda: ""  # the team the board is on (board_team.team_key), for a draft to a teammate
        # Called with each card a write deletes, a restore's too: the team link drops a hub track into it.
        self.on_card_deleted = None
        # Called after each batch, a restore's too, with the ids of the cards it touched (a card, its work record, or an
        # item through its card) and whether it was a restore: the team link marks them for sharing (board_team.py).
        self.on_write = None
        # What runs the turns of an agent that cannot wake by itself (board_driver.py). It looks after each batch.
        self.driver = None
        # The search by words that runs unseen (board_uses.Unseen). It looks after each batch.
        self.unseen = None
        # The sessions that are not on the board (board_connect.py).
        self.connect = None
        # Which sessions run an older Claude Code, and their restarts (board_restart.py).
        self.restarts = None
        self.usage = None           # what the usage panel shows (board_usage.py)
        self.minute_counted = {}    # page id -> time.monotonic() when its last minute of use was counted
        self.prompted = {}          # conversation id -> time.monotonic() of its last typed prompt, until it stops (tally_hook)
        # True while the team link waits on the hub for something that must not be dropped (a removal, a leave): the
        # server does not exit idle then.
        self.busy = None
        for name in COLLECTIONS:
            folder = data_dir / name
            folder.mkdir(parents=True, exist_ok=True)
            if name in PRIVATE_COLLECTIONS:
                os.chmod(folder, 0o700)
            for file in folder.glob("*.json"):
                doc = json.loads(file.read_text(encoding="utf-8"))
                self.docs[name][doc["id"]] = doc
        self.private_file = data_dir.parent / board_private.FILE
        self.private_boards, self.private_problem = board_private.read(self.private_file)  # which boards are private, and why that cannot be read
        if self.private_problem:
            self.private_boards = board_private.by_the_cards(self.docs, self.areas(), self.home_session())
        self.number_old_items()
        self.follow_home()
        self.commit([], restore=True, tabs=board_tabs.sessions_in((name, doc_id, doc) for name in ("streams", "meta") for doc_id, doc in self.docs[name].items()))

    def listing(self, collection):
        with self.lock:
            return sorted(self.docs[collection].values(), key=lambda doc: doc["id"])

    def get(self, collection, doc_id):
        with self.lock:
            return self.docs[collection].get(doc_id)

    # Writes. A batch is checked whole before anything is written, so it is applied all or nothing.

    def for_agents(self, collection):
        """This collection as an agent sees it: without the teammates' words the person has not passed on (board_passed.py)."""
        with self.lock:
            view = board_passed.View(self.docs)
            return [self.seen_by_agents(view, collection, doc) for doc in self.listing(collection)]

    @staticmethod
    def seen_by_agents(view, collection, doc):
        data = view.see(collection, doc["id"], doc["data"])
        return doc if data is doc["data"] else dict(doc, data=data)

    def write(self, writes, restore=False, by_session=False, by_page=False, boards=None, opened=None):
        """`by_session`: a session's write, so an item made for a card it gives to another session says so. `by_page`: a press of the person's on the board's page, which alone
        takes the private tick off a card (plan). `boards` and `opened`: see commit."""
        with self.lock:
            # Each write is checked against the cards as the writes before it in the batch leave them, so a batch can
            # renumber a card and its children together (see move_under_writes).
            planned, cards = [], dict(self.docs["streams"])
            made_before = [self.made_before(write) for write in writes]
            asked, writes = writes, [write for write, before in zip(writes, made_before) if not before]
            for write in writes:
                planned.append(self.plan(write, restore, cards, by_page))
                if planned[-1][0] == "streams":
                    collection, doc_id, doc = planned[-1]
                    if doc is None:
                        cards.pop(doc_id, None)
                    else:
                        cards[doc_id] = doc
            named = [(collection, doc_id.lower()) for collection, doc_id, _ in planned]
            if len(named) != len(set(named)):
                raise Refused(400, "a batch may name a document only once (ids that differ only in case count as one)")
            if not restore:
                planned = self.with_numbers(self.with_areas(board_agent_asks.with_push(self, board_waits.carried_on(self, self.with_read_digests(board_results.with_push(self, planned, now_iso()))), now_iso()), by_session))
                planned = self.with_private_kept(board_history.with_decisions(self, planned, board_waits.now_text()))
            held = {doc_id: doc["data"] for doc_id, doc in self.docs["streams"].items()} if any(doc is None for _, _, doc in planned) else {}
            gone = {doc_id: {"private": True, **{field: held[doc_id][field] for field in ("privateBy",) if field in held[doc_id]}} for collection, doc_id, doc in planned
                    if collection == "streams" and doc is None and doc_id in held and (held[doc_id].get("private") is True or board_share.private_above(doc_id, held, "public")[1])}
            self.commit(planned, restore, boards=boards, opened=opened)
            self.private_gone.update(gone)
            if restore:
                self.number_old_items()
            if restore or any(collection == "meta" and doc_id == board_areas.DOCUMENT for collection, doc_id, _ in planned):
                self.follow_home()
            made = iter(planned)
            return [dict(self.result(write["collection"], write["press"]), again=True) if before else self.result(*next(made)[:2]) for write, before in zip(asked, made_before)]

    def not_opened(self, writes):
        """What a command says of the cards that these writes would open to the team, if they could (board_share.with_tick)."""
        said = []
        for write in writes:
            data, doc_id = write.get("data"), str(write.get("doc_id", ""))
            if write.get("collection") != "streams" or write.get("op") not in ("set", "update", "add") or not isinstance(data, dict):
                continue
            doc = self.docs["streams"].get(doc_id)
            before = doc["data"] if doc else self.private_gone.get(doc_id, {})
            wanted = merge(before, data) if doc and write["op"] == "update" else data
            private = board_share.with_tick(before, wanted).get("private")
            name = board_waits.name_of(doc or {"id": doc_id or "the card", "data": data})
            if private is True and wanted.get("private") is not True:
                said.append(name + " stays private: only the person takes that off, on the board's page.")
            elif wanted.get("private") is False and private is not False:
                said.append(name + " does not become public: only the person does that, on the board's page.")
        return said

    def with_private_kept(self, planned):
        """The batch with a private tick for each card that was private only through a card above it, which this batch deletes or takes it
        away from, and a line in its chat that says so. Without it the card would be shared by nobody's word."""
        written = {doc_id: doc for collection, doc_id, doc in planned if collection == "streams"}
        held = self.docs["streams"]
        if not any(doc_id in held and (doc is None or doc["data"].get("parent") != held[doc_id]["data"].get("parent")) for doc_id, doc in written.items()):
            return planned
        before = {doc_id: doc["data"] for doc_id, doc in held.items()}
        docs = {doc_id: doc for doc_id, doc in dict(held, **written).items() if doc is not None}
        for card_id, hidden_by in board_share.left_open(before, {doc_id: doc["data"] for doc_id, doc in docs.items()}, self.team_visibility()).items():
            doc = docs[card_id]
            kept = dict(doc, data=dict(doc["data"], private=True), version=doc["version"] + (0 if card_id in written else 1))
            if card_id in written:
                planned = [(collection, doc_id, kept if (collection, doc_id) == ("streams", card_id) else other) for collection, doc_id, other in planned]
            else:
                planned = planned + [("streams", card_id, kept)]
            what = "which was deleted" if hidden_by not in docs else "and it is no longer under that card"
            line = {"stream": card_id, "item": "", "who": "board", "kind": "update", "at": now_iso(),
                    "text": "It was private through " + (label_of(before[hidden_by]) or hidden_by) + ", " + what + ". It stays private."}
            line_id = self.new_id("talk")
            planned = planned + [("talk", line_id, {"id": line_id, "data": line, "version": 1})]
        return planned

    def made_before(self, write):
        """Whether this `add` is a press of the person's (`press`, the page's id of it) that made its document already: a second
        press before the first answer, or one after an answer that was lost."""
        return write.get("op") == "add" and isinstance(write.get("press"), str) and write["press"] in self.docs.get(write.get("collection"), {})

    def result(self, collection, doc_id):
        """What a write answers for one document: its id and version, and an item's readable id as `ask`."""
        doc = self.docs[collection].get(doc_id)
        answer = {"id": doc_id, "version": doc["version"] if doc else None}
        if collection == "items" and doc:
            ask = board_items.ask_id(doc["data"], (self.docs["streams"].get(doc["data"].get("stream")) or {}).get("data"))
            if ask:
                answer["ask"] = ask
        return answer

    def areas(self):
        return board_areas.entries_of(self.docs["meta"].get(board_areas.DOCUMENT))

    def with_read_digests(self, planned):
        """A press of Read on a morning digest or a finished card, from the page or the phone: its item closes and its card
        is done and read, in the same batch, so no session wakes for it. With another ask open the card stays with the
        person, for that one. A press with words is a reply like any other. A
        teammate's note ends through board_team.done alone, which knows what the person wants to tell the sender."""
        written = {(collection, doc_id): doc for collection, doc_id, doc in planned}
        for (collection, item_id), doc in list(written.items()):
            if collection != "items" or doc is None or not board_items.is_read_ask(doc["data"]):
                continue
            item = doc["data"]
            card_id = item.get("stream")
            card = written.get(("streams", card_id)) or self.docs["streams"].get(card_id)
            pressed = item.get("status") == "answered" and item.get("choice") in (board_items.READ, "done") and not (item.get("reply") or item.get("files"))
            if not pressed or card is None:
                continue
            if board_waits.role_of(card) == "recipient":
                raise Refused(409, "a teammate's note asks first what to tell the sender: press Read on the board's page")
            now = now_iso()
            written[collection, item_id] = dict(doc, data=dict(item, status="closed", seenAt=now))
            version = card["version"] + (0 if ("streams", card_id) in written else 1)
            others = {**self.docs["items"], **{doc_id: doc for (name, doc_id), doc in written.items() if name == "items"}}
            waits = any(doc and doc["data"].get("stream") == card_id and doc["data"].get("status") == "open" and doc["data"].get("askedBy") != "you"
                        for doc in others.values())
            written["streams", card_id] = dict(card, data=dict(card["data"], state="you" if waits else "done", readAt=now), version=version)
        return [(collection, doc_id, doc) for (collection, doc_id), doc in written.items()]

    def with_areas(self, planned, by_session=False):
        """The batch with every card's owner and area in step (board_areas.keep_in_step): the cards it writes corrected,
        and after a change of the areas the cards that follow, with the item that wakes a session given cards."""
        cards = {doc_id: doc for collection, doc_id, doc in planned if collection == "streams"}
        written = [doc for collection, doc_id, doc in planned if collection == "meta" and doc_id == board_areas.DOCUMENT]
        before = self.areas()
        after = board_areas.entries_of(written[0]) if written else before
        if not (cards or written) or not (before or after):
            return planned
        changed, items = board_areas.keep_in_step(cards, self.docs["streams"], before, after, self.home_session(), datetime.now(timezone.utc))
        kept = [(collection, doc_id, changed.pop(doc_id, doc) if collection == "streams" else doc) for collection, doc_id, doc in planned]
        followers = [("streams", doc_id, doc) for doc_id, doc in changed.items()]
        items = [dict(item, bySession=True) for item in items] if by_session else items
        return kept + followers + [("items", item_id, {"id": item_id, "data": item, "version": 1})
                                   for item_id, item in ((self.new_id("items"), item) for item in items)]

    def with_numbers(self, planned):
        """The batch with the number of every item it writes (board_items), whatever the writer gave: the number the item
        has, else its card's next one, with the counter in the same batch. An item put on another card keeps its number
        when that card never gave it."""
        counters, before_counters = None, self.docs["meta"].get(board_items.COUNTERS)
        numbered = []
        for collection, doc_id, doc in planned:
            if collection == "items" and doc is not None:
                stored = (self.docs["items"].get(doc_id) or {"data": {}})["data"]
                stream, n = doc["data"].get("stream"), stored.get("n")
                if stored.get("stream") != stream or n is None:
                    if counters is None:
                        counters = board_items.counters_of(before_counters)
                    if isinstance(stream, str):
                        highest = board_items.highest_given(stream, counters, self.docs["items"].values())
                        n = n if n is not None and n > highest else highest + 1
                        counters[stream] = n
                    else:
                        n = None
                data = {key: value for key, value in doc["data"].items() if key != "n"}
                doc = dict(doc, data=data if n is None else dict(data, n=n))
            numbered.append((collection, doc_id, doc))
        if counters and counters != board_items.counters_of(before_counters):
            numbered.append(self.counters_doc(counters))
        return numbered

    def counters_doc(self, counters):
        before = self.docs["meta"].get(board_items.COUNTERS)
        return "meta", board_items.COUNTERS, {"id": board_items.COUNTERS, "data": {"last": counters}, "version": (before["version"] if before else 0) + 1}

    def number_old_items(self):
        """Numbers the items that have none: those from before 0.41.0, at the server's first start on them or after a
        restore, per card in the order they were created. Of two items with one number on a card, the later gets a new
        one. With none to number it writes nothing."""
        items = [doc for doc in self.docs["items"].values() if isinstance(doc["data"].get("stream"), str)]
        numbers = [(doc["data"]["stream"], doc["data"]["n"]) for doc in items if whole(doc["data"].get("n"))]
        old = [doc for doc in items if not whole(doc["data"].get("n"))]
        if len(numbers) != len(set(numbers)):
            old += board_items.doubled(board_items.creation_order(items, self.docs["talk"].values(), iso_utc))
        if not old:
            return
        counters = board_items.counters_of(self.docs["meta"].get(board_items.COUNTERS))
        highest = {card: board_items.highest_given(card, counters, self.docs["items"].values()) for card in {doc["data"]["stream"] for doc in old}}
        planned = []
        for doc in board_items.creation_order(old, self.docs["talk"].values(), iso_utc):
            card = doc["data"]["stream"]
            highest[card] += 1
            planned.append(("items", doc["id"], {"id": doc["id"], "data": dict(doc["data"], n=highest[card]), "version": doc["version"] + 1}))
        self.commit(planned + [self.counters_doc(dict(counters, **highest))], restore=True)

    def follow_home(self):
        """The areas of the home session follow it to a new name (board.json's `session`). meta/homeSession keeps the name
        they were last written for; a board without areas has none. No session wakes: the cards are whose they were."""
        with self.lock:
            home, record, before = self.home_session(), self.docs["meta"].get(board_areas.HOME), self.areas()
            known = record["data"].get("name") if record else None
            if not before or not home or known == home:
                return
            planned = [("meta", board_areas.HOME, {"id": board_areas.HOME, "data": {"name": home}, "version": (record["version"] if record else 0) + 1})]
            after = [dict(entry, session=home) if entry["session"] == known else entry for entry in before]
            if known and after != before:
                areas = self.docs["meta"][board_areas.DOCUMENT]
                changed, _ = board_areas.keep_in_step({}, self.docs["streams"], before, after, home, datetime.now(timezone.utc))
                planned.append(("meta", board_areas.DOCUMENT, dict(areas, data={"areas": after}, version=areas["version"] + 1)))
                planned += [("streams", doc_id, doc) for doc_id, doc in changed.items()]
            self.commit(planned, restore=True)

    def tabs(self):
        """The sessions whose tab the board keeps (board_tabs)."""
        return board_tabs.sessions_of(self.docs["meta"].get(board_tabs.DOCUMENT))

    def with_tabs(self, planned, sessions):
        """The batch with meta/tabs, when it or `sessions` give a session a tab that has none yet."""
        given = [doc for collection, doc_id, doc in planned if collection == "meta" and doc_id == board_tabs.DOCUMENT]  # a restore's
        kept = board_tabs.sessions_of(given[0]) if given else self.tabs()
        connected = self.connect.connected_names() if self.connect else []
        after = sorted((set(kept) | board_tabs.sessions_in(planned) | set(sessions) | set(connected)) - {self.home_session()})
        if after == sorted(kept):
            return planned
        return [entry for entry in planned if entry[:2] != ("meta", board_tabs.DOCUMENT)] + [self.tabs_doc(after)]

    def tabs_doc(self, sessions):
        before = self.docs["meta"].get(board_tabs.DOCUMENT)
        return "meta", board_tabs.DOCUMENT, {"id": board_tabs.DOCUMENT, "data": {"sessions": sessions}, "version": (before["version"] if before else 0) + 1}

    def with_private_boards(self, planned, restore, boards, opened):
        """(the batch with every card's tick as its board wants it, which boards are private after it): see board_private.py."""
        given = [doc for collection, doc_id, doc in planned if collection == "meta" and doc_id == board_areas.DOCUMENT]
        before, home, was = self.areas(), self.home_session(), self.private_boards
        after = board_areas.entries_of(given[0]) if given else before
        held = board_private.followed(was if boards is None else boards, after, home)
        if restore and not self.private_file.exists():
            held = board_private.told_by_a_snapshot(held, planned, after, home)
        planned, left = board_private.settle(planned, self.docs["streams"], was, held, before, after, home, opened or {}, restore or bool(given) or held != was)
        for card_id, board in left.items():
            line_id = self.new_id("talk")
            line = {"stream": card_id, "item": "", "who": "board", "kind": "update", "at": now_iso(), "text": board_private.line_of(board)}
            planned.append(("talk", line_id, {"id": line_id, "data": line, "version": 1}))
        return planned, held

    def keep_private_boards(self, held):
        """The file goes first, before the cards: after a stop in between, the next start ticks what is missing and opens nothing. One that cannot be read stays as
        it is until the person says how to go on."""
        if held != self.private_boards and not self.private_problem:
            board_team.private_write(self.private_file, held)

    def write_private_boards_anew(self):
        """The person's Go on (board_private.go_on). The file that could not be read stays beside it."""
        with self.lock:
            if self.private_problem:
                try:
                    with contextlib.suppress(FileNotFoundError):
                        board_platform.replace(self.private_file, self.private_file.with_name(board_private.FILE + ".broken"))
                    board_team.private_write(self.private_file, self.private_boards)
                except OSError as error:
                    raise Refused(500, "not written: " + str(error)) from error
                self.private_problem = ""
                self.announce_listening()

    def tally(self, stat, n=1, **attrs):
        """A usage counter of this board (board_stats.py)."""
        board_stats.count(self.data_dir.parent, stat, n, **attrs)

    def tally_batch(self, changes):
        """The usage counters that show in a written batch: changes are (collection, document before or None, document after or None)."""
        for collection, before, doc in changes:
            if doc is None:
                continue
            data, old = doc["data"], before["data"] if before else {}
            if collection == "items" and before is None and data.get("askedBy") not in ("you", "team"):
                self.tally("rb.ask.created", kind=board_stats.ask_kind(data.get("kind")))
            elif collection == "items" and before and board_stats.closed_unanswered(old, data):
                self.tally("rb.ask.closed_unanswered", kind=board_stats.ask_kind(data.get("kind")))
            elif collection == "streams" and before:
                if data.get("state") == "done" and old.get("state") != "done" and (old.get("goesBackTo") or {}).get("state") != "done":  # not done a second time
                    talk = [line["data"] for line in self.docs["talk"].values() if line["data"].get("stream") == doc["id"]]
                    attrs = board_stats.done_after(data, talk, datetime.now(timezone.utc))
                    if attrs:
                        self.tally("rb.card.done_after", **attrs)
                if old.get("onIce") and not data.get("onIce"):
                    self.tally("rb.card.ice", action="off")
                if data.get("shareAnyway") and data["shareAnyway"] != old.get("shareAnyway"):
                    self.tally("rb.team.sharing_actions", action="share_anyway")
            elif collection == "meta" and doc["id"] == "compact":
                for field, step in (("request", "asked"), ("handled", "handled")):
                    if whole(data.get(field)) and data[field] > (old[field] if whole(old.get(field)) else 0):
                        self.tally("rb.model.compacts", step=step)

    def held(self, writes):
        """{(collection, id): data} of the documents these writes name, as they are before the write."""
        with self.lock:
            return {(w.get("collection"), w.get("doc_id")): self.docs[w["collection"]][w["doc_id"]]["data"] for w in writes
                    if w.get("collection") in COLLECTIONS and w.get("doc_id") in self.docs[w["collection"]]}

    def tally_page(self, writes, results, held):
        """Counts what the person did in a batch of the page (board_stats.page_batch). `held`: self.held, from before the write."""
        with self.lock:
            changes = [(w["collection"], r["id"], held.get((w["collection"], w.get("doc_id"))), (self.docs[w["collection"]].get(r["id"]) or {}).get("data"))
                       for w, r in zip(writes, results) if not r.get("again")]
            cards = {doc_id: doc["data"] for doc_id, doc in self.docs["streams"].items()}
            items = [doc["data"] for doc in self.docs["items"].values()]
        for stat, attrs in board_stats.page_batch(changes, cards, items):
            self.tally(stat, **attrs)

    def tally_agent(self, name):
        """An agent worked on the board today: counted once a day each."""
        board_stats.count_once_a_day(self.data_dir.parent, "rb.snap.agents_used", agent=board_stats.agent_name(name))

    def tally_hook(self, sid, event, continued=False):
        """The turns and typed prompts that the hooks of the conversations tell of, and the seconds from a prompt to its stop. `continued`:
        a stop of a turn that a Stop hook made go on, which was counted at its first stop."""
        with self.lock:
            name = board_stats.agent_name((self.hooks_seen.get(sid) or {}).get("agent"))
            self.tally_agent(name)
            if event == "prompt" and not (self.driver and self.driver.turns_now(sid)):  # the board's own turn was not typed
                self.tally("rb.model.prompts_typed", agent=name)
                self.prompted[sid] = time.monotonic()
            elif event == "stop" and not continued:
                self.tally("rb.model.turns", agent=name)
                began = self.prompted.pop(sid, None)
                if began is not None and time.monotonic() - began <= board_stats.MOST_BUSY_SECONDS:
                    self.tally("rb.model.busy_seconds", round(time.monotonic() - began), agent=name)

    def count_idle_pages(self):
        """Once a minute: a minute for each page that is open but hidden or untouched."""
        with self.lock:
            now = time.monotonic()
            idle = self.count("page") - sum(1 for until in self.presence.values() if until > now)
        if idle > 0:
            self.tally("rb.use.page_open_minutes_idle", idle)
        self.count_pages()

    def count_pages(self):
        with self.lock:
            board_stats.count_day_maximum(self.data_dir.parent, "rb.use.pages_max", self.count("page"))

    def count_not_listening(self):
        """Once a minute: a busy session whose waiter is gone. Counted once a day for the board, so a restart does not count it again."""
        quiet = board_stats.not_listening(self.busy_sessions(), self.waiting_sessions(), self.driver.driven_names() if self.driver else [],
                                          self.heard(), datetime.now(timezone.utc), board_doctor.BUSY_AWAY)
        if quiet:
            board_stats.count_once_a_day(self.data_dir.parent, "rb.health.not_listening")

    def not_answered(self, item_ids):
        """{id: status} of those of these items that stand on the board and are not answered."""
        with self.lock:
            return {item_id: self.docs["items"][item_id]["data"].get("status") for item_id in item_ids
                    if isinstance(item_id, str) and item_id in self.docs["items"] and self.docs["items"][item_id]["data"].get("status") != "answered"}

    def tally_answered(self, waiting, channel):
        """Counts those of `waiting` (not_answered, from before the write) that are answered now. A press of Read is answered and closed in one
        batch (with_read_digests): an ask that was open and is closed with that choice counts too."""
        with self.lock:
            for item_id, before in waiting.items():
                data = self.docs["items"].get(item_id, {}).get("data", {})
                pressed = before == "open" and data.get("status") == "closed" and data.get("choice") in (board_items.READ, "done")
                if (data.get("status") == "answered" or pressed) and data.get("askedBy") != "you":
                    self.tally("rb.ask.answered", kind=board_stats.ask_kind(data.get("kind")), channel=channel)

    def tally_minute(self, page):
        """A minute of use, once a minute for each page: the page says it is in use that often, and once more after a reconnect."""
        with self.lock:
            now = time.monotonic()
            if page not in self.minute_counted or now - self.minute_counted[page] >= 55:  # 55: the page's minute, less the way here
                self.minute_counted[page] = now
                self.tally("rb.use.minutes")
                self.tally("rb.use.view_minutes", view=self.presence_tabs.get(page) or "board")

    def commit(self, planned, restore, tabs=(), boards=None, opened=None):
        """Writes the planned documents, all of them or none, and tells the open streams and the team link. `tabs`: sessions
        that get a tab without a document, as one whose waiter connects does. `boards`: which boards are private from now on, and `opened`: the cards
        whose tick of their board comes off, both by the person's press on the page."""
        with self.lock:
            planned, held = self.with_private_boards(planned, restore, boards, opened)
            if not restore:
                planned = board_private.mark_history(planned, self.docs["streams"], self.team_visibility)
            planned = self.with_tabs(planned, tabs)
            done, was = [], self.private_boards
            try:
                self.keep_private_boards(held)
                self.private_boards = held
                for collection, doc_id, doc in planned:
                    done.append((collection, doc_id, self.docs[collection].get(doc_id)))
                    self.persist(collection, doc_id, doc)
            except OSError as error:
                self.put_back(done)
                self.private_boards = was
                if held != was and not self.private_problem:
                    with contextlib.suppress(OSError):
                        board_team.private_write(self.private_file, was)
                raise Refused(500, "the batch was not applied: " + str(error)) from error
            if not restore:
                self.tally_batch([(collection, before, doc) for (collection, _, before), (_, _, doc) in zip(done, planned)])
            for collection in dict.fromkeys(collection for collection, _, _ in planned if collection in SNAPSHOT_COLLECTIONS):
                self.broadcast_docs(collection)
            if held != was and self.streams:
                self.announce_listening()  # which boards are private goes to the pages with it
            if any(collection == board_work.COLLECTION for collection, _, _ in planned):
                text = self.work_event()
                for role, _, stream in self.streams:
                    if role == "page":
                        stream.put(text)
            for collection, _, doc in planned:
                if collection == "talk" and doc and isinstance(doc["data"].get("sid"), str):
                    self.works_again(doc["data"]["sid"], doc["data"].get("sidAt"))
            finished = [doc for (collection, _, before), (_, _, doc) in zip(done, planned)
                        if collection == "streams" and doc and doc["data"].get("state") == "done" and (before or {"data": {}})["data"].get("state") != "done"]
            if self.on_card_done and not restore:
                for doc in finished:
                    self.on_card_done(doc)
            if self.on_card_deleted:
                for (collection, _, before), (_, _, doc) in zip(done, planned):
                    if collection == "streams" and before and doc is None:
                        self.on_card_deleted(before)
            if self.on_write:
                touched = set()
                for (collection, doc_id, before), (_, _, doc) in zip(done, planned):
                    if collection in ("streams", board_work.COLLECTION):
                        touched.add(doc_id)
                    elif collection == "items":
                        touched |= {version["data"]["stream"] for version in (before, doc) if version and isinstance(version["data"].get("stream"), str)}
                    elif collection == "talk" and doc and str(doc["data"].get("stream")).startswith(board_ask.ID):
                        touched.add(doc["data"]["stream"])  # an answer on a discussion, which the pages and the phone hear of
                if touched:
                    try:
                        self.on_write(touched, restore)
                    except Exception as error:  # the batch is written; sharing catches up at the next reconcile
                        print("The team link missed a write: " + repr(error), file=sys.stderr, flush=True)
            if self.driver:
                self.driver.changed.set()
            if self.unseen and not restore:
                self.unseen.look([(collection, before, doc) for (collection, _, before), (_, _, doc) in zip(done, planned)])

    def plan(self, write, restore=False, cards=None, by_page=False):
        """The document one write leads to, or None for a delete. Refuses a bad write or a stale if_version. A restore
        skips the parking, schedule and result card checks, since a snapshot keeps cards as they were saved. The private tick of a card
        stays, a restore's write included, unless the person takes it off on the page (`by_page`)."""
        op, collection = write.get("op"), write.get("collection")
        if collection not in COLLECTIONS:
            raise Refused(400, "unknown collection: " + str(collection))
        press = write.get("press") if op == "add" else None
        if press is not None and not (isinstance(press, str) and PRESS.fullmatch(press)):
            raise Refused(400, "press is the page's id of a press: 24 of 0-9 and a-f")
        doc_id = press or (self.new_id(collection) if op == "add" else str(write.get("doc_id", "")))
        if not DOC_ID.match(doc_id):
            raise Refused(400, "bad document id: " + json.dumps(doc_id))
        current = self.docs[collection].get(doc_id)
        twin = self.case_twin(collection, doc_id)
        if current is None and twin and op != "delete":
            raise Refused(409, collection + "/" + twin + " exists already. An id that differs only in case would share its file.")
        expected = write.get("if_version")
        if expected is not None and (current is None or current["version"] != expected):
            found = current["version"] if current else "none"
            raise Refused(409, collection + "/" + doc_id + " is at version " + str(found) + ", not " + str(expected) + ". Read it again.")
        if op == "delete":
            if collection == "meta" and doc_id in (board_items.COUNTERS, board_areas.HOME, board_tabs.DOCUMENT):
                raise Refused(400, "meta/" + doc_id + " is written by the board's server only")
            return collection, doc_id, None
        data = write.get("data")
        if not isinstance(data, dict):
            raise Refused(400, "data must be a JSON object")
        if op == "update":
            if current is None:
                raise Refused(404, "no document " + collection + "/" + doc_id + " to update")
            data = merge(current["data"], data)
        elif op not in ("set", "add"):
            raise Refused(400, "unknown op: " + str(op))
        if collection == "streams" and not by_page:
            data = board_share.with_tick(current["data"] if current else self.private_gone.get(doc_id, {}), data)
            if current or not restore:
                data = board_backlog.keep_from_team(current["data"] if current else {}, data)
        # meta/order is the page's manual order of the cards: one field, `ids`, the card ids top first.
        if collection == "meta" and doc_id == "order" and not is_card_order(data):
            raise Refused(400, "meta/order holds only ids, a list of card ids")
        # meta/sessionLabels holds the labels the person gave the session tabs on the page.
        if collection == "meta" and doc_id == "sessionLabels" and not is_session_labels(data):
            raise Refused(400, "meta/sessionLabels holds only labels, at most 200 session names each with a label of 1 to 20 characters")
        # meta/areas holds the areas and the session behind each (see board_areas).
        if collection == "meta" and doc_id == board_areas.DOCUMENT and not restore and board_areas.areas_problem(data):
            raise Refused(400, board_areas.areas_problem(data))
        # meta/itemNumbers holds the highest item number each card gave. The server writes it, and a restore.
        if collection == "meta" and doc_id == board_items.COUNTERS and not (restore and board_items.is_counters(data)):
            raise Refused(400, "meta/itemNumbers is written by the board's server only")
        if collection == "meta" and doc_id == board_areas.HOME and not restore:
            raise Refused(400, "meta/homeSession is written by the board's server only")
        if collection == "meta" and doc_id == board_tabs.DOCUMENT and not restore:
            raise Refused(400, "meta/tabs is written by the board's server only")
        # A state the board does not know is refused, but on a card that has it already, whose other fields stay writable.
        if collection == "streams" and not restore and "state" in write["data"] and state_problem(data["state"]):
            if not current or data["state"] != current["data"].get("state"):
                raise Refused(400, collection + "/" + doc_id + ": " + state_problem(data["state"]))
        # Only a write that sets the state to parked is checked, so the page's own writes and cards already parked
        # keep working.
        if collection == "streams" and not restore and write["data"].get("state") == "parked":
            # A card that was the person's goes back to the park it had, also when its date passed meanwhile: it then falls due.
            goes_back = current and current["data"].get("state") == "you" and "due" not in write["data"] and data.get("dueHandled") != data.get("due")
            if not parkable(data) or (iso_utc(data["due"]) <= datetime.now(timezone.utc) and not goes_back):
                raise Refused(400, collection + "/" + doc_id + ": a parked card needs waitingOn (what it waits on), due (an ISO UTC time in the future, such as 2026-12-09T08:00:00Z) and atDue (check or ask)")
        # Likewise a write that sets the state to blocked: a blocked card names who or what it waits on.
        if collection == "streams" and not restore and write["data"].get("state") == "blocked" and not blocked_ok(data):
            raise Refused(400, collection + "/" + doc_id + ": a blocked card needs blocked, who or what it waits on (such as \"Waiting on Iris\")")
        # A write that touches a card's schedule or its number under a parent is checked, so a bad schedule or a
        # number that names no card is never stored.
        if collection == "streams" and not restore and data.get("repeat") is not None and "repeat" in write["data"]:
            problem = repeat_problem(data["repeat"])
            if problem:
                raise Refused(400, collection + "/" + doc_id + ": " + problem)
        if collection == "streams" and not restore and any(key in write["data"] for key in ("no", "sub", "parent")):
            problem = child_problem(data, self.docs["streams"] if cards is None else cards)
            if problem:
                raise Refused(400, collection + "/" + doc_id + ": " + problem)
        # A write of a card's blocks (its Summary tab) stamps when they were written, so `board.py check` can
        # tell a card whose blocks fell behind its transcript. A restore keeps the snapshot's stamp.
        if collection == "streams" and not restore and "blocks" in write["data"]:
            data = dict(data, blocksAt=datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"))
            # And when the write before had something that this one has not, so `check` can remind of the History.
            if current and board_history.has_left(current["data"].get("blocks"), data.get("blocks")):
                data["blocksLeftAt"] = data["blocksAt"]
        # The History of a card only grows, whatever a write says of it (board_history.py).
        if collection == "streams" and not restore:
            data = board_history.kept(current["data"] if current else {}, data, write["data"], board_waits.now_text(), by_page)
        # A write that takes a card out of parking stamps when, so `board.py check` can tell a card that left parking
        # without a `resume` transcript line. A restore keeps the snapshot's stamp.
        if collection == "streams" and not restore and current and current["data"].get("state") == "parked" and data.get("state") != "parked":
            data = dict(data, unparkedAt=datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"))
        if collection == "streams" and not restore and current:
            data = board_waits.park_kept(current["data"], data, write["data"])
        # `doneBy` says that the person marked the card done (board_close.py), until it is open again, by whatever write.
        if collection == "streams" and not restore and data.get("state") != "done":
            data = {key: value for key, value in data.items() if key not in ("doneBy", "doneAt")}
        # `goesBackTo` says what a card was before a colleague's words brought it back (board_conversations.raised), until it is anything but the person's move.
        if collection == "streams" and not restore and "goesBackTo" in data and (data.get("state") != "you" or data.get("archived")):
            data = {key: value for key, value in data.items() if key != "goesBackTo"}
        # Only an archived card is on ice. One that comes back to the board, by whatever write, is off it, so that a later
        # archiving puts it in the archive, also when an older board brought it back and left the field.
        if collection == "streams" and not restore and "onIce" in data:
            was = current is not None and is_on_ice(current["data"])
            if not is_on_ice(data) or not (was or "onIce" in write["data"]):
                data = {key: value for key, value in data.items() if key != "onIce"}
        if collection == "items" and not restore:
            data = self.with_team(data, write["data"])
        version = (current["version"] if current else 0) + 1
        return collection, doc_id, {"id": doc_id, "data": data, "version": version}

    def with_team(self, data, written):
        """An ask's draft for teammates is kept with the team it was written in, `toTeam`, since the ids in `to` are a team's own.
        A write that leaves a receiver named before as it is, on the ask or on a note, leaves the team as it is too."""
        if not board_notes.names_receivers(data):
            return dict(data, toTeam=None) if "to" in written else data
        named_now = ("to" in written or not board_notes.names_someone(data.get("to"))) and ("blocks" in written or not board_notes.names_receivers(dict(data, to=None)))
        return dict(data, toTeam=self.team_key()) if named_now else data

    def new_id(self, collection):
        while True:
            doc_id = "".join(secrets.choice(ID_LETTERS) for _ in range(20))
            if doc_id not in self.docs[collection] and not self.case_twin(collection, doc_id):
                return doc_id

    def case_twin(self, collection, doc_id):
        """An existing id equal to this one except for case. The Mac's file system would give both one file."""
        lowered = doc_id.lower()
        return next((other for other in self.docs[collection] if other != doc_id and other.lower() == lowered), None)

    def persist(self, collection, doc_id, doc):
        """Writes the file first, then memory, so a failed write leaves memory as it was."""
        path = self.data_dir / collection / (doc_id + ".json")
        if doc is None:
            path.unlink(missing_ok=True)
            self.docs[collection].pop(doc_id, None)
            return
        temporary = path.with_name(path.name + ".tmp")
        # The files of turns and answers are created readable by the owner only, where the system has such modes.
        mode = 0o600 if collection in PRIVATE_COLLECTIONS else 0o666
        temporary.unlink(missing_ok=True)
        with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "w", encoding="utf-8") as file:
            file.write(json.dumps(doc, indent=2, ensure_ascii=False))
        board_platform.replace(temporary, path)
        self.docs[collection][doc_id] = doc

    def put_back(self, done):
        """Puts back the documents a failed batch had already written, newest first."""
        for collection, doc_id, previous in reversed(done):
            try:
                self.persist(collection, doc_id, previous)
            except OSError:
                pass

    # Leases: the page holds one on meta/board for a second while it takes a card number.

    def note_turn(self, sid):
        """A turn began in this conversation that no prompt of the person began, as when its waiter woke it."""
        with self.lock:
            entry = self.records.get(sid) if isinstance(sid, str) else None
            if entry is not None:
                board_restart.note(entry, "turn", {}, datetime.now(timezone.utc))
                works_again = entry.pop("stopped", None)
                board_doctor.write_records(self.data_dir.parent, self.records, set(self.waiter_ids.values()))
                if works_again:
                    self.announce_listening()

    def note_hook(self, sid, event, agent_name=None, folder=None, session=None, said=None):
        """A hook of this agent session reached the server (see board_doctor). The hook names its agent; a turn does
        not, and keeps the one noted before, else this server's. The hook's folder and that folder's session name go
        into the session record; a hook older than the record sends neither. A sighting that gives the record a hook
        time it did not have (the conversation's first start, prompt or stop here) is announced to the streams, so an
        open page drops its "no hooks" mark, and so is the first one after a stop; later sightings of the same hook are not,
        to spare an event per turn. `said`: the hook's whole input, with what it says of the session's work (board_restart.note)."""
        if not isinstance(sid, str) or not board_hooks.SESSION_ID.match(sid) or event not in board_doctor.EVENTS:
            raise Refused(400, "a sighting is {sid, event, agent}, with an agent session id and an event of " + ", ".join(board_doctor.EVENTS))
        if agent_name not in agent.AGENTS:
            agent_name = None
        with self.lock:
            agent_name = agent_name or (self.hooks_seen.get(sid) or {}).get("agent") or agent.current().NAME
            now = datetime.now(timezone.utc)
            held = self.records.get(sid) or {}
            first = not held.get(event) or bool(held.get("stopped"))
            board_doctor.note_hook(self.data_dir.parent, self.hooks_seen, sid, event, agent_name, now)
            board_doctor.note_sighting(self.records, sid, event, agent_name, folder, session, now)
            if said is not None:
                board_restart.note(self.records[sid], event, said, now)
            if self.connect:
                self.connect.is_heard(sid)
            board_doctor.write_records(self.data_dir.parent, self.records, set(self.waiter_ids.values()))
            if first:
                self.announce_listening()  # under the lock, as open_stream and close_stream do, so no older list follows a newer one

    def take_stops(self):
        """Reads the stops the hooks left (board_stops) into the session record, of the conversations it knows, unless the
        conversation was heard after. The pages learn of a change at once."""
        with self.lock:
            changed = False
            for stop in board_stops.take_in(self.data_dir.parent):
                self.prompted.pop(stop.get("sid"), None)  # the turn ended without a Stop hook: its time is not a turn's
                entry = self.records.get(stop.get("sid"))
                if entry is None:
                    continue
                board_stops.note(entry, stop)
                self.tally("rb.model.turn_errors", category=board_stats.error_category(stop.get("error")))
                changed = True
                if any(board_stops.is_after(at, entry["stopped"]) for at in self.heard_times(stop["sid"], entry)):
                    entry.pop("stopped")
            if changed:
                self.keep_records()

    def heard_times(self, sid, entry):
        """When a conversation was heard: its hooks, and the lines it wrote on the board."""
        return [entry.get(event) for event in board_doctor.EVENTS] + [doc["data"].get("sidAt") for doc in self.docs["talk"].values() if doc["data"].get("sid") == sid]

    def works_again(self, sid, at):
        """The conversation wrote on the board, or started a waiter, at this time: when that is after it stopped, it works again."""
        entry = self.records.get(sid)
        if entry and entry.get("stopped") and board_stops.is_after(at, entry["stopped"]):
            entry.pop("stopped")
            self.keep_records()

    def keep_records(self):
        board_doctor.write_records(self.data_dir.parent, self.records, set(self.waiter_ids.values()))
        self.announce_listening()

    def doctor(self, project, version):
        """board_doctor's lines for the home session, as the server sees them, and the sessions whose hooks it saw."""
        adapter = agent.current()
        answer = {"version": version, "pages": self.count("page"), "sessions": self.waiting_sessions(), "heard": self.heard(),
                  "busy": self.busy_sessions(), "driven": self.driver.driven_names() if self.driver else [],
                  "explain": board_explain.for_page(self), "phone": self.phone_view()}
        with self.lock:
            seen = json.loads(json.dumps(self.hooks_seen))
        return {"agent": adapter.DISPLAY_NAME,
                "lines": board_doctor.report(adapter, project, True, answer, seen, self.home_session(), "", version),
                "sessions": self.session_rows()}

    def session_rows(self):
        """board_doctor.session_report's rows (one per session name and conversation, the home session first), each
        with its agent's name and the command that resumes the conversation."""
        with self.lock:
            seen, records = json.loads(json.dumps(self.hooks_seen)), json.loads(json.dumps(self.records))
            names = {claude_id: name for name, claude_id in self.claude_ids.items()
                     if isinstance(claude_id, str) and board_hooks.SESSION_ID.match(claude_id)}
            waiter_ids = dict(self.waiter_ids)
        rows = board_doctor.session_report(agent.current(), seen, self.waiting_sessions(), names, records, self.home_session(),
                                           waiter_ids)
        for row in rows:
            row.update(resume_fields(row["sid"], row["agent"], (records.get(row["sid"]) or {}).get("folder") or row["folder"]))
        return rows

    def records_for_page(self):
        """The session record as the page reads it: each conversation with its agent's name and resume command, its
        hook times, filled from the sightings (hooks_seen.json) where the record has none, as board_doctor's session
        rows are, and under each name whether that conversation's waiter listens now. `stopped`: board_stops.for_page."""
        with self.lock:
            records, connected = json.loads(json.dumps(self.records)), dict(self.waiter_ids)
            seen = json.loads(json.dumps(self.hooks_seen))
        for sid, entry in records.items():
            entry.update({event: entry.get(event) or (seen.get(sid) or {}).get(event) for event in board_doctor.EVENTS
                          if entry.get(event) or (seen.get(sid) or {}).get(event)})
            if entry.get("stopped"):
                entry["stopped"] = board_stops.for_page(entry["stopped"])
            names = {name: held for name, held in (entry.get("names") or {}).items() if isinstance(held, dict)}
            folders = [held["folder"] for held in names.values() if held.get("folder")]
            entry.update(resume_fields(sid, entry.get("agent"), entry.get("folder") or (folders[0] if folders else None)))
            if entry["drive"] and entry.get("folderSession") and not self.may_run(entry["folderSession"], entry.get("agent")):
                entry["drive"] = None  # the page would say that the board starts it on a card of another agent's session
            for name, held in names.items():
                held["listening"] = connected.get(name) == sid
            entry["names"] = names
            for key in board_restart.PRIVATE:
                entry.pop(key, None)
        return records

    def may_run(self, session, agent_name):
        import board_home
        with self.lock:
            return board_home.may_run(self, session, agent.AGENTS.get(agent_name))

    def busy_sessions(self):
        """The sessions the page counts as busy, for doctor's "not listening" rule (board_doctor.busy_sessions)."""
        with self.lock:
            cards = [dict(doc["data"], id=doc["id"]) for doc in self.docs["streams"].values()]
            items = [doc["data"] for doc in self.docs["items"].values()]
        return board_doctor.busy_sessions(cards, items, self.home_session())

    def acquire(self, collection, doc_id, holder, ttl_ms):
        key, now = collection + "/" + doc_id, time.monotonic()
        with self.lock:
            current = self.leases.get(key)
            if current and current[0] != holder and current[1] > now:
                return False
            self.leases[key] = (holder, now + ttl_ms / 1000)
            return True

    # Event streams. A new stream gets every collection first, then each change as it happens.

    def open_stream(self, role, session, claude_id="", folder=None, started=None, process=None):
        """`started`: when the waiter's process started, which tells a new one from one that only connects again. `process`: the pid of
        the agent it runs under. Refuses a waiter whose session name already listens. The check and the registration share one lock hold,
        so two waiters that connect at once cannot both get in. A waiter's Claude Code session id is kept for its
        session name, and the session record notes the waiter's name and folder under that id."""
        stream = queue.Queue()
        process = [process, board_platform.started(process)] if process and board_platform.process_alive(process) else None
        with self.lock:
            if role == "waiter" and self.connect:
                self.connect.refuse_another(session, claude_id, process)
            if role == "waiter" and session in self.waiting_sessions():
                raise Refused(409, "a session named " + json.dumps(session) + " already listens on this board")
            if role == "phone" and self.count("phone"):
                raise Refused(409, "a session reads the phone page already")
            if role == "waiter" and self.ends_at_once(session, claude_id, process):
                stream.put(event_text("tabclosed", {}))
                return stream  # it is not one of the streams, so the name stays free for another session
            if role == "waiter" and board_hooks.SESSION_ID.match(claude_id) and session:
                previous = self.claude_ids.get(session)
                board_doctor.note_waiter(self.records, claude_id, session, folder, previous, agent.current().NAME, datetime.now(timezone.utc))
                if self.connect:
                    self.connect.listens(session, claude_id, process)
                board_doctor.write_records(self.data_dir.parent, self.records, set(self.waiter_ids.values()))
                self.waiter_ids[session] = claude_id
                self.works_again(claude_id, started)
            if role == "waiter" and claude_id and self.claude_ids.get(session) != claude_id:
                self.claude_ids[session] = claude_id
                temporary = self.claude_ids_file.with_name(self.claude_ids_file.name + ".tmp")
                try:
                    temporary.write_text(json.dumps(self.claude_ids), encoding="utf-8")
                    board_platform.replace(temporary, self.claude_ids_file)
                except OSError:
                    pass  # kept in memory until the server ends
            if role == "waiter" and session:
                self.commit([], restore=False, tabs=[session])
            # A waiter learns at once whether the board page is in use, so a reconnected waiter knows it.
            if role in ("waiter", "phone"):
                stream.put(event_text("presence", {"active": self.in_use}))
            for name in SNAPSHOT_COLLECTIONS:
                stream.put(self.docs_event(name, role))
            if role == "page":
                stream.put(self.work_event())
            self.streams.append((role, session, stream))
            self.announce_listening()
            self.note_phone_helper()
            if role == "page":
                self.count_pages()
        return stream

    def close_stream(self, stream):
        with self.lock:
            for role, session, open_one in self.streams:
                if open_one is stream and role == "waiter":
                    self.waiter_heard[session] = now_iso()
                    if session in self.waiter_ids:
                        board_doctor.note_waiter_left(self.records, self.waiter_ids.pop(session), session, datetime.now(timezone.utc))
                        board_doctor.write_records(self.data_dir.parent, self.records, set(self.waiter_ids.values()))
            self.streams = [entry for entry in self.streams if entry[2] is not stream]
            self.announce_listening()
            self.note_phone_helper()
            if not self.streams:
                self.quiet_since = time.monotonic()

    def end_waiter(self, session):
        """Sends `tabclosed` to the waiter of that session, which then ends. When none is connected (a waiter
        reconnects after each wake), the session is marked for END_MARK_SECONDS, and its next waiter ends as it
        connects (ends_at_once). The board no longer keeps its tab (board_tabs). Never the home session or an unnamed one. True when a
        connected waiter was told."""
        if not session or session == self.home_session():
            raise Refused(409, "the home session's waiter, or one without a name, is not ended from the page")
        running = [entry["name"] for entry in self.areas() if entry["session"] == session]
        if running:
            raise Refused(409, "the session still runs " + ", ".join(running) + ": close them or give them to another session first")
        with self.lock:
            found = [stream for role, name, stream in self.streams if role == "waiter" and name == session]
            for stream in found:
                stream.put(event_text("tabclosed", {}))
            had_it = self.connect.tab_closed(session) if self.connect else self.claude_ids.get(session, "")
            self.end_marks.pop(session, None)
            if not found:
                self.end_marks[session] = time.monotonic() + END_MARK_SECONDS, had_it
            if session in self.tabs():
                self.commit([self.tabs_doc([name for name in self.tabs() if name != session])], restore=False)
            return bool(found)

    def ends_at_once(self, session, claude_id, process):
        """Whether a waiter that connects is the one an end mark waits for: of the conversation whose tab the person closed, or of the
        one that followed it in the same process (/clear). A waiter without an id is taken for it. The mark counts once."""
        until, marked = self.end_marks.get(session, (0, ""))
        if until > time.monotonic() and claude_id and claude_id != marked and not (self.connect and self.connect.follows(claude_id, marked, process)):
            return False
        self.end_marks.pop(session, None)
        return until > time.monotonic()

    def note_phone_helper(self):
        """Keeps on meta/mirror whether the helper's waiter is connected and when that changed (board_phone.helper_alive),
        so the pages and the home session's waiter hear of it. Also run by the presence timer, for a server that ended with
        one connected."""
        with self.lock:
            doc, listening = self.docs["meta"].get("mirror"), self.count("phone") > 0
            if doc and bool(doc["data"].get("helperListening")) != listening:
                self.write([{"op": "update", "collection": "meta", "doc_id": "mirror", "data": {"helperListening": listening, "helperHeard": now_iso()}}])

    def phone_view(self):
        """board_phone_helper.view of the phone page's helper, for the doctor."""
        doc = self.get("meta", "mirror")
        return board_phone_helper.view(doc["data"], datetime.now(timezone.utc)) if doc else None

    def heard(self):
        """{session: when its waiter was last heard}: now for a waiter connected, else the newest of the session
        record's time and of when its stream closed on this server (a waiter older than the record sends no id)."""
        with self.lock:
            heard = dict(self.waiter_heard)
            for entry in self.records.values():
                for name, held in (entry.get("names") or {}).items():
                    if isinstance(held, dict) and isinstance(held.get("heard"), str) and held["heard"] > heard.get(name, ""):
                        heard[name] = held["heard"]
            heard.update({session: now_iso() for session in self.waiting_sessions()})
            return heard

    def set_presence(self, page, active, tab=None):
        """A board page says it is in use (touched in the last minute while visible) or no longer, and which view it
        shows (`tab`, kept from its last say when absent)."""
        with self.lock:
            if active:
                self.presence[page] = time.monotonic() + PRESENCE_SECONDS
                if tab is not None:
                    self.presence_tabs[page] = tab
            else:
                self.presence.pop(page, None)
                self.presence_tabs.pop(page, None)
        self.check_presence()

    def team_tab_open(self):
        """Whether a page in use shows the Team tab: the team cache reads the hub more often then."""
        with self.lock:
            now = time.monotonic()
            return any(until > now and self.presence_tabs.get(page) == "team" for page, until in self.presence.items())

    def page_in_use(self):
        with self.lock:
            now = time.monotonic()
            return any(until > now for until in self.presence.values())

    def check_presence(self):
        """Notes whether the phone helper listens, drops expired pages and, when "any page in use" flipped, tells every waiter. Run on each change and every
        PING_SECONDS by a timer, so an expiry reaches the waiters within 10 seconds."""
        with self.lock:
            self.note_phone_helper()
            now = time.monotonic()
            self.presence = {page: until for page, until in self.presence.items() if until > now}
            in_use = bool(self.presence)
            if in_use == self.in_use:
                return
            self.in_use = in_use
            text = event_text("presence", {"active": in_use})
            for role, _, stream in self.streams:
                if role in ("waiter", "phone"):
                    stream.put(text)

    def work_event(self):
        return event_text("work", {"work": board_work.for_page(self)})

    def announce_listening(self):
        """Tells every stream which sessions listen, the home session, the session record (records_for_page), what the
        sessions the board runs are doing (`drive`, board_driver.Driver.view), what became of a press on Sign in (`signIns`, board_login.py), the agent this server was started by (`agent`),
        whose name an unrecorded session gets, and how it can run a session no conversation is recorded for, by its name
        (`drivable`, with `problem`: why it cannot run that agent, "" when it can, null when it did not look, `about`: what
        the person must know of it, and `since`: replies from before it start no turn, Driver.starts_a_turn)."""
        own = agent.current()
        with self.lock:
            self.broadcast(event_text("listening", {"sessions": self.waiting_sessions(), "home": self.home_session(), "records": self.records_for_page(),
                                                    "agent": dict(agent.abilities(own), name=own.SHORT_NAME, repliesThroughHooks=own.REPLIES_THROUGH_HOOKS),
                                                    "drive": self.driver.view() if self.driver else {},
                                                    "signIns": self.driver.sign_ins.view() if self.driver else {},
                                                    "offers": self.connect.for_page() if self.connect else [],
                                                    "restarts": self.restarts.for_page() if self.restarts else {},
                                                    "privateBoards": dict(board_private.for_page(self.private_boards, self.areas(), self.home_session()), problem=self.private_problem),
                                                    "drivable": {adapter.SESSION_NAME: dict(drive_fields(adapter), problem=self.driver.problem(adapter) if self.driver else None, about=adapter.DRIVE_INFO, since=self.driver.since_of(adapter) if self.driver else None)
                                                                 for adapter in board_driver.driven_adapters()},
                                                    "steps": board_steps.for_page(self, self.pointer_file.parent.parent)}))

    def waiting_sessions(self):
        with self.lock:
            return sorted({session for role, session, _ in self.streams if role == "waiter"})

    def home_session(self):
        try:
            return json.loads(self.pointer_file.read_text(encoding="utf-8")).get("session") or ""
        except (OSError, ValueError, AttributeError):
            return ""

    def docs_event(self, collection, role):
        """A page gets the documents as they are, a waiter as an agent sees them."""
        return event_text("docs", {"collection": collection, "docs": self.listing(collection) if role == "page" else self.for_agents(collection)})

    def broadcast_docs(self, collection):
        texts = {}
        for role, _, stream in self.streams:
            kind = "page" if role == "page" else "agent"
            if kind not in texts:
                texts[kind] = self.docs_event(collection, kind)
            stream.put(texts[kind])

    def tell_pages(self, name, data):
        """An event for the board's own pages, which no waiter gets."""
        with self.lock:
            for role, _, stream in self.streams:
                if role == "page":
                    stream.put(event_text(name, data))

    def broadcast(self, text):
        for _, _, stream in self.streams:
            stream.put(text)

    def count(self, role):
        with self.lock:
            return sum(1 for stream_role, _, _ in self.streams if stream_role == role)

    def idle_seconds(self):
        with self.lock:
            return 0 if self.streams else time.monotonic() - self.quiet_since


# Turns. The Stop hook sends {sid, start, text}; the server keeps it only when that session wrote transcript lines
# through board.py between the turn's start and now, found by the `sid` and `sidAt` board.py stamps on them (never by
# `at`, which the session writes itself). The turn holds those lines' ids as `lines`, which link it to its cards.

# Which usage counter a team action, or an act on a discussion, is (board_stats.STATS). One that is not here is not counted.
TEAM_NOTES = {"send": "sent", "send-item": "sent", "reply": "replied", "writeback": "replied", "take": "taken", "takeandsend": "taken", "done": "done", "passon": "passed",
              "addto": "added", "takeback": "taken_back"}
DISCUSSION_ACTS = {"create": "opened", "line": "replied", "read": "read", "withdraw": "taken_back", "delete": "deleted"}
JOIN_ANSWERS = {"connect": "accepted", "no": "refused"}
TEAM_MEMBERSHIP = {"closeown": "close"}


def count_team_action(store, action, body, answer):
    if answer.get("again"):
        return  # the same press once more: it was counted when it came first
    if action == "send-item" and body.get("how") == "self":
        return  # the person sends it another way: the board sends nothing
    # A press on Done can send further words and leave the note open (done: None), or go out as a plain reply.
    further = action == "done" and ("replied" in answer or ("done" in answer and answer["done"] is None))
    if further or (action == "send-item" and body.get("answer") is True):
        store.tally("rb.team.notes", action="replied")
    elif action in TEAM_NOTES:
        store.tally("rb.team.notes", action=TEAM_NOTES[action])
    elif action == "share":
        store.tally("rb.team.sharing_actions", action="private_new" if body.get("answer") == "new-only" else "share")
    elif action == "visibility":
        store.tally("rb.team.sharing_actions", action="private" if body.get("visibility") == "private" else "share")
    elif action in ("blockedby", "unblock"):
        store.tally("rb.card.blocked_unblocked", action="block" if action == "blockedby" else "unblock")
    member, wait = TEAM_MEMBERSHIP.get(action, action), action
    if member in board_stats.MEMBERSHIP_ACTIONS:
        store.tally("rb.team.membership_actions", action=member)
    if wait in board_stats.WAIT_ACTIONS:
        store.tally("rb.team.wait_actions", action=wait)
    if action == "keepwaiting":
        store.tally("rb.card.blocked_unblocked", action="keep_waiting")


def keep_turn(store, body):
    sid, start, text = body.get("sid"), body.get("start"), body.get("text")
    if set(body) != {"sid", "start", "text"} or not isinstance(sid, str) or not board_hooks.SESSION_ID.match(sid):
        raise Refused(400, "a turn is {sid, start, text}, with a Claude Code session id")
    begun = iso_utc(start)
    if begun is None or len(start) > 40:
        raise Refused(400, "a turn's start is an ISO UTC time")
    if not isinstance(text, str) or not text.strip() or len(text) > board_hooks.TURN_TEXT_MAX + board_hooks.CUT_NOTE_MAX:
        raise Refused(400, "a turn's text is a string of at most " + str(board_hooks.TURN_TEXT_MAX) + " characters")
    now = datetime.now(timezone.utc)
    with store.lock:
        lines = [doc["id"] for doc in store.listing("talk")
                 if doc["data"].get("sid") == sid and begun <= (iso_utc(doc["data"].get("sidAt")) or datetime.min.replace(tzinfo=timezone.utc)) <= now]
        if not lines:
            return {"kept": False}
        doc_id = "turn-" + "".join(c for c in start if c.isdigit())[:14] + "-" + sid[:8]
        if doc_id not in store.docs["turns"]:  # the same turn is sent again when it goes on after its Stop hook
            store.tally("rb.model.turns_with_board_lines", agent=board_stats.agent_name((store.hooks_seen.get(sid) or {}).get("agent")))
        others = sorted(other for other in store.docs["turns"] if other != doc_id)
        oldest = others[:max(0, len(others) + 1 - TURNS_KEPT)]
        data = {"sid": sid, "start": start, "end": now.isoformat(timespec="milliseconds").replace("+00:00", "Z"), "text": text, "lines": lines}
        store.write([{"op": "set", "collection": "turns", "doc_id": doc_id, "data": data}]
                    + [{"op": "delete", "collection": "turns", "doc_id": old} for old in oldest])
        # Pages hear which cards have a new turn, so one showing Full asks for that card's turns again. The event
        # names cards only, and goes to pages only, not to board.py waiters.
        cards = sorted({doc["data"].get("stream") for doc in store.listing("talk") if doc["id"] in lines} - {None})
        for role, _, stream in store.streams:
            if role == "page":
                stream.put(event_text("turn", {"streams": cards}))
    return {"kept": True, "id": doc_id, "lines": lines}


def card_turns(store, stream):
    """The turns that wrote at least one of the card's transcript lines, oldest first, each its fields with the id."""
    with store.lock:
        ids = {doc["id"] for doc in store.listing("talk") if doc["data"].get("stream") == stream}
        return [dict(doc["data"], id=doc["id"]) for doc in store.listing("turns") if ids & set(doc["data"].get("lines") or [])]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.handle_safely(self.route_get)

    def do_POST(self):
        self.handle_safely(self.route_post)

    def log_message(self, format, *args):
        pass

    def handle_safely(self, route):
        try:
            self.check_caller()
            route(urlparse(self.path))
        except board_connect.NameGiven as refusal:
            self.send_refusal(refusal.status, {"error": str(refusal), "given": True})
        except board_shared.Changed as refusal:
            self.send_refusal(refusal.status, {"error": str(refusal), "present": refusal.present})
        except board_shared.Taken as refusal:
            self.send_refusal(refusal.status, {"error": str(refusal), "taker": refusal.taker})
        except board_team.Changed as refusal:
            self.send_refusal(refusal.status, {"error": str(refusal), "changed": refusal.changed})
        except board_team.Held as refusal:
            self.send_refusal(refusal.status, {"error": str(refusal), "held": refusal.held})
        except Refused as refusal:
            self.send_refusal(refusal.status, {"error": str(refusal)})
        except board_team.LocalFile as error:
            self.send_refusal(500, {"error": str(error)})

    def count_error(self, status):
        store = getattr(self.server, "store", None)  # the start page's server (board_start.py) has no board, so it counts nothing
        if store:
            store.tally("rb.health.errors", route=board_stats.route_of(urlparse(self.path).path), code=status)

    def send_refusal(self, status, payload):
        self.count_error(status)
        store = getattr(self.server, "store", None)
        if store and "Origin" not in self.headers and not board_door.is_older_page(self.headers):  # not a browser: board.py or an agent
            store.tally("rb.cli.refusals", route=board_stats.route_of(urlparse(self.path).path), code=status)
        self.send_json(status, payload)

    def check_caller(self):
        """Only this server's own page and board.py get in. Another web page on this machine cannot send this
        server's Host and Origin, and knows neither the token, which only server.json holds, nor the page's key (board_door.py)."""
        own = "127.0.0.1:" + str(self.server.server_port)
        if self.headers.get("Host") != own:
            raise Refused(403, "wrong Host")
        if (self.command, urlparse(self.path).path) == ("POST", "/open"):
            return  # it comes from a file, so its Origin says nothing: the key does (open_with_key)
        origin = self.headers.get("Origin")
        if origin is not None and origin != "http://" + own:
            raise Refused(403, "wrong Origin")
        url = urlparse(self.path)
        if url.path in ("/", board_watch.PAGE_PATH) or (self.command, url.path) == ("POST", "/api/page"):
            return  # these give nothing of the board without a key
        if url.path in APP_FILES or url.path == MANIFEST_PATH and board_door.same(parse_qs(url.query).get("for", [""])[0], board_door.manifest_mark(self.server.token)):
            # These go out without the token, so another site could load one as an image to learn that a board
            # runs on this port. A browser says where a request comes from; only the board's own page gets them.
            if self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
                raise Refused(403, "wrong site")
            return
        if url.path.startswith(board_files.PREFIX):
            # The address of one file, whose own ticket or key stands for the token (board_files.Files). Only the board's page opens it.
            if self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
                raise Refused(403, "wrong site")
            return
        if not self.server.door.opens(self.given_token(), url.path):
            raise Refused(403, "wrong token")

    def route_get(self, url):
        store = self.server.store
        parts = url.path.strip("/").split("/")
        if url.path in ("/", board_watch.PAGE_PATH):
            self.send_html(PAGE.with_name("door.html").read_text(encoding="utf-8"))
        elif url.path == board_watch.NEWS_PATH:
            query = parse_qs(url.query)
            self.send_json(200, board_watch.news(store.driver, *(query.get(key, [""])[0] for key in ("session", "started", "after"))))
        elif url.path.startswith(board_files.PREFIX):
            self.send_file_page(url)
        elif url.path == MANIFEST_PATH:
            self.send_manifest(parse_qs(url.query).get("token", [""])[0])
        elif url.path in APP_FILES:
            self.send_app_file(url.path)
        elif url.path == "/events":
            query = parse_qs(url.query)
            role = query["role"][0] if query.get("role") in (["waiter"], ["phone"]) else "page"  # phone: board_phone_helper's waiter
            self.send_events(role, query.get("session", [""])[0], query.get("claude_session", [""])[0], query.get("folder", [None])[0], query.get("started", [None])[0],
                             int(query["process"][0]) if query.get("process", [""])[0].isdigit() else None)
        elif url.path == "/api/ping":
            # `board` is this plugin's board.py, for the page's "Run once: python3 <board.py> meters-setup".
            # `installed` is the newest river-board Claude Code has installed, and `published` the newest its
            # marketplace publishes (see board_updates), for the page's update dot when either is above `version`, the
            # version of this running server. `clone`: see published_and_clone.
            install = highest_install(self.server.project)
            published, clone = published_and_clone(self.server.project)
            # `active`: whether a board page is in use (presence); `heard`: when each session's waiter was last connected;
            # `busy`: the sessions with a running card or a reply not closed, for doctor's "not listening" rule; `driven`:
            # those whose turns the board runs, which have no waiter to restart (board_hooks.lost_waiter); `working`: whether one of
            # them is in a turn now, for the installer; `explain`: which agents can explain, and the one that does (board_explain.for_page); `signIn`: {from, until} when the agent's sign-in
            # ends soon (board_sign_in); `phone`: how the phone page's helper does, for doctor; `shut`: whether a browser got no page
            # lately, for `board.py start`. A page from before 0.60.0 gets a cookie along (board_door.py).
            self.send_json(200, {"pages": store.count("page"), "waiters": store.count("waiter"), "sessions": store.waiting_sessions(),
                                 "active": store.page_in_use(), "heard": store.heard(), "busy": store.busy_sessions(),
                                 "driven": store.driver.driven_names() if store.driver else [], "working": bool(store.driver and store.driver.working()),
                                 "version": self.server.version, "board": str(PAGE.resolve().with_name("board.py")),
                                 "installed": install[1]["version"] if install else None,
                                 "published": published["version"] if published else None, "clone": clone, "team": self.server.team.info_for_ping(),
                                 "explain": board_explain.for_page(store), "signIn": self.sign_in_reminder(store),
                                 "phone": store.phone_view(), "shut": self.server.door.was_shut},
                           self.cookie_for_older_page())
        elif url.path == "/api/changelog":
            store.tally("rb.ui.whats_new_opened")
            self.send_json(200, {"entries": changelog(self.server.project, published_and_clone(self.server.project)[0])})
        elif url.path == "/api/update":
            self.send_json(200, self.update_offer())
        elif url.path == "/api/team":
            # The link's state, and from the team cache (never waiting on the hub) the roster, today's overview,
            # fetchedAt (the last good hub read), hubOk and the team's areas. rosterError is why the last hub read failed
            # (board_team.roster_error).
            link = board_team.files_tried(self.server.team.info)
            answer = {"link": link, "members": None, "rosterError": "", "overview": None, "fetchedAt": None, "hubOk": False, "areas": []}
            if link["state"] != "not joined":
                answer.update(self.server.team.cached_team())
            self.send_json(200, answer)
        elif url.path == "/api/team/invites":
            self.send_json(200, self.server.team.read_links("invites"))
        elif url.path == "/api/team/passes":
            self.send_json(200, self.server.team.read_links("passes"))  # the links that open a team, for the server's owner
        elif url.path == "/api/team/server":
            self.send_json(200, board_teams.server(self.server.team))  # the server's teams, for its owner
        elif url.path in ("/api/team/overview", "/api/team/cards", "/api/team/card", "/api/team/insights"):
            # Teammates' shared cards from the team cache: the overview, a member's cards (every member's without
            # member), one card; and the hub's insights as last read.
            query = {key: values[0] for key, values in parse_qs(url.query).items() if key in ("since", "member", "id")}
            self.send_json(200, self.server.team.cached(url.path[len("/api/team/"):], query))
        elif url.path == "/api/work":
            self.send_json(200, {"work": board_work.for_page(store)})
        elif url.path == "/api/knowledge":
            # What the person keeps (board_keep.py) and what became of it (board_uses.py): the drawer, with `name` one entry whole, with `find` those that hold these
            # words, with `compare` what a search would have offered beside what was opened.
            self.send_json(200, board_uses.asked_for(self.server, {key: values[0] for key, values in parse_qs(url.query, keep_blank_values=True).items()}))
        elif url.path == "/api/statistics":
            self.send_json(200, board_send.status(store.data_dir.parent))
        elif url.path == "/api/doctor":
            store.tally("rb.ui.doctor_opened")
            self.send_json(200, self.server.store.doctor(self.server.project, self.server.version))
        elif url.path == "/api/sessions":
            # board.py sessions: the session rows, and the record as the page reads it.
            self.send_json(200, {"home": store.home_session(), "listening": store.waiting_sessions(), "rows": store.session_rows(),
                                 "records": store.records_for_page()})
        elif url.path == "/api/meters":
            with store.lock:
                home_claude_id = store.claude_ids.get(store.home_session())
            self.send_json(200, read_meters(store.data_dir.parent, home_claude_id))
        elif url.path == "/api/usage":
            self.send_json(200, store.usage.answer(parse_qs(url.query).get("zone", [""])[0]))
        elif len(parts) == 3 and parts[:2] == ["api", "attachments"]:
            self.send_attachment(unquote(parts[2]))
        elif url.path == "/api/turns":
            self.send_json(200, {"turns": card_turns(store, parse_qs(url.query).get("stream", [""])[0])})
        elif len(parts) == 3 and parts[:2] == ["api", "docs"] and parts[2] in SNAPSHOT_COLLECTIONS:
            self.send_json(200, {"docs": store.listing(parts[2]) if wants_all(url) else store.for_agents(parts[2])})
        elif len(parts) == 4 and parts[:2] == ["api", "docs"] and parts[2] in SNAPSHOT_COLLECTIONS:
            doc_id = unquote(parts[3])
            doc = store.get(parts[2], doc_id)
            if doc is None:
                raise Refused(404, "no document " + parts[2] + "/" + doc_id)
            self.send_json(200, doc if wants_all(url) else store.seen_by_agents(board_passed.View(store.docs), parts[2], doc))
        else:
            raise Refused(404, "no such address")

    def sign_in_reminder(self, store):
        reminder = board_sign_in.reminder() if store.count("page") else None
        if reminder:
            board_stats.count_once_a_day(store.data_dir.parent, "rb.health.sign_in_warnings")
        return reminder

    def route_post(self, url):
        if url.path == "/open":
            self.open_with_key()
            return
        if url.path == "/api/page":
            self.send_opened(self.read_json())
            return
        if url.path == "/api/attach":
            self.send_json(200, self.save_attachment())
            return
        body = self.read_json()
        if url.path == "/api/count":
            self.count_from_page(body)
        elif url.path == "/api/write":
            writes = body.get("writes")
            if not isinstance(writes, list) or not all(isinstance(w, dict) for w in writes):
                raise Refused(400, "writes must be a list of objects")
            if any(w.get("collection") in PRIVATE_COLLECTIONS for w in writes):
                raise Refused(400, "turns, explains and work are written by the board's server only")
            store, restore = self.server.store, body.get("restore") is True
            board_usage.check_writes(writes)
            with store.lock:
                board_driver.check_writes(store, writes, phone=body.get("phone") is True, restore=restore)
                # A browser names the page's address in Origin, which board.py never sends: so a page opened before an update,
                # which does not say `page`, counts as the person too.
                person = body.get("page") is True or body.get("phone") is True or self.headers.get("Origin") is not None
                # The import of the phone page's replies writes none of what these two keep for the person.
                if restore or not person or body.get("phone") is True:
                    board_overview.check_writes(store, writes, restore)
                    board_driver.check_settings(store, writes, restore)
                if not restore:
                    board_waits.check_done(store, writes, body.get("personSaidSo") is True)
                    board_waits.note_writer(store, writes, person)
                if not person and not restore:
                    board_passed.check_writes(store, writes, merge)
                if not restore:  # not the page's either: it has its own address for both (/api/shared/ask and link)
                    board_ask.check_writes(store, writes)
                    board_links.check_writes(store, writes, merge)
                notes = [] if person or restore else board_close.check_writes(store, writes)
                by_page = person and not restore and body.get("phone") is not True  # what came from the phone page is not from a press on this one
                notes += [] if by_page or restore else store.not_opened(writes)
                waiting = {} if restore else store.not_answered([w.get("doc_id") for w in writes if w.get("collection") == "items"])
                held = store.held(writes)
                results = store.write(writes, restore=restore, by_session=not person and not restore, by_page=by_page)
                store.tally_answered(waiting, "phone" if body.get("phone") is True else "page" if person else "session")
                if person and not restore:
                    store.tally_page(writes, results, held)
                if body.get("phone") is True:
                    store.tally("rb.phone.replies_pushes", event="reply")
                if store.driver:
                    board_trust.note_writes(store.driver, writes, board_driver.driven_adapters())
            self.send_json(200, dict({"results": results}, **({"notes": notes} if notes else {})))
        elif url.path == "/api/answer":
            # The page's answer to an ask of an agent the board runs: {item, choice, reply}. No other address of the page or
            # of board.py writes such an ask, but for the import from the phone page (`phone` on /api/write).
            store = self.server.store
            with store.lock:
                waiting = store.not_answered([body.get("item")])
                answer = store.driver.answer(body)
                store.tally_answered(waiting, "page")
            self.send_json(200, answer)
        elif url.path.startswith("/api/files/"):
            # Open and Show in Finder, by a press on the page alone: a browser names its page in Origin, which `check_caller` compared.
            if body.get("page") is not True or self.headers.get("Origin") is None:
                raise Refused(403, "only the person opens a file, on the board's page")
            self.send_json(200, self.server.files.act(url.path[len("/api/files/"):], body))
        elif url.path.startswith(board_files.PREFIX):
            if self.headers.get("Origin") is None:
                raise Refused(403, "only the person opens a file, on the board's page")
            self.send_json(200, self.server.files.post(url.path))
        elif url.path == "/api/session":
            # The Chat tab's position Session, for the page, reading too. A plain call with the token, as board.py makes it, and another web page are
            # refused. It is no wall against an agent on this computer that writes the page's Origin by hand: such a one can read the file itself.
            if body.get("page") is not True or self.headers.get("Origin") is None:
                raise Refused(403, "a conversation shows on the board's page alone")
            self.send_json(200, self.server.sessions.answer(body))
        elif url.path == "/api/sign-in":
            # Sign in, on the page alone: a browser names its page in Origin, which `check_caller` compared. Of the body only the agent's name counts.
            if body.get("page") is not True or self.headers.get("Origin") is None:
                raise Refused(403, "only the person signs in to an agent, on the board's page")
            if board_driver.switched_off():
                raise Refused(409, "This board runs no agents: " + board_driver.OFF_VARIABLE + " is off.")
            self.send_json(200, self.server.store.driver.sign_ins.press(body.get("agent"), body.get("again") is True))
        elif url.path in ("/api/block", "/api/unblock", "/api/finish"):
            # board.py's commands of the same names, for sessions.
            name = url.path[len("/api/"):]
            answer = getattr(board_waits, name)(self.server.store, body)
            if name != "finish":
                self.server.store.tally("rb.card.blocked_unblocked", action=name)
            self.send_json(200, answer)
        elif url.path == "/api/reopen":
            # Open again on the page, or board.py reopen (`by` "session").
            answer = board_waits.reopen(self.server.store, body, page=body.get("by") != "session")
            self.server.store.tally("rb.card.reopened", by="session" if body.get("by") == "session" else "person")
            self.send_json(200, answer)
        elif url.path == "/api/close":
            # Mark as done, on the page. A session has board.py finish, which asks the person.
            if body.get("page") is not True:
                raise Refused(403, "only the person marks a card done, on the page. A session runs board.py finish")
            answer = board_close.close(self.server.store, body)
            if "stay" in answer:  # else it asks first, and nothing is done yet
                self.server.store.tally("rb.card.marked_done")
            self.send_json(200, answer)
        elif url.path == "/api/ice":
            # Move to my backlog and the drawer's line for an idea, or board.py backlog (`by` "session").
            answer = board_ice.act(self.server.store, body, page=body.get("by") != "session")
            if not answer.get("again"):
                self.server.store.tally("rb.card.ice", action="on" if body.get("action") == "put" else "idea")
            self.send_json(200, answer)
        elif url.path == "/api/knowledge":
            # Save as knowledge, the drawer and board.py knowledge draft, get and used. Only a browser sends Origin, which `check_caller` compared with this page's address.
            answer = board_uses.act(self.server, body, person=body.get("page") is True and self.headers.get("Origin") is not None)
            self.server.store.tally("rb.knowledge.actions", action=body.get("action"))
            self.send_json(200, answer)
        elif url.path == "/api/acquire":
            ttl = body.get("ttl_ms")
            if not isinstance(ttl, (int, float)):
                raise Refused(400, "ttl_ms must be a number")
            acquired = self.server.store.acquire(str(body.get("collection")), str(body.get("doc_id")), str(body.get("holder")), ttl)
            self.send_json(200, {"acquired": acquired})
        elif url.path == "/api/turn":
            if isinstance(body.get("sid"), str) and board_hooks.SESSION_ID.match(body["sid"]):
                self.server.store.note_hook(body["sid"], "stop")
            self.send_json(200, keep_turn(self.server.store, body))
        elif url.path == "/api/seen":
            # A hook of the plugin ran (board_hooks.py start, prompt, or stop), from `folder`, whose
            # session name is `session`.
            if body.get("event") == "turn":
                self.server.store.note_turn(body.get("sid"))
            else:
                self.server.store.note_hook(body.get("sid"), body.get("event"), body.get("agent"), body.get("folder"), body.get("session"), said=body)
                self.server.store.tally_hook(body.get("sid"), body.get("event"), body.get("continued") is True)
                if body.get("event") == "start" and body.get("fresh") is True:
                    self.server.store.restarts.started_again(body.get("sid"))
            self.send_json(200, {"noted": True})
        elif url.path == "/api/explain":
            # Runs on this request's own thread for as long as the agent takes; the server answers other
            # requests meanwhile.
            try:
                answer = board_explain.explain(self.server.store, body, self.server.explaining, body.get("page") is True or self.headers.get("Origin") is not None)
                self.server.store.tally("rb.card.explain", question="yes" if body.get("question") else "no", agent=board_stats.agent_name(answer.get("by") or "claude"))
                self.send_json(200, answer)
            except board_explain.Failed as failure:
                raise Refused(failure.status, str(failure))
        elif url.path == "/api/move-under":
            # The page's "Move under...": the same batch as board.py move-under, computed and written under one lock.
            store = self.server.store
            with store.lock:
                writes, moved = move_under_writes(store.docs["streams"], str(body.get("card")), str(body.get("parent")))
                store.write(writes)
            store.tally("rb.card.moved_under_out", action="under")
            self.send_json(200, {"moved": moved})
        elif url.path == "/api/move-session":
            # The page's "Move to session...": the card's new owner and a `moved` item, written under one lock.
            store = self.server.store
            with store.lock:
                store.write(move_session_writes(store.docs["streams"], str(body.get("card")), body.get("session"), store.home_session(),
                                                datetime.now(timezone.utc)))
            store.tally("rb.card.moved_area_session", action="session")
            self.send_json(200, {"moved": str(body.get("card"))})
        elif url.path == "/api/move-area":
            # The page's "Move to area..." and a drop on a tab: {card, area: an entry's id, or session for that
            # session's own area, subs: true to take the open sub-cards along}. `item` is the item that woke the other
            # session, null within one session.
            # A card of a private board stays private, but with `open`: the person said that the team may see it.
            store, link = self.server.store, self.server.team
            opens = body.get("open") is not None
            people = self.person_says(body, board_private.people_of, link) if opens else None
            with store.lock:
                writes = self.move_writes(body)
                if opens:
                    board_private.check_seen(board_private.ask_move(store, link, writes, people), {"seen": body["open"]})
                results = store.write(writes, opened=board_private.opening_by_move(store, link, writes) if opens else None)
            store.tally("rb.card.moved_area_session", action="area")
            woken = next((result["id"] for write, result in zip(writes, results) if write["collection"] == "items"), None)
            self.send_json(200, {"moved": [write["doc_id"] for write in writes if write["collection"] == "streams"], "item": woken})
        elif url.path == "/api/areas":
            # The page's New area and an area's menu: {action: add, rename, give or close, id, name, session}. `private` with add: who sees its cards.
            store, boards = self.server.store, None
            with store.lock:
                areas = board_areas.changed_areas(store.areas(), body, store.new_id("items"))
                writes = [{"op": "set", "collection": "meta", "doc_id": board_areas.DOCUMENT, "data": {"areas": areas}}]
                if body.get("action") == "add" and isinstance(body.get("private"), bool) and not board_areas.areas_problem({"areas": areas}):
                    boards = self.person_says(body, board_private.with_board, store.private_boards, {"area": areas[-1]["id"]}, areas, store.home_session(), body["private"])
                store.write(writes, boards=boards)
            store.tally("rb.board.boards_changed", action=body.get("action"))
            self.send_json(200, {"areas": areas})
        elif url.path in ("/api/who-sees/ask", "/api/who-sees/set", "/api/who-sees/go-on"):
            self.send_json(200, self.person_says(body, self.who_sees, url.path.rsplit("/", 1)[1], body))
        elif url.path == "/api/move-out":
            # The page's ← on a card's grip: the same batch as board.py move-out, computed and written under one lock.
            store = self.server.store
            with store.lock:
                writes, moved = move_out_writes(store.docs["streams"], store.get("meta", "board"), str(body.get("card")))
                store.write(writes)
            store.tally("rb.card.moved_under_out", action="out")
            self.send_json(200, {"moved": moved})
        elif url.path.startswith("/api/work/"):
            self.send_json(200, self.work_action(url.path[len("/api/work/"):], body))
        elif url.path.startswith("/api/shared/"):
            # The team's discussions, for the page alone, reading too: a browser names its page in Origin, which `check_caller` compared.
            if body.get("page") is not True or self.headers.get("Origin") is None:
                raise Refused(403, "a discussion is the team's: the person reads and writes there, on the board's page")
            action = url.path[len("/api/shared/"):]
            answer = self.server.team.shared.act(action, body)
            if action in DISCUSSION_ACTS and not answer.get("again"):
                self.server.store.tally("rb.team.discussions", action=DISCUSSION_ACTS[action])
            self.send_json(200, answer)
        elif url.path.startswith("/api/team/"):
            action = url.path[len("/api/team/"):]
            answer = self.team_action(action, body)
            count_team_action(self.server.store, action, body, answer)
            self.send_json(200, answer)
        elif url.path == "/api/update":
            if self.headers.get("Origin") is None:
                raise Refused(403, "only the person starts an update, on the board's page")
            try:
                board_update_now.start(self.server.project, self.update_offer(), body.get("version"))
            except board_update_now.NotNow as reason:
                raise Refused(409, str(reason))
            self.server.store.tally("rb.health.upgrades", event="update_pressed")
            self.send_json(200, self.update_offer())
        elif url.path == "/api/presence":
            # The board page: {page, active, tab}. `page` is a random id per page load; `tab` (optional) is the view
            # it shows, "board" or "team".
            if not (isinstance(body.get("page"), str) and PAGE_ID.fullmatch(body["page"]) and isinstance(body.get("active"), bool)
                    and body.get("tab") in (None, "board", "team")):
                raise Refused(400, "presence is {page: an id of 8 to 64 letters, digits, _ or -, active: true or false, tab: board or team}")
            self.server.store.set_presence(body["page"], body["active"], body.get("tab"))
            if body["active"]:
                self.server.store.tally_minute(body["page"])
            if body.get("tab") == "team":
                self.server.team.wake_poll()  # the cache reads the hub at once when its last read is older than 15 s
            self.send_json(200, {"active": self.server.store.page_in_use()})
        elif url.path == "/api/connect":
            # Connect or "Not this one" on the page: {page, sid, answer, name}.
            answer = self.server.store.connect.press(body)
            if body.get("answer") in JOIN_ANSWERS:
                self.server.store.tally("rb.board.sessions_joined", answer=JOIN_ANSWERS[body["answer"]])
            self.send_json(200, answer)
        elif url.path == "/api/restart":
            # Restart a session on the Claude Code installed since, by a press on the page alone (board_restart.py): a browser names its page in Origin.
            if body.get("page") is not True or self.headers.get("Origin") is None:
                raise Refused(403, "only the person restarts a session, on the board's page")
            self.send_json(200, self.server.store.restarts.press(body))
        elif url.path == "/api/connect/find":
            # "Find running sessions" on the page, and `forget`, which puts its answer away.
            self.send_json(200, self.server.store.connect.find(body))
        elif url.path == "/api/connect/look":
            self.server.store.connect.look()  # the background hook wrote an offer
            self.send_json(200, {})
        elif url.path == "/api/end-waiter":
            # The page asks this after the person closed a session's tab.
            if not isinstance(body.get("session"), str):
                raise Refused(400, "session must be a string")
            ended = self.server.store.end_waiter(body["session"])
            self.server.store.tally("rb.ui.tab_renamed_closed", action="closed")
            self.send_json(200, {"ended": ended})
        elif url.path == "/api/statistics":
            board_dir = self.server.store.data_dir.parent
            if "choice" in body or "line" in body:  # the yes and where the counts go: by a press on the page alone
                self.send_json(200, self.person_says(body, board_send.change, board_dir, body))
            else:
                self.send_json(200, board_send.change(board_dir, body))
        elif url.path == "/api/key":
            # `board.py start` and the start page: a key that opens the board in a browser, once. {file: whether to write the file that leads there}.
            way = self.server.door.new_key(self.given_token(), body.get("file") is True)
            if way is None:
                raise Refused(403, "wrong token")
            self.server.door.was_shut = False
            self.send_json(200, way)
        elif url.path == "/api/new-key":
            self.server.new_token()
            self.send_json(200, {})
        elif url.path == "/api/stop":
            # The request names the pid it means to stop. A command that read an older server.json may reach the
            # server that already replaced that one on the same port, which must keep running.
            if body.get("pid") != os.getpid():
                raise Refused(409, "this server is pid " + str(os.getpid()) + ", not " + json.dumps(body.get("pid")))
            self.server.store.tally("rb.health.restarts", event="stop")
            self.send_json(200, {"stopping": True})
            threading.Thread(target=stop_between_writes, args=(self.server.store,), daemon=True).start()
        else:
            raise Refused(404, "no such address")

    def given_token(self):
        return self.headers.get("X-Board-Token") or parse_qs(urlparse(self.path).query).get("token", [""])[0]

    def cookie_for_older_page(self):
        """The header that lets a page from before 0.60.0 in again: such a page alone comes from a browser with the board's token (board_door.py)."""
        cookie = self.server.door.cookie(self.given_token()) if board_door.is_older_page(self.headers) else None
        return {"Set-Cookie": cookie} if cookie else {}

    def update_offer(self):
        project, driver = self.server.project, self.server.store.driver
        published, clone = published_and_clone(project)
        return board_update_now.offer(project, highest_install(project), published, clone, driver.names_at_work() if driver else [])

    def person_says(self, body, act, *given):
        """`act` with these, for a press on the page alone, as for /api/files: a browser names its page in Origin, which `check_caller` compared."""
        if body.get("page") is not True or self.headers.get("Origin") is None:
            raise Refused(403, board_private.ONLY_THE_PERSON)
        return act(*given)

    def move_writes(self, body):
        store = self.server.store
        return move_area_writes(store.docs["streams"], store.areas(), str(body.get("card")), body.get("area"), body.get("session"),
                                body.get("subs") is True, store.home_session(), datetime.now(timezone.utc))

    def who_sees(self, action, body):
        store, link = self.server.store, self.server.team
        if action == "go-on":
            return board_private.go_on(store, link)
        if action == "set":
            return board_private.set_board(store, link, body)
        people = None if body.get("private") is True else board_private.people_of(link)
        if body.get("card") is None:
            return board_private.ask_board(store, link, body, people)
        with store.lock:
            return board_private.ask_move(store, link, self.move_writes(body), people)

    def work_action(self, action, body):
        """board.py work: add, note, sync and backfill (see board_work.py)."""
        store = self.server.store
        if action == "add":
            return board_work.add(store, body)
        if action == "note":
            return board_work.note(store, body)
        if action == "sync":
            store.tally("rb.cli.work", action="sync")
            return board_work.sync(store)
        if action == "backfill":
            return board_work.backfill(store, str(self.server.project))
        raise Refused(404, "no such address")

    def team_action(self, action, body):
        team = self.server.team
        if action == "join":
            return team.join(body.get("link"), body.get("timeZone"))
        if action == "leave":
            return team.leave()
        if action == "send-item":
            return board_team.files_tried(lambda: team.send_item(body))
        if action == "send" and self.headers.get("Origin") is not None and not isinstance(body.get("inTeam"), str):
            raise Refused(409, board_team.OLDER_PAGE)  # a page from before 0.48.0, whose ticks may be from a team the board has left
        if action in ("passon", "takeandsend"):
            if body.get("page") is not True and self.headers.get("Origin") is None:
                raise Refused(403, "only the person passes a teammate's words on to an agent, on the board's page")
            return team.pass_on(body) if action == "passon" else board_team.files_tried(lambda: team.take_and_send(body))
        if action in ("addto", "takeback"):
            if body.get("page") is not True or self.headers.get("Origin") is None:
                raise Refused(403, "only the person adds a note to a card, on the board's page")
            return board_team.files_tried(lambda: team.talks.add(body) if action == "addto" else team.talks.take_back(body))
        if action in ("send", "reply", "take", "done", "writeback"):  # each writes the outbox first, so nothing is done yet when a file fails
            return board_team.files_tried(lambda: getattr(team, action)(body))
        if action == "share" and body.get("answer") == "choose" and body.get("page") is not True and self.headers.get("Origin") is None:
            raise Refused(403, "only the person chooses which cards the team sees, on the board's page. A session has new-only and all")
        if action == "share" and "private" in body:  # the boards that become private with the answer
            return self.person_says(body, team.share, body)
        if action in ("share", "track", "untrack", "stopwaiting", "keepwaiting", "blockedby", "unblock"):
            return getattr(team, action)(body)
        if action == "visibility":
            return team.set_visibility(body)
        if action == "areas":
            return team.set_areas(body)
        if action == "role":
            return team.set_role(body)
        if action in board_teams.ACTIONS:
            return board_teams.ACTIONS[action](team, body)
        if action in board_teams.MAKES_A_LINK:
            if self.headers.get("Origin") is None:
                raise Refused(403, "only the person makes a link to the team, on the board's page")
            return board_teams.MAKES_A_LINK[action](team, body)
        if action in board_teams.BY_THE_PERSON:
            if body.get("page") is not True or self.headers.get("Origin") is None:
                raise Refused(403, "only the person takes a member out, closes a team or handles its links, on the board's page")
            return board_teams.BY_THE_PERSON[action](team, body)
        if action in board_late.ACTIONS:
            if body.get("page") is not True or self.headers.get("Origin") is None:
                raise Refused(403, "only the person tries the team's events again or hides the line about them, on the board's page")
            return board_late.ACTIONS[action](team.late, body)
        raise Refused(404, "no such address")

    def content_length(self):
        """The body's length from Content-Length. A missing, negative or non-numeric value is refused, since a read of a
        negative length would wait for the connection to close."""
        text = (self.headers.get("Content-Length") or "").strip()
        if not (text.isascii() and text.isdigit()):
            raise Refused(400, "the request needs a Content-Length of 0 or more")
        return int(text)

    def read_json(self):
        length = self.content_length()
        if length > MAX_BODY:
            raise Refused(413, "request too large")
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            raise Refused(400, "the body is not JSON")
        if not isinstance(body, dict):
            raise Refused(400, "the body must be a JSON object")
        return body

    def save_attachment(self):
        """Keeps the file in the body as a new file in the attachments folder. Returns its id, its original name (from
        the X-File-Name header, percent-encoded), its type and its size. Refuses an empty or oversize body, and a body
        shorter than its Content-Length, with nothing written."""
        kind = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() or "application/octet-stream"
        name = Path(unquote(self.headers.get("X-File-Name") or "")).name
        name = "".join(letter for letter in name if letter.isprintable())[:200] or "file"
        length = self.content_length()
        if length > MAX_ATTACHMENT:
            raise Refused(413, "a file may be at most 25 MB")
        data = self.rfile.read(length)
        if length == 0 or len(data) != length:
            raise Refused(400, "the file did not arrive whole")
        plain = PLAIN_EXTENSION.search(name.lower())
        extension = INLINE_TYPES.get(kind) or (plain.group(1) if plain else "")
        folder = self.server.store.data_dir.parent / "attachments"
        folder.mkdir(exist_ok=True)
        while True:
            file_id = "".join(secrets.choice(ID_LETTERS) for _ in range(20)) + ("." + extension if extension else "")
            if not (folder / file_id).exists():
                break
        temporary = folder / (file_id + ".tmp")
        temporary.write_bytes(data)
        board_platform.replace(temporary, folder / file_id)
        # The page does not say yet whether a file was dropped, pasted or chosen with the button.
        self.server.store.tally("rb.card.attachments", via="other", size=board_stats.size_of(length))
        return {"id": file_id, "name": name, "type": kind, "size": length}

    def send_attachment(self, file_id):
        """Serves one file of the attachments folder. An id that is not one the server gave is refused, so no path can
        reach outside the folder. A PNG, JPEG, GIF or WebP is served inline as that image type. Anything else, SVG and
        HTML included, is served as a download of plain bytes."""
        path = self.server.store.data_dir.parent / "attachments" / file_id
        if not ATTACHMENT_NAME.fullmatch(file_id) or not path.is_file():
            raise Refused(404, "no such attachment")
        body = path.read_bytes()
        image = next((kind for kind, extension in INLINE_TYPES.items() if file_id.endswith("." + extension)), None)
        self.send_response(200)
        self.send_header("Content-Type", image or "application/octet-stream")
        if not image:
            self.send_header("Content-Disposition", "attachment")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        # An id is never given twice, so the browser may keep the file.
        self.send_header("Cache-Control", "private, max-age=31536000, immutable")
        self.end_headers()
        self.wfile.write(body)

    def send_file_page(self, url):
        """What stands behind the address of a file that the person opened (board_files.py)."""
        query = parse_qs(url.query)
        status, look = 200, query.get("look", [""])[0]
        try:
            if url.path == board_files.DOOR:
                address = self.server.files.behind_door(query.get("path", [""])[0], query.get("key", [""])[0])
                self.send_response(303)
                for name, value in {"Location": address, "Referrer-Policy": "no-referrer", "Cache-Control": "no-store", "Content-Length": "0"}.items():
                    self.send_header(name, value)
                self.end_headers()
                return
            headers, body = self.server.files.get(url.path, look, "http://127.0.0.1:" + str(self.server.server_port))
        except Refused as refusal:
            status, (headers, body) = refusal.status, board_files.trouble(str(refusal))
            self.count_error(status)
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, payload, headers={}):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def count_from_page(self, body):
        """The clicks and seconds the page counted: {page: true, counts: [{stat, attrs, n}]}. board.py and agents never call it."""
        if body.get("page") is not True or self.headers.get("Origin") is None:
            raise Refused(403, "only the board's page counts its clicks")
        counts = body.get("counts")
        if self.content_length() > MAX_COUNT_BODY or not isinstance(counts, list) or len(counts) > board_stats.PAGE_ENTRIES:
            raise Refused(400, "counts must be a list of at most " + str(board_stats.PAGE_ENTRIES) + " entries, in " + str(MAX_COUNT_BODY) + " bytes")
        for stat, n, attrs in board_stats.page_counts(counts):
            self.server.store.tally(stat, n, **attrs)
        self.send_json(200, {})

    def open_with_key(self):
        """The form of the file that `board.py start` opens in the browser (board_door.write_opener)."""
        form = parse_qs(self.rfile.read(min(self.content_length(), 1000)).decode("ascii", "replace"))
        with self.server.door.lock:
            good = self.server.door.takes(form.get("key", [""])[0])
            answer = board_door.welcome(board_door.page_key(self.server.token), self.server.door.new_key(self.server.token)["key"]) if good else ""
        if answer:
            self.send_html(answer)
            return
        self.send_response(303)  # an old key: the board opens all the same in a browser that has been here
        self.send_header("Location", "/")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def send_opened(self, body):
        """The page at `path`, for a browser that shows a key: {path, keys}. The page's key goes along, which door.html keeps."""
        key = self.server.door.lets_in(body["keys"] + [self.server.door.cookie_key(self.headers)]) if isinstance(body.get("keys"), list) else ""
        if not key:
            raise Refused(403, "no key")
        watching = body.get("path") == board_watch.PAGE_PATH
        store = getattr(self.server, "store", None)  # the start page's server has none
        if store:
            store.tally("rb.use.browser_class", browser=board_stats.browser_class(self.headers.get("User-Agent")))
            if watching:
                store.tally("rb.card.watch_opened")
        self.send_html(board_watch.page(key) if watching else self.page(key), {"X-Page-Key": key})

    def page(self, key):
        # A full document, as claude.ai served it, so the browser does not fall back to quirks mode.
        head = '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        # What the browser needs to install the page as an app. Safari gets the manifest whose app starts with the key (send_manifest).
        manifest = MANIFEST_PATH + ("?token=" + key if board_door.is_safari(self.headers) else "?for=" + board_door.manifest_mark(self.server.token))
        head += ('<link rel="manifest" href="' + manifest + '">\n<link rel="icon" href="/icon.svg" type="image/svg+xml">\n'
                 '<link rel="apple-touch-icon" href="/icon-180.png">\n<meta name="theme-color" content="' + PAGE_BACKGROUND + '">\n')
        stand_in = "<script>" + STAND_IN.replace("__TOKEN__", json.dumps(key)).replace("__VERSION__", json.dumps(self.server.version)) + "</script>\n"
        return head + stand_in + PAGE.read_text(encoding="utf-8")

    def send_html(self, text, headers={}):
        body = text.encode("utf-8")
        self.send_response(200)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    def send_manifest(self, key):
        """The web app manifest. The app's name is the board's title as the page shows it: meta/board's title, else
        "River Board". `key`: the page's key, when the app starts with it (page)."""
        board_doc = self.server.store.get("meta", "board") or {}
        title = str(board_doc.get("data", {}).get("title") or "River Board")
        icons = [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                 {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                 {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}]
        manifest = {"id": "/", "name": title, "short_name": title[:12], "start_url": "/" + ("#key=" + key if key else ""), "scope": "/", "display": "standalone",
                    "background_color": PAGE_BACKGROUND, "theme_color": PAGE_BACKGROUND, "icons": icons}
        self.send_open_file(json.dumps(manifest, ensure_ascii=False).encode("utf-8"), "application/manifest+json")

    def send_app_file(self, path):
        """One file of APP_FILES, read from this skill's folder."""
        self.send_open_file(PAGE.with_name(path.lstrip("/")).read_bytes(), APP_FILES[path])

    def send_open_file(self, body, kind):
        """A file served without the token. The browser asks the server again before it uses its copy, so a newer
        plugin's file replaces the old one."""
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def send_events(self, role, session, claude_id, folder, started, process):
        store = self.server.store
        stream = store.open_stream(role, session, claude_id, folder, started, process)
        if not self.server.door.opens(self.given_token()):
            stream.put(None)  # a new token was made since the check, and ended the streams that were there
        # The page and the waiter send nothing after their request, so a read returns only when they close the
        # connection. It then ends the stream at once, which keeps the listening state and the idle time exact. A waiter
        # that ends with events still unread resets the connection: that ends the stream too.
        def end_when_closed():
            with contextlib.suppress(OSError):
                self.rfile.read(1)
            stream.put(None)
        threading.Thread(target=end_when_closed, daemon=True).start()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            for name, value in self.cookie_for_older_page().items():  # it connects again within a second of the update
                self.send_header(name, value)
            self.end_headers()
            if role == "page":
                # How soon the browser asks again after the connection broke, as when a newer server takes this one's place. Its own
                # time is 3 seconds, and the page shows nothing new until then.
                self.wfile.write(("retry: " + str(PAGE_RETRY_MS) + "\n\n").encode("utf-8"))
            while True:
                try:
                    text = stream.get(timeout=PING_SECONDS)
                except queue.Empty:
                    text = ": ping\n\n"
                if text is None:
                    break
                self.wfile.write(text.encode("utf-8"))
                self.wfile.flush()
        except OSError:
            pass  # the page or the waiter went away
        finally:
            store.close_stream(stream)
            with contextlib.suppress(OSError):
                self.connection.shutdown(socket.SHUT_RDWR)  # else the read above holds the connection open, and the other side waits on


def wants_all(url):
    """Whether a read of documents asks for them as they are, `?whole=1`: the page does, and the commands of board.py that keep a copy of the board. Anything else gets
    what an agent may see (board_passed.py)."""
    return parse_qs(url.query).get("whole") == ["1"]


def resume_fields(sid, agent_name, folder):
    """`agentName`, `shortName` (how a card names it), `resume`, the command that opens the conversation again ("" when the conversation's agent has none
    to give), `repliesThroughHooks`, true for an agent without a waiter, and `drive`, {agent, name} for an agent whose
    turns the board can run, else null. And what the agent has (agent.abilities)."""
    adapter = agent.AGENTS.get(agent_name) or agent.current()
    return dict(agent.abilities(adapter), **{"agentName": adapter.DISPLAY_NAME, "shortName": adapter.SHORT_NAME, "resume": adapter.resume_command(sid, folder), "repliesThroughHooks": adapter.REPLIES_THROUGH_HOOKS,
            "drive": drive_fields(adapter)})


def drive_fields(adapter):
    return dict({"agent": adapter.NAME, "name": adapter.SHORT_NAME}, **adapter.DRIVE_FOR_THE_PAGE) if adapter.DRIVE_COMMAND else None


def write_server_file(path, port, token):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps({"port": port, "pid": os.getpid(), "token": token}), encoding="utf-8")
    os.chmod(temporary, 0o600)
    board_platform.replace(temporary, path)


def registry_dir():
    """The user's registry of boards: one file per board, so that `board.py boards` in another folder finds them."""
    base = os.environ.get("RIVER_BOARD_HOME")
    return (Path(base) if base else agent.shared_folder()) / "boards"


def registry_file(project):
    """A board's file in the registry, named by a short hash of its resolved project folder."""
    return registry_dir() / (hashlib.sha256(str(project).encode("utf-8")).hexdigest()[:16] + ".json")


def register(project, pointer_file):
    """Writes this board's entry in the registry: the folder, the pointer's title and home session, and the start
    time. No port, pid or token. A failure is ignored: the board works without the entry."""
    try:
        pointer = json.loads(pointer_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pointer = {}
    if not isinstance(pointer, dict):
        pointer = {}
    entry = {"project": str(project), "title": pointer.get("title"), "session": pointer.get("session"),
             "startedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    path = registry_file(project)
    temporary = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
        board_platform.replace(temporary, path)
    except OSError:
        pass


def previous_address(path):
    """The port and token of the last server of this project, or (0, None)."""
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0, None
    port, token = info.get("port"), info.get("token")
    return (port if isinstance(port, int) else 0), (token if isinstance(token, str) and token else None)


def stop_when_idle(store, idle_seconds):
    while True:
        time.sleep(min(30, idle_seconds / 4))
        if store.idle_seconds() > idle_seconds and not (store.busy and store.busy()) and not (store.driver and store.driver.busy()):
            store.tally("rb.health.restarts", event="idle_stop")
            stop_between_writes(store)  # as a signal does: never in the middle of a write, such as a digest run's


def watch_presence(store):
    while True:
        time.sleep(PING_SECONDS)
        store.check_presence()
        try:
            store.take_stops()
        except Exception as error:
            print("The stops of the sessions were not read: " + repr(error), file=sys.stderr, flush=True)
        try:
            store.connect.look()
        except Exception as error:
            print("The new sessions were not read: " + repr(error), file=sys.stderr, flush=True)
        try:
            store.follow_home()  # board.json can get another session name while the server runs
        except Exception as error:
            print("The boards did not follow the home session's name: " + repr(error), file=sys.stderr, flush=True)


def sync_work(store):
    """Looks for the commits handed over, at the start and every 10 minutes (board_work.sync)."""
    while True:
        try:
            board_work.sync(store)
        except Exception as error:
            print("The work sync did not run: " + repr(error), file=sys.stderr, flush=True)
        time.sleep(board_work.SYNC_SECONDS)


def team_cache(link):
    """A copy of the team cache for the morning digest, taken under its lock, or None when the board is on no team, or was taken off it.
    A cache from before 0.37.0 has no memberId until the first roster poll: team.json's stands in."""
    team = link.team()
    if team is None or link.removed():
        return None
    with link.cache_lock:
        cache = json.loads(json.dumps(link.cache))
    cache["memberId"] = cache.get("memberId") or team.get("memberId")
    cache["backlogReady"] = link.shared.backlog.ready()
    return cache


def old_entries(store, project):
    """How many entries of what the person keeps ask whether they are still true. The digest comes also when that cannot be read."""
    try:
        return board_uses.count_to_confirm(store, project)
    except Exception as error:
        print("The old entries were not looked at: " + repr(error), file=sys.stderr, flush=True)
        return 0


def run_server_cards(store, link, project):
    """Makes the board's morning digest card once, then runs the cards the server runs itself (repeat.by "server")
    at the start and once a minute. See board_digest.py. A run that fails is tried again at the next minute. The
    digest's Team section reads the link's cache."""
    import board_digest  # here, not at the top: board_digest imports board.py, which imports this file
    meters = lambda: read_meters(store.data_dir.parent, None)  # the newest meters file
    try:
        board_digest.make_digest_card(store, datetime.now(timezone.utc))
    except Exception as error:
        print("The morning digest card was not made: " + repr(error), file=sys.stderr, flush=True)
    pruned = None  # the day the old counts were last deleted: once a day too, for a server that runs for weeks
    while True:
        if board_stats.today() != pruned:
            pruned = board_stats.today()
            board_stats.prune(store.data_dir.parent)
        try:
            board_digest.run_due(store, meters=meters, team=lambda: team_cache(link), to_confirm=lambda: old_entries(store, project))
        except Exception as error:
            print("The morning digest did not run: " + repr(error), file=sys.stderr, flush=True)
        try:
            link.ask_quiet_waits()
        except Exception as error:
            print("The waits for an answer were not looked at: " + repr(error), file=sys.stderr, flush=True)
        time.sleep(60)  # the first snapshot waits for the waiters to have connected again
        count_minute(store)
        take_snapshot(store, link)


def count_minute(store):
    """The usage counters that are looked for once a minute."""
    try:
        store.count_idle_pages()
        store.count_not_listening()
    except Exception as error:
        print("The usage of this minute was not counted: " + repr(error), file=sys.stderr, flush=True)


def take_snapshot(store, link):
    """How the board stands, counted once a day (board_stats.snapshot)."""
    board_dir = store.data_dir.parent
    if not board_stats.snapshot_due(board_dir):
        return
    try:
        on_team = link.team() is not None and not link.removed()
        members = None
        if on_team:
            with link.cache_lock:
                members = list(link.cache["members"] or [])
        sessions = [(row["agent"], row.get("listening")) for row in store.session_rows() if row["latest"] and row["name"]]
        with store.lock:
            docs = {name: dict(store.docs[name]) for name in ("streams", "items", "talk", "meta")}
            tabs = len(store.tabs())
        meters = board_stats.meters_on(read_meters(board_dir, None).get("at"), datetime.now(timezone.utc))
        board_stats.snapshot(board_dir, docs=docs, sessions=sessions, tabs=tabs, boards=board_stats.boards_on_machine(registry_dir()),
                             meters=meters, team=on_team, members=members)
    except Exception as error:
        print("The daily usage snapshot was not taken: " + repr(error), file=sys.stderr, flush=True)


def stop_between_writes(store):
    """The handler of SIGTERM, SIGINT and SIGHUP, and the end of a stop request. It takes the store's lock and never
    gives it back, so a stop never lands in the middle of a write, ends Explain's `claude` call and the agents the board
    runs, and os._exit ends the process at once, before another thread could take the lock."""
    store.lock.acquire()
    board_explain.end_child()
    if store.driver:
        store.driver.stop()
    os._exit(0)


class BoardHTTPServer(ThreadingHTTPServer):
    """On Windows SO_REUSEADDR lets a second socket bind a port that another server listens on, so the fallback to
    any free port below would never happen and two servers could share a port. It is not set there."""

    def __init__(self, *arguments):
        super().__init__(*arguments)
        self.door = board_door.Door(self)

    def server_bind(self):
        self.allow_reuse_address = not board_platform.windows()
        super().server_bind()

    def new_token(self):
        """Ends what was given out: `board.py start --new-key`. Every stream ends, also a waiter's: who has the old token can listen as one. The
        waiters of board.py connect again with the token of the new server.json."""
        with self.door.lock:
            self.token = secrets.token_urlsafe(32)
            write_server_file(self.store.data_dir.parent / "server.json", self.server_port, self.token)
            self.door.forget_keys()
        self.team.server_tokens = [self.token, board_door.page_key(self.token)]
        self.files.forget_tickets()
        with self.store.lock:
            self.store.broadcast(None)


def main():
    board_platform.utf8_console()
    parser = argparse.ArgumentParser(description="The board's local server.")
    parser.add_argument("--project", required=True)
    parser.add_argument("--idle-seconds", type=float, default=1800)
    args = parser.parse_args()

    project = Path(args.project).resolve()
    board_dir = project / ".claude" / "board"
    board_dir.mkdir(parents=True, exist_ok=True)
    new = not (board_dir / "data").exists()
    # One server per project: the lock is held for the server's whole life.
    lock = open(board_dir / "server.lock", "w")
    if not board_platform.lock_exclusive(lock):
        sys.exit("A board server already runs for this project.")

    board_git.keep_out(project, new)
    server_file = board_dir / "server.json"
    port, token = previous_address(server_file)
    try:
        server = BoardHTTPServer(("127.0.0.1", port), Handler)
    except OSError:
        server, token = BoardHTTPServer(("127.0.0.1", 0), Handler), None  # the old port is taken: any free one. Who has it can hear the old token and key
    server.store = Store(board_dir / "data", board_dir.parent / "board.json")
    board_stats.prune(board_dir)
    server.store.tally("rb.health.restarts", event="start")
    server.token = token or secrets.token_urlsafe(32)
    # A project can be in a folder that a browser on macOS asks about before it reads there. On Linux a browser may read no folder of the home whose name begins with a dot.
    server.door.folder = registry_dir().parent if sys.platform == "darwin" else board_dir
    server.door.clear_files()
    server.version = plugin_version()
    board_stats.note_version(board_dir, server.version)
    server.project = project
    server.explaining = threading.Lock()  # one Explain call at a time on this board
    server.store.driver = board_driver.Driver(server.store, board_dir, project)
    server.files = board_files.Files(server.store, project, server.store.driver.trust, server.token)
    server.sessions = board_session.Sessions(server.store, project, lambda: mirror.own_tokens(server.store.data_dir))
    server.store.connect = board_connect.Connect(server.store, project)
    server.store.restarts = board_restart.Restarts(server.store)
    server.store.unseen = board_uses.Unseen(server.store, project)
    server.store.unseen.start()
    server.store.take_stops()
    for name in ["SIGTERM", "SIGINT", "SIGHUP"]:  # Windows has no SIGHUP
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda signum, frame: stop_between_writes(server.store))
    atexit.register(board_explain.end_child)
    write_server_file(server_file, server.server_port, server.token)
    register(project, board_dir.parent / "board.json")
    server.team = board_team.TeamLink(server.store, board_dir, lambda: server.store.count("page"))
    server.team.late.version = server.version
    server.team.server_tokens = [server.token, board_door.page_key(server.token)]
    threading.Thread(target=stop_when_idle, args=(server.store, args.idle_seconds), daemon=True).start()
    threading.Thread(target=run_server_cards, args=(server.store, server.team, project), daemon=True).start()
    threading.Thread(target=sync_work, args=(server.store,), daemon=True).start()
    threading.Thread(target=watch_presence, args=(server.store,), daemon=True).start()
    server.team.start()
    threading.Thread(target=board_send.send_loop, args=(board_dir, server.team.team_key, server.version), daemon=True).start()
    server.store.usage = board_usage.Usage(server.store, board_dir, project)
    server.store.usage.start()
    server.store.driver.start()
    server.store.restarts.start()
    server.serve_forever()


if __name__ == "__main__":
    main()
