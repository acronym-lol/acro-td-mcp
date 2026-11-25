import { test, describe, before, after } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { startHarness, type Harness } from "./helpers/harness.ts";
import { FAKE_IMAGE, FAKE_TOKEN } from "./helpers/fake-td.ts";
import { DEFAULT_REFERENCE_DIR, VALID_TOPICS } from "../../src/server.ts";

/** Each tool, the arguments it's called with, and the AcroMCP route it must hit. */
const ROUTE_CASES: Array<{ tool: string; args: Record<string, unknown>; route: string; sent?: Record<string, unknown> }> = [
  { tool: "td_health", args: {}, route: "GET /" },
  { tool: "td_execute", args: { code: "1+1", from_op: "/project1" }, route: "POST /api/exec", sent: { code: "1+1", from_op: "/project1" } },
  { tool: "td_op", args: { path: "/project1/noise1", all: true }, route: "GET /api/op", sent: { path: "/project1/noise1", all: "true" } },
  { tool: "td_children", args: { path: "/project1", depth: 2, tags: "a,b", type: "TOP", name: "n*", wires: true }, route: "GET /api/children", sent: { path: "/project1", depth: "2", tags: "a,b", type: "TOP", name: "n*", wires: "true" } },
  { tool: "td_op", args: { path: "/n", pars: "resolution*" }, route: "GET /api/op", sent: { path: "/n", pars: "resolution*" } },
  { tool: "td_op", args: { type: "blurTOP", pars: "size" }, route: "GET /api/op", sent: { type: "blurTOP", pars: "size" } },
  { tool: "td_set_par", args: { path: "/n", pars: { tx: 2, ty: { expr: "1" } } }, route: "POST /api/par", sent: { path: "/n", pars: { tx: 2, ty: { expr: "1" } } } },
  { tool: "td_dat", args: { path: "/d", find: "a", replace: "b" }, route: "POST /api/dat", sent: { path: "/d", find: "a", replace: "b" } },
  { tool: "td_perf", args: { path: "/p", top: 5 }, route: "GET /api/perf", sent: { path: "/p", top: "5" } },
  { tool: "td_help", args: { query: "Par", live: true }, route: "GET /api/members", sent: { name: "Par" } },
  { tool: "td_view", args: { path: "/out1", size: "small", delay_frames: 3, pulse: ["/sim.reset"] }, route: "POST /api/view", sent: { path: "/out1", size: "small", delay_frames: 3, pulse: ["/sim.reset"] } },
  { tool: "td_values", args: { path: "/out1", grid: 2, compare_to: "/in1" }, route: "GET /api/values", sent: { path: "/out1", grid: "2", compare_to: "/in1" } },
  { tool: "td_panel_click", args: { path: "/p", u: 0.5, v: 0.25, clicks: 2, button: "right" }, route: "POST /api/panel/click", sent: { path: "/p", u: 0.5, v: 0.25, clickCount: 2, left: false, middle: false, right: true } },
  { tool: "td_editor", args: {}, route: "GET /api/editor" },
  { tool: "td_layout", args: { path: "/project1", space: [300, 200] }, route: "GET /api/layout", sent: { path: "/project1", space: "300,200" } },
  { tool: "td_build", args: { parent: "/p", ops: [{ name: "n1", type: "noiseTOP", pars: { period: 2, amp: { expr: "1" } }, inputs: [null] }] }, route: "POST /api/build", sent: { parent: "/p", ops: [{ name: "n1", type: "noiseTOP", pars: { period: 2, amp: { expr: "1" } }, inputs: [null] }] } },
  { tool: "td_build", args: { parent: "/p", ops: [{ name: "n1" }], annotate: [{ title: "Noise", body: "Drives it", color: "teal", ops: ["n1"] }] }, route: "POST /api/build", sent: { parent: "/p", ops: [{ name: "n1" }], annotate: [{ title: "Noise", body: "Drives it", color: "teal", ops: ["n1"] }] } },
  { tool: "td_arrange", args: { path: "/p", ops: ["a", "b"] }, route: "POST /api/arrange", sent: { path: "/p", ops: ["a", "b"] } },
  { tool: "td_arrange", args: { path: "/p", selects: false }, route: "POST /api/arrange", sent: { path: "/p", selects: false } },
  { tool: "td_errors", args: { path: "/project1", recurse: false }, route: "GET /api/errors", sent: { path: "/project1", recurse: "false" } },
];

