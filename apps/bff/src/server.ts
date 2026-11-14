import { createServer, type ServerResponse } from "node:http";

const port = Number(process.env["PORT"] ?? 3001);
const host = process.env["HOST"] ?? "0.0.0.0";

function writeJson(res: ServerResponse, status: number, body: unknown): void {
  const payload = JSON.stringify(body);
  res.writeHead(status, { "content-type": "application/json" });
  res.end(payload);
}

const server = createServer((req, res) => {
  if (req.method === "GET" && req.url === "/health") {
    writeJson(res, 200, { status: "ok" });
    return;
  }
  writeJson(res, 404, { error: "not_found" });
});

server.listen(port, host, () => {
  process.stdout.write(`bff listening on ${host}:${port}\n`);
});
