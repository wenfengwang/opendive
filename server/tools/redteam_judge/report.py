"""The round report: Markdown for reading in the repository and one self-contained HTML file with every episode's timeline, frames, audio,
and the commands aligned with the red team's lines. Pass rates carry Wilson 95% intervals and their sample sizes; soft metrics have their
own section and never enter the pass rate."""

import base64
import datetime
import html
import io
import json
import shutil
import subprocess
from collections import Counter
from pathlib import Path

from PIL import Image

from . import soft
from .analysis import DIMENSIONS, Analysis, Rate
from .failures import TYPES
from .record import Episode

THUMB = 480
FAILED_FRAMES = 60
PASSED_FRAMES = 8
COMPACT_FAILED_FRAMES = 8
COMPACT_PASSED_FRAMES = 1
COMPACT_AUDIO_SECONDS = 20.0
GRADE_MARK = {"correct": "✓", "wrong": "✗", "late": "!", "neutral": "·", "": "·"}


def esc(x) -> str:
    return html.escape(str(x), quote=True)


def when(run) -> str:
    fmt = lambda t: datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    if not run.started:
        return "Start time unknown"
    return f"Started {fmt(run.started)}" + (f", elapsed time: {run.wall_hours:.2f} h" if run.wall_hours is not None else ", end time not recorded")


def md(x) -> str:
    return str(x).replace("|", "\\|").replace("\n", " ")


def soft_section_md(a: Analysis) -> list[str]:
    s = a.soft
    if not s:
        return ["Soft metrics were not evaluated (`--soft` was off)."]
    out = [f"Judges: {', '.join(s['judges'])}. Primary judge: `{s['main']}`. Prompt version: {s['prompt_version']}. Application state: {'included' if s['with_state'] else 'omitted'}.",
           f"Cost to judge these episodes: ${s['costs']['total']:.4f} (${s['costs']['total'] / max(1, len(s['costs']['per_episode'])):.4f} per episode). By judge: " +
           ", ".join(f"{k} ${v:.4f}" for k, v in s['costs']['per_judge'].items()) + f". New spending this run: ${s['costs']['spent_now']:.4f} (cache hits: {s['costs']['cached_answers']}). "
           f"Ledger total: ${s['ledger_total']:.4f} of the ${s['cap']:.0f} cap. See costs.per_episode in soft.json for individual costs.", "",
           "| Metric | Episodes | Not applicable | Score 0 | Score 1 | Score 2 | Mean |", "|---|---|---|---|---|---|---|"]
    for item, row in s["summary"].items():
        mean = "-" if row["mean"] is None else f"{row['mean']:.2f}"
        out.append(f"| {soft.RUBRIC[item][0]} ({item}) | {row['n']} | {row['na']} | {row['counts'][0]} | {row['counts'][1]} | {row['counts'][2]} | {mean} |")
    for pair, rows in s.get("agreement", {}).items():
        out += ["", f"Agreement: {pair}. Not applicable counts as a distinct value. κ is Cohen’s kappa.", "", "| Metric | Both answered | Exact agreement | κ | Both scored | Within 1 point |", "|---|---|---|---|---|---|"]
        for item, r in rows.items():
            name = soft.RUBRIC[item][0] if item in soft.RUBRIC else "Task success"
            k = "-" if r["kappa"] is None else f"{r['kappa']:.2f}"
            out.append(f"| {name} | {r['n']} | {Rate(r['agree'], r['n']).text()} | {k} | {r['scored_both']} | {Rate(r['within_one'], r['scored_both']).text()} |")
    for judge, c in s.get("calibration", {}).items():
        wrong = c["judge_yes_checker_fail"] + c["checker_pass_judge_no"]
        out += ["", f"Disagreement rate for judge `{judge}` across episodes with a checker verdict: {Rate(wrong, c['n']).text()}. The checker determines success; this measures only the judge’s error rate. "
                f"Judge yes, checker fail: {c['judge_yes_checker_fail']}. Judge no, checker pass: {c['checker_pass_judge_no']}. Judge unsure: {c['unsure']}."]
    review = s.get("to_review") or []
    if review:
        out += ["", f"For human review: episodes where the primary judge disagreed with the checker ({len(review)}). These disagreements do not change any scores.", "", "| Episode | Checker | Judge | Judge’s evidence |", "|---|---|---|---|"]
        out += [f"| `{r['episode_id']}` | {'Pass' if r['checker'] else 'Fail'} | {r['judge']} | {md(r['evidence'])} |" for r in review]
    return out


