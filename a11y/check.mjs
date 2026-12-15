// Opens docs/index.html in a real browser and fails on accessibility or layout regressions.
// Covers 3 screen sizes x light/dark x 4 year/airport states. Usage: node check.mjs [path-to-html]
import { chromium } from "@playwright/test";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import path from "node:path";

const require = createRequire(import.meta.url);
const axeSource = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const page_ = pathToFileURL(path.resolve(process.argv[2] ?? "../docs/index.html")).href;
const SIZES = [[375, 812], [768, 1024], [1280, 900]];
const STATES = [["2013", "All three"], ["2023", "EWR"], ["2023", "JFK"], ["2013", "LGA"]];
const RULES = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"];

const browser = await chromium.launch(process.env.BROWSER_CHANNEL ? { channel: process.env.BROWSER_CHANNEL } : {});
const problems = [];
let runs = 0;

for (const scheme of ["light", "dark"]) {
  for (const [width, height] of SIZES) {
    const ctx = await browser.newContext({ viewport: { width, height }, colorScheme: scheme });
    const page = await ctx.newPage();
    const logged = [];
    page.on("console", (m) => m.type() === "error" && logged.push(m.text()));
    page.on("pageerror", (e) => logged.push(e.message));
    page.on("requestfailed", (r) => logged.push("request failed: " + r.url()));
    await page.goto(page_, { waitUntil: "networkidle" });
    await page.addScriptTag({ content: axeSource });
    for (const [year, airport] of STATES) {
      const where = `${scheme} ${width}px ${year} ${airport}`;
      await page.getByRole("button", { name: year, exact: true }).click();
      await page.getByRole("button", { name: airport, exact: true }).click();
      const violations = await page.evaluate(
        async (rules) => (await axe.run(document, { runOnly: rules })).violations.map((v) => `${v.id} (${v.impact}) x${v.nodes.length}: ${v.nodes[0].target.join(" ").slice(0, 70)}`),
        RULES,
      );
      violations.forEach((v) => problems.push(`${where}: axe ${v}`));
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      if (overflow > 0) problems.push(`${where}: page scrolls sideways by ${overflow}px`);
      runs++;
    }
    logged.forEach((l) => problems.push(`${scheme} ${width}px: ${l}`));
    await ctx.close();
  }
}
await browser.close();

if (problems.length) {
  console.error(`FAILED: ${problems.length} problem(s) in ${runs} checked states\n` + [...new Set(problems)].map((p) => " - " + p).join("\n"));
  process.exit(1);
}
console.log(`ok: ${runs} states (3 sizes x light/dark x 4 year/airport) have no axe violations, no sideways page scroll, no console errors`);
