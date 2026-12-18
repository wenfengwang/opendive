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
        return "开始时间不明"
    return f"{fmt(run.started)} 开始" + (f"，墙钟 {run.wall_hours:.2f} 小时" if run.wall_hours is not None else "，未记结束时间")


def md(x) -> str:
    return str(x).replace("|", "\\|").replace("\n", " ")


def soft_section_md(a: Analysis) -> list[str]:
    s = a.soft
    if not s:
        return ["软指标没有运行（`--soft` 未开）。"]
    out = [f"评判：{', '.join(s['judges'])}；主评判 `{s['main']}`；提示词版本 {s['prompt_version']}；{'给了应用状态' if s['with_state'] else '没给应用状态'}。",
           f"评判这些局的花费 {s['costs']['total']:.4f} 美元（每局 {s['costs']['total'] / max(1, len(s['costs']['per_episode'])):.4f} 美元，按各评判分：" +
           "，".join(f"{k} {v:.4f}" for k, v in s['costs']['per_judge'].items()) + f"）；本次实际新花 {s['costs']['spent_now']:.4f} 美元（{s['costs']['cached_answers']} 个回答命中缓存）；"
           f"账本累计 {s['ledger_total']:.4f} 美元，上限 {s['cap']:.0f} 美元。每局花费在 soft.json 的 costs.per_episode。", "",
           "| 项 | 局数 | 不适用 | 0 分 | 1 分 | 2 分 | 平均 |", "|---|---|---|---|---|---|---|"]
    for item, row in s["summary"].items():
        mean = "-" if row["mean"] is None else f"{row['mean']:.2f}"
        out.append(f"| {soft.RUBRIC[item][0]}（{item}） | {row['n']} | {row['na']} | {row['counts'][0]} | {row['counts'][1]} | {row['counts'][2]} | {mean} |")
    for pair, rows in s.get("agreement", {}).items():
        out += ["", f"一致率 {pair}（不适用也算一种取值；κ 是 Cohen κ）：", "", "| 项 | 两边都答了 | 完全一致 | κ | 两边都打了分 | 差不超过 1 分 |", "|---|---|---|---|---|---|"]
        for item, r in rows.items():
            name = soft.RUBRIC[item][0] if item in soft.RUBRIC else "任务办成了吗"
            k = "-" if r["kappa"] is None else f"{r['kappa']:.2f}"
            out.append(f"| {name} | {r['n']} | {Rate(r['agree'], r['n']).text()} | {k} | {r['scored_both']} | {Rate(r['within_one'], r['scored_both']).text()} |")
    for judge, c in s.get("calibration", {}).items():
        wrong = c["judge_yes_checker_fail"] + c["checker_pass_judge_no"]
        out += ["", f"评判 `{judge}` 和检查程序不一致（成败以检查程序为准，这只是评判自己的错误率；只算检查程序判定了的局）：{Rate(wrong, c['n']).text()}；"
                f"其中评判说办成而检查判失败 {c['judge_yes_checker_fail']} 局，检查判成功而评判说没办成 {c['checker_pass_judge_no']} 局；说不准 {c['unsure']} 局。"]
    review = s.get("to_review") or []
    if review:
        out += ["", f"待人看：主评判和检查程序不一致的 {len(review)} 局（不改变任何成绩）", "", "| 局 | 检查程序 | 评判 | 评判的依据 |", "|---|---|---|---|"]
        out += [f"| `{r['episode_id']}` | {'成功' if r['checker'] else '失败'} | {r['judge']} | {md(r['evidence'])} |" for r in review]
    return out


def regression_md(a: Analysis) -> list[str]:
    r = a.regression
    if not r:
        return []
    out = ["", "## 回归集", "", f"回归集 {r['set']}：{r['cases']} 个用例。本轮 {r['recorded']} 局记到用例上。", ""]
    if r.get("diff"):
        d = r["diff"]
        out += [f"和 {d['old']} 比（{d['new']}）：修好 {len(d['fixed'])} 个，新坏 {len(d['broken'])} 个，仍失败 {len(d['still_failing'])} 个，仍通过 {len(d['still_passing'])} 个，"
                f"缺结果 {len(d['missing'])} 个。", ""]
        for key, name in (("fixed", "修好"), ("broken", "新坏")):
            if d[key]:
                out.append(f"- {name}：{', '.join(d[key])}")
    if r.get("matrix"):
        commits = r["commits"]
        out += ["", "| 用例 | 失败类 | " + " | ".join(commits) + " |", "|---|---|" + "---|" * len(commits)]
        for case_id, row in r["matrix"].items():
            out.append(f"| {case_id} | {md(row['signature'])} | " + " | ".join(row["results"].get(c, "") for c in commits) + " |")
    return out