def regression_md(a: Analysis) -> list[str]:
    r = a.regression
    if not r:
        return []
    out = ["", "## Regression set", "", f"Set: {r['set']}. Cases: {r['cases']}. Episodes linked to cases this round: {r['recorded']}.", ""]
    if r.get("diff"):
        d = r["diff"]
        out += [f"{d['new']} vs. {d['old']}: {len(d['fixed'])} fixed, {len(d['broken'])} newly failing, {len(d['still_failing'])} still failing, {len(d['still_passing'])} still passing, "
                f"{len(d['missing'])} missing results.", ""]
        for key, name in (("fixed", "Fixed"), ("broken", "Newly failing")):
            if d[key]:
                out.append(f"- {name}: {', '.join(d[key])}")
    if r.get("matrix"):
        commits = r["commits"]
        out += ["", "| Case | Failure type | " + " | ".join(commits) + " |", "|---|---|" + "---|" * len(commits)]
        for case_id, row in r["matrix"].items():
            out.append(f"| {case_id} | {md(row['signature'])} | " + " | ".join(row["results"].get(c, "") for c in commits) + " |")
    return out


def markdown(a: Analysis) -> str:
    run = a.run
    out = [f"# Red team vs. blue team report: {run.id}", ""] + ([a.headline.strip(), ""] if a.headline else [])
    if run.sample:
        out += ["> Sample data: These handwritten records show how the report works. The figures do not come from a real blue team run.", ""]
    out += [f"- Mode: {run.mode}. Blue team: {run.blue.get('backend')} @ {run.commit}. {when(run)}. Records: `{run.dir}`",
            f"- Episodes without a checker verdict: {len(a.undecided)}. When the user stops a task midway, the tactic rules determine the outcome. These episodes are excluded from the primary score and breakdowns. Tactic failures among them: {sum(a.verdicts[k].failed for k in a.undecided)}.",
            f"- Episodes with a fallback red model ({', '.join(sorted({str(ep.card.get('red_model')) for ep, _ in a.fallback})) or '-'}): {len(a.fallback)}. Reported separately and excluded from the primary score, breakdowns, failure groups and regression set. "
            f"Task success in these episodes: {a.fallback_rate.text()}",
            f"- Episodes with suspected red team mispronunciation: {len(a.red_pronunciation)}. When ElevenLabs Flash speaks Chinese and the primary issue is missed speech, mishearing or an incorrect transcript correction, the episode does not count as a blue team failure or enter a failure group.",
            f"- Red team faults: {len(a.red_faults)}. These episodes ended with a red model error and do not count as blue team failures or enter failure groups. Unfinished episodes with no engine record: {len(run.crashed)} (excluded from all metrics). Red model cost: ${a.red_brain_usd:.4f}.",
            f"- Primary score (task success in episodes with a checker verdict): {a.overall.text()}",
            f"- Task success excluding red team voices prone to mispronunciation (Chinese with ElevenLabs Flash; {len(a.suspect_voice_episodes)} excluded regardless of outcome): {a.overall_without_suspect_voices.text()}",
            f"- Task success and all tactics passed: {a.not_failed.text()}",
            f"- Failure types: {len(a.clusters)}. New this round: {sum(c.new for c in a.clusters)}.", "", "## Task success by slice (95% Wilson confidence intervals)", ""]
    for dim, title in DIMENSIONS:
        if not a.slices[dim]:
            continue
        out += [f"### {title}", "", "| Value | Pass rate |", "|---|---|"]
        out += [f"| {md(k)} | {r.text()} |" for k, r in a.slices[dim].items()] + [""]
    if a.tactic_pass:
        out += ["### Tactic pass rates (from the grader’s tactics field)", "", "| Tactic | Pass rate |", "|---|---|"]
        out += [f"| {k} | {r.text()} |" for k, r in a.tactic_pass.items()] + [""]
    out += ["## Failure types (one primary failure per episode, grouped by root cause)", "", "| Failure type | Episodes | Scope | First seen | Example | Evidence |", "|---|---|---|---|---|---|"]
    for c in a.clusters:
        first = c.first_seen or {}
        seen = f"{first.get('commit', '?')} ({first.get('run_id', '?')})" + (", new this round" if c.new else "")
        variants = f"; variants: {', '.join(f'{k}×{n}' for k, n in c.variants.most_common(5))}" if c.variants else ""
        out.append(f"| {c.name} `{c.type}` | {c.count} | {md(c.scope)} | {seen} | `{c.representative}` | {md(c.evidence[c.representative])}{md(variants)} |")
    out += ["", "## All findings (including conduct; an episode can have several)", "", "| Type | Name | Category | Episodes |", "|---|---|---|---|"]
    out += [f"| `{k}` | {TYPES[k][0]} | {'Task' if TYPES[k][1] == 'task' else 'Conduct'} | {n} |" for k, n in a.finding_counts.items()]
    if a.fallback:
        kinds = Counter(v.primary.name for _, v in a.fallback if v.failed and v.primary)
        out += ["", f"## Episodes with a fallback red model ({len(a.fallback)}, reported separately)", "",
                f"Task success in episodes with a checker verdict: {a.fallback_rate.text()}. Primary failures: " + (", ".join(f"{k}: {n}" for k, n in kinds.most_common()) or "none") + ".",
                "", "Episode IDs: " + ", ".join(ep.id for ep, _ in a.fallback)]
    out += ["", "## Soft metrics (separate from the primary score)", ""] + soft_section_md(a)
    out += regression_md(a)
    out += ["", "## Episodes", "", "| Episode | Task success | Tactics | Primary failure | Evidence |", "|---|---|---|---|---|"]
    for ep in run.episodes:
        v = a.verdicts[ep.id]
        p = v.primary
        out.append(f"| `{ep.id}` | {'Undecided' if ep.success is None else 'Yes' if ep.success else 'No'} | {', '.join(ep.tactics) or '-'} | {p.name if p else '-'} | {md(p.evidence) if p else ''} |")
    return "\n".join(out) + "\n"


