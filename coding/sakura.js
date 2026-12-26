// What pi gets from Sakura. Runs inside the sandbox, so nothing here is a safety rule: the rules are in
// src/sakura/coding.py, on the other side of the two sockets.
import net from "node:net";

const MODEL = process.env.SAKURA_CODE_MODEL_SOCKET;
const BROKER = process.env.SAKURA_CODE_BROKER_SOCKET;
const PORT = Number(process.env.SAKURA_CODE_PORT);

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
    server.listen(PORT, "127.0.0.1", () => { server.unref(); resolve(); });
  });
}

function ask(op, args, signal) {
  return new Promise((resolve, reject) => {
    const socket = net.connect(BROKER);
    let text = "";
    signal?.addEventListener("abort", () => { socket.destroy(); reject(new Error("stopped")); }, { once: true });
    socket.on("connect", () => socket.write(JSON.stringify({ op, args }) + "\n"));
    socket.on("data", (chunk) => { text += chunk; });
    socket.on("error", reject);
    socket.on("end", () => {
      try {
        const reply = JSON.parse(text);
        if (reply.ok) resolve(reply.text); else reject(new Error(reply.text));
      } catch { reject(new Error("Sakura gave no answer")); }
    });
  });
}

const words = (description) => ({ type: "string", description });

export default async function (pi) {
  await relay();
  const tool = (name, label, description, properties, required = Object.keys(properties)) => pi.registerTool({
    name, label, description, parameters: { type: "object", properties, required, additionalProperties: false },
    async execute(_id, params, signal) {
      return { content: [{ type: "text", text: await ask(name, params, signal) }], details: {} };
    },
  });
  tool("recall", "Recall", "Search the user's own notes in Sakura's memory: decisions, preferences, how things are done.",
    { query: words("a few search words") });
  tool("search_documents", "Search documents", "Search the documents the user has let Sakura index. Gives path and lines.",
    { query: words("a few search words") });
  tool("remember", "Remember", "Suggest a note for Sakura's memory. The user is asked, and it is saved only if they agree.",
    { content: words("the note, in one or two sentences") });
  tool("outside", "Outside the project",
    "Run one shell command outside the project folder, or with the network. The user sees the exact command and is asked each "
    + "time. Use it only when the work needs it; everything inside the project goes through bash, read, edit and write.",
    { command: words("the exact shell command"), folder: words("the absolute folder to run it in; the project when left out") },
    ["command"]);
}