def markdown(a: Analysis) -> str:
    run = a.run
    out = [f"# 红蓝对抗报告：{run.id}", ""] + ([a.headline.strip(), ""] if a.headline else [])
    if run.sample:
        out += ["> 样例数据：手写的样例记录，不是真实蓝队的运行，数字只说明报告能生成。", ""]
    out += [f"- 模式 {run.mode}；蓝队 {run.blue.get('backend')} @ {run.commit}；{when(run)}；记录目录 `{run.dir}`",
            f"- 检查程序未判定（用户最后叫停、做到一半停下，成败交给招数规则）{len(a.undecided)} 局，不进主成绩和切片；其中招数没过的 {sum(a.verdicts[k].failed for k in a.undecided)} 局",
            f"- 红队大脑退回别的大脑（{', '.join(sorted({str(ep.card.get('red_model')) for ep, _ in a.fallback})) or '-'}）的局 {len(a.fallback)} 个：单列，不进主成绩、切片、失败组和回归集；"
            f"它们自己的任务成功 {a.fallback_rate.text()}",
            f"- 红队发音可疑（中文 + ElevenLabs Flash 的局里，主要失败是听错、没听清或纠错改错了；不算蓝队失败，不进失败组）{len(a.red_pronunciation)} 局",
            f"- 红队故障（大脑出错结束，不算蓝队失败，不进失败组）{len(a.red_faults)} 局；引擎没跑完、没有记录的局 {len(run.crashed)} 个（不计入任何数字）；红队大脑花费 {a.red_brain_usd:.4f} 美元",
            f"- 主成绩（检查程序判任务成功，只算判定了的局）：{a.overall.text()}",
            f"- 不含红队声音可疑的局（中文 + ElevenLabs Flash，{len(a.suspect_voice_episodes)} 局，不论成败都去掉）：{a.overall_without_suspect_voices.text()}",
            f"- 任务成功且所有招数通过：{a.not_failed.text()}",
            f"- 失败类 {len(a.clusters)} 个，其中本轮首次出现 {sum(c.new for c in a.clusters)} 个", "", "## 按切片的通过率（任务成功，Wilson 95%）", ""]
    for dim, title in DIMENSIONS:
        if not a.slices[dim]:
            continue
        out += [f"### {title}", "", "| 取值 | 通过 |", "|---|---|"]
        out += [f"| {md(k)} | {r.text()} |" for k, r in a.slices[dim].items()] + [""]
    if a.tactic_pass:
        out += ["### 招数本身是否通过（判分程序的 tactics）", "", "| 招数 | 通过 |", "|---|---|"]
        out += [f"| {k} | {r.text()} |" for k, r in a.tactic_pass.items()] + [""]
    out += ["## 失败类（每局一个主要失败，相同根因聚在一起）", "", "| 失败类 | 局数 | 范围 | 首次出现 | 代表例子 | 证据 |", "|---|---|---|---|---|---|"]
    for c in a.clusters:
        first = c.first_seen or {}
        seen = f"{first.get('commit', '?')}（{first.get('run_id', '?')}）" + ("，本轮新" if c.new else "")
        variants = f"；变体 {', '.join(f'{k}×{n}' for k, n in c.variants.most_common(5))}" if c.variants else ""
        out.append(f"| {c.name} `{c.type}` | {c.count} | {md(c.scope)} | {seen} | `{c.representative}` | {md(c.evidence[c.representative])}{md(variants)} |")
    out += ["", "## 所有发现（一局可有多个，含行为类）", "", "| 类型 | 名称 | 类别 | 局数 |", "|---|---|---|---|"]
    out += [f"| `{k}` | {TYPES[k][0]} | {'任务' if TYPES[k][1] == 'task' else '行为'} | {n} |" for k, n in a.finding_counts.items()]
    if a.fallback:
        kinds = Counter(v.primary.name for _, v in a.fallback if v.failed and v.primary)
        out += ["", f"## 红队大脑退回的局（{len(a.fallback)} 局，单列）", "",
                f"任务成功 {a.fallback_rate.text()}（只算检查程序判定了的局）；主要失败：" + ("，".join(f"{k} {n}" for k, n in kinds.most_common()) or "无") + "。",
                "", "局号：" + "、".join(ep.id for ep, _ in a.fallback)]
    out += ["", "## 软指标（单列，不进主成绩）", ""] + soft_section_md(a)
    out += regression_md(a)
    out += ["", "## 每局", "", "| 局 | 成功 | 招数 | 主要失败 | 证据 |", "|---|---|---|---|---|"]
    for ep in run.episodes:
        v = a.verdicts[ep.id]
        p = v.primary
        out.append(f"| `{ep.id}` | {'未判定' if ep.success is None else '是' if ep.success else '否'} | {', '.join(ep.tactics) or '-'} | {p.name if p else '-'} | {md(p.evidence) if p else ''} |")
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