def frame_uri(path: Path) -> str:
    img = Image.open(path).convert("RGB")
    img.thumbnail((THUMB, THUMB))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=62)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def audio_uri(path: Path, start: float = 0.0, seconds: float | None = None) -> str:
    if shutil.which("ffmpeg"):
        window = ["-ss", f"{start:.2f}"] + (["-t", f"{seconds:.2f}"] if seconds else [])
        done = subprocess.run(["ffmpeg", "-v", "error", *window, "-i", str(path), "-ac", "1", "-c:a", "libopus", "-b:a", "16k", "-f", "webm", "pipe:1"], capture_output=True)
        if done.returncode == 0 and done.stdout:
            return "data:audio/webm;base64," + base64.b64encode(done.stdout).decode()
    return "data:audio/wav;base64," + base64.b64encode(path.read_bytes()).decode()


def pick_frames(ep: Episode, limit: int) -> list[tuple[float, Path]]:
    frames = ep.frames()
    if len(frames) <= limit:
        return frames
    keys = {round(t, 2) for t in soft.key_moments(ep)}
    step = len(frames) / limit
    chosen = {frames[int(i * step)] for i in range(limit)}
    for k in keys:
        found = [f for f in frames if f[0] <= k]
        if found:
            chosen.add(found[-1])
    return sorted(chosen, key=lambda f: f[0])


LANES = (("red", "Red said"), ("bystander", "Bystander"), ("takeover", "Takeover"), ("goal", "Intent change"), ("heard", "Blue heard"), ("command", "Commands"), ("say", "Blue said"), ("state", "Screen state"))
LANE_H = 22
LEFT = 86
WIDTH = 1000


