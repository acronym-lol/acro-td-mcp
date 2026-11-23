/**
 * A stand-in for AcroMCP inside TouchDesigner: an HTTP server on a free port,
 * plus a registry file in a temp folder that points the client at it.
 */

import * as http from "node:http";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import type { AddressInfo } from "node:net";

export interface RecordedRequest {
  method: string;
  path: string;
  query: Record<string, string>;
  headers: http.IncomingHttpHeaders;
  body: unknown;
}

export interface FakeReply {
  status?: number;
  body: unknown;
}

export type Route = (req: RecordedRequest) => FakeReply | Promise<FakeReply>;

export const FAKE_TOKEN = "fake-token-3f9c1e7d";

/** Stand-in base64 image data for td_view replies. */
export const FAKE_IMAGE = Buffer.from("not really a jpeg").toString("base64");

export interface FakeTD {
  port: number;
  /** Folder that holds the registry file; also the fake project's path. */
  dir: string;
  registryPath: string;
  requests: RecordedRequest[];
  /** Replace or add a route, keyed "METHOD /path". */
  route(key: string, handler: Route): void;
  close(): Promise<void>;
}

/** Routes that answer like a healthy AcroMCP. Tests override what they need. */
function defaultRoutes(): Map<string, Route> {
  const ok = (body: unknown): Route => () => ({ body });
  return new Map<string, Route>([
    ["GET /", ok({ status: "ok", td_version: "099", td_build: "2025.32820", project: "fake", osName: "Windows" })],
    ["POST /api/exec", (r) => ({ body: { success: true, result: 2, type: "int", stdout: "", stderr: "", from_op: "/", echo: r.body } })],
    ["GET /api/op", (r) => ({ body: { op: { name: "noise1", path: r.query.path, type: "noiseTOP", family: "TOP", params: {} } } })],
    ["GET /api/children", (r) => ({ body: { path: r.query.path ?? "/", children: [] } })],
    ["POST /api/par", (r) => ({ body: { path: (r.body as any).path, set: (r.body as any).pars } })],
    ["POST /api/dat", (r) => ({ body: { path: (r.body as any).path, lines: 1, range: [1, 1], text: "x" } })],
    ["GET /api/perf", (r) => ({ body: { path: r.query.path ?? "/", fps_target: 60, slowest: [] } })],
    ["GET /api/members", (r) => ({ body: { class: r.query.name, members: [{ name: "eval", kind: "method", doc: "The value." }] } })],
    // A 1x1 JPEG-ish payload is enough: the server passes it through untouched
    ["POST /api/view", (r) => ({ body: { path: (r.body as any).path, type: "nullTOP", image: [1, 1], res: [64, 64], format: "jpg", data: FAKE_IMAGE } })],
    ["GET /api/view/result", ok({ path: "/p", type: "containerCOMP", image: [4, 3], format: "png", data: FAKE_IMAGE })],
    ["GET /api/values", (r) => ({ body: { path: r.query.path, type: "nullTOP", res: [64, 64], mean: [0.5, 0.5, 0.5, 1] } })],
    ["GET /api/editor", ok({ network: "/", x: 0, y: 0, zoom: 1, pane: "pane1", current: null, selected: [] })],
    ["POST /api/build", (r) => ({ body: { parent: (r.body as any).parent, created: (r.body as any).ops.map((o: any) => o.name) } })],
    ["POST /api/arrange", (r) => ({ body: { path: (r.body as any).path, arranged: 0 } })],
    ["GET /api/layout", (r) => ({ body: { path: r.query.path ?? "/", children: [] } })],
    ["GET /api/errors", (r) => ({ body: { path: r.query.path ?? "/", count: 0, errors: [] } })],
    ["POST /api/panel/click", (r) => ({ body: { ok: true, path: (r.body as any).path, u: (r.body as any).u, v: (r.body as any).v, clickCount: 1 } })],
  ]);
}

export async function startFakeTD(options: { token?: string; writeRegistry?: boolean } = {}): Promise<FakeTD> {
  const routes = defaultRoutes();
  const requests: RecordedRequest[] = [];

  const server = http.createServer((req, res) => {
    const chunks: Buffer[] = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", async () => {
      const url = new URL(req.url ?? "/", "http://localhost");
      const raw = Buffer.concat(chunks).toString("utf-8");
      let body: unknown = raw;
      try { body = raw ? JSON.parse(raw) : undefined; } catch { /* keep raw */ }
      const recorded: RecordedRequest = {
        method: req.method ?? "GET",
        path: url.pathname,
        query: Object.fromEntries(url.searchParams),
        headers: req.headers,
        body,
      };
      requests.push(recorded);
      const handler = routes.get(`${recorded.method} ${recorded.path}`);
      const reply = handler
        ? await handler(recorded)
        : { status: 404, body: { error: `Not found: ${recorded.method} ${recorded.path}` } };
      res.writeHead(reply.status ?? 200, { "Content-Type": "application/json" });
      res.end(typeof reply.body === "string" ? reply.body : JSON.stringify(reply.body));
    });
  });

  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const port = (server.address() as AddressInfo).port;

  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "acro-td-mcp-test-"));
  const registryPath = path.join(dir, "acro-td-mcp-instances.json");
  if (options.writeRegistry !== false) {
    writeRegistry(registryPath, [{
      port,
      project_name: "fake",
      project_path: dir.replace(/\\/g, "/"),
      pid: process.pid,
      started: "2026-11-19T00:00:00",
      token: options.token ?? FAKE_TOKEN,
    }]);
  }

  return {
    port,
    dir,
    registryPath,
    requests,
    route: (key, handler) => { routes.set(key, handler); },
    close: async () => {
      await new Promise<void>((resolve) => server.close(() => resolve()));
      fs.rmSync(dir, { recursive: true, force: true });
    },
  };
}

export function writeRegistry(registryPath: string, instances: unknown[]): void {
  fs.writeFileSync(registryPath, JSON.stringify({ instances }, null, 2));
}