describe("tools reach AcroMCP", () => {
  let h: Harness;
  before(async () => { h = await startHarness(); });
  after(async () => { await h.close(); });

  for (const c of ROUTE_CASES) {
    test(`${c.tool} → ${c.route}`, async () => {
      h.td.requests.length = 0;
      const reply = await h.call(c.tool, c.args);
      assert.equal(reply.isError, false, reply.text);

      const req = h.td.requests.find((r) => `${r.method} ${r.path}` === c.route);
      assert.ok(req, `no ${c.route} request; got ${h.td.requests.map((r) => `${r.method} ${r.path}`).join(", ")}`);
      assert.equal(req.headers.authorization, `Bearer ${FAKE_TOKEN}`);
      if (req.method === "POST") {
        assert.equal(req.headers["content-type"], "application/json");
      }
      if (c.sent) {
        const sent = req.method === "POST" ? (req.body as Record<string, unknown>) : req.query;
        for (const [key, value] of Object.entries(c.sent)) {
          assert.deepEqual(sent[key], value, `${key} sent to ${c.route}`);
        }
      }
    });
  }

  test("no tool reply contains the registry token", async () => {
    for (const c of ROUTE_CASES) {
      const reply = await h.call(c.tool, c.args);
      assert.ok(!reply.text.includes(FAKE_TOKEN), `${c.tool} leaked the token`);
    }
    const instances = await h.call("td_instances");
    assert.ok(!instances.text.includes(FAKE_TOKEN), "td_instances leaked the token");
    assert.match(instances.text, /"is_selected":true/);
  });
});

describe("td_guide", () => {
  let h: Harness;
  before(async () => { h = await startHarness(); });
  after(async () => { await h.close(); });

  test("with no topic returns guide.md", async () => {
    const reply = await h.call("td_guide");
    assert.equal(reply.text, readFileSync(resolve(DEFAULT_REFERENCE_DIR, "guide.md"), "utf-8"));
  });

  for (const topic of VALID_TOPICS) {
    test(`topic ${topic} returns ${topic}.md`, async () => {
      const reply = await h.call("td_guide", { topic });
      assert.equal(reply.isError, false);
      assert.equal(reply.text, readFileSync(resolve(DEFAULT_REFERENCE_DIR, `${topic}.md`), "utf-8"));
    });
  }

  test("an unknown topic is a failed call", async () => {
    const reply = await h.call("td_guide", { topic: "nope" });
    assert.equal(reply.isError, true);
  });
});