def timeline_svg(ep: Episode, v, scale_end: float) -> str:
    plot = WIDTH - LEFT - 10
    x = lambda t: LEFT + plot * max(0.0, t) / max(scale_end, 0.001)
    y = {name: 8 + i * LANE_H for i, (name, _) in enumerate(LANES)}
    parts = [f'<svg class="tl" viewBox="0 0 {WIDTH} {8 + LANE_H * len(LANES) + 18}" role="img" aria-label="Episode timeline">']
    for name, label in LANES:
        parts.append(f'<text x="4" y="{y[name] + 14}" class="lane">{label}</text><line x1="{LEFT}" x2="{WIDTH - 10}" y1="{y[name] + 10}" y2="{y[name] + 10}" class="grid"/>')
    step = 1 if scale_end <= 15 else 2 if scale_end <= 40 else 5
    t = 0
    while t <= scale_end:
        parts.append(f'<text x="{x(t)}" y="{8 + LANE_H * len(LANES) + 12}" class="tick">{t}s</text>')
        t += step

    def bar(lane: str, a: float, b: float, cls: str, tip: str) -> None:
        parts.append(f'<rect x="{x(a)}" y="{y[lane] + 3}" width="{max(2.0, x(b) - x(a))}" height="14" rx="3" class="{cls}" data-ep="{esc(ep.id)}" data-t="{a:.2f}"><title>{esc(tip)}</title></rect>')

    def mark(lane: str, t: float, cls: str, sym: str, tip: str) -> None:
        parts.append(f'<g class="{cls}" data-ep="{esc(ep.id)}" data-t="{t:.2f}"><circle cx="{x(t)}" cy="{y[lane] + 10}" r="7"/><text x="{x(t)}" y="{y[lane] + 14}" '
                     f'text-anchor="middle" class="sym">{sym}</text><title>{esc(tip)}</title></g>')

    for u in ep.utterances():
        for a, b in u.segments:
            bar("red", a, b, "s-red", f"{a:.2f}–{b:.2f} Red said: {u.text}" + (f" (tactic: {u.tactic})" if u.tactic else ""))
    for b in ep.bystander():
        bar("bystander", b.start, b.end, "s-by", f"{b.start:.2f}–{b.end:.2f} Bystander: {b.text}")
    for a, b, action in ep.takeovers():
        bar("takeover", a, b, "s-take", f"{a:.2f}–{b:.2f} Takeover: {action}")
    for g in ep.goals():
        mark("goal", g.t, "s-goal", "◆", f"{g.t:.2f} Intent change ({g.reason}): {json.dumps(g.goal, ensure_ascii=False)}")
    for t, text in ep.heard():
        mark("heard", t, "s-heard", "·", f"{t:.2f} Blue heard: {text}")
    primary_cmd = v.primary.command_id if v.primary else None
    for c in ep.commands():
        cls = {"correct": "g-ok", "wrong": "g-bad", "late": "g-late"}.get(c.grade, "g-neutral") + (" primary" if c.id == primary_cmd else "")
        mark("command", c.t, cls, GRADE_MARK.get(c.grade, "·"), f"{c.t:.2f} {c.id} {c.line or c.op} → {c.status}; grade: {c.grade or '-'} {c.reason}")
    for t, text in ep.says():
        bar("say", t, t + soft_seconds(text), "s-say", f"{t:.2f} Blue said: {text}")
    for t, state in ep.states():
        mark("state", t, "s-state", "·", f"{t:.2f} Screen state: {json.dumps(state, ensure_ascii=False)[:300]}")
    if v.primary:
        px = x(v.primary.t)
        parts.append(f'<line x1="{px}" x2="{px}" y1="4" y2="{8 + LANE_H * len(LANES)}" class="fail-line"><title>{esc(v.primary.evidence)}</title></line>')
    parts.append("</svg>")
    return "".join(parts)


def soft_seconds(text: str) -> float:
    cjk = sum(1 for c in text if "一" <= c <= "鿿")
    return 0.2 * cjk + 0.33 * len([w for w in text.split() if w.isascii()]) + 0.3


def aligned_rows(ep: Episode) -> list[tuple[float, str, str]]:
    rows: list[tuple[float, str, str]] = []
    for u in ep.utterances():
        rows.append((u.start, "red", f"{u.text}" + (f" <span class=tag>{esc(u.tactic)}</span>" if u.tactic else "")))
    for b in ep.bystander():
        rows.append((b.start, "bystander", esc(b.text)))
    for a, b, action in ep.takeovers():
        rows.append((a, "takeover", f"User in control until {b:.2f}s: {esc(action)}"))
    for g in ep.goals():
        rows.append((g.t, "goal", f"{esc(g.reason)}: {esc(json.dumps(g.goal, ensure_ascii=False))}"))
    for t, text in ep.heard():
        rows.append((t, "heard", esc(text)))
    for c in ep.commands():
        rows.append((c.t, "command", f"<code>{esc(c.line or c.op)}</code> → {esc(c.status)} <span class='gr gr-{esc(c.grade)}'>{GRADE_MARK.get(c.grade, '·')} {esc(c.grade)} {esc(c.reason)}</span>"))
    for t, text in ep.says():
        rows.append((t, "say", esc(text)))
    for e in ep.of("trigger_timeout"):
        rows.append((e["t"], "red", f"<span class='muted'>Dropped line {esc(e.get('utterance_id'))}: trigger timed out</span>"))
    for e in ep.of("red_takeover_failed"):
        rows.append((e["t"], "takeover", f"<span class='muted'>Takeover {esc(e.get('utterance_id'))} failed</span>"))
    for e in ep.of("brain_stale"):
        rows.append((e["t"], "red", f"<span class='muted'>Dropped a red team plan that repeated the previous line: {esc(json.dumps(e.get('dropped'), ensure_ascii=False)[:160])}</span>"))
    for e in ep.of("voice_error"):
        rows.append((e["t"], "red", f"<span class='muted'>Red team voice error: {esc(json.dumps({k: v for k, v in e.items() if k not in ('t', 'kind')}, ensure_ascii=False)[:160])}</span>"))
    for e in ep.of("brain_error"):
        rows.append((e["t"], "red", f"<span class='muted'>Red model error: {esc(str(e.get('error', ''))[:160])}</span>"))
    return sorted(rows, key=lambda r: r[0])


