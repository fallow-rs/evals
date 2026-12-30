// The only route out of an agent container. It forwards model requests to the API
// and adds the credential, so no agent container holds it.
import { createServer } from "node:http";
import { request } from "node:https";

const PATHS = new Set(["/v1/messages", "/v1/messages/count_tokens"]);
const { ANTHROPIC_API_KEY: key, CLAUDE_CODE_OAUTH_TOKEN: token } = process.env;
const credential = token ? { authorization: `Bearer ${token}` } : { "x-api-key": key };

createServer((incoming, outgoing) => {
  const { pathname } = new URL(incoming.url, "http://gateway");
  if (incoming.method !== "POST" || !PATHS.has(pathname)) {
    console.log(`refused ${incoming.method} ${pathname}`);
    incoming.resume();
    outgoing.writeHead(incoming.method === "HEAD" ? 200 : 403).end();
    return;
  }
  const { authorization, "x-api-key": _key, host, connection, ...headers } = incoming.headers;
  const upstream = request(
    { host: "api.anthropic.com", path: incoming.url, method: "POST", headers: { ...headers, ...credential } },
    (response) => {
      outgoing.writeHead(response.statusCode, response.headers);
      response.pipe(outgoing);
    },
  );
  upstream.on("error", () => (outgoing.headersSent ? outgoing.destroy() : outgoing.writeHead(502).end()));
  outgoing.on("close", () => upstream.destroy());
  incoming.pipe(upstream);
}).listen(3128, "0.0.0.0");