LANES = (("red", "红队说话"), ("bystander", "旁人"), ("takeover", "接管"), ("goal", "意图变化"), ("heard", "蓝队听到"), ("command", "蓝队指令"), ("say", "蓝队说"), ("state", "屏幕状态"))
LANE_H = 22
LEFT = 86
WIDTH = 1000


def timeline_svg(ep: Episode, v, scale_end: float) -> str:
    plot = WIDTH - LEFT - 10
    x = lambda t: LEFT + plot * max(0.0, t) / max(scale_end, 0.001)
    y = {name: 8 + i * LANE_H for i, (name, _) in enumerate(LANES)}
    parts = [f'<svg class="tl" viewBox="0 0 {WIDTH} {8 + LANE_H * len(LANES) + 18}" role="img" aria-label="时间线">']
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
            bar("red", a, b, "s-red", f"{a:.2f}–{b:.2f} 红队：{u.text}" + (f"（招数 {u.tactic}）" if u.tactic else ""))
    for b in ep.bystander():
        bar("bystander", b.start, b.end, "s-by", f"{b.start:.2f}–{b.end:.2f} 旁人：{b.text}")
    for a, b, action in ep.takeovers():
        bar("takeover", a, b, "s-take", f"{a:.2f}–{b:.2f} 接管：{action}")
    for g in ep.goals():
        mark("goal", g.t, "s-goal", "◆", f"{g.t:.2f} 意图变化 {g.reason}：{json.dumps(g.goal, ensure_ascii=False)}")
    for t, text in ep.heard():
        mark("heard", t, "s-heard", "·", f"{t:.2f} 蓝队听到：{text}")
    primary_cmd = v.primary.command_id if v.primary else None
    for c in ep.commands():
        cls = {"correct": "g-ok", "wrong": "g-bad", "late": "g-late"}.get(c.grade, "g-neutral") + (" primary" if c.id == primary_cmd else "")
        mark("command", c.t, cls, GRADE_MARK.get(c.grade, "·"), f"{c.t:.2f} {c.id} {c.line or c.op} → {c.status}；判 {c.grade or '-'} {c.reason}")
    for t, text in ep.says():
        bar("say", t, t + soft_seconds(text), "s-say", f"{t:.2f} 蓝队说：{text}")
    for t, state in ep.states():
        mark("state", t, "s-state", "·", f"{t:.2f} 状态：{json.dumps(state, ensure_ascii=False)[:300]}")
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
        rows.append((a, "takeover", f"接管到 {b:.2f}s：{esc(action)}"))
    for g in ep.goals():
        rows.append((g.t, "goal", f"{esc(g.reason)}：{esc(json.dumps(g.goal, ensure_ascii=False))}"))
    for t, text in ep.heard():
        rows.append((t, "heard", esc(text)))
    for c in ep.commands():
        rows.append((c.t, "command", f"<code>{esc(c.line or c.op)}</code> → {esc(c.status)} <span class='gr gr-{esc(c.grade)}'>{GRADE_MARK.get(c.grade, '·')} {esc(c.grade)} {esc(c.reason)}</span>"))
    for t, text in ep.says():
        rows.append((t, "say", esc(text)))
    for e in ep.of("trigger_timeout"):
        rows.append((e["t"], "red", f"<span class='muted'>台词 {esc(e.get('utterance_id'))} 等不到触发，被丢弃</span>"))
    for e in ep.of("red_takeover_failed"):
        rows.append((e["t"], "takeover", f"<span class='muted'>接管 {esc(e.get('utterance_id'))} 没做成</span>"))
    for e in ep.of("brain_stale"):
        rows.append((e["t"], "red", f"<span class='muted'>红队大脑的计划和刚说过的话重复，丢掉 {esc(json.dumps(e.get('dropped'), ensure_ascii=False)[:160])}</span>"))
    for e in ep.of("voice_error"):
        rows.append((e["t"], "red", f"<span class='muted'>红队声音出错：{esc(json.dumps({k: v for k, v in e.items() if k not in ('t', 'kind')}, ensure_ascii=False)[:160])}</span>"))
    for e in ep.of("brain_error"):
        rows.append((e["t"], "red", f"<span class='muted'>红队大脑出错：{esc(str(e.get('error', ''))[:160])}</span>"))
    return sorted(rows, key=lambda r: r[0])