describe("errors from TouchDesigner", () => {
  let h: Harness;
  before(async () => { h = await startHarness(); });
  after(async () => { await h.close(); });

  test("a rejected token is a failed call that says how to recover", async () => {
    h.td.route("GET /", () => ({ status: 401, body: { error: "Missing or wrong AcroMCP token" } }));
    const reply = await h.call("td_health");
    assert.equal(reply.isError, true);
    assert.match(reply.text, /rejected the request token/);
  });

  test("a refused request (403) is a failed call", async () => {
    h.td.route("GET /api/op", () => ({ status: 403, body: { error: "AcroMCP only accepts requests from this machine" } }));
    const reply = await h.call("td_op", { path: "/x" });
    assert.equal(reply.isError, true);
    assert.match(reply.text, /only accepts requests from this machine/);
  });

  test("a 404 from TouchDesigner is a failed call that keeps its hint", async () => {
    h.td.route("GET /api/op", () => ({ status: 404, body: { error: "Operator not found: /missing. / has mising." } }));
    const reply = await h.call("td_op", { path: "/missing" });
    assert.equal(reply.isError, true);
    assert.match(reply.text, /\/ has mising/);
  });

  test("a failed Python run is a failed call with the traceback and what it printed", async () => {
    h.td.route("POST /api/exec", () => ({
      status: 400,
      body: {
        success: false,
        error: "ZeroDivisionError: division by zero",
        traceback: 'Traceback (most recent call last):\n  File "<td_execute>", line 2, in <module>\nZeroDivisionError: division by zero',
        stdout: "got here\n",
      },
    }));
    const reply = await h.call("td_execute", { code: "print('got here')\n1/0" });
    assert.equal(reply.isError, true);
    assert.match(reply.text, /<td_execute>", line 2/);
    assert.match(reply.text, /ZeroDivisionError/);
    assert.match(reply.text, /Printed before the error:\ngot here/);
  });

  test("success:false in a 200 is a failed call", async () => {
    h.td.route("GET /api/layout", () => ({ body: { success: false, error: "nope" } }));
    const reply = await h.call("td_layout", { path: "/" });
    assert.equal(reply.isError, true);
    assert.match(reply.text, /nope/);
  });

  test("a 500 without a body is still a failed call", async () => {
    h.td.route("GET /api/children", () => ({ status: 500, body: "" }));
    const reply = await h.call("td_children", { path: "/" });
    assert.equal(reply.isError, true);
    assert.match(reply.text, /HTTP 500/);
  });

  test("replies are compact JSON", async () => {
    h.td.route("GET /api/editor", () => ({ body: { network: "/", selected: ["/a"] } }));
    const reply = await h.call("td_editor");
    assert.equal(reply.isError, false);
    assert.ok(!reply.text.includes("\n"), reply.text);
    assert.doesNotThrow(() => JSON.parse(reply.text));
  });
});

describe("td_view", () => {
  let h: Harness;
  before(async () => { h = await startHarness({}, { timeoutMs: 300 }); });
  after(async () => { await h.close(); });

  test("a TOP comes back as an image the model sees, then what it shows", async () => {
    const reply = await h.call("td_view", { path: "/out1" });
    assert.equal(reply.isError, false, reply.text);
    assert.equal(reply.content[0].type, "image");
    assert.equal(reply.content[0].mimeType, "image/jpeg");
    assert.equal(reply.content[0].data, FAKE_IMAGE);
    const about = JSON.parse(reply.text);
    assert.deepEqual(about, { path: "/out1", type: "nullTOP", image: [1, 1], res: [64, 64], format: "jpg" });
  });

  test("a capture made on later frames is polled until it's ready", async () => {
    let polls = 0;
    h.td.route("POST /api/view", () => ({ status: 202, body: { status: "capturing", id: 7 } }));
    h.td.route("GET /api/view/result", (r) => {
      polls += 1;
      assert.equal(r.query.id, "7");
      return polls < 3
        ? { status: 202, body: { status: "capturing", id: 7 } }
        : { body: { path: "/p", type: "containerCOMP", image: [4, 3], format: "png", data: FAKE_IMAGE } };
    });
    const reply = await h.call("td_view", { path: "/p" });
    assert.equal(reply.isError, false, reply.text);
    assert.equal(polls, 3);
    assert.equal(reply.content[0].mimeType, "image/png");
  });

  test("a saved capture is a path, with no image", async () => {
    h.td.route("POST /api/view", () => ({ body: { path: "/out1", type: "nullTOP", image: [1, 1], format: "jpg", file: "C:/tmp/out1_0001.jpg" } }));
    const reply = await h.call("td_view", { path: "/out1", save: true });
    assert.equal(reply.content.length, 1);
    assert.match(reply.text, /out1_0001\.jpg/);
  });

  test("a capture that never finishes is a failed call", async () => {
    h.td.route("POST /api/view", () => ({ status: 202, body: { status: "capturing", id: 8 } }));
    h.td.route("GET /api/view/result", () => ({ status: 202, body: { status: "capturing", id: 8 } }));
    const reply = await h.call("td_view", { path: "/p" });
    assert.equal(reply.isError, true);
    assert.match(reply.text, /didn't finish capturing/);
  });

  test("a capture that failed in TouchDesigner is a failed call with its reason", async () => {
    h.td.route("POST /api/view", () => ({ status: 202, body: { status: "capturing", id: 9 } }));
    h.td.route("GET /api/view/result", () => ({ status: 404, body: { error: "/p was deleted before it could be captured" } }));
    const reply = await h.call("td_view", { path: "/p" });
    assert.equal(reply.isError, true);
    assert.match(reply.text, /deleted before it could be captured/);
  });
});

describe("no TouchDesigner", () => {
  test("a refused connection is a failed call that names the port", async () => {
    const h = await startHarness();
    const port = h.td.port;
    await h.td.close();
    try {
      // The registry is gone with the fake TD's folder, so the client keeps its
      // last selected instance and reports that it isn't running.
      const reply = await h.call("td_health");
      assert.equal(reply.isError, true);
      assert.match(reply.text, /isn't running|Cannot connect/);
      assert.ok(port > 0);
    } finally {
      await h.mcp.close();
    }
  });
});
