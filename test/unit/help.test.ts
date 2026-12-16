import { test, describe } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { buildVariants, createHelp, matchPage, parseWikiPage, pickSection, sections, shapePage, stripBoilerplate } from "../../src/help.ts";
import { noNetwork } from "./helpers/harness.ts";

// A hand-written page in the shape of TouchDesigner's offline MediaWiki help:
// the content sits in mw-parser-output wrappers that also hold the footer, so
// the region the parser cuts out leaves those wrappers unclosed, as on real pages.
const PAGE = `<!DOCTYPE html><html><body>
<h1 id="firstHeading" class="firstHeading">Noise <i>TOP</i></h1>
<div id="mw-content-text" class="mw-body-content"><div class="mw-parser-output"><div class="mw-parser-output">
<h2><span class="mw-headline">Summary</span><span class="mw-editsection">[edit]</span></h2>
<p>Makes a noise pattern.</p>
<div id="toc">Contents should be removed</div>
<h2>Parameters - Noise Page</h2>
<div id="seed"><span class="parNameTOP">Seed</span> <code>seed</code> - Any number; changes the pattern.</div>
<table><tr><th>Name</th><th>Value</th></tr><tr><td>a</td><td>1</td></tr></table>
<ul><li>first</li><li>second</li></ul>
<div class="printfooter">Retrieved from "https://docs.derivative.ca/Noise_TOP"</div>
</div></div></div>
</body></html>`;

describe("page matching", () => {
  const index = ["Noise_TOP.htm", "Noise_CHOP.htm", "NoiseTOP_Class.htm", "Composite_TOP.htm"];

  test("exact, case-insensitive and variant matches", () => {
    assert.deepEqual(matchPage(index, "Noise TOP"), { file: "Noise_TOP.htm" });
    assert.deepEqual(matchPage(index, "noise top"), { file: "Noise_TOP.htm" });
    assert.deepEqual(matchPage(index, "compositeTOP"), { file: "Composite_TOP.htm" });
    assert.deepEqual(matchPage(index, "NoiseTOP Class"), { file: "NoiseTOP_Class.htm" });
  });

  test("no match gives suggestions", () => {
    assert.deepEqual(matchPage(index, "noise"), { suggestions: ["Noise_TOP", "Noise_CHOP", "NoiseTOP_Class"] });
  });

  test("buildVariants splits the family suffix and tries _Class", () => {
    assert.deepEqual(buildVariants("noiseCHOP"), ["noise_CHOP", "Noise_CHOP", "noiseCHOP_Class"]);
    assert.deepEqual(buildVariants("compositeTOP"), ["composite_TOP", "Composite_TOP", "compositeTOP_Class"]);
  });
});