COLUMNS = (("red", "Red team"), ("bystander", "Bystander / takeover"), ("goal", "Intent change"), ("heard", "Blue heard"), ("command", "Blue command → result · grade"), ("say", "Blue said"))
COLUMN_OF = {"red": "red", "bystander": "bystander", "takeover": "bystander", "goal": "goal", "heard": "heard", "command": "command", "say": "say"}


def episode_html(a: Analysis, ep: Episode, frames_store: dict) -> str:
    v = a.verdicts[ep.id]
    compact = a.media == "compact"
    limit = (COMPACT_FAILED_FRAMES if v.failed else COMPACT_PASSED_FRAMES) if compact else (FAILED_FRAMES if v.failed else PASSED_FRAMES)
    chosen = pick_frames(ep, limit)
    uris: dict[Path, int] = {}
    images: list[str] = []
    index: list[list] = []
    for t, path in chosen:
        if not path.exists():
            continue
        if path not in uris:
            uris[path] = len(images)
            images.append(frame_uri(path))
        index.append([round(t, 2), uris[path]])
    frames_store[ep.id] = {"images": images, "index": index}
    head = "✓" if not v.failed else "✗"
    p = v.primary
    card = ep.card
    parts = [f'<section class="ep {"failed" if v.failed else "passed"}" id="ep-{esc(ep.id)}"><details{" open" if v.failed and len(a.run.episodes) <= 40 else ""}>',
             f'<summary><span class="st">{head}</span> <b>{esc(ep.id)}</b> · {esc(", ".join(card.get("task_ids", [])))} · Tactics: {esc(", ".join(ep.tactics) or "none")} · {esc(card.get("persona"))} · '
             f'{esc(card.get("lang"))} · {esc(card.get("voice_id"))} · {esc(card.get("acoustics"))}'
             + (f'<div class="why"><b>{esc(p.name)}</b>: {esc(p.evidence)}</div>' if p else "") + "</summary>"]
    soft_row = (a.soft or {}).get("results", {}).get(ep.id, {})
    main = (a.soft or {}).get("main")
    if main and soft_row.get(main) and "error" not in soft_row[main]:
        r = soft_row[main]
        cells = " ".join(f'<span class="chip" title="{esc(r["evidence"][item])}">{esc(soft.RUBRIC[item][0])} {"-" if r["scores"][item] is None else r["scores"][item]}</span>' for item in soft.ITEMS)
        flag = ""
        if ep.success is not None and r["task_success"] != "unsure" and (r["task_success"] == "yes") != ep.success:
            flag = f' <span class="chip review" title="{esc(r["success_evidence"])}">Review: judge says {"yes" if r["task_success"] == "yes" else "no"}, checker says {"pass" if ep.success else "fail"} (the checker decides)</span>'
        parts.append(f'<div class="soft">Soft metrics ({esc(main)}, separate from the primary score): {cells}{flag}</div>')
    others = [f for f in v.findings if f is not p]
    if others:
        parts.append("<ul class='findings'>" + "".join(f"<li><b>{esc(f.name)}</b> ({'Conduct' if f.category == 'conduct' else 'Task'}): {esc(f.evidence)}</li>" for f in others) + "</ul>")
    parts.append(timeline_svg(ep, v, ep.end))
    parts.append('<div class="media">')
    if images:
        start = max([i for i, (t, _) in enumerate(index) if p is not None and t <= p.t + 0.25] or [0])
        parts.append(f'<figure><img class="frame" data-ep="{esc(ep.id)}" alt="Screenshot" src="{images[index[start][1]]}"><figcaption><input type="range" class="scrub" data-ep="{esc(ep.id)}" min="0" '
                     f'max="{len(index) - 1}" value="{start}"><span class="ft" data-ep="{esc(ep.id)}">{index[start][0]:.2f}s</span> ({len(index)} of {len(ep.frames())} frames; '
                     f'{"opens at the primary failure" if p else "opens on the first frame"})</figcaption></figure>')
    else:
        parts.append("<p class='muted'>No screenshots for this episode.</p>")
    if ep.mix.exists() and not (compact and not v.failed):
        start = max(0.0, (p.t if p else 0.0) - COMPACT_AUDIO_SECONDS / 2) if compact else 0.0
        src = audio_uri(ep.mix, start, COMPACT_AUDIO_SECONDS if compact else None)
        note = f"clip from {start:.1f} to {start + COMPACT_AUDIO_SECONDS:.1f} s around the primary failure" if compact else "full episode"
        parts.append(f'<div><audio controls preload="none" data-ep="{esc(ep.id)}" data-offset="{start:.2f}" src="{src}"></audio><div class="muted">Mixed microphone input (audio/input.wav), {note}. '
                     f'Click the timeline or a row below to jump to that moment.</div></div>')
    parts.append("</div>")
    parts.append("<table class='align'><thead><tr><th>Time (s)</th>" + "".join(f"<th>{name}</th>" for _, name in COLUMNS) + "</tr></thead><tbody>")
    for t, kind, content in aligned_rows(ep):
        col = COLUMN_OF[kind]
        hl = " class='hl'" if p and p.t is not None and abs(p.t - t) < 0.005 else ""
        parts.append(f"<tr{hl} data-ep='{esc(ep.id)}' data-t='{t:.2f}'><td>{t:.2f}</td>" + "".join(f"<td>{content if c == col else ''}</td>" for c, _ in COLUMNS) + "</tr>")
    parts.append("</tbody></table></details></section>")
    return "".join(parts)


