/**
 * Raw HTTP access to a TouchDesigner's AcroMCP, for setting up and checking live
 * tests. Deliberately not the MCP tools: a tool is never used to check itself.
 *
 * Works against every AcroMCP version: an expression goes through eval and comes
 * back as JSON text; statements go through exec and return nothing.
 */

import { createHash } from "node:crypto";

export interface TDTarget {
  port: number;
  token: string;
}

export class TD {
  readonly target: TDTarget;
  constructor(target: TDTarget) { this.target = target; }

  private async post(code: string): Promise<Record<string, any>> {
    const res = await fetch(`http://127.0.0.1:${this.target.port}/api/exec`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${this.target.token}` },
      body: JSON.stringify({ code }),
      signal: AbortSignal.timeout(15000),
    });
    const body = (await res.json()) as Record<string, any>;
    if (!res.ok || body.success === false) {
      throw new Error(`TD exec failed (${res.status}): ${body.error ?? ""}\n${body.traceback ?? ""}\n--- code ---\n${code}`);
    }
    return body;
  }

  /** Evaluate one Python expression and return its value, via JSON. */
  async eval<T = unknown>(expression: string): Promise<T> {
    const body = await this.post(`__import__('json').dumps(${expression}, default=str)`);
    return JSON.parse(body.result as string) as T;
  }

  /** Run Python statements. Use eval() to read anything back. */
  async exec(statements: string): Promise<void> {
    // A trailing statement keeps a lone expression from being eval'd instead
    await this.post(`${statements}\npass`);
  }

  /**
   * Load a self-contained Python file into a fresh namespace that has TD's names,
   * then evaluate `call` there and return its value. Unlike exec(), the file's
   * functions can see each other and its imports.
   */
  async call<T = unknown>(source: string, call: string, filename = "<test>"): Promise<T> {
    const lit = (s: string) => JSON.stringify(s);
    return this.eval<T>(
      `(lambda g: (exec('from td import *', g), exec(compile(${lit(source)}, ${lit(filename)}, 'exec'), g), ` +
      `eval(${lit(call)}, g))[2])({'__name__': '__acro_test__'})`
    );
  }

  async frame(): Promise<number> {
    return this.eval<number>("absTime.frame");
  }

  async fps(): Promise<number> {
    return this.eval<number>("project.cookRate");
  }

  /** Wait until TouchDesigner has drawn at least `frames` more frames. */
  async waitFrames(frames: number, timeoutMs = 20000): Promise<void> {
    const start = await this.frame();
    const deadline = Date.now() + timeoutMs;
    while ((await this.frame()) < start + frames) {
      if (Date.now() > deadline) throw new Error(`TouchDesigner didn't advance ${frames} frames in ${timeoutMs} ms`);
      await new Promise((r) => setTimeout(r, 20));
    }
  }

  /** SHA-256 of a DAT's text with line endings normalised, or null if it doesn't exist. */
  async datHash(path: string): Promise<string | null> {
    const text = await this.eval<string | null>(`op(${JSON.stringify(path)}).text if op(${JSON.stringify(path)}) else None`);
    return text === null ? null : sha256(text);
  }
}

export function sha256(text: string): string {
  return createHash("sha256").update(text.replace(/\r\n?/g, "\n")).digest("hex");
}
