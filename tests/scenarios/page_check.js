// What a board page shows for one session after it has been open for a while: whether it marks the session
// "not listening", and the mark's tooltip. Headless Chromium, through Playwright for Node.
//   node page_check.js <port> <session name> <seconds to keep the page open>
// Prints one JSON line. Exits 3 when Playwright cannot be loaded (set NODE_PATH to the node_modules holding
// @playwright/test), so the scenario reports the check as skipped.
let chromium;
try {
  ({ chromium } = require("@playwright/test"));
} catch (e) {
  console.error("Playwright for Node not found: " + e.message);
  process.exit(3);
}
const [port, session, seconds] = process.argv.slice(2);
(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage();
  await page.goto("http://127.0.0.1:" + port + "/");   // the page carries its own token
  await page.waitForTimeout(Number(seconds) * 1000);
  const seen = await page.evaluate((name) => ({
    notListening: notListening(name),
    tip: notListening(name) ? notListeningTip(name) : "",
    chips: [...document.querySelectorAll(".chip.owner")].map(chip => ({ text: chip.innerText, className: chip.className })),
  }), session);
  await browser.close();
  console.log(JSON.stringify(seen));
})().catch(error => { console.error(error.stack || String(error)); process.exit(1); });