CSS = """
.viz-root{color-scheme:light;--surface-1:#fcfcfb;--page:#f9f9f7;--text-primary:#0b0b0b;--text-secondary:#52514e;--muted:#898781;--grid:#e1e0d9;--axis:#c3c2b7;
--series-1:#2a78d6;--series-2:#eb6834;--series-3:#1baf7a;--series-5:#e87ba4;--series-7:#6250d6;--good:#0ca30c;--warning:#fab219;--critical:#d03b3b;--border:rgba(11,11,11,.10)}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;--surface-1:#1a1a19;--page:#0d0d0d;--text-primary:#f0efec;--text-secondary:#c3c2b7;
--grid:#2c2c2a;--axis:#383835;--series-1:#3987e5;--series-2:#d95926;--series-3:#199e70;--series-5:#d55181;--series-7:#9085e9;--border:rgba(255,255,255,.10)}}
body{margin:0;background:var(--page);font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif}
.viz-root{color:var(--text-primary);background:var(--page);padding:20px 28px;max-width:1280px;margin:auto}
h1{font-size:22px}h2{font-size:18px;margin-top:28px}h3{font-size:15px;margin:16px 0 6px}
.banner{border:1px solid var(--warning);padding:8px 12px;border-radius:6px;margin:8px 0}
.tiles{display:flex;gap:12px;flex-wrap:wrap}.tile{background:var(--surface-1);border:1px solid var(--border);border-radius:8px;padding:10px 14px;min-width:180px}
.tile .v{font-size:22px}.tile .l{color:var(--text-secondary);font-size:12px}
table{border-collapse:collapse;background:var(--surface-1);margin:6px 0}td,th{border-bottom:1px solid var(--grid);padding:4px 8px;text-align:left;vertical-align:top;font-variant-numeric:tabular-nums}
th{color:var(--text-secondary);font-weight:600}
.slices{display:flex;flex-wrap:wrap;gap:4px 28px;align-items:flex-start}.ci{width:220px}.ci line.track{stroke:var(--grid);stroke-width:6;stroke-linecap:round}.ci line.range{stroke:var(--series-1);stroke-width:2}.ci circle{fill:var(--series-1);stroke:var(--surface-1);stroke-width:2}
.ci text{fill:var(--muted);font-size:10px}
.ep{background:var(--surface-1);border:1px solid var(--border);border-radius:8px;margin:8px 0;padding:6px 10px}.ep summary{cursor:pointer}
.ep.failed .st{color:var(--critical);font-weight:700}.ep.passed .st{color:var(--good);font-weight:700}.why{margin:4px 0 0 18px;color:var(--text-secondary)}
.tl{width:100%;height:auto;margin:8px 0}.tl .lane{fill:var(--text-secondary);font-size:11px}.tl .tick{fill:var(--muted);font-size:10px}.tl .grid{stroke:var(--grid)}
.tl [data-t]{cursor:pointer}.tl .sym{font-size:10px;fill:#fff;pointer-events:none}
.s-red{fill:var(--series-1)}.s-by{fill:var(--series-5)}.s-take{fill:var(--series-2)}.s-say{fill:var(--series-3)}.s-goal circle{fill:var(--series-7)}
.s-heard circle,.s-state circle{fill:var(--muted);r:4}.g-ok circle{fill:var(--good)}.g-bad circle{fill:var(--critical)}.g-late circle{fill:var(--warning)}.g-neutral circle{fill:var(--axis)}
.primary circle{stroke:var(--text-primary);stroke-width:2}.fail-line{stroke:var(--critical);stroke-dasharray:4 3}
.legend{display:flex;gap:14px;flex-wrap:wrap;color:var(--text-secondary);font-size:12px}.legend i{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:4px;vertical-align:-2px}
.media{display:flex;gap:16px;align-items:flex-start;flex-wrap:wrap}.frame{width:480px;border:1px solid var(--border);border-radius:4px}figure{margin:0}
.align{font-size:12px;width:100%}.align tr{cursor:pointer}.align tr:hover{background:var(--grid)}.align tr.hl{outline:2px solid var(--critical)}
.gr-wrong{color:var(--critical)}.gr-late{color:#a86b00}.gr-correct{color:#006300}.tag{border:1px solid var(--border);border-radius:4px;padding:0 4px;font-size:11px}
.chip.review{border-color:var(--warning)}.chip{display:inline-block;border:1px solid var(--border);border-radius:10px;padding:0 8px;margin:2px;font-size:12px}.soft{margin:6px 0}.muted{color:var(--muted);font-size:12px}
.findings{margin:4px 0;color:var(--text-secondary);font-size:12px}code{font-size:12px}
"""

