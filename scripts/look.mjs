// Looks at live pages the way a visitor's browser does, without any sign-in:
//   node scripts/look.mjs FOLDER URL... [--press "Log in"]
// For every address it says where the browser ended up, which backend requests the page made, what failed, and whether the page asked its own
// address for data (it must ask backend.<app>). A picture of each page goes to FOLDER. "LOOK" is not always a fault: a visitor who isn't signed
// in gets a 401 from /v1/me. With --press it clicks the button or link with exactly this text, and shows where that leads: "Log in" has to end
// on our sign-in page, and "Continue with Google" there on Google's, without a complaint about the return address.
// Every address gets a browser of its own, so that two sign-ins don't replace each other. Needs Node 22 and Chrome (or CHROME=/path/to/it).
import { spawn } from "node:child_process"; import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync, existsSync } from "node:fs"; import { tmpdir } from "node:os"; import { join } from "node:path";
const args = process.argv.slice(2), at = args.indexOf("--press"), press = at < 0 ? "" : args.splice(at, 2)[1], [out, ...urls] = args;
if (!out || !urls.length || !urls.every((u) => /^https?:/.test(u)) || press === undefined) { console.error('node scripts/look.mjs FOLDER URL... [--press "Log in"]'); process.exit(2); }
mkdirSync(out, { recursive: true });
const program = process.env.CHROME ?? (process.platform === "darwin" ? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" : "google-chrome");
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const look = async (url) => {
  const dir = mkdtempSync(join(tmpdir(), "look-"));
  const chrome = spawn(program, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${dir}`, "--no-first-run", "--window-size=1280,900", "about:blank"], { stdio: "ignore" });
  try {
    const file = join(dir, "DevToolsActivePort"); for (let i = 0; i < 100 && !existsSync(file); i++) await wait(100); await wait(200);
    const port = readFileSync(file, "utf8").split("\n")[0];
    const t = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: "PUT" })).json();
    const ws = new WebSocket(t.webSocketDebuggerUrl); await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
    let n = 0; const answers = new Map(), sent = new Map(), bad = [], own = [], api = new Map(), said = [];
    const ask = (method, params = {}) => new Promise((r) => { const id = ++n; answers.set(id, r); ws.send(JSON.stringify({ id, method, params })); });
    const host = new URL(url).host;
    ws.onmessage = ({ data }) => {
      const m = JSON.parse(data); if (m.id) return answers.get(m.id)?.(m.result ?? m.error);
      const p = m.params;
      if (m.method === "Network.requestWillBeSent") sent.set(p.requestId, `${p.request.method} ${p.request.url}`);
      if (m.method === "Network.responseReceived") {
        const u = new URL(p.response.url), line = `${p.response.status} ${sent.get(p.requestId)?.slice(0, 150)}`;
        if (/^backend\./.test(u.host)) api.set(line.split("?")[0], 1);
        if (u.host === host && /^\/(api\/)?v\d+\//.test(u.pathname)) own.push(line);
        if (p.response.status >= 400) bad.push(line);
      }
      if (m.method === "Network.loadingFailed" && !p.canceled) bad.push(`${p.errorText} ${p.blockedReason ?? ""}${p.corsErrorStatus?.corsError ?? ""} ${sent.get(p.requestId)?.slice(0, 150)}`);
      if (m.method === "Runtime.exceptionThrown") said.push("exception: " + (p.exceptionDetails.exception?.description ?? p.exceptionDetails.text).slice(0, 200));
      if (m.method === "Runtime.consoleAPICalled" && p.type === "error") said.push("console: " + p.args.map((a) => a.value ?? a.description ?? "").join(" ").slice(0, 200));
      if (m.method === "Log.entryAdded" && p.entry.level === "error" && p.entry.source !== "network") said.push(`${p.entry.source}: ${p.entry.text.slice(0, 200)}`);
    };
    await Promise.all(["Network.enable", "Runtime.enable", "Log.enable", "Page.enable"].map((m) => ask(m)));
    await ask("Page.navigate", { url }); await wait(press ? 6000 : 9000);
    if (press) {
      const hit = await ask("Runtime.evaluate", { returnByValue: true, userGesture: true, expression: `(() => { const b = [...document.querySelectorAll("button,a")].find((e) => e.innerText.trim() === ${JSON.stringify(press)}); b?.click(); return !!b })()` });
      if (hit.result?.value) await wait(9000); else said.push(`there is no button or link "${press}"`);
    }
    const see = await ask("Runtime.evaluate", { returnByValue: true, expression: "JSON.stringify({at:location.origin+location.pathname,title:document.title,words:(document.body?.innerText||'').replace(/\\s+/g,' ').trim().slice(0,170),length:(document.body?.innerText||'').length})" });
    const shot = await ask("Page.captureScreenshot", { format: "jpeg", quality: 55 }), name = url.replace(/^https:\/\//, "").replace(/[^a-z0-9]+/gi, "-").slice(0, 70);
    if (shot?.data) writeFileSync(join(out, name + ".jpg"), Buffer.from(shot.data, "base64")); ws.close();
    const v = JSON.parse(see.result?.value ?? "{}");
    return [`${bad.length + own.length + said.length ? "LOOK" : "good"} ${url}`, `     at ${v.at} | ${v.title} | ${v.length} characters: ${v.words}`, ...[...api.keys()].slice(0, 6).map((x) => "     backend: " + x), ...own.map((x) => "     OWN ADDRESS: " + x), ...bad.map((x) => "     failed: " + x), ...said.map((x) => "     " + x)].join("\n");
  } finally { chrome.kill(); await wait(500); rmSync(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); }
};
// Four browsers at a time are enough for one computer.
const left = [...urls], said = new Map();
await Promise.all(Array.from({ length: Math.min(4, urls.length) }, async () => { for (let u; (u = left.shift()); ) said.set(u, await look(u).catch((e) => `LOOK ${u}: ${e?.message ?? e}`)); }));
console.log(urls.map((u) => said.get(u)).join("\n"));
