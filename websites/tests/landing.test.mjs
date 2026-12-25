import assert from "node:assert/strict";
import { readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

const repositoryRoot = fileURLToPath(new URL("../../", import.meta.url));
const directory = fileURLToPath(new URL("../out/", import.meta.url));
const repository = "https://github.com/wenfengwang/opendive";
const file = repository + "/blob/main/";
const source = repository + "/tree/main/";
const html = readFileSync(join(directory, "index.html"), "utf8");
const page = html.replace(/<script\b[^>]*>[\s\S]*?<\/script>/g, "");
const text = (markup) => markup.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();

function section(id) {
  const match = page.match(new RegExp(`<section\\b[^>]* id="${id}"[^>]*>([\\s\\S]*?)</section>`));
  assert.ok(match, "Missing section " + id);
  return match[1];
}

function link(markup, href) {
  assert.ok(markup.includes(`href="${href}"`), "Missing link to " + href);
}

function meta(key) {
  const match = page.match(new RegExp(`<meta (?:name|property)="${key}" content="([^"]+)"`));
  assert.ok(match, "Missing metadata: " + key);
  return match[1];
}

function frameworkDescription(description) {
  assert.match(description, /open-source framework/i);
  assert.match(description, /native full-duplex computer use/i);
  assert.match(description, /data collection.*training.*real-time inference.*end-to-end evaluation/i);
}

test("the first screen introduces the framework and points to code and issues, not a download", () => {
  const hero = page.match(/<header\b[^>]*>([\s\S]*?)<\/header>/)?.[1] ?? "";
  assert.equal(page.match(/<h1[ >]/g)?.length, 1);
  assert.equal(text(hero.match(/<h1[^>]*>([\s\S]*?)<\/h1>/)?.[1] ?? ""), "Full-duplex computer use.");
  assert.match(text(hero), /open-source framework.*MIT/i);
  const promise = hero.match(/<strong>([^<]+)<\/strong>/)?.[1] ?? "";
  assert.match(promise, /(?:’ll|will).*open-source.*datasets.*training recipes/i);
  const intro = text(hero.slice(0, hero.indexOf(promise)));
  assert.match(intro, /OpenDive.*train.*run.*evaluat/i);
  assert.match(intro, /listen.*watch.*screen.*(?:click|act)/i);
  const actions = hero.match(/<div class="heroActions">([\s\S]*?)<\/div>/)?.[1] ?? "";
  link(actions, repository);
  link(actions, repository + "/issues/new");
  assert.ok(hero.indexOf(promise) < hero.indexOf(actions), "Show the release plan before the actions");
  assert.doesNotMatch(hero, /download|\.dmg|ChatGPT|SkyDive/i);
  assert.doesNotMatch(page, /alternative|replacement for OpenAI|<dialog[ >]|Watch concept|Simulated concept|In development|Open Skydive/i);
});

test("the framework explains direct speech input and links all four capabilities to code and guides", () => {
  const framework = section("features");
  assert.match(text(framework), /native full duplex.*same model.*speech directly.*transcript.*another model/i);
  link(framework, repository + "#readme");
  for (const [name, code, guide] of [
    ["Data collection", source + "server/tools/native_data", "docs/plan/native-data.md"],
    ["Model training", file + "server/src/sd_server/native/train.py", "docs/training.md"],
    ["Real-time inference", source + "server/src/sd_server/native", "server/README.md"],
    ["End-to-end evaluation", source + "server/tools/native_eval", "server/README.md#tasks-for-a-trained-model"],
  ]) {
    assert.ok(framework.includes(`href="${code}">${name}`), name);
    link(framework, file + guide);
  }
  assert.match(text(framework), /WebRTC.*commands and text/);
  assert.match(text(framework), /virtual desktop.*final state/);
});

test("the correction and stop example describes a research goal, not demonstrated performance", () => {
  const goal = text(section("vision"));
  assert.match(goal, /goal.*match OpenAI SkyDive.*response speed.*task success rate.*natural/i);
  assert.match(goal, /(?:isn’t|not) ready for everyday use/);
  assert.match(goal, /spoken replies.*stopping by voice.*research goals/);
  assert.match(goal, /Bluetooth.*actually.*Wi-Fi.*stop.*should stop/i);
  assert.doesNotMatch(text(page), /\b\d+\s*(?:ms|milliseconds|%)/i);
});

test("research links lead to principles, methods, experiments and background notes", () => {
  const research = section("research");
  for (const doc of ["PRINCIPLES", "METHODOLOGY", "native-readout-results", "native-combination-results"]) {
    link(research, file + "docs/plan/" + doc + ".md");
  }
  for (const note of ["skydive", "skydive-media-path", "safety", "performance"]) {
    link(research, file + "docs/research/" + note + ".md");
  }
  assert.match(text(research), /background.*SkyDive.*OpenAI.*performance/i);
  link(research, repository + "/issues/new");
  assert.match(text(research), /fictional.*(?:leave out|avoid|don’t share).*screenshots.*recordings.*(?:personal|private) data/i);
  for (const [, href] of page.matchAll(/href="([^"]+)"/g)) {
    if (href.startsWith(file)) assert.ok(statSync(join(repositoryRoot, href.slice(file.length).split("#")[0])).isFile(), href);
    if (href.startsWith(source)) assert.ok(statSync(join(repositoryRoot, href.slice(source.length))).isDirectory(), href);
  }
});