describe("page parsing", () => {
  test("keeps the title, headings, parameters, tables and lists", () => {
    const out = parseWikiPage(PAGE, "fallback");
    assert.match(out, /^# Noise TOP/);
    assert.match(out, /## Summary/);
    assert.match(out, /Makes a noise pattern\./);
    assert.match(out, /\*\*Seed\*\* `seed` — Any number; changes the pattern\./);
    assert.match(out, /Name \| Value/);
    assert.match(out, /- second/);
  });

  test("a page whose wrapper is closed isn't taken for one big parameter", () => {
    const closed = PAGE.replace('<div class="printfooter">', '</div></div>\n<div class="printfooter">');
    const out = parseWikiPage(closed, "fallback");
    assert.match(out, /^## Summary$/m);
    assert.match(out, /^## Parameters - Noise Page$/m);
    assert.match(out, /^\*\*Seed\*\* `seed` — Any number; changes the pattern\.$/m);
  });

  test("reads the parameters of every operator family", () => {
    for (const family of ["CHOP", "TOP", "SOP", "POP", "DAT", "COMP", "MAT"]) {
      const out = parseWikiPage(PAGE.replace("parNameTOP", `parName${family}`), "fallback");
      assert.match(out, /^\*\*Seed\*\* `seed` — /m, family);
    }
  });

  test("code samples keep their layout and lose their coloring tags", () => {
    const code = '<div class="mw-highlight"><pre><span></span><span class="k">def</span> <span class="nf">f</span>():\n' +
      '    <span class="k">return</span> <span class="n">a</span> <span class="o">&lt;</span> <span class="n">b</span>\n</pre></div>';
    const out = parseWikiPage(PAGE.replace("<table>", `${code}<table>`), "fallback");
    assert.ok(out.includes("\ndef f():\n    return a < b\n"), out);
    assert.doesNotMatch(out, /<\/?span/);
  });

  test("drops edit links, the table of contents and the footer", () => {
    const out = parseWikiPage(PAGE, "fallback");
    assert.doesNotMatch(out, /\[edit\]/);
    assert.doesNotMatch(out, /Contents should be removed/);
    assert.doesNotMatch(out, /Retrieved from/);
  });

  test("stripBoilerplate cuts navigation and footers", () => {
    assert.equal(stripBoilerplate("Body text\n\n## Navigation menu\nLinks"), "Body text");
    assert.equal(stripBoilerplate("Body\n\nThis page was last edited on 1 Jan"), "Body");
  });
});

describe("lookup", () => {
  test("reads a page from the offline help folder", async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "acro-help-"));
    try {
      fs.writeFileSync(path.join(dir, "Noise_TOP.htm"), PAGE);
      const help = createHelp({ dir, fetch: noNetwork });
      assert.equal(help.isAvailable(), true);
      assert.match(await help.lookup("Noise TOP"), /^# Noise TOP/);
      assert.match(await help.lookup("Nois"), /Did you mean:\n- Noise_TOP/);
    } finally {
      fs.rmSync(dir, { recursive: true, force: true });
    }
  });

  test("falls back to docs.derivative.ca when there is no offline help", async () => {
    const urls: string[] = [];
    const fakeFetch: typeof globalThis.fetch = async (input) => {
      urls.push(String(input));
      return new Response(PAGE, { status: 200 });
    };
    const help = createHelp({ dir: null, fetch: fakeFetch });
    const out = await help.lookup("Noise TOP");
    assert.equal(urls[0], "https://docs.derivative.ca/Noise_TOP");
    assert.match(out, /^# Noise TOP/);
    assert.match(out, /offline help not available/);
  });

  test("reads the help of the TouchDesigner that's running, found through its Samples folder", async () => {
    const samples = fs.mkdtempSync(path.join(os.tmpdir(), "acro-samples-"));
    const dir = path.join(samples, "Learn", "OfflineHelp", "https.docs.derivative.ca");
    try {
      fs.mkdirSync(dir, { recursive: true });
      fs.writeFileSync(path.join(dir, "Noise_TOP.htm"), PAGE);
      let asked = 0;
      const help = createHelp({ fetch: noNetwork, locate: async () => { asked += 1; return samples; } });
      assert.match(await help.lookup("Noise TOP"), /^# Noise TOP/);
      await help.lookup("Noise TOP");
      assert.equal(asked, 1, "asks TouchDesigner once");
    } finally {
      fs.rmSync(samples, { recursive: true, force: true });
    }
  });

  test("asks TouchDesigner again after it couldn't be reached", async () => {
    let asked = 0;
    const help = createHelp({
      fetch: noNetwork,
      locate: async () => { asked += 1; throw new Error("not running"); },
    });
    await help.lookup("Nothing Here");
    await help.lookup("Nothing Here");
    assert.equal(asked, 2);
  });

  test("says so when nothing is found anywhere", async () => {
    const help = createHelp({ dir: null, fetch: noNetwork });
    assert.match(await help.lookup("Nothing Here"), /No pages found matching "Nothing Here"/);
  });
});

describe("shaping a page", () => {
  const page = [
    "# Noise TOP", "", "Intro.",
    "## Summary", "Makes noise.",
    "## Parameters - Noise Page", "Type.", "### Seed", "Seed text.",
    "## Parameters - Common Page", "Resolution.",
    "## Info CHOP Channels", "Channels.",
  ].join("\n");

  test("lists the sections", () => {
    assert.deepEqual(sections(page), ["Summary", "Parameters - Noise Page", "Seed", "Parameters - Common Page", "Info CHOP Channels"]);
  });

  test("picks a section by name or part of it, down to the next heading at its level", () => {
    assert.equal(pickSection(page, "summary"), "## Summary\nMakes noise.");
    assert.equal(pickSection(page, "Noise Page"), "## Parameters - Noise Page\nType.\n### Seed\nSeed text.");
    assert.equal(pickSection(page, "nothing"), null);
  });

  test("a missing section lists the ones there are", () => {
    assert.match(shapePage(page, "Python"), /No section "Python" on this page\. Sections: Summary, Parameters - Noise Page/);
  });

  test("a long page is cut, with its sections listed", () => {
    const long = page + "\n" + "x".repeat(500);
    const out = shapePage(long, undefined, 100);
    assert.ok(out.length < 400);
    assert.match(out, /\[Cut at 100 characters\. Ask for one section with section\. Sections: Summary/);
    assert.equal(shapePage(page, undefined, 10_000), page);
  });
});
