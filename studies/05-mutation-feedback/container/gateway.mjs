// The only route out of an agent container. It forwards model requests to the API
// and adds the credential, so no agent container holds it. It refuses requests that
// make the API itself read from the internet, such as web search.
import { createServer } from "node:http";
import { request } from "node:https";

const PATHS = new Set(["/v1/messages", "/v1/messages/count_tokens"]);
const HEADERS = ["accept", "anthropic-beta", "anthropic-version", "content-type", "user-agent", "x-app"];
const MAX_BYTES = 32 * 1024 * 1024;
const { ANTHROPIC_API_KEY: key, CLAUDE_CODE_OAUTH_TOKEN: token, STUDY_MODEL: model } = process.env;
const credential = token ? { authorization: `Bearer ${token}` } : { "x-api-key": key };

/** True when a content block of any depth points to a URL or a stored file. */
const hasRemoteSource = (value) => {
  if (value === null || typeof value !== "object") return false;
  if (["url", "file"].includes(value.source?.type)) return true;
  return Object.values(value).some(hasRemoteSource);
};

const refusal = (body) => {
  if (body === null || typeof body !== "object") return "body";
  if (body.model !== model) return `model ${String(body.model).slice(0, 60)}`;
  if (body.mcp_servers !== undefined || body.container !== undefined) return "server feature";
  const tools = body.tools ?? [];
  if (!Array.isArray(tools)) return "tools";
  const remote = tools.find((tool) => (tool?.type ?? "custom") !== "custom");
  if (remote) return `server tool ${String(remote.type).slice(0, 60)}`;
  return hasRemoteSource([body.messages, body.system]) ? "remote source" : null;
};

const refuse = (outgoing, status, reason) => {
  console.log(`refused ${reason}`);
  outgoing.writeHead(status, { "content-type": "application/json", connection: "close" });
  outgoing.end(JSON.stringify({ type: "error", error: { type: "permission_error", message: `gateway: ${reason}` } }));
};

const forward = (path, incoming, body, outgoing) => {
  const headers = Object.fromEntries(HEADERS.filter((n) => incoming.headers[n]).map((n) => [n, incoming.headers[n]]));
  const text = Buffer.from(JSON.stringify(body));
  const upstream = request(
    { host: "api.anthropic.com", path, method: "POST", headers: { ...headers, ...credential, "content-length": text.length } },
    (response) => {
      outgoing.writeHead(response.statusCode, response.headers);
      response.on("error", () => outgoing.destroy());
      response.pipe(outgoing);
    },
  );
  upstream.on("error", () => (outgoing.headersSent ? outgoing.destroy() : outgoing.writeHead(502).end()));
  outgoing.on("close", () => upstream.destroy());
  upstream.end(text);
};

createServer(async (incoming, outgoing) => {
  try {
    const [path] = incoming.url.split("?");
    if (incoming.method !== "POST" || !PATHS.has(path)) {
      refuse(outgoing, 403, "path");
      return;
    }
    const chunks = [];
    let size = 0;
    for await (const chunk of incoming) {
      size += chunk.length;
      if (size > MAX_BYTES) {
        refuse(outgoing, 413, "size");
        return;
      }
      chunks.push(chunk);
    }
    const body = JSON.parse(Buffer.concat(chunks).toString("utf8"));
    const reason = refusal(body);
    if (reason) refuse(outgoing, 403, reason);
    else forward(incoming.url.includes("beta=true") ? `${path}?beta=true` : path, incoming, body, outgoing);
  } catch {
    if (outgoing.headersSent) outgoing.destroy();
    else refuse(outgoing, 400, "request");
  }
}).listen(3128, "0.0.0.0");
