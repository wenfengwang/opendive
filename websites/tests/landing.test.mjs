import assert from "node:assert/strict";
import { readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

const repositoryRoot = fileURLToPath(new URL("../../", import.meta.url));
const directory = fileURLToPath(new URL("../out/", import.meta.url));
const html = () => readFileSync(join(directory, "index.html"), "utf8");

test("the production page identifies the project and its release status", () => {
  const page = html();
  assert.match(page, /<title>Open Skydive/);
  assert.match(page, /rel="canonical" href="https:\/\/opendive\.ai\/?"/);
  assert.match(page, /In development/);
  assert.equal(page.match(/<h1[ >]/g)?.length, 1);
  assert.match(page, /<dialog[ >]/);
  assert.match(page, /Watch concept/);
  assert.doesNotMatch(page, /Download now|Get the app/);
});

test("the download link points to the latest macOS release", () => {
  const page = html();
  const dmg = "https://github.com/wenfengwang/opendive/releases/latest/download/OpenDive.dmg";
  assert.ok(page.includes('href="' + dmg + '"'));
  assert.match(page, /Download for macOS/);
  assert.doesNotMatch(page, /no desktop app to install/);
});

test("navigation and research links have real destinations", () => {
  const page = html();
  for (const id of ["vision", "research", "faq"]) {
    assert.ok(page.includes('href="#' + id + '"'));
  }
  for (const [, id] of page.matchAll(/href="#([^"]*)"/g)) {
    assert.ok(id && page.includes('id="' + id + '"'), "Missing section " + id);
  }
  const repo = "https://github.com/wenfengwang/opendive";
  assert.ok(page.includes('href="' + repo + '"'));
  for (const note of ["skydive", "performance", "safety"]) {
    const file = "docs/research/" + note + ".md";
    assert.ok(page.includes('href="' + repo + '/blob/main/' + file + '"'));
    assert.ok(statSync(join(repositoryRoot, file)).isFile());
  }
});

test("Next.js exports a self-contained page and compact artwork", () => {
  const page = html();
  assert.match(page, /\/_next\/static\//);
  assert.doesNotMatch(page, /<(?:script|img)[^>]+src="https?:/);
  for (const [, url] of page.matchAll(/(?:src|href)="(\/[^"]+)"/g)) {
    const file = join(directory, url.split("?")[0]);
    assert.ok(statSync(file).isFile(), file);
  }
  const photo = statSync(join(directory, "freefall.webp"));
  assert.ok(photo.size > 20_000 && photo.size < 550_000);
});

test("concept and FAQ are accessible without device permissions", () => {
  const page = html();
  assert.match(page, /aria-haspopup="dialog"/);
  assert.match(page, /Simulated concept/);
  assert.ok(page.match(/<summary[ >]/g)?.length >= 3);
  assert.match(page, /aria-label="Next example"/);
  const headers = readFileSync(join(directory, "_headers"), "utf8");
  assert.match(headers, /microphone=\(\)/);
  assert.match(headers, /display-capture=\(\)/);
});

const jsonLd = (page) =>
  [...page.matchAll(/<script type="application\/ld\+json">([^<]*)<\/script>/g)].flatMap(([, json]) => {
    const data = JSON.parse(json);
    return data["@graph"] ?? [data];
  });

test("search metadata positions the project as an open-source OpenAI Skydive alternative", () => {
  const page = html();
  const title = page.match(/<title>([^<]*)<\/title>/)?.[1] ?? "";
  assert.match(title, /Open Skydive/);
  assert.match(title, /open-source OpenAI Skydive alternative/i);
  const description = page.match(/<meta name="description" content="([^"]*)"/)?.[1] ?? "";
  assert.match(description, /open-source/i);
  assert.match(description, /OpenAI Skydive/);
  assert.ok(description.length >= 70 && description.length <= 170, description.length);
  assert.match(page, /<meta name="keywords" content="[^"]*OpenAI Skydive alternative/);
  assert.match(page, /<html lang="en"/);
  for (const property of ["og:title", "og:description", "og:url", "og:image", "og:type"]) {
    assert.match(page, new RegExp('<meta property="' + property + '" content="[^"]+"'));
  }
  assert.match(page, /<meta property="og:image" content="https:\/\/opendive\.ai\/og\.jpg"/);
  assert.match(page, /<meta name="twitter:card" content="summary_large_image"/);
  assert.ok(statSync(join(directory, "og.jpg")).size < 300_000);
});

test("the single h1 states the open-source alternative positioning", () => {
  const page = html();
  const h1 = page.match(/<h1[^>]*>([\s\S]*?)<\/h1>/)?.[1].replace(/<[^>]+>/g, " ") ?? "";
  assert.match(h1, /open-source/i);
  assert.match(h1, /OpenAI Skydive alternative/);
  assert.match(page, /not affiliated with OpenAI/i);
});

test("structured data describes the project, site and FAQ", () => {
  const items = jsonLd(html());
  const types = items.map((item) => item["@type"]);
  for (const type of ["SoftwareSourceCode", "WebSite", "Organization", "FAQPage"]) {
    assert.ok(types.includes(type), "Missing " + type);
  }
  const code = items.find((item) => item["@type"] === "SoftwareSourceCode");
  assert.equal(code.codeRepository, "https://github.com/wenfengwang/opendive");
  assert.match(code.license, /MIT/);
  assert.ok(!JSON.stringify(items).includes("aggregateRating"));
  const faq = items.find((item) => item["@type"] === "FAQPage");
  assert.ok(faq.mainEntity.length >= 4);
  const page = html();
  for (const question of faq.mainEntity) {
    assert.ok(page.includes(question.name.replace(/'/g, "&#x27;")) || page.includes(question.name), question.name);
    assert.ok(question.acceptedAnswer.text.length > 20);
  }
});

test("the copy makes no claims about an undecided product plan", () => {
  const page = html();
  assert.doesNotMatch(page, /local-first/i);
  assert.doesNotMatch(page, /pilot/i);
  assert.match(
    page,
    /<meta name="description" content="Open Skydive is an independent, open-source \(MIT\) alternative to OpenAI Skydive: an early-stage macOS agent you guide by voice or text\."/,
  );
});

test("the export includes a sitemap and robots.txt for crawlers", () => {
  const sitemap = readFileSync(join(directory, "sitemap.xml"), "utf8");
  assert.match(sitemap, /<loc>https:\/\/opendive\.ai\/?<\/loc>/);
  const robots = readFileSync(join(directory, "robots.txt"), "utf8");
  assert.match(robots, /Allow: \//);
  assert.match(robots, /Sitemap: https:\/\/opendive\.ai\/sitemap\.xml/);
});
