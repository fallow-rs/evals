// The only route out of an agent container: a CONNECT proxy for the model API.
import { createServer } from "node:http";
import { connect } from "node:net";

const ALLOWED = new Set(["api.anthropic.com:443"]);

const server = createServer((_request, response) => response.writeHead(403).end());
server.on("connect", (request, client, head) => {
  client.on("error", () => client.destroy());
  if (!ALLOWED.has(request.url)) {
    console.log(`refused ${request.url}`);
    client.end("HTTP/1.1 403 Forbidden\r\n\r\n");
    return;
  }
  const [host, port] = request.url.split(":");
  const upstream = connect(Number(port), host, () => {
    client.write("HTTP/1.1 200 Connection Established\r\n\r\n");
    upstream.write(head);
    upstream.pipe(client).pipe(upstream);
  });
  upstream.on("error", () => client.destroy());
  client.on("close", () => upstream.destroy());
});
server.listen(3128, "0.0.0.0");
