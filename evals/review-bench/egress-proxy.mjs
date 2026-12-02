// The reviewer's only way out: a forward proxy that reaches the model and nothing else.
// The benchmark's expected findings are public, so an open network lets an agent
// look up the answers. ALLOW is a comma-separated list of host:port.
import http from "node:http";
import net from "node:net";

const allowed = new Set((process.env.ALLOW ?? "").split(",").filter(Boolean));

function refuse(target) {
  console.log(`DENY ${target}`);
}

const server = http.createServer((request, response) => {
  // Plain HTTP arrives with an absolute URL (a local model server).
  let url;
  try { url = new URL(request.url); } catch { response.writeHead(400).end(); return; }
  const target = `${url.hostname}:${url.port || 80}`;
  if (!allowed.has(target)) { refuse(target); response.writeHead(403).end(); return; }
  const upstream = http.request(url, { method: request.method, headers: request.headers }, (answer) => {
    response.writeHead(answer.statusCode, answer.headers);
    answer.pipe(response);
  });
  upstream.on("error", () => response.destroy());
  request.pipe(upstream);
});

server.on("connect", (request, client, head) => {
  client.on("error", () => {});
  if (!allowed.has(request.url)) { refuse(request.url); client.end("HTTP/1.1 403 Forbidden\r\n\r\n"); return; }
  const [host, port] = request.url.split(":");
  const upstream = net.connect(Number(port), host, () => {
    client.write("HTTP/1.1 200 Connection Established\r\n\r\n");
    upstream.write(head);
    upstream.pipe(client);
    client.pipe(upstream);
  });
  upstream.on("error", () => client.destroy());
});

// HOST limits who may use the proxy. In a container it stays unset (the isolated network is
// the limit); on the host (no Docker) it is 127.0.0.1, so that nothing else on the network can.
const listening = () => console.log(`allow: ${[...allowed].join(" ")}`);
const port = Number(process.env.PORT ?? 3128);
if (process.env.HOST) server.listen(port, process.env.HOST, listening);
else server.listen(port, listening);
