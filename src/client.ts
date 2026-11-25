/**
 * AcroMCP HTTP API Client
 * Typed wrapper for the Acro TD Core AcroMCP webserver endpoints.
 */

import * as fs from "fs";
import * as os from "os";
import * as path from "path";

// --- Instance Registry Types ---

export interface TDInstance {
  port: number;
  project_name: string;
  project_path: string;
  pid: number;
  started: string;
  // Per-session secret AcroMCP requires as `Authorization: Bearer <token>`.
  // Never print or return it from a tool.
  token?: string;
}

interface InstanceRegistry {
  instances: TDInstance[];
}

// --- Registry Functions ---

/** Where AcroMCP writes the shared instance registry. */
export function defaultRegistryPath(): string {
  return path.join(os.tmpdir(), "acro-td-mcp-instances.json");
}

function isProcessRunning(pid: number): boolean {
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}

/** The registry's instances whose process is still running; [] if missing or unreadable. */
export function readRegistry(registryPath: string = defaultRegistryPath()): TDInstance[] {
  if (!fs.existsSync(registryPath)) {
    return [];
  }
  try {
    const data = fs.readFileSync(registryPath, "utf-8");
    const registry: InstanceRegistry = JSON.parse(data);
    const instances = registry.instances || [];
    // Filter out entries whose PID is no longer running
    return instances.filter((inst) => isProcessRunning(inst.pid));
  } catch {
    return [];
  }
}

export function normalizePath(p: string): string {
  return p.replace(/\\/g, "/").replace(/\/+$/, "").toLowerCase();
}

/**
 * The instance a server started in `cwdPath` should talk to, or null if none are running.
 *
 * The project that holds the working directory wins, and of several the deepest: a git
 * worktree inside the main checkout picks the worktree's TouchDesigner, not the main one.
 * Failing that, the project nearest below it; failing that, the first one running.
 */
export function pickInstance(instances: TDInstance[], cwdPath: string): TDInstance | null {
  if (instances.length === 0) return null;
  const cwd = normalizePath(cwdPath);
  const byLength = (a: TDInstance, b: TDInstance) =>
    normalizePath(a.project_path).length - normalizePath(b.project_path).length;

  const holding = instances.filter((i) => {
    const p = normalizePath(i.project_path);
    return cwd === p || cwd.startsWith(p + "/");
  });
  if (holding.length) return [...holding].sort(byLength).at(-1)!;

  const below = instances.filter((i) => normalizePath(i.project_path).startsWith(cwd + "/"));
  if (below.length) return [...below].sort(byLength)[0];

  return instances[0];
}

/** A request TouchDesigner refused or failed; the MCP server reports it as a failed tool call. */
export class TdError extends Error {
  readonly status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "TdError";
    this.status = status;
  }
}

/** The message for a failed request: the traceback (or error), then what ran before it printed. */
export function describeFailure(status: number, body: unknown): string {
  const b = (body && typeof body === "object" ? body : {}) as Record<string, unknown>;
  const str = (v: unknown) => (typeof v === "string" ? v.trim() : "");
  const parts = [str(b.traceback) || str(b.error) || `TouchDesigner answered HTTP ${status}`];
  if (str(b.stdout)) parts.push(`Printed before the error:\n${str(b.stdout)}`);
  if (str(b.stderr)) parts.push(`stderr:\n${str(b.stderr)}`);
  return parts.join("\n\n");
}

/** How long a request may take before it fails (ACRO_TD_MCP_TIMEOUT_MS overrides). */
export const DEFAULT_TIMEOUT_MS = 60_000;

// --- Types ---

export interface HealthResult {
  status: string;
  td_version: string;
  td_build: string;
  saved_build?: string;
  project: string;
  osName: string;
  fps_target?: number;
  fps_now?: number | null;
  playing?: boolean;
  perform_mode?: boolean;
  follow?: boolean;
  /** TouchDesigner's Samples folder; the offline help lives under it. */
  samples_folder?: string;
}

/** A successful run; a failed one throws TdError with the traceback. */
export interface ExecResult {
  /** The value of a lone expression, or of the last line when it's an expression. */
  result?: unknown;
  type?: string;
  stdout?: string;
  stderr?: string;
}

