"use strict";
// run-pi tool extension: registers run(script, fix_target?) and forwards
// "[SESSION] DONE" replies. It talks to the run-pi broker over a Unix socket.
const fs = require("fs");
const net = require("net");
const path = require("path");

const DONE_RE = /^\[([^\]\s]+)\]\s+DONE(?::\s*(.*))?$/;
const MAX_MESSAGE = 200;

function shortMessage(text) {
  const line = String(text || "failed").trim().split("\n")[0];
  return line.slice(0, MAX_MESSAGE) || "failed";
}

function errorResult(text) {
  return { content: [{ type: "text", text: "run-pi: " + shortMessage(text) }], isError: true, details: {} };
}

function loadBridge(env, dir) {
  const file = env.RUN_PI_BRIDGE || path.join(dir, "bridge.json");
  let doc;
  try {
    doc = JSON.parse(fs.readFileSync(file, "utf8"));
  } catch (e) {
    throw new Error("cannot read bridge.json");
  }
  if (!doc || typeof doc.token !== "string" || typeof doc.session !== "string") {
    throw new Error("invalid bridge.json");
  }
  // A relative socket is resolved against the directory of the bridge.json actually loaded.
  const fromDoc = typeof doc.socket === "string" && doc.socket
    ? path.resolve(path.dirname(file), doc.socket) : "";
  const socket = env.RUN_PI_SOCKET || fromDoc;
  if (!socket) throw new Error("no broker socket");
  return { socket, session: doc.session, token: doc.token };
}

// One request line out, one reply line in. No timeout: human review can take minutes.
function request(socketPath, payload) {
  return new Promise((resolve, reject) => {
    const sock = net.createConnection(socketPath);
    let buf = "";
    let settled = false;
    const finish = (fn, value) => {
      if (settled) return;
      settled = true;
      sock.destroy();
      fn(value);
    };
    sock.setTimeout(0);
    sock.setEncoding("utf8");
    sock.on("connect", () => sock.write(JSON.stringify(payload) + "\n"));
    sock.on("data", (chunk) => {
      buf += chunk;
      const end = buf.indexOf("\n");
      if (end < 0) return;
      try {
        finish(resolve, JSON.parse(buf.slice(0, end)));
      } catch (e) {
        finish(reject, new Error("invalid reply from broker"));
      }
    });
    sock.on("error", () => finish(reject, new Error("cannot reach the broker")));
    sock.on("close", () => finish(reject, new Error("broker closed the connection")));
  });
}

// Text blocks (never thinking) before the matching toolCall of its assistant message.
function reasoningFor(ctx, toolCallId) {
  try {
    const branch = ctx.sessionManager.getBranch();
    for (let i = branch.length - 1; i >= 0; i--) {
      const msg = branch[i] && branch[i].message;
      if (!msg || msg.role !== "assistant" || !Array.isArray(msg.content)) continue;
      const at = msg.content.findIndex((b) => b && b.type === "toolCall" && b.id === toolCallId);
      if (at < 0) continue;
      return msg.content
        .slice(0, at)
        .filter((b) => b && b.type === "text" && typeof b.text === "string")
        .map((b) => b.text.trim())
        .filter(Boolean)
        .join("\n\n");
    }
  } catch (e) {
    // reasoning is display-only; never fail a step because of it
  }
  return "";
}

function lastAssistantText(messages) {
  for (let i = (messages || []).length - 1; i >= 0; i--) {
    const msg = messages[i];
    if (!msg || msg.role !== "assistant") continue;
    if (msg.stopReason === "error" || msg.stopReason === "aborted") return null;
    if (!Array.isArray(msg.content) || msg.content.some((b) => b && b.type === "toolCall")) return null;
    return msg.content
      .filter((b) => b && b.type === "text" && typeof b.text === "string")
      .map((b) => b.text)
      .join("\n")
      .trim();
  }
  return null;
}

function parseDone(text, session) {
  const lines = (text || "").split("\n").map((l) => l.trim()).filter(Boolean);
  const m = lines.length ? DONE_RE.exec(lines[lines.length - 1]) : null;
  if (!m || m[1] !== session) return null;
  return { note: (m[2] || "").trim() || "Completed", report: text };
}

function register(pi, env, dir) {
  env = env || process.env;
  dir = dir || __dirname;
  let bridge = null;
  const getBridge = () => bridge || (bridge = loadBridge(env, dir));

  pi.registerTool({
    name: "run",
    label: "run",
    description: "Run a shell script through the human-reviewed run-block bridge. " +
      "Pass fix_target (a step of this session) to repair a failed step.",
    parameters: {
      type: "object",
      properties: {
        script: { type: "string", description: "Script to run" },
        fix_target: { type: "string", description: "Failed step to repair (optional)" },
      },
      required: ["script"],
      additionalProperties: false,
    },
    async execute(toolCallId, params, signal, onUpdate, ctx) {
      try {
        const b = getBridge();
        const req = { action: "run", token: b.token, script: params.script, reasoning: reasoningFor(ctx, toolCallId) };
        if (params.fix_target) req.fix_target = params.fix_target;
        const reply = await request(b.socket, req);
        if (!reply || !reply.ok) return errorResult(reply && reply.error);
        if (typeof reply.prompt === "string" && reply.prompt) {
          pi.sendUserMessage(reply.prompt, { deliverAs: "steer" });
        }
        return {
          content: [{ type: "text", text: String(reply.output || "") || "(no output)" }],
          details: { step: reply.step, outcome: reply.outcome },
        };
      } catch (e) {
        return errorResult(e && e.message);
      }
    },
  });

  pi.on("agent_end", async (event, ctx) => {
    try {
      const b = getBridge();
      const text = lastAssistantText(event.messages);
      const done = text && parseDone(text, b.session);
      if (done) {
        const reply = await request(b.socket, { action: "done", token: b.token, note: done.note, report: done.report });
        if (!reply || !reply.ok) throw new Error(reply && reply.error);
      }
    } catch (e) {
      if (ctx && ctx.hasUI && ctx.ui) ctx.ui.notify("run-pi: " + shortMessage(e && e.message), "error");
    }
    await notifyState("reply");
  });

  // Display-only state for the tab label; the model waits for the operator after its turn.
  async function notifyState(state) {
    try {
      const b = getBridge();
      await request(b.socket, { action: "state", token: b.token, state });
    } catch (e) {
      // best effort: a missing broker must never disturb the agent
    }
  }
  pi.on("session_start", () => notifyState("idle"));
  pi.on("turn_start", () => notifyState("idle"));
}

module.exports = (pi) => register(pi);
module.exports.default = module.exports;
module.exports.register = register;
