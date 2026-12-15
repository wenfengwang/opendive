import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const html = readFileSync(new URL("prototype.html", import.meta.url), "utf8");
const css = html.match(/<style>([\s\S]+?)<\/style>/)[1];

test("the standalone preview keeps the two surfaces and needs no permissions", () => {
  assert.match(html, /default-src 'none'/);
  assert.doesNotMatch(
    html,
    /getUserMedia|getDisplayMedia|fetch\(|WebSocket|@import/,
  );
  assert.match(css, /#launcher\s*\{[^}]*378px[^}]*299px/);
  assert.match(css, /#bar\s*\{[^}]*293px[^}]*55px/);
  assert.match(css, /#start\s*\{[^}]*74px[^}]*74px/);
  assert.match(css, /#stop\s*\{[^}]*58px[^}]*32px/);
  assert.match(html, /<button id="stop"[^>]*>Stop<\/button>/);
  assert.match(
    css,
    /#pin\[aria-pressed=true\] path\s*\{[^}]*fill:\s*currentColor/,
  );
  assert.match(css, /\[data-reduced=true\][^{}]*\{[^}]*animation:\s*none/);
});

test("preview settings fully cover the launcher in either appearance", () => {
  const dialog = css.match(/\bdialog\s*\{([^}]+)\}/)[1];
  assert.match(dialog, /background:\s*var\(--dialog\);/);
  const themes = Array.from(css.matchAll(/:root\s*\{([^}]+)\}/g));
  assert.equal(themes.length, 2);
  for (const [, rules] of themes) {
    assert.match(rules, /--dialog:\s*#[a-f0-9]{6};/i);
  }
});

function over(color, backdrop) {
  const [r, g, b, a = 255] = color
    .match(/../g)
    .map((part) => parseInt(part, 16));
  return [r, g, b].map(
    (value, i) => backdrop[i] + ((value - backdrop[i]) * a) / 255,
  );
}

function luminance(rgb) {
  const [r, g, b] = rgb.map((c) => {
    const v = c / 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

test("both palettes keep labels, controls and Stop states legible on light and dark desktops", () => {
  const modes = css.split(/@media\s*\(prefers-color-scheme:\s*dark\)/);
  assert.equal(modes.length, 2);
  for (const mode of modes) {
    const root = mode.match(/:root\s*\{([^}]+)\}/)[1];
    const palette = Object.fromEntries(
      Array.from(root.matchAll(/--([\w-]+):\s*#([\da-f]+);/gi), (m) => [
        m[1],
        m[2],
      ]),
    );
    function check(key, surface, minimum) {
      const fg = luminance(over(palette[key], surface));
      const bg = luminance(surface);
      const ratio = (Math.max(fg, bg) + 0.05) / (Math.min(fg, bg) + 0.05);
      assert.ok(ratio >= minimum, key + " contrast " + ratio.toFixed(2));
    }
    for (const desktop of [
      [0, 0, 0],
      [255, 255, 255],
    ]) {
      const launcher = over(palette.glass, desktop);
      const bar = over(palette.bar, desktop);
      check("ink", launcher, 4.5);
      check("secondary", over(palette.wash, launcher), 4.5);
      check("pin", launcher, 3);
      check("teal", launcher, 3);
      check("teal", bar, 3);
      check("ink", bar, 4.5);
      for (const state of ["stop", "stop-hover", "stop-pressed"]) {
        check("stop-ink", over(palette[state], bar), 4.5);
      }
    }
  }
});