/** An operator's summary, its matching parameters in detail, or an operator type's parameters. */
export interface OpInfo {
  path?: string;
  type: string;
  family?: string;
  pars?: Record<string, unknown>;
  [key: string]: unknown;
}

export interface ChildInfo {
  path: string;
  type: string;
  /** With `wires`: each input's name (or path, if in another network); null for an open one. */
  inputs?: Array<string | null>;
}

export interface ChildrenResult {
  path: string;
  children: ChildInfo[];
}

export interface SetParsResult {
  path: string;
  /** Each parameter set, as it is now: a value, or what drives it; a sequence's block count. */
  set: Record<string, unknown>;
  check?: unknown;
}

export interface DatEdit {
  /** [first, last], from 1: lines of a text DAT, rows of a table. */
  range?: number[];
  /** New text for the whole DAT, or for `range`. A table takes tab-separated rows. */
  text?: string;
  find?: string;
  replace?: string;
}

export interface ViewOptions {
  size?: "small" | "medium" | "large";
  format?: "jpg" | "png";
  delay_frames?: number;
  pulse?: string[];
  save?: boolean;
}

export interface ViewResult {
  path: string;
  type: string;
  /** The captured image's size; `res` is a TOP's own resolution. */
  image: [number, number];
  res?: [number, number];
  format: "jpg" | "png";
  /** Set when the image is blank: all black, one flat colour, or transparent. */
  note?: string;
  /** Base64 image data, unless `save` was set. */
  data?: string;
  /** Where the image was saved, when `save` was set. */
  file?: string;
}

export interface PanelClickResult {
  ok: boolean;
  path: string;
  u: number;
  v: number;
  clickCount: number;
}

export interface EditorResult {
  /** The network shown, or null with no network editor open. */
  network: string | null;
  x?: number;
  y?: number;
  zoom?: number;
  pane?: string;
  current?: string | null;
  selected?: string[];
}

export interface LayoutChild {
  name: string;
  type: string;
  x: number;
  y: number;
  w: number;
  h: number;
  /** The host's name, for a docked operator. */
  dock?: string;
}

export interface LayoutResult {
  path: string;
  children: LayoutChild[];
  /** With `space`: the lower-left corner of a clear area that size. */
  empty?: [number, number];
}

/** One operator for td_build. */
export interface BuildOp {
  name: string;
  /** e.g. noiseTOP; leave out to update an operator that exists. */
  type?: string;
  /** Values, or {expr: "..."} / {bind: "..."}. */
  pars?: Record<string, unknown>;
  /** Sources by name or path, in input order; null leaves one open; [] disconnects all. */
  inputs?: Array<string | null>;
  /** [x, y] */
  at?: number[];
  comment?: string;
}

/** An annotation td_build frames a group of operators with. */
export interface BuildAnnotation {
  title: string;
  /** A line or two on what the group does. */
  body?: string;
  /** A palette name (blue, green, amber, purple, teal, red, grey) or [r, g, b]; the next unused one when left out. */
  color?: string | number[];
  /** The operators it frames, by name. */
  ops: string[];
}

export interface ErrorEntry {
  path: string;
  name: string;
  type: string;
  errors: string[];
  warnings: string[];
}

export interface ErrorsResult {
  path: string;
  count: number;
  errors: ErrorEntry[];
}


// --- Client ---

export interface ClientOptions {
  /** Registry file to read (default: the shared one in the OS temp folder). */
  registryPath?: string;
  /** Working directory used to pick an instance (default: process.cwd()). */
  cwd?: string;
  /** Pin a port instead of picking an instance (default: $ACRO_TD_MCP_PORT). */
  port?: string | number;
  /** fetch implementation (default: the global one). */
  fetch?: typeof globalThis.fetch;
  /** Milliseconds a request may take (default: $ACRO_TD_MCP_TIMEOUT_MS, else 60 s). */
  timeoutMs?: number;
  /** Milliseconds between polls for a capture made on later frames (default 25). */
  pollMs?: number;
}

