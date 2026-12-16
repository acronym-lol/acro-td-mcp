/**
 * TD Help — reads from TouchDesigner's bundled documentation.
 * Falls back to fetching from https://docs.derivative.ca/ when offline help
 * is unavailable or a page isn't found locally.
 */

import { readFileSync, readdirSync, existsSync } from "fs";
import { resolve } from "path";
import { parse } from "node-html-parser";

const WIKI_BASE_URL = "https://docs.derivative.ca";

// ---------------------------------------------------------------------------
// Path resolution
// ---------------------------------------------------------------------------

/** Where the offline help sits inside TouchDesigner's Samples folder. */
const OFFLINE_SUBPATH = "Learn/OfflineHelp/https.docs.derivative.ca";
const HELP_SUBPATH = `Samples/${OFFLINE_SUBPATH}`;

export function findHelpDir(): string | null {
  // Environment override
  if (process.env.TD_HELP_PATH) {
    return existsSync(process.env.TD_HELP_PATH)
      ? process.env.TD_HELP_PATH
      : null;
  }

  if (process.platform === "win32") {
    // Check common Windows install locations
    const candidates = [
      resolve("C:/Program Files/Derivative/TouchDesigner", HELP_SUBPATH),
    ];
    for (const c of candidates) {
      if (existsSync(c)) return c;
    }
  }

  if (process.platform === "darwin") {
    // TODO: verify macOS path
    const candidates = [
      resolve(
        "/Applications/Derivative/TouchDesigner.app/Contents/Resources",
        HELP_SUBPATH
      ),
    ];
    for (const c of candidates) {
      if (existsSync(c)) return c;
    }
  }

  return null;
}

// ---------------------------------------------------------------------------
// Search / match helpers (pure)
// ---------------------------------------------------------------------------

/** Find a page in a list of .htm file names: exact, case-insensitive, naming variants, then suggestions. */
export function matchPage(index: string[], query: string): { file: string } | { suggestions: string[] } {
  // Normalize: "Noise CHOP" → "Noise_CHOP", "noiseCHOP Class" → "noiseCHOP_Class"
  const normalized = query.trim().replace(/\s+/g, "_");

  // 1. Exact match
  const exact = `${normalized}.htm`;
  if (index.includes(exact)) {
    return { file: exact };
  }

  // 2. Case-insensitive match
  const lower = normalized.toLowerCase();
  const ci = index.find((f) => f.toLowerCase() === `${lower}.htm`);
  if (ci) {
    return { file: ci };
  }

  // 3. Try common naming variants
  //    "noise chop" → "Noise_CHOP", "compositeTOP" → "Composite_TOP"
  const variants = buildVariants(normalized);
  for (const v of variants) {
    const match = index.find((f) => f.toLowerCase() === `${v.toLowerCase()}.htm`);
    if (match) return { file: match };
  }

  // 4. Partial match — return suggestions
  const matches = index
    .filter((f) => f.toLowerCase().includes(lower))
    .map((f) => f.replace(".htm", ""))
    .slice(0, 15);

  return { suggestions: matches };
}

export function buildVariants(name: string): string[] {
  const variants: string[] = [];

  // Try inserting underscore before family suffix: "NoiseCHOP" → "Noise_CHOP"
  const familyMatch = name.match(
    /^(.+?)(CHOP|TOP|SOP|DAT|COMP|MAT|POP|Class)$/i
  );
  if (familyMatch) {
    const [, base, family] = familyMatch;
    const upperFamily = family.toUpperCase() === "CLASS" ? "Class" : family.toUpperCase();
    variants.push(`${base}_${upperFamily}`);
    // Also try with capitalized base: "noise" → "Noise"
    const capBase = base.charAt(0).toUpperCase() + base.slice(1);
    variants.push(`${capBase}_${upperFamily}`);
  }

  // Try appending _Class: "NoiseCHOP" → "NoiseCHOP_Class"
  if (!name.toLowerCase().includes("class")) {
    variants.push(`${name}_Class`);
  }

  return variants;
}

// ---------------------------------------------------------------------------
// HTML → text extraction (pure)
// ---------------------------------------------------------------------------

// The parser keeps <pre> as raw text unless told otherwise, and the wiki's code samples are
// full of syntax-coloring tags. Script and style stay raw, so their code isn't read as HTML.
const parseHTML = (html: string) =>
  parse(html, { blockTextElements: { script: true, noscript: true, style: true } });