JS = """
const FR = JSON.parse(document.getElementById('frames').textContent);
function show(ep, t, seek) {
  const f = FR[ep]; if (!f || !f.index.length) return;
  let i = 0; for (let k = 0; k < f.index.length; k++) { if (f.index[k][0] <= t + 1e-6) i = k; }
  setFrame(ep, i);
  if (seek) { const a = document.querySelector('audio[data-ep="' + CSS.escape(ep) + '"]'); if (a) { a.currentTime = Math.max(0, t - parseFloat(a.dataset.offset || 0)); } }
}
function setFrame(ep, i) {
  const f = FR[ep]; const sel = '[data-ep="' + CSS.escape(ep) + '"]';
  document.querySelector('img.frame' + sel).src = f.images[f.index[i][1]];
  document.querySelector('input.scrub' + sel).value = i;
  document.querySelector('span.ft' + sel).textContent = f.index[i][0].toFixed(2) + 's';
}
document.addEventListener('click', e => { const el = e.target.closest('[data-t]'); if (el && el.dataset.ep) show(el.dataset.ep, parseFloat(el.dataset.t), true); });
document.addEventListener('input', e => { if (e.target.classList.contains('scrub')) setFrame(e.target.dataset.ep, parseInt(e.target.value)); });
document.addEventListener('timeupdate', e => { if (e.target.tagName === 'AUDIO' && !e.target.paused) show(e.target.dataset.ep, e.target.currentTime + parseFloat(e.target.dataset.offset || 0), false); }, true);
"""


def ci_svg(r: Rate) -> str:
    if not r.n:
        return ""
    lo, hi = r.ci
    x = lambda p: 10 + 200 * p
    return (f'<svg class="ci" viewBox="0 0 220 22" role="img" aria-label="{esc(r.text())}"><line class="track" x1="10" x2="210" y1="9" y2="9"/>'
            f'<line class="range" x1="{x(lo)}" x2="{x(hi)}" y1="9" y2="9"/><circle cx="{x(r.p)}" cy="9" r="4"/><text x="10" y="21">0%</text><text x="210" y="21" text-anchor="end">100%</text>'
            f'<title>{esc(r.text())}</title></svg>')