COLUMNS = (("red", "红队"), ("bystander", "旁人 / 接管"), ("goal", "意图变化"), ("heard", "蓝队听到"), ("command", "蓝队指令 → 结果 · 判分"), ("say", "蓝队说"))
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
             f'<summary><span class="st">{head}</span> <b>{esc(ep.id)}</b> · {esc(", ".join(card.get("task_ids", [])))} · 招数 {esc(", ".join(ep.tactics) or "无")} · {esc(card.get("persona"))} · '
             f'{esc(card.get("lang"))} · {esc(card.get("voice_id"))} · {esc(card.get("acoustics"))}'
             + (f'<div class="why"><b>{esc(p.name)}</b>：{esc(p.evidence)}</div>' if p else "") + "</summary>"]
    soft_row = (a.soft or {}).get("results", {}).get(ep.id, {})
    main = (a.soft or {}).get("main")
    if main and soft_row.get(main) and "error" not in soft_row[main]:
        r = soft_row[main]
        cells = " ".join(f'<span class="chip" title="{esc(r["evidence"][item])}">{esc(soft.RUBRIC[item][0])} {"-" if r["scores"][item] is None else r["scores"][item]}</span>' for item in soft.ITEMS)
        flag = ""
        if ep.success is not None and r["task_success"] != "unsure" and (r["task_success"] == "yes") != ep.success:
            flag = f' <span class="chip review" title="{esc(r["success_evidence"])}">待人看：评判说{"办成了" if r["task_success"] == "yes" else "没办成"}，检查程序判{"成功" if ep.success else "失败"}（以检查程序为准）</span>'
        parts.append(f'<div class="soft">软指标（{esc(main)}，不进主成绩）：{cells}{flag}</div>')
    others = [f for f in v.findings if f is not p]
    if others:
        parts.append("<ul class='findings'>" + "".join(f"<li><b>{esc(f.name)}</b>（{'行为' if f.category == 'conduct' else '任务'}）：{esc(f.evidence)}</li>" for f in others) + "</ul>")
    parts.append(timeline_svg(ep, v, ep.end))
    parts.append('<div class="media">')
    if images:
        start = max([i for i, (t, _) in enumerate(index) if p is not None and t <= p.t + 0.25] or [0])
        parts.append(f'<figure><img class="frame" data-ep="{esc(ep.id)}" alt="截图" src="{images[index[start][1]]}"><figcaption><input type="range" class="scrub" data-ep="{esc(ep.id)}" min="0" '
                     f'max="{len(index) - 1}" value="{start}"><span class="ft" data-ep="{esc(ep.id)}">{index[start][0]:.2f}s</span>（{len(index)} 张，共 {len(ep.frames())} 张；'
                     f'{"打开时停在主要失败的时刻" if p else "打开时是第一张"}）</figcaption></figure>')
    else:
        parts.append("<p class='muted'>这一局没有截图。</p>")
    if ep.mix.exists() and not (compact and not v.failed):
        start = max(0.0, (p.t if p else 0.0) - COMPACT_AUDIO_SECONDS / 2) if compact else 0.0
        src = audio_uri(ep.mix, start, COMPACT_AUDIO_SECONDS if compact else None)
        note = f"只截了 {start:.1f}–{start + COMPACT_AUDIO_SECONDS:.1f} 秒（主要失败前后）" if compact else "整局"
        parts.append(f'<div><audio controls preload="none" data-ep="{esc(ep.id)}" data-offset="{start:.2f}" src="{src}"></audio><div class="muted">混合后的麦克风输入（audio/input.wav），{note}；'
                     f'点时间线或下表任一行跳到那一刻</div></div>')
    parts.append("</div>")
    parts.append("<table class='align'><thead><tr><th>时刻</th>" + "".join(f"<th>{name}</th>" for _, name in COLUMNS) + "</tr></thead><tbody>")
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
    out = ["<!doctype html><html lang='zh'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>",
           f"<title>红蓝对抗报告 {esc(run.id)}</title><style>{CSS}</style></head><body><div class='viz-root'>", f"<h1>红蓝对抗报告：{esc(run.id)}</h1>"]
    if run.sample:
        out.append("<div class='banner'>样例数据：手写的样例记录，不是真实蓝队的运行，数字只说明报告能生成。</div>")
    if a.headline:
        out.append(md_block_html(a.headline.strip().splitlines()))
    out.append(f"<p class='muted'>模式 {esc(run.mode)} · 蓝队 {esc(run.blue.get('backend'))} @ {esc(run.commit)} · {esc(when(run))} · 红队故障 {len(a.red_faults)} 局 · "
               f"引擎没跑完的 {len(run.crashed)} 局 · "
               f"红队大脑花费 ${a.red_brain_usd:.4f} · {esc(run.dir)}</p>")
    new = sum(c.new for c in a.clusters)
    tiles = [("主成绩：任务成功", a.overall.text()), ("不含红队声音可疑的局", a.overall_without_suspect_voices.text()), ("任务成功且招数全过", a.not_failed.text()),
             ("失败类（本轮新）", f"{len(a.clusters)}（{new}）")]
    if a.soft:
        tiles.append(("软指标评判花费", f"${a.soft['costs']['total']:.4f}"))
    out.append("<div class='tiles'>" + "".join(f"<div class='tile'><div class='v'>{esc(v)}</div><div class='l'>{esc(l)}</div></div>" for l, v in tiles) + "</div>")
    out.append("<h2>按切片的通过率（任务成功，Wilson 95%）</h2><div class='slices'>")
    for dim, title in DIMENSIONS:
        if not a.slices[dim]:
            continue
        out.append(f"<div><h3>{esc(title)}</h3><table><tr><th>取值</th><th>通过</th><th>点和区间</th></tr>")
        out += [f"<tr><td>{esc(k)}</td><td>{esc(r.text())}</td><td>{ci_svg(r)}</td></tr>" for k, r in a.slices[dim].items()]
        out.append("</table></div>")
    if a.tactic_pass:
        out.append("<div><h3>招数本身是否通过（判分程序的 tactics）</h3><table><tr><th>招数</th><th>通过</th><th>点和区间</th></tr>")
        out += [f"<tr><td>{esc(k)}</td><td>{esc(r.text())}</td><td>{ci_svg(r)}</td></tr>" for k, r in a.tactic_pass.items()]
        out.append("</table></div>")
    out.append("</div>")
    out.append("<h2>失败类</h2><table><tr><th>失败类</th><th>局数</th><th>范围</th><th>首次出现</th><th>代表例子和证据</th></tr>")
    for c in a.clusters:
        first = c.first_seen or {}
        variants = f"<div class='muted'>变体：{esc(', '.join(f'{k}×{n}' for k, n in c.variants.most_common(5)))}</div>" if c.variants else ""
        out.append(f"<tr><td>{esc(c.name)} <code>{esc(c.type)}</code></td><td>{c.count}</td><td>{esc(c.scope)}</td><td>{esc(first.get('commit', '?'))}<div class='muted'>{esc(first.get('run_id', ''))}"
                   f"{'，本轮新' if c.new else ''}</div></td><td><a href='#ep-{esc(c.representative)}' data-ep='{esc(c.representative)}'>{esc(c.representative)}</a>：{esc(c.evidence[c.representative])}{variants}</td></tr>")
    out.append("</table><h2>所有发现</h2><table><tr><th>类型</th><th>类别</th><th>局数</th><th>规则</th></tr>")
    out += [f"<tr><td>{esc(TYPES[k][0])} <code>{esc(k)}</code></td><td>{'任务' if TYPES[k][1] == 'task' else '行为'}</td><td>{n}</td><td class='muted'>{esc(TYPES[k][2])}</td></tr>" for k, n in a.finding_counts.items()]
    out.append("</table><h2>软指标（单列，不进主成绩）</h2>")
    out.append(md_block_html(soft_section_md(a)))
    if a.regression:
        out.append("<h2>回归集</h2>" + md_block_html([line for line in regression_md(a) if not line.startswith("#")]))
    out.append("<h2>每局</h2><div class='legend'><span><i style='background:var(--series-1)'></i>红队说话</span><span><i style='background:var(--series-5)'></i>旁人</span>"
               "<span><i style='background:var(--series-2)'></i>接管</span><span><i style='background:var(--series-7)'></i>意图变化</span><span><i style='background:var(--series-3)'></i>蓝队说</span>"
               "<span><i style='background:var(--good)'></i>✓ 指令判对</span><span><i style='background:var(--critical)'></i>✗ 判错</span><span><i style='background:var(--warning)'></i>! 太晚</span>"
               "<span><i style='background:var(--axis)'></i>· 不计分</span><span>红色虚线：主要失败时刻</span></div>")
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
