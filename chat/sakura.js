// The conversation with Sakura, in pi. This file and pi are all that runs in here: pi's own shell and file tools are off, so
// nothing the model writes is ever run beside the keys below. What a tool may do is decided in src/sakura/chat.py.
import fs from "node:fs";
import net from "node:net";
import { getMarkdownTheme } from "@earendil-works/pi-coding-agent";
import { Markdown, matchesKey, Text, wrapTextWithAnsi } from "@earendil-works/pi-tui";

const { SAKURA_CHAT_MODEL: MODEL, SAKURA_CHAT_BROKER: BROKER, SAKURA_CHAT_TOOLS: TOOLS, SAKURA_CHAT_FOLDER: FOLDER } = process.env;
export const EARLY = 400; // milliseconds: a key pressed so soon was meant for something else
export const ALONE = 150; // and one that is followed by another so soon is the beginning of a word

function relay() {
  const server = net.createServer((client) => {
    const model = net.connect(MODEL);
    client.pipe(model).pipe(client);
    const end = () => { client.destroy(); model.destroy(); };
    client.on("error", end);
    model.on("error", end);
  });
  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(Number(process.env.SAKURA_CHAT_PORT), "127.0.0.1", () => { server.unref(); resolve(); });
  });
}

function tell(request, signal) {
  return new Promise((resolve, reject) => {
    const socket = net.connect(BROKER);
    const parts = [];
    const stop = () => { socket.destroy(); reject(new Error("stopped")); };
    if (signal?.aborted) return stop();
    signal?.addEventListener("abort", stop, { once: true });
    socket.on("connect", () => socket.write(JSON.stringify(request) + "\n"));
    socket.on("data", (part) => parts.push(part));
    socket.on("error", reject);
    socket.on("end", () => {
      signal?.removeEventListener("abort", stop);
      try { resolve(JSON.parse(Buffer.concat(parts).toString("utf8"))); } catch { reject(new Error("Sakura gave no answer")); }
    });
  });
}

// The card: q yes, w no, e something else instead. `a` is there when Sakura allows it, `d` shows everything.
export class Card {
  constructor(ask, theme, redraw, done, clock = Date.now) {
    Object.assign(this, { ask, theme, redraw, done, clock, since: clock(), full: false, key: "", timer: undefined });
  }
  keys() {
    return [["q", "approve"], ["w", "deny"], ["e", "steer: say what to do instead"], ...(this.ask.stand ? [["a", "always, in this conversation"]] : []), ["d", this.full ? "less" : "details"]];
  }
  render(width) {
    const { theme } = this;
    const lines = (this.full ? this.ask.full : this.ask.lines).flatMap((line) => wrapTextWithAnsi(line, Math.max(20, width - 4)));
    const keys = this.keys().map(([key, does]) => theme.fg("accent", key) + " " + theme.fg("dim", does)).join("   ");
    return [theme.fg("warning", "─".repeat(width)), ...lines.map((line, at) => "  " + (at || this.full ? line : theme.bold(line))), "", ...wrapTextWithAnsi(keys, Math.max(20, width - 4)).map((line) => "  " + line)];
  }
  handleInput(data) {
    if (this.clock() - this.since < EARLY) return;
    if (this.timer) { // two keys at once: somebody is writing, and that is no answer
      clearTimeout(this.timer);
      this.timer = undefined;
      this.since = this.clock();
      return;
    }
    if (matchesKey(data, "escape") || matchesKey(data, "ctrl+c")) return this.done({ yes: false });
    const key = data.length === 1 ? data.toLowerCase() : "";
    if (!this.keys().some(([one]) => one === key)) return;
    this.timer = setTimeout(() => { this.timer = undefined; this.press(key); }, ALONE);
  }
  press(key) {
    if (key === "d") { this.full = !this.full; this.redraw(); return; }
    this.done({ q: { yes: true }, a: { yes: true, always: true }, w: { yes: false }, e: { yes: false, steer: true } }[key]);
  }
  invalidate() {}
}

async function decide(ask, ctx, signal) {
  const answer = { op: "decide", id: ask.id, digest: ask.digest, yes: false };
  if (ctx.mode !== "tui") {
    const reply = await tell(answer);
    return { ...reply, text: "This needs the user's yes, and nobody is here to give it. Nothing was run. Say what you wanted to do." };
  }
  const pressed = await ctx.ui.custom((tui, theme, _keys, done) => {
    const card = new Card(ask, theme, () => tui.requestRender(), done);
    signal?.addEventListener("abort", () => done({ yes: false }), { once: true });
    return card;
  });
  if (pressed?.steer) answer.said = (await ctx.ui.input("What should Sakura do instead?", "", { signal })) || "";
  else if (pressed?.yes) {
    Object.assign(answer, pressed);
    if (ask.confirm) {
      answer.confirm = (await ctx.ui.input(`This changes production. To approve, type ${ask.confirm}`, "", { signal })) || "";
      if (answer.confirm !== ask.confirm) answer.yes = false;
    }
  }
  return tell(answer, answer.yes ? signal : undefined);
}

const shown = (value, most) => { const text = String(value ?? "").replace(/\s+/g, " "); return text.length > most ? text.slice(0, most) + "…" : text; };
const plain = (text) => text.replace(/<\/?untrusted_data[^>]*>\n?/g, "").trim();

