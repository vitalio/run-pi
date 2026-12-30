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

const RETRY_CODES = new Set(["ENOENT", "ECONNREFUSED"]);
const RETRY_DELAY_MS = 200;
const RETRY_LIMIT_MS = 10000;

// One request line out, one reply line in. No reply timeout: human review can take minutes.
// Connecting is retried while the broker is not listening yet; a written request is never resent.
function request(socketPath, payload, limitMs) {
  const limit = typeof limitMs === "number" ? limitMs : RETRY_LIMIT_MS;
  const deadline = Date.now() + limit;
  return new Promise((resolve, reject) => {
    let sock = null;
    let settled = false;
    const finish = (fn, value) => {
      if (settled) return;
      settled = true;
      if (sock) sock.destroy();
      fn(value);
    };
    const attempt = () => {
      let buf = "";
      let connected = false;
      sock = net.createConnection(socketPath);
      sock.setTimeout(0);
      sock.setEncoding("utf8");
      sock.on("connect", () => {
        connected = true;
        sock.write(JSON.stringify(payload) + "\n");
      });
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
      sock.on("error", (err) => {
        if (settled) return;
        const code = (err && err.code) || "error";
        if (!connected && RETRY_CODES.has(code) && Date.now() + RETRY_DELAY_MS <= deadline) {
          sock.destroy();
          setTimeout(() => { if (!settled) attempt(); }, RETRY_DELAY_MS);
          return;
        }
        finish(reject, new Error("cannot reach the broker (" + code + " at " + socketPath + ")"));
      });
      sock.on("close", () => {
        if (connected) finish(reject, new Error("broker closed the connection"));
      });
    };
    attempt();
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

// The follow-up message for a step re-issued after a resume: pi answered the
// original tool call with a synthetic error result, so the result comes here.
function resumeMessage(reply) {
  const lines = [
    "run-pi: step " + reply.step + " was still waiting for confirmation when the " +
      "session stopped, so its tool call got no result. It was shown again after the " +
      "resume; outcome: " + (reply.outcome || "unknown") + ".",
    "",
    String(reply.output || "") || "(no output)",
  ];
  if (typeof reply.prompt === "string" && reply.prompt) lines.push("", reply.prompt);
  return lines.join("\n");
}

function parseDone(text, session) {
  const lines = (text || "").split("\n").map((l) => l.trim()).filter(Boolean);
  const m = lines.length ? DONE_RE.exec(lines[lines.length - 1]) : null;
  if (!m || m[1] !== session) return null;
  return { note: (m[2] || "").trim() || "Completed", report: text };
}

function register(pi, env, dir, opts) {
  env = env || process.env;
  const limitMs = opts && opts.connectLimitMs;
  dir = dir || __dirname;
  let bridge = null;
  const getBridge = () => bridge || (bridge = loadBridge(env, dir));
  let background = Promise.resolve();

  pi.registerTool({
    name: "run",
    label: "run",
    description: "Run a shell script through the human-reviewed run-block bridge. " +
      "Pass fix_target (a step of this session) to repair a failed step.",
    parameters: {
      type: "object",
      properties: {
        script: {
          type: "string",
          description: "Raw bash script without Markdown fences or RUN_BLOCK/RUN_FIX heredoc " +
            "wrappers; with fix_target, a Python patch on `text` instead.",
        },
        fix_target: {
          type: "string",
          description: "<session>/<step> ref of the step to repair, usually the latest failed " +
            "step or the latest slot of its fix chain; omit for normal steps.",
        },
      },
      required: ["script"],
      additionalProperties: false,
    },
    async execute(toolCallId, params, signal, onUpdate, ctx) {
      try {
        const b = getBridge();
        const req = { action: "run", token: b.token, script: params.script, reasoning: reasoningFor(ctx, toolCallId) };
        if (params.fix_target) req.fix_target = params.fix_target;
        const reply = await request(b.socket, req, limitMs);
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
        const reply = await request(b.socket, { action: "done", token: b.token, note: done.note, report: done.report }, limitMs);
        if (!reply || !reply.ok) throw new Error(reply && reply.error);
      }
    } catch (e) {
      if (ctx && ctx.hasUI && ctx.ui) ctx.ui.notify("run-pi: " + shortMessage(e && e.message), "error");
    }
    await notifyState("reply");
  });

  // Display-only state for the tab label: the model works during a turn and
  // waits for the operator after it.
  async function notifyState(state) {
    try {
      const b = getBridge();
      await request(b.socket, { action: "state", token: b.token, state }, limitMs);
    } catch (e) {
      // best effort: a missing broker must never disturb the agent
    }
  }
  // Ask the broker to re-issue a step left pending by an earlier launch. Not
  // awaited: its card waits for the operator while pi finishes starting.
  async function resumePending() {
    try {
      const b = getBridge();
      const reply = await request(b.socket, { action: "resume", token: b.token }, limitMs);
      if (!reply || !reply.ok || !reply.step) return;
      pi.sendUserMessage(resumeMessage(reply), { deliverAs: "followUp" });
    } catch (e) {
      // best effort: a missing broker must never disturb the agent
    }
  }
  pi.on("session_start", () => {
    background = resumePending();
    return notifyState("idle");
  });
  pi.on("turn_start", () => notifyState("working"));

  // The operator tracks the context limit, so automatic compaction at the fill
  // threshold is canceled; manual /compact and overflow recovery stay with pi.
  pi.on("session_before_compact", (event) =>
    (event && event.reason === "threshold" ? { cancel: true } : undefined));

  // Lets a test harness wait for the background resume request.
  return { background: () => background };
}

module.exports = (pi) => register(pi);
module.exports.default = module.exports;
module.exports.register = register;