// 127.0.0.1, not localhost: localhost can resolve to ::1 first, where TD doesn't listen
const host = (port: number | string) => `http://127.0.0.1:${port}`;

export class AcroMCPClient {
  private baseUrl: string;
  private port: number;
  // True when ACRO_TD_MCP_PORT pins the port; otherwise the port follows the selected instance
  private fixedPort = false;
  private selectedInstance: TDInstance | null = null;
  private readonly registryPath: string;
  private readonly cwd: string;
  private readonly fetchImpl: typeof globalThis.fetch;
  private readonly timeoutMs: number;
  private readonly pollMs: number;

  constructor(options: ClientOptions = {}) {
    this.pollMs = options.pollMs ?? 25;
    this.registryPath = options.registryPath ?? defaultRegistryPath();
    this.cwd = options.cwd ?? process.cwd();
    this.fetchImpl = options.fetch ?? globalThis.fetch;
    this.timeoutMs = options.timeoutMs ?? (Number(process.env.ACRO_TD_MCP_TIMEOUT_MS) || DEFAULT_TIMEOUT_MS);

    // Check for explicit port override first
    const envPort = options.port ?? process.env.ACRO_TD_MCP_PORT;
    if (envPort) {
      this.fixedPort = true;
      this.port = Number(envPort);
      this.baseUrl = host(envPort);
      return;
    }

    // Auto-select instance from registry
    const instances = readRegistry(this.registryPath);
    const instance = pickInstance(instances, this.cwd);
    if (instance) {
      this.selectedInstance = instance;
      this.port = instance.port;
    } else {
      // Fallback to default port if no instances found
      this.port = 54200;
    }
    this.baseUrl = host(this.port);
  }

  /**
   * The selected instance's current registry entry, or null if it isn't running.
   *
   * The instance is tracked by PID, not port: if its TD re-registers on another
   * port the client follows it, and a different TD that later takes the old port
   * is never used. After a TD restart (new PID) the same project is picked up
   * again; a different project never is.
   */
  private currentInstance(): TDInstance | null {
    const instances = readRegistry(this.registryPath);
    if (this.fixedPort) {
      return instances.find((i) => i.port === this.port) ?? null;
    }

    const prev = this.selectedInstance;
    const instance = prev
      ? instances.find((i) => i.pid === prev.pid) ??
        instances.find((i) => normalizePath(i.project_path) === normalizePath(prev.project_path)) ??
        null
      : pickInstance(instances, this.cwd); // nothing was running when this server started

    if (instance) {
      this.selectedInstance = instance;
      this.port = instance.port;
      this.baseUrl = host(instance.port);
    }
    return instance;
  }

  /**
   * Get all registered TD instances
   */
  getInstances(): TDInstance[] {
    return readRegistry(this.registryPath);
  }

  /** The working directory instances are matched against. */
  get workingDirectory(): string {
    return this.cwd;
  }

  /**
   * Get the currently selected instance
   */
  getSelectedInstance(): TDInstance | null {
    return this.currentInstance();
  }

  /**
   * Switch to a different instance by port or project name
   */
  selectInstance(portOrName: number | string): TDInstance | null {
    const instances = readRegistry(this.registryPath);
    let instance: TDInstance | undefined;

    if (typeof portOrName === "number") {
      instance = instances.find((i) => i.port === portOrName);
    } else {
      instance = instances.find(
        (i) => i.project_name.toLowerCase() === portOrName.toLowerCase()
      );
    }

    if (instance) {
      this.selectedInstance = instance;
      this.port = instance.port;
      this.baseUrl = host(instance.port);
      return instance;
    }
    return null;
  }

