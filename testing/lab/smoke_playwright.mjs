// Smoke test for the pinned Playwright MCP server: speaks MCP over stdio, lists tools, opens a page with the system Edge.
import { spawn } from "node:child_process";
const child = spawn(process.execPath, ["node_modules/@playwright/mcp/cli.js", "--browser", "msedge", "--headless", "--isolated"], { stdio: ["pipe", "pipe", "inherit"] });
let buf = ""; const waiting = new Map();
child.stdout.on("data", (d) => { buf += d; let i; while ((i = buf.indexOf("\n")) >= 0) { const line = buf.slice(0, i); buf = buf.slice(i + 1); try { const m = JSON.parse(line); waiting.get(m.id)?.(m); } catch {} } });
let id = 0; const call = (method, params) => new Promise((ok) => { const n = ++id; waiting.set(n, ok); child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: n, method, params }) + "\n"); });
const timer = setTimeout(() => { console.log("TIMEOUT"); child.kill(); process.exit(2); }, 90000);
await call("initialize", { protocolVersion: "2024-11-05", capabilities: {}, clientInfo: { name: "iris-smoke", version: "0" } });
child.stdin.write(JSON.stringify({ jsonrpc: "2.0", method: "notifications/initialized" }) + "\n");
const tools = (await call("tools/list", {})).result.tools.map((t) => t.name);
console.log("tools:", tools.length, tools.slice(0, 6).join(", "));
const nav = await call("tools/call", { name: "browser_navigate", arguments: { url: "https://openiris.vercel.app/" } });
const text = nav.result?.content?.map((c) => c.text).join("\n") ?? JSON.stringify(nav.error);
console.log("page title line:", (text.match(/Page Title: .*/) ?? ["(none)"])[0]);
clearTimeout(timer); child.kill(); process.exit(text.includes("Page Title") ? 0 : 1);