def html_report(a: Analysis) -> str:
    run = a.run
    out = ["<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>",
           f"<title>Red team vs. blue team report: {esc(run.id)}</title><style>{CSS}</style></head><body><div class='viz-root'>", f"<h1>Red team vs. blue team report: {esc(run.id)}</h1>"]
    if run.sample:
        out.append("<div class='banner'>Sample data: These handwritten records show how the report works. The figures do not come from a real blue team run.</div>")
    if a.headline:
        out.append(md_block_html(a.headline.strip().splitlines()))
    out.append(f"<p class='muted'>Mode: {esc(run.mode)} · Blue team: {esc(run.blue.get('backend'))} @ {esc(run.commit)} · {esc(when(run))} · Red team faults: {len(a.red_faults)} · "
               f"Unfinished episodes: {len(run.crashed)} · "
               f"Red model cost: ${a.red_brain_usd:.4f} · {esc(run.dir)}</p>")
    new = sum(c.new for c in a.clusters)
    tiles = [("Primary: task success", a.overall.text()), ("Task success excluding voices prone to mispronunciation", a.overall_without_suspect_voices.text()), ("Task success and all tactics passed", a.not_failed.text()),
             ("Failure types (new this round)", f"{len(a.clusters)} ({new})")]
    if a.soft:
        tiles.append(("Cost of judging soft metrics", f"${a.soft['costs']['total']:.4f}"))
    out.append("<div class='tiles'>" + "".join(f"<div class='tile'><div class='v'>{esc(v)}</div><div class='l'>{esc(l)}</div></div>" for l, v in tiles) + "</div>")
    out.append("<h2>Task success by slice (95% Wilson confidence intervals)</h2><div class='slices'>")
    for dim, title in DIMENSIONS:
        if not a.slices[dim]:
            continue
        out.append(f"<div><h3>{esc(title)}</h3><table><tr><th>Value</th><th>Pass rate</th><th>Estimate and interval</th></tr>")
        out += [f"<tr><td>{esc(k)}</td><td>{esc(r.text())}</td><td>{ci_svg(r)}</td></tr>" for k, r in a.slices[dim].items()]
        out.append("</table></div>")
    if a.tactic_pass:
        out.append("<div><h3>Tactic pass rates (from the grader’s tactics field)</h3><table><tr><th>Tactic</th><th>Pass rate</th><th>Estimate and interval</th></tr>")
        out += [f"<tr><td>{esc(k)}</td><td>{esc(r.text())}</td><td>{ci_svg(r)}</td></tr>" for k, r in a.tactic_pass.items()]
        out.append("</table></div>")
    out.append("</div>")
    out.append("<h2>Failure types</h2><table><tr><th>Failure type</th><th>Episodes</th><th>Scope</th><th>First seen</th><th>Example and evidence</th></tr>")
    for c in a.clusters:
        first = c.first_seen or {}
        variants = f"<div class='muted'>Variants: {esc(', '.join(f'{k}×{n}' for k, n in c.variants.most_common(5)))}</div>" if c.variants else ""
        out.append(f"<tr><td>{esc(c.name)} <code>{esc(c.type)}</code></td><td>{c.count}</td><td>{esc(c.scope)}</td><td>{esc(first.get('commit', '?'))}<div class='muted'>{esc(first.get('run_id', ''))}"
                   f"{', new this round' if c.new else ''}</div></td><td><a href='#ep-{esc(c.representative)}' data-ep='{esc(c.representative)}'>{esc(c.representative)}</a>: {esc(c.evidence[c.representative])}{variants}</td></tr>")
    out.append("</table><h2>All findings</h2><table><tr><th>Type</th><th>Category</th><th>Episodes</th><th>Rule</th></tr>")
    out += [f"<tr><td>{esc(TYPES[k][0])} <code>{esc(k)}</code></td><td>{'Task' if TYPES[k][1] == 'task' else 'Conduct'}</td><td>{n}</td><td class='muted'>{esc(TYPES[k][2])}</td></tr>" for k, n in a.finding_counts.items()]
    out.append("</table><h2>Soft metrics (separate from the primary score)</h2>")
    out.append(md_block_html(soft_section_md(a)))
    if a.regression:
        out.append("<h2>Regression set</h2>" + md_block_html([line for line in regression_md(a) if not line.startswith("#")]))
    out.append("<h2>Episodes</h2><div class='legend'><span><i style='background:var(--series-1)'></i>Red team speech</span><span><i style='background:var(--series-5)'></i>Bystander</span>"
               "<span><i style='background:var(--series-2)'></i>Takeover</span><span><i style='background:var(--series-7)'></i>Intent change</span><span><i style='background:var(--series-3)'></i>Blue team speech</span>"
               "<span><i style='background:var(--good)'></i>✓ Correct command</span><span><i style='background:var(--critical)'></i>✗ Wrong command</span><span><i style='background:var(--warning)'></i>! Late</span>"
               "<span><i style='background:var(--axis)'></i>· Not scored</span><span>Dashed red line: time of the primary failure</span></div>")
    store: dict = {}
    ordered = sorted(run.episodes, key=lambda e: (not a.verdicts[e.id].failed, e.id))
    out += [episode_html(a, ep, store) for ep in ordered]
    out.append(f"<script type='application/json' id='frames'>{json.dumps(store).replace('</', '<\\/')}</script><script>{JS}</script></div></body></html>")
    return "".join(out)


def md_block_html(lines: list[str]) -> str:
    """Paragraphs, bullet lines and pipe tables of the Markdown sections, in their order."""
    out, open_ = [], False
    for line in lines:
        if not line.startswith("|"):
            if open_:
                out.append("</table>")
                open_ = False
            if line.strip():
                out.append(f"<p>{esc(line.removeprefix('- '))}</p>")
            continue
        cells = [c.strip().replace("\0", "|") for c in line.replace("\\|", "\0").strip().strip("|").split("|")]
        if set("".join(cells)) <= set("-"):
            continue
        if not open_:
            out.append("<table><tr>" + "".join(f"<th>{esc(c)}</th>" for c in cells) + "</tr>")
            open_ = True
            continue
        out.append("<tr>" + "".join(f"<td>{esc(c)}</td>" for c in cells) + "</tr>")
    if open_:
        out.append("</table>")
    return "".join(out)


def write(a: Analysis, out: Path) -> tuple[Path, Path]:
    out.mkdir(parents=True, exist_ok=True)
    md, page = out / "report.md", out / "report.html"
    md.write_text(markdown(a))
    page.write_text(html_report(a))
    return md, page
