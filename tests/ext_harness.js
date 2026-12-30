// Drives src/ext/run_tool.js with a stub pi object.
// argv[2]: JSON list of steps; prints a JSON list of per-step results.
const path = require("path");
const ext = require(path.join(__dirname, "..", "src", "ext", "run_tool.js"));

const tools = {};
const handlers = {};
let sent = [];
const pi = {
  registerTool: (t) => { tools[t.name] = t; },
  on: (name, fn) => { handlers[name] = fn; },
  sendUserMessage: (text, opts) => { sent.push({ text, opts }); },
};
const limit = process.env.HARNESS_CONNECT_LIMIT_MS;
const api = ext.register(pi, process.env, __dirname,
  limit ? { connectLimitMs: Number(limit) } : undefined);

(async () => {
  const out = [];
  const props = tools.run.parameters.properties;
  const descriptions = {};
  for (const key of Object.keys(props)) descriptions[key] = props[key].description;
  out.push({ tool: { name: tools.run.name, required: tools.run.parameters.required, descriptions } });
  for (const step of JSON.parse(process.argv[2])) {
    sent = [];
    const ctx = { sessionManager: { getBranch: () => step.branch || [] }, hasUI: false };
    const rec = {};
    if (step.kind === "run") {
      rec.result = await tools.run.execute(step.id, step.params, undefined, undefined, ctx);
    } else if (step.kind === "event") {
      const returned = await handlers[step.name](step.event || {}, ctx);
      await api.background();
      if (returned !== undefined) rec.returned = returned;
    } else {
      await handlers.agent_end({ messages: step.messages }, ctx);
    }
    rec.sent = sent;
    out.push(rec);
  }
  console.log(JSON.stringify(out));
})();