  private async request(path: string, options?: RequestInit): Promise<unknown> {
    // Look the instance up on every request, so a TD restart (new token) or a
    // move to another port is picked up without restarting this server.
    const instance = this.currentInstance();
    if (!instance && this.selectedInstance && !this.fixedPort) {
      throw new Error(
        `TouchDesigner for ${this.selectedInstance.project_path} isn't running. ` +
        `Reopen that project, or reconnect this MCP server to pick another instance.`
      );
    }
    const url = `${this.baseUrl}${path}`;
    const headers = new Headers(options?.headers);
    if (instance?.token) headers.set("Authorization", `Bearer ${instance.token}`);

    let res: Response;
    try {
      const fetchImpl = this.fetchImpl;
      res = await fetchImpl(url, { ...options, headers, signal: AbortSignal.timeout(this.timeoutMs) });
    } catch (err) {
      if ((err as Error)?.name === "TimeoutError") {
        throw new TdError(
          `TouchDesigner didn't answer within ${Math.round(this.timeoutMs / 1000)} s. It may be busy ` +
          `with a long cook or script, or stuck; the request may still finish. td_health shows when it's back.`,
          408
        );
      }
      throw new TdError(
        `Cannot connect to TouchDesigner at ${this.baseUrl}. ` +
        `Is TouchDesigner running with AcroMCP active?`,
        0
      );
    }

    if (res.status === 401) {
      throw new TdError(
        `AcroMCP at ${this.baseUrl} rejected the request token. The registry ` +
        `entry for port ${this.port} is missing or stale: reload AcroMCP or restart TouchDesigner.`,
        401
      );
    }
    const body = await res.json().catch(() => null);
    if (res.status === 403 || res.status === 415) {
      const error = (body as { error?: string } | null)?.error;
      throw new TdError(`AcroMCP at ${this.baseUrl} refused the request: ${error ?? res.statusText}`, res.status);
    }
    if (!res.ok || (body as { success?: unknown } | null)?.success === false) {
      throw new TdError(describeFailure(res.status, body), res.status);
    }
    return body;
  }

  async health(): Promise<HealthResult> {
    return this.request("/") as Promise<HealthResult>;
  }