/**
 * Turn a MediaWiki page (offline mirror or docs.derivative.ca) into readable
 * markdown-ish text. `fallbackTitle` is used when the page has no heading.
 */
export function parseWikiPage(html: string, fallbackTitle: string): string {
  // Extract title from raw HTML (full-page parse chokes on large MediaWiki pages)
  const titleMatch = html.match(/<h1[^>]*id="firstHeading"[^>]*>(.+?)<\/h1>/s);
  const title = titleMatch
    ? parseHTML(titleMatch[1]).text.trim()
    : fallbackTitle;

  // Extract inner content region — find the mw-content-text div and stop at footer/nav
  // The content div is followed by navigation, categories, and footer elements
  const contentMatch = html.match(
    /<div id="mw-content-text"[^>]*>([\s\S]+?)(?=<div[^>]*(?:id="catlinks"|class="printfooter"|id="mw-navigation"))/
  );
  if (!contentMatch) {
    // Fallback: try simpler extraction if the lookahead didn't match
    const fallbackMatch = html.match(/<div id="mw-content-text"[^>]*>([\s\S]+?)<\/div>\s*<div/);
    if (!fallbackMatch) return title || "No content found.";
    return formatContent(title, parseHTML(fallbackMatch[1]));
  }

  // Parse just the content region (much smaller, parser handles it fine)
  const content = parseHTML(contentMatch[1]);

  // Remove unwanted elements
  content.querySelectorAll("script, style, .mw-editsection, #toc, .noprint")
    .forEach((el) => el.remove());

  // Process the HTML into readable text, then strip boilerplate that slipped through
  return stripBoilerplate(formatContent(title, content));
}