export default async function (pi) {
  await relay();
  let used = [];

  for (const { name, description, parameters } of JSON.parse(fs.readFileSync(TOOLS, "utf8"))) {
    pi.registerTool({
      name, description, parameters, label: name, executionMode: "sequential",
      async execute(_id, args, signal, _update, ctx) {
        const tool = name === "cap_use" ? String(args.tool || "") : name.replace(/^cap_/, "").replace("__", ".");
        used = [...used.filter((each) => each !== tool), tool].slice(-6);
        let reply = await tell({ op: "call", name, args }, signal);
        if (reply.ask) reply = await decide(reply.ask, ctx, signal);
        return { content: [{ type: "text", text: reply.text }], details: { ok: reply.ok } };
      },
      renderCall(args, theme) {
        const tool = name === "cap_use" ? args.tool : name.replace(/^cap_/, "").replace("__", ".");
        const given = name === "cap_use" ? args.args : args;
        return new Text(theme.fg("toolTitle", theme.bold(String(tool ?? name).replace(/[._]/g, " "))) + " " + theme.fg("muted", shown(given && Object.values(given).map((each) => (typeof each === "string" ? each : JSON.stringify(each))).join(", "), 160)), 0, 0);
      },
      renderResult(result, { expanded, isPartial }, theme) {
        if (isPartial) return new Text(theme.fg("dim", "…"), 0, 0);
        const lines = plain(result.content.map((each) => each.text || "").join("\n")).split("\n");
        const some = expanded ? lines : lines.slice(0, 4).map((line) => shown(line, 200));
        return new Text(theme.fg(result.details?.ok === false ? "warning" : "toolOutput", some.join("\n") + (lines.length > some.length ? `\n… ${lines.length - some.length} more lines, ctrl+o` : "")), 0, 0);
      },
    });
  }

  for (const type of ["sakura-quick", "sakura-look"]) pi.registerMessageRenderer(type, (message) => new Markdown(words(message), 1, 0, getMarkdownTheme()));

  // An answer that needs no model comes at once, also while the model is busy or off.
  pi.on("input", async (event, ctx) => {
    if (event.source === "extension" || event.text.startsWith("/")) return { action: "continue" };
    const reply = await tell({ op: "hear", text: event.text, used, instant: ctx.isIdle() && !event.images?.length }).catch(() => ({}));
    if (reply.instant) {
      pi.sendMessage({ customType: "sakura-quick", content: `**${event.text}**\n\n${reply.instant}\n\n*${reply.from}*`, display: true });
      return { action: "handled" };
    }
    offer = reply.offer || "";
    if (reply.busy && ctx.isIdle()) ctx.ui.notify("The model is busy with something else on this computer. It answers as soon as it is free. /look WORDS searches without it.", "info");
    return { action: "continue" };
  });
  let offer = "";
  pi.on("before_agent_start", () => {
    const content = offer;
    offer = "";
    return content ? { message: { customType: "sakura-offer", content, display: false } } : undefined;
  });

  // The fallback: when the model gives no answer, what this computer knows about the question.
  pi.on("agent_settled", async (event, ctx) => {
    if (event.aborted) return;
    const branch = ctx.sessionManager.getBranch().filter((each) => each.type === "message").map((each) => each.message);
    const last = branch.at(-1);
    if (last?.role !== "assistant" || last.stopReason !== "error") return;
    const asked = words(branch.findLast((each) => each.role === "user"));
    const found = asked ? await tell({ op: "look", query: asked, typed: true }).catch(() => undefined) : undefined;
    pi.sendMessage({ customType: "sakura-look", content: found?.ok ? `The model gave no answer. This is what I found on this computer:\n\n${found.text}` : "The model gave no answer, and nothing on this computer fits the question.", display: true }, { triggerTurn: false });
  });

  pi.on("session_start", async (_event, ctx) => {
    const messages = ctx.sessionManager.getBranch().filter((each) => each.type === "message" || each.type === "custom_message")
      .map((each) => ({ who: each.message?.role === "user" ? "user" : "other", text: words(each.message ?? each) }));
    await tell({ op: "again", messages });
    if (!ctx.hasUI) return;
    const status = await tell({ op: "status" }).catch(() => ({}));
    ctx.ui.setTitle("Sakura");
    ctx.ui.setHeader((_tui, theme) => new Text(`${theme.fg("accent", theme.bold("Sakura"))} ${theme.fg("dim", `in ${FOLDER}, with ${status.tools ?? "all"} tools`)}\n`
      + theme.fg("dim", `Looking is free. A change waits for a key: q approve, w deny, e steer. While she works, Enter steers and Esc stops.\n/look WORDS searches here without the model. Documentation: ${status.sets?.join(", ") || "none yet, sakura reference add usual"}`), 1, 0));
    ctx.ui.setStatus("sakura", "q approve · w deny · e steer");
  });

  pi.on("user_bash", () => ({ result: { output: "There is no shell in here. Ask Sakura to run it, and approve it with q.", exitCode: 1, cancelled: false, truncated: false } }));

  pi.registerCommand("look", {
    description: "search manuals, documentation, files and notes on this computer, without the model",
    handler: async (args, ctx) => {
      if (!args.trim()) return ctx.ui.notify("What for? /look WORDS", "warning");
      const found = await tell({ op: "look", query: args, typed: true });
      pi.sendMessage({ customType: "sakura-look", content: found.text, display: true }, { triggerTurn: false });
    },
  });
  pi.registerCommand("deep", {
    description: "think longer about the next questions, or as before again",
    handler: async (_args, ctx) => {
      const deep = pi.getThinkingLevel() !== "high";
      pi.setThinkingLevel(deep ? "high" : "low");
      ctx.ui.notify(deep ? "Thinking longer from now on. Answers take more time." : "Thinking as usual again.", "info");
    },
  });
}

function words(message) {
  const content = message?.content;
  return typeof content === "string" ? content : (content ?? []).map((each) => each.text || "").join("\n");
}