  async execute(code: string, fromOp?: string): Promise<ExecResult> {
    const body: Record<string, string> = { code };
    if (fromOp) body.from_op = fromOp;
    return this.request("/api/exec", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }) as Promise<ExecResult>;
  }

  /**
   * An operator's summary; with `pars` (a name pattern), full details of those parameters.
   * With `type` and no path, the parameters of an operator type.
   */
  async getOp(path?: string, options: { all?: boolean; pars?: string; type?: string } = {}): Promise<OpInfo> {
    const params = new URLSearchParams();
    if (path) params.set("path", path);
    if (options.type) params.set("type", options.type);
    if (options.pars) params.set("pars", options.pars);
    if (options.all) params.set("all", "true");
    return this.request(`/api/op?${params}`) as Promise<OpInfo>;
  }

  async getChildren(
    path?: string, depth?: number, tags?: string,
    filters: { type?: string; name?: string; wires?: boolean } = {}
  ): Promise<ChildrenResult> {
    const params = new URLSearchParams();
    if (path) params.set("path", path);
    if (depth !== undefined) params.set("depth", String(depth));
    if (tags) params.set("tags", tags);
    if (filters.type) params.set("type", filters.type);
    if (filters.name) params.set("name", filters.name);
    if (filters.wires) params.set("wires", "true");
    return this.request(`/api/children?${params}`) as Promise<ChildrenResult>;
  }

  /** Create, set and wire operators in one call; see AcroMCP's _handleBuild. */
  async build(
    parent: string,
    ops: BuildOp[],
    options: { annotate?: BuildAnnotation[]; arrange?: boolean } = {},
  ): Promise<Record<string, unknown>> {
    const body: Record<string, unknown> = { parent, ops };
    if (options.annotate?.length) body.annotate = options.annotate;
    if (options.arrange !== undefined) body.arrange = options.arrange;
    return this.request("/api/build", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }) as Promise<Record<string, unknown>>;
  }

  /** Tidy a component's network, or just the named operators in it; `selects: false` keeps wires that run back. */
  async arrange(path: string, ops?: string[], selects?: boolean): Promise<Record<string, unknown>> {
    const body: Record<string, unknown> = { path };
    if (ops?.length) body.ops = ops;
    if (selects !== undefined) body.selects = selects;
    return this.request("/api/arrange", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }) as Promise<Record<string, unknown>>;
  }

  /** Set parameters from a map: values, or {expr}, {bind}, {reset}, {pulse}, {unbind}; a sequence takes blocks. */
  async setPars(path: string, pars: Record<string, unknown>): Promise<SetParsResult> {
    return this.post("/api/par", { path, pars }) as Promise<SetParsResult>;
  }

  /** Read a DAT, or edit it: replace all, replace a range of lines or rows, or find and replace. */
  async dat(path: string, edit: DatEdit = {}): Promise<Record<string, unknown>> {
    return this.post("/api/dat", { path, ...edit }) as Promise<Record<string, unknown>>;
  }

  /** The frame's cost, and the operators under a path that cooked lately, slowest first. */
  async perf(path?: string, top?: number): Promise<Record<string, unknown>> {
    const params = new URLSearchParams();
    if (path) params.set("path", path);
    if (top !== undefined) params.set("top", String(top));
    return this.request(`/api/perf?${params}`) as Promise<Record<string, unknown>>;
  }

  /** The Python members of a TouchDesigner class or operator type, from the running TD. */
  async members(name: string): Promise<{ class: string; members: Array<{ name: string; kind: string; doc: string }> }> {
    const params = new URLSearchParams({ name });
    return this.request(`/api/members?${params}`) as Promise<{ class: string; members: Array<{ name: string; kind: string; doc: string }> }>;
  }

  private post(path: string, body: unknown): Promise<unknown> {
    return this.request(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  }

  /**
   * An image of any operator. A TOP comes back at once; anything else, or a capture after
   * delay_frames or a pulse, is made on later frames, so this polls until it's ready.
   */
  async view(path: string, options: ViewOptions = {}): Promise<ViewResult> {
    const started = Date.now();
    let reply = (await this.request("/api/view", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path, ...options }),
    })) as ViewResult | { status: "capturing"; id: number };
    while ("status" in reply && reply.status === "capturing") {
      if (Date.now() - started > this.timeoutMs) {
        throw new TdError(`TouchDesigner didn't finish capturing ${path} within ${Math.round(this.timeoutMs / 1000)} s.`, 408);
      }
      await new Promise((resolve) => setTimeout(resolve, this.pollMs));
      reply = (await this.request(`/api/view/result?id=${reply.id}`)) as typeof reply;
    }
    return reply as ViewResult;
  }

  async values(path: string, options: { grid?: number; compare_to?: string } = {}): Promise<Record<string, unknown>> {
    const params = new URLSearchParams({ path });
    if (options.grid !== undefined) params.set("grid", String(options.grid));
    if (options.compare_to) params.set("compare_to", options.compare_to);
    return this.request(`/api/values?${params}`) as Promise<Record<string, unknown>>;
  }

  async panelClick(
    path: string,
    u: number,
    v: number,
    options?: { clickCount?: number; left?: boolean; middle?: boolean; right?: boolean }
  ): Promise<PanelClickResult> {
    const body: Record<string, unknown> = { path, u, v };
    if (options?.clickCount !== undefined) body.clickCount = options.clickCount;
    if (options?.left !== undefined) body.left = options.left;
    if (options?.middle !== undefined) body.middle = options.middle;
    if (options?.right !== undefined) body.right = options.right;

    return this.request("/api/panel/click", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }) as Promise<PanelClickResult>;
  }

  /** The network editor the user is looking at: network, view, current operator, selection. */
  async getEditor(): Promise<EditorResult> {
    return this.request("/api/editor") as Promise<EditorResult>;
  }

  /** A component's children with positions; with `space`, also a clear spot of that size. */
  async getLayout(path?: string, space?: number[]): Promise<LayoutResult> {
    const params = new URLSearchParams();
    if (path) params.set("path", path);
    if (space) params.set("space", space.join(","));
    return this.request(`/api/layout?${params}`) as Promise<LayoutResult>;
  }

  async getErrors(path?: string, recurse?: boolean): Promise<ErrorsResult> {
    const params = new URLSearchParams();
    if (path) params.set("path", path);
    if (recurse !== undefined) params.set("recurse", String(recurse));
    return this.request(`/api/errors?${params}`) as Promise<ErrorsResult>;
  }

}