test("navigation, old bookmarks and the skip link have real destinations", () => {
  const nav = page.match(/<nav aria-label="Main navigation">([\s\S]*?)<\/nav>/)?.[1] ?? "";
  for (const id of ["features", "vision", "research", "macos", "faq"]) {
    link(nav, "#" + id);
    assert.match(section(id), /<h2\b/);
  }
  link(page, "#top");
  link(page, "#how");
  assert.match(section("features"), /<h2 id="how">[^<]+<\/h2>/);
  assert.match(page, /href="#main">Skip to main content<\/a>/);
  assert.match(page, /<main id="main">/);
  const ids = [...page.matchAll(/\bid="([^"]+)"/g)].map(([, id]) => id);
  assert.equal(ids.length, new Set(ids).size, "Duplicate id");
  for (const [, id] of page.matchAll(/href="#([^"]*)"/g)) {
    assert.ok(id && ids.includes(id), "Missing target " + id);
  }
});

test("only the separate Mac client section offers the latest DMG and explains its default service", () => {
  const mac = section("macos");
  link(mac, repository + "/releases/latest/download/OpenDive.dmg");
  assert.equal(page.match(/href="[^"]+\.dmg"/g)?.length, 1);
  link(mac, source + "macos");
  link(mac, file + "docs/research/chatgpt-sign-in.md");
  assert.match(text(mac), /Download for macOS/);
  assert.match(text(mac), /OpenAI’s hosted service by default.*doesn’t include a trained OpenDive model/);
  assert.match(text(mac), /macOS 14 or later.*microphone.*default service.*ChatGPT subscription/);
  assert.doesNotMatch(page, /local-first|no desktop app to install|ChatGPT subscription login only/i);
  const faq = text(section("faq"));
  assert.match(faq, /Native inference requires CUDA.*local model weights.*matching training export/);
  assert.match(faq, /source build.*development server.*receives your audio and video.*control your Mac/);
  assert.match(faq, /Sign in with ChatGPT.*Microphone, Screen Recording and Accessibility/);
  assert.match(faq, /not affiliated with or endorsed by OpenAI/);
  assert.match(page, /not affiliated with OpenAI/i);
});

test("Mac data flow, recording defaults, automatic approval and Stop are visible without opening the FAQ", () => {
  const mac = text(section("macos"));
  assert.match(mac, /chatgpt\.com\/realtime\/sd.*WebRTC.*data channel/);
  assert.match(mac, /stream.*microphone audio.*video.*all displays.*OpenAI/i);
  assert.match(mac, /by default.*voice recordings.*transcripts.*screen images.*up to 7 days/i);
  assert.match(mac, /turn off.*Save session records.*before.*session.*only timings and states/i);
  assert.match(mac, /doesn’t turn off streaming/);
  assert.match(mac, /automatically approves confirmation requests.*without a prompt/);
  assert.match(mac, /pauses control.*Stop button.*not a voice command.*can’t undo completed actions/);
});

test("search, Open Graph and Twitter describe the same open-source framework", () => {
  assert.match(page, /<html lang="en"/);
  assert.match(page, /rel="canonical" href="https:\/\/opendive\.ai\/?"/);
  const title = page.match(/<title>([^<]*)<\/title>/)?.[1] ?? "";
  assert.match(title, /^OpenDive.*open-source framework.*full-duplex computer use/i);
  const description = meta("description");
  assert.ok(description.length >= 70 && description.length <= 170, description.length);
  frameworkDescription(description);
  assert.match(meta("keywords"), /native full-duplex models.*computer use.*open-source framework/);
  assert.doesNotMatch(title + description + meta("keywords"), /SkyDive|macOS|ChatGPT/i);
  assert.equal(meta("og:type"), "website");
  assert.match(meta("og:url"), /^https:\/\/opendive\.ai\/?$/);
  assert.equal(meta("twitter:card"), "summary_large_image");
  for (const key of ["og", "twitter"]) {
    assert.equal(meta(key + ":title"), title);
    assert.equal(meta(key + ":description"), description);
    assert.equal(meta(key + ":image"), "https://opendive.ai/og.jpg");
    assert.match(meta(key + ":image:alt"), /skydiver/i);
  }
  assert.ok(statSync(join(directory, "og.jpg")).size < 300_000);
});

test("structured data describes the code and exactly matches the visible FAQ", () => {
  const items = [...html.matchAll(/<script type="application\/ld\+json">([^<]*)<\/script>/g)].flatMap(([, json]) => {
    const data = JSON.parse(json);
    return data["@graph"] ?? [data];
  });
  const item = (type) => items.find((entry) => entry["@type"] === type);
  assert.equal(item("WebSite").name, "OpenDive");
  assert.ok(item("Organization").sameAs.includes(repository));
  const code = item("SoftwareSourceCode");
  assert.equal(code.codeRepository, repository);
  assert.match(code.license, /MIT/);
  frameworkDescription(code.description);
  assert.doesNotMatch(JSON.stringify(items), /aggregateRating|alternative/i);
  const questions = [...section("faq").matchAll(/<details><summary>([^<]+)<\/summary><p>([^<]+)<\/p><\/details>/g)];
  assert.ok(questions.length >= 4);
  assert.deepEqual(item("FAQPage").mainEntity, questions.map(([, name, answer]) => ({
    "@type": "Question",
    name,
    acceptedAnswer: { "@type": "Answer", text: answer },
  })));
  assert.match(text(section("faq")), /MIT License.*will also open-source the datasets and training recipes.*own licenses/);
});

test("Next.js exports self-contained artwork and assets without requesting device access", () => {
  assert.match(html, /\/_next\/static\//);
  assert.match(page, /<img\b[^>]*alt=""[^>]*src="\/freefall\.webp"/);
  assert.doesNotMatch(html, /<(?:script|img|iframe)[^>]+src="(?:https?:)?\/\//);
  assert.doesNotMatch(page, /<(?:table|pre|canvas)\b/);
  for (const [, url] of html.matchAll(/(?:src|href)="(\/[^" ]+)"/g)) {
    const asset = join(directory, url.split("?")[0]);
    assert.ok(statSync(asset).isFile(), asset);
  }
  const photo = statSync(join(directory, "freefall.webp"));
  assert.ok(photo.size > 20_000 && photo.size < 550_000);
  const headers = readFileSync(join(directory, "_headers"), "utf8");
  assert.match(headers, /microphone=\(\)/);
  assert.match(headers, /camera=\(\)/);
  assert.match(headers, /display-capture=\(\)/);
});

test("the export includes a sitemap and robots.txt for crawlers", () => {
  const sitemap = readFileSync(join(directory, "sitemap.xml"), "utf8");
  assert.match(sitemap, /<loc>https:\/\/opendive\.ai\/?<\/loc>/);
  const robots = readFileSync(join(directory, "robots.txt"), "utf8");
  assert.match(robots, /Allow: \//);
  assert.match(robots, /Sitemap: https:\/\/opendive\.ai\/sitemap\.xml/);
});
