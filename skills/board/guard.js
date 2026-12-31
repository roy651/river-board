// Runs before everything else on the board's page (board_server.py puts it there), so that a page on which nothing gets drawn says so. The page sets
// `boardScriptEnded` in the last line of its program and `boardDrawn` once its cards are drawn. Until then this looks every second, and shows a sentence with
// a Reload button: soon when the program stopped before its last line, and late when it runs, since its data can be slow. The page says "Loading the
// board" meanwhile, and a sentence of its own (#err) after 10 seconds. While that one shows, this waits. It never loads the page by itself.
(() => {
  const STOPPED = 3, RUNS = 15;   // looks, not seconds: a computer that sleeps counts none
  // Where the person was. Reload forgets it, since it can be what stops the page. What they typed is kept under other names and stays.
  const VIEW = ["board-steps", "board-places", "board-tab", "board-split-selected", "board-answers-open"];
  const errors = [];
  let looks = 0, notice = null;

  // A text of the board can stand in double quotes in an error's message, and an address can have a key behind its #.
  const plain = (text) => String(text || "").replace(/".*"/gs, '"..."').replace(/#\S*/g, "").slice(0, 300);
  function noteError(error, message) {
    if (window.boardDrawn || errors.length >= 3 || String(message).startsWith("ResizeObserver loop")) return;  // that one is the browser's own, and harmless
    const lines = String(error && error.stack || "").split("\n").filter(line => /:\d+:\d+\)?$/.test(line)).slice(0, 8);
    errors.push({ message: plain(message), stack: lines.map(plain) });
  }
  window.addEventListener("error", (ev) => { if (ev.message) noteError(ev.error, ev.message); });
  window.addEventListener("unhandledrejection", (ev) => noteError(ev.reason, ev.reason));

  // Names, sizes and counts. No text of a card.
  function whatIsHere() {
    const kept = {}, body = document.body, streams = document.getElementById("streams");
    try { for (const key of Object.keys(sessionStorage)) kept[key.slice(0, 60)] = sessionStorage.getItem(key).length; } catch (e) {}
    return { errors, looks, runs: !!window.boardScriptEnded, kept, step: !!(history.state && history.state.step), steps: history.length, elements: document.querySelectorAll("*").length,
      cards: streams ? streams.children.length : -1, height: body ? body.scrollHeight : 0, window: [innerWidth, innerHeight], visible: document.visibilityState,
      app: matchMedia("(display-mode: standalone)").matches, worker: !!(navigator.serviceWorker && navigator.serviceWorker.controller) };
  }

  async function reload() {
    for (const key of VIEW) for (const store of ["sessionStorage", "localStorage"]) try { window[store].removeItem(key); } catch (e) {}
    try { history.replaceState(null, "", "/"); } catch (e) {}
    // The page's own worker keeps only the offline page. It registers again when the board is drawn.
    const forget = async () => { for (const worker of await navigator.serviceWorker.getRegistrations()) await worker.unregister(); };
    if (navigator.serviceWorker) await Promise.race([forget().catch(() => {}), new Promise(done => setTimeout(done, 1000))]);
    // The page notes where the person was as it goes, which would bring the same back.
    window.addEventListener("pagehide", () => { for (const key of VIEW) try { sessionStorage.removeItem(key); } catch (e) {} });
    location.reload();
  }

  function show() {
    notice = document.createElement("div");
    notice.id = "notDrawn"; notice.setAttribute("role", "alert");
    notice.style.cssText = "position:fixed;z-index:2147483647;top:72px;left:50%;transform:translateX(-50%);box-sizing:border-box;width:min(440px,calc(100vw - 32px));padding:16px;"
      + "border:1px solid #aab0bd;border-radius:8px;background:#fff;color:#171a22;font:15px/1.5 system-ui,sans-serif";
    const text = document.createElement("p"), button = document.createElement("button");
    text.textContent = "The board could not be shown. Reload opens it again at the start. Text you typed is kept."; text.style.margin = "0 0 12px";
    button.type = "button"; button.textContent = "Reload";
    button.style.cssText = "padding:6px 14px;border:0;border-radius:6px;background:#3836c4;color:#fff;font:inherit;cursor:pointer";
    button.addEventListener("click", () => { button.disabled = true; reload(); });
    notice.append(text, button); document.body.append(notice);
    fetch("/api/not-drawn", { method: "POST", headers: { "Content-Type": "application/json", "X-Board-Token": __TOKEN__ }, body: JSON.stringify(whatIsHere()) }).catch(() => {});
  }

  const timer = setInterval(() => {
    if (window.boardDrawn) { clearInterval(timer); if (notice) notice.remove(); return; }
    if (notice || document.readyState === "loading" || !document.body) return;
    const said = document.getElementById("err");
    looks = said && !said.hidden ? 0 : looks + 1;
    if (looks >= (window.boardScriptEnded ? RUNS : STOPPED)) show();
  }, 1000);
})();
