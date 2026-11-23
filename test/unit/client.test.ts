// The HTTP client on its own: timeouts, error text, and where it connects.
import { test } from "node:test";
import assert from "node:assert/strict";
import { AcroMCPClient, TdError, describeFailure } from "../../src/client.ts";
import { startFakeTD } from "./helpers/fake-td.ts";

test("a request TouchDesigner doesn't answer in time fails with TdError 408", async () => {
  const td = await startFakeTD();
  td.route("GET /", () => new Promise((resolve) => setTimeout(() => resolve({ body: { status: "ok" } }), 400)));
  const client = new AcroMCPClient({ registryPath: td.registryPath, cwd: td.dir, port: "", timeoutMs: 50 });
  try {
    await assert.rejects(client.health(), (err: unknown) => {
      assert.ok(err instanceof TdError);
      assert.equal(err.status, 408);
      assert.match(err.message, /didn't answer within/);
      return true;
    });
  } finally {
    await td.close();
  }
});

test("it connects to 127.0.0.1, not localhost", async () => {
  const urls: string[] = [];
  const client = new AcroMCPClient({
    port: 54299,
    fetch: async (input) => {
      urls.push(String(input));
      return new Response(JSON.stringify({ status: "ok" }), { status: 200 });
    },
  });
  await client.health();
  assert.equal(urls[0], "http://127.0.0.1:54299/");
});

test("describeFailure prefers the traceback, then the error, then the status", () => {
  assert.equal(describeFailure(400, { error: "E", traceback: "TB" }), "TB");
  assert.equal(describeFailure(404, { error: "Operator not found: /x." }), "Operator not found: /x.");
  assert.equal(describeFailure(500, null), "TouchDesigner answered HTTP 500");
  assert.match(describeFailure(400, { error: "E", stdout: "out\n", stderr: "warn\n" }), /^E\n\nPrinted before the error:\nout\n\nstderr:\nwarn$/);
});
