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

test("navigation and research links have real destinations", () => {
  const page = html();
  for (const id of ["vision", "research", "faq"]) {
    assert.ok(page.includes('href="#' + id + '"'));
  }
  for (const [, id] of page.matchAll(/href="#([^"]*)"/g)) {
    assert.ok(id && page.includes('id="' + id + '"'), "Missing section " + id);
  }
  const repo = "https://github.com/wenfengwang/openskydive";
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