function formatContent(title: string, node: any): string {
  const lines: string[] = [];
  if (title) lines.push(`# ${title}`, "");

  // Walk through child elements
  for (const child of node.childNodes) {
    processNode(child, lines);
  }

  // Clean up excessive blank lines
  return lines
    .join("\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function processNode(node: any, lines: string[]): void {
  if (node.nodeType === 3) {
    // Text node
    const text = node.text?.trim();
    if (text) lines.push(text);
    return;
  }

  if (node.nodeType !== 1) return; // Skip non-element nodes

  const tag = node.tagName?.toLowerCase();

  switch (tag) {
    case "h2": {
      const text = node.text?.trim();
      if (text) lines.push("", `## ${text}`, "");
      return;
    }
    case "h3": {
      const text = node.text?.trim();
      if (text) lines.push("", `### ${text}`, "");
      return;
    }
    case "h4": {
      const text = node.text?.trim();
      if (text) lines.push("", `#### ${text}`, "");
      return;
    }
    case "p": {
      const text = node.text?.trim();
      if (text) lines.push(text, "");
      return;
    }
    case "pre": {
      // A code sample: one piece, with its line breaks and indentation
      node.querySelectorAll("br").forEach((br: any) => br.replaceWith("\n"));
      const text = node.text?.trim();
      if (text) lines.push(text);
      return;
    }
    case "ul":
    case "ol": {
      for (const li of node.querySelectorAll(":scope > li")) {
        const text = li.text?.trim();
        if (text) lines.push(`- ${text}`);
      }
      lines.push("");
      return;
    }
    case "div": {
      // A parameter's div has its name as a direct child. Looking any deeper would also match
      // the div around the whole page, and turn the page into one parameter.
      const parName = node.querySelector(
        ":scope > .parNameCHOP, :scope > .parNameTOP, :scope > .parNameSOP, :scope > .parNamePOP, " +
        ":scope > .parNameDAT, :scope > .parNameCOMP, :scope > .parNameMAT"
      );
      const code = node.querySelector("code");
      if (parName && code) {
        // This is a parameter block
        const label = parName.text?.trim();
        const codeName = code.text?.trim();
        // Get description (text after the code element)
        const fullText = node.text?.trim() || "";
        // Remove the label and code from the full text to get description
        let desc = fullText;
        if (label) desc = desc.replace(label, "").trim();
        if (codeName) desc = desc.replace(codeName, "").trim();
        desc = desc.replace(/^[\s-]+/, "").trim();
        lines.push(`**${label}** \`${codeName}\` — ${desc}`);
        return;
      }
      // Generic div — recurse
      for (const c of node.childNodes) {
        processNode(c, lines);
      }
      return;
    }
    case "table": {
      // Simple table extraction
      const rows = node.querySelectorAll("tr");
      for (const row of rows) {
        const cells = row.querySelectorAll("th, td");
        const cellTexts = cells.map((c: any) => c.text?.trim() || "");
        if (cellTexts.some((t: string) => t)) {
          lines.push(cellTexts.join(" | "));
        }
      }
      lines.push("");
      return;
    }
    default: {
      // For other elements, recurse
      for (const c of node.childNodes) {
        processNode(c, lines);
      }
    }
  }
}

/** Remove MediaWiki footers, navigation and family link lists. */
export function stripBoilerplate(text: string): string {
  // Remove everything after common footer markers
  const footerMarkers = [
    /\n+TouchDesigner Build:[\s\S]*/,
    /\n+Retrieved from "[\s\S]*/,
    /\n+## Navigation menu[\s\S]*/,
    /\n+### Personal tools[\s\S]*/,
    /\n+Category\s*:[\s\S]*/,
    /\n+This page was last edited[\s\S]*/,
  ];

  let cleaned = text;
  for (const marker of footerMarkers) {
    cleaned = cleaned.replace(marker, "");
  }

  // Remove operator family link lists at the end (e.g., "COMPs\nActor • Ambient Light...")
  cleaned = cleaned.replace(
    /\n+(CHOPs|TOPs|SOPs|DATs|COMPs|MATs)\n+[\w\s•]+$/,
    ""
  );

  // Remove glossary-style definitions that appear at the end
  cleaned = cleaned.replace(
    /\n+An Operator Family that (?:contains|reads|creates|manipulates|operate)[\s\S]*$/,
    ""
  );

  return cleaned.trim();
}

// ---------------------------------------------------------------------------
// Help service
// ---------------------------------------------------------------------------

export interface HelpOptions {
  /** Offline help folder; undefined finds it, null means none. */
  dir?: string | null;
  /** fetch implementation for the docs.derivative.ca fallback. */
  fetch?: typeof globalThis.fetch;
  /**
   * The running TouchDesigner's Samples folder (app.samplesFolder), so the help comes
   * from the build in use wherever it's installed. Tried before the usual install path.
   */
  locate?: () => Promise<string | null | undefined>;
}

export interface Help {
  isAvailable(): boolean;
  findPage(query: string): { file: string } | { suggestions: string[] };
  readPage(filename: string): string;
  /** A docs page, or with `section` just that part of it; cut to `maxChars` with a list of its sections. */
  lookup(query: string, options?: { section?: string; maxChars?: number }): Promise<string>;
}

/** How long a help reply can be before it's cut (a page like GLSL TOP runs past 40,000 characters). */
export const HELP_MAX_CHARS = 12_000;

/** The `## ` headings of a page, in order. */
export function sections(page: string): string[] {
  return page.split("\n").filter((l) => /^#{2,4} /.test(l)).map((l) => l.replace(/^#+ /, "").trim());
}

/**
 * One section of a page: from the heading that matches (exactly, else containing the name,
 * ignoring case) to the next heading at the same level or above. Null if none matches.
 */
export function pickSection(page: string, name: string): string | null {
  const lines = page.split("\n");
  const want = name.trim().toLowerCase();
  const heads = lines.map((l, i) => ({ i, m: /^(#{2,4}) (.*)$/.exec(l) })).filter((h) => h.m);
  const hit = heads.find((h) => h.m![2].trim().toLowerCase() === want) ??
    heads.find((h) => h.m![2].toLowerCase().includes(want));
  if (!hit) return null;
  const level = hit.m![1].length;
  const end = heads.find((h) => h.i > hit.i && h.m![1].length <= level)?.i ?? lines.length;
  return lines.slice(hit.i, end).join("\n").trim();
}

/** A page made to fit: one section if asked for, and cut with a list of sections when it's long. */
export function shapePage(page: string, section?: string, maxChars = HELP_MAX_CHARS): string {
  let out = page;
  if (section) {
    const picked = pickSection(page, section);
    if (!picked) {
      return `No section "${section}" on this page. Sections: ${sections(page).join(", ") || "(none)"}`;
    }
    out = picked;
  }
  if (out.length <= maxChars) return out;
  const list = sections(out).slice(0, 40).join(", ");
  return out.slice(0, maxChars).trimEnd() +
    `\n\n[Cut at ${maxChars.toLocaleString("en-US")} characters. Ask for one section with section. Sections: ${list}]`;
}

export function createHelp(options: HelpOptions = {}): Help {
  const fetchImpl = options.fetch ?? globalThis.fetch;
  let cachedDir: string | null | undefined = options.dir;
  let cachedIndex: string[] | null = null;
  // Whether the running TouchDesigner has been asked where its help is
  let located = options.dir !== undefined || !options.locate;

  async function locateFromTD(): Promise<void> {
    if (located || process.env.TD_HELP_PATH) return;
    try {
      const samples = await options.locate!();
      located = true;
      const dir = samples ? resolve(samples, OFFLINE_SUBPATH) : null;
      if (dir && existsSync(dir)) {
        cachedDir = dir;
        cachedIndex = null;
      }
    } catch {
      // TouchDesigner isn't reachable yet: use the usual path, and ask again next time
    }
  }

  function getHelpDir(): string | null {
    if (cachedDir === undefined) {
      cachedDir = findHelpDir();
    }
    return cachedDir;
  }

  function getIndex(): string[] | null {
    const dir = getHelpDir();
    if (!dir) return null;
    if (!cachedIndex) {
      cachedIndex = readdirSync(dir).filter((f) => f.endsWith(".htm"));
    }
    return cachedIndex;
  }

  function isAvailable(): boolean {
    return getHelpDir() !== null;
  }

  function findPage(query: string): { file: string } | { suggestions: string[] } {
    const index = getIndex();
    if (!index) return { suggestions: [] };
    return matchPage(index, query);
  }

  function readPage(filename: string): string {
    const dir = getHelpDir();
    if (!dir) return "Error: TouchDesigner offline help directory not found.";
    const html = readFileSync(resolve(dir, filename), "utf-8");
    return parseWikiPage(html, filename.replace(".htm", ""));
  }

  async function fetchPage(url: string): Promise<Response> {
    return fetchImpl(url, {
      headers: { "User-Agent": "AcroMCP/1.0 (TouchDesigner Help Lookup)" },
    });
  }

  async function fetchFromWeb(query: string): Promise<string | null> {
    // Normalize query to wiki page name format
    const pageName = query.trim().replace(/\s+/g, "_");
    try {
      const response = await fetchPage(`${WIKI_BASE_URL}/${encodeURIComponent(pageName)}`);
      if (!response.ok) {
        // Try common naming variants
        for (const variant of buildVariants(pageName)) {
          const variantResponse = await fetchPage(`${WIKI_BASE_URL}/${encodeURIComponent(variant)}`);
          if (variantResponse.ok) {
            return parseWikiPage(await variantResponse.text(), variant.replace(/_/g, " "));
          }
        }
        return null;
      }
      return parseWikiPage(await response.text(), pageName.replace(/_/g, " "));
    } catch {
      // Network error or other issue
      return null;
    }
  }

  async function lookup(query: string, options: { section?: string; maxChars?: number } = {}): Promise<string> {
    const page = await lookupPage(query);
    // Only a page found is shaped; "not found" messages pass through
    return page.startsWith("# ") ? shapePage(page, options.section, options.maxChars) : page;
  }

  async function lookupPage(query: string): Promise<string> {
    await locateFromTD();
    // Try offline help first
    if (isAvailable()) {
      const result = findPage(query);

      if ("file" in result) {
        return readPage(result.file);
      }

      // No exact match in offline help — try web fallback before showing suggestions
      const webResult = await fetchFromWeb(query);
      if (webResult) {
        return webResult + "\n\n---\n*Fetched from docs.derivative.ca (not in offline help)*";
      }

      // Web also failed — show suggestions from offline help
      if (result.suggestions.length > 0) {
        return (
          `No exact match for "${query}". Did you mean:\n` +
          result.suggestions.map((s) => `- ${s}`).join("\n")
        );
      }

      return `No pages found matching "${query}". Try a different search term.`;
    }

    // Offline help not available — try web directly
    const webResult = await fetchFromWeb(query);
    if (webResult) {
      return webResult + "\n\n---\n*Fetched from docs.derivative.ca (offline help not available)*";
    }

    return (
      `No pages found matching "${query}".\n\n` +
      "Offline help not found at: " +
      (process.platform === "win32"
        ? "C:\\Program Files\\Derivative\\TouchDesigner\\" +
          "Samples\\Learn\\OfflineHelp\\https.docs.derivative.ca"
        : "/Applications/Derivative/TouchDesigner.app/...") +
      "\nSet TD_HELP_PATH environment variable to override.\n" +
      "Web lookup also failed — check your network connection."
    );
  }

  return { isAvailable, findPage, readPage, lookup };
}
