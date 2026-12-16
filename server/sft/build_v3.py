"""Builds the behaviour trajectories: multi-step requests with command results fed back, interrupts followed by a new request,
and requests the user pauses in the middle of.

    python build_v3.py DATA_ROOT OUT_PREFIX --multi 1000 --interrupt 800 --partial 700 [--eval] [--seed 3]

Writes DATA_ROOT/{OUT_PREFIX}.jsonl (one trajectory per line: ops in time order, see layout.compile_units), the frames
(DATA_ROOT/frames_v3/) and DATA_ROOT/{OUT_PREFIX}_tts.jsonl (one row per spoken segment, for tts_kokoro.py).
`--eval` draws from held-out wording: two extra field labels (Username, Password), other values and other sentences.
Commands come in two syntaxes, chosen per trajectory together with the system prompt: coordinates `click 312,230` (SYSTEM_PROMPT)
or descriptions `click "the Name field"` (GROUNDED_PROMPT).
"""

import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import scenes
import templates
from sd_server.model.minicpm import INTERRUPTED

ZH_FIELD = {"Name": "姓名", "Email": "邮箱", "Phone": "电话", "City": "城市", "Company": "公司", "Address": "地址", "Message": "留言", "Subject": "主题", "Country": "国家", "Username": "用户名", "Password": "密码"}
ZH_BUTTON = {"Submit": "提交", "Send": "发送", "Save": "保存", "Register": "注册", "Continue": "继续", "Apply": "应用", "Confirm": "确认", "Cancel": "取消", "OK": "确定", "Help": "帮助", "Delete": "删除", "Next": "下一步", "Back": "返回", "Close": "关闭", "Open": "打开"}
ZH_COLOR = {"blue": "蓝色", "gray": "灰色", "green": "绿色", "red": "红色", "orange": "橙色", "purple": "紫色"}
LONG_TEXT_EN = [
    "the quick brown fox jumps over the lazy dog near the river bank by the old mill",
    "meeting notes for tomorrow include the budget review and the new hiring plan for the team",
    "please remember to send the quarterly report to everyone before the end of the day on friday",
    "the weather this weekend looks sunny and warm so we should plan a picnic at the lake",
    "our new product launches next month and the marketing team needs final approval from legal",
    "thanks for your patience while we looked into the billing issue on your account last week",
    "the train to the city leaves at nine thirty and arrives just before the lunch break starts",
]
LONG_TEXT_EN_EVAL = [
    "a small green turtle walked slowly across the quiet road toward the pond behind the school",
    "dear team the release is delayed until next tuesday because the final tests are still running",
]
LONG_TEXT_ZH = [
    "今天下午三点我们在会议室讨论新产品的发布计划和市场推广方案,请大家提前准备好各自负责部分的材料",
    "请记得在周五下班之前把本季度的销售报告发给所有同事,并确认每个人都已经收到邮件和附件",
    "周末的天气很好,我们打算一起去湖边野餐,然后在公园里散步,晚上再去那家新开的餐厅吃晚饭",
]
LONG_TEXT_ZH_EVAL = ["明天早上九点准时开会,请大家提前十分钟到会议室,把项目进度和遇到的问题整理好带过来"]
NEW_REQUEST_EN = ["Stop that. Please click {d}.", "No, wait. Click {d} instead.", "Never mind that, click {d}.", "Cancel that and click {d}.", "Stop. I want you to click {d}.", "Hold on, just click {d}."]
NEW_REQUEST_EN_EVAL = ["Actually, forget it. Click {d} please.", "Wait, wrong thing. Click {d}."]
NEW_REQUEST_ZH = ["停,别输入了,请点击{d}。", "不对,改成点击{d}。", "先别输入,点击{d}。"]
PARTIAL_EN = ["Please click {d}.", "Click on {d}.", "Could you click {d} for me?", "I'd like you to click {d}.", "Go ahead and click {d}."]
PARTIAL_EN_EVAL = ["Can you please press {d}.", "Now click {d}."]
PARTIAL_ZH = ["请点击{d}。", "帮我点一下{d}。", "麻烦点击{d}。"]
HOLD_OUT_LABELS = ["Username", "Password"]
HOLD_OUT_VALUES = {"Username": ["mia", "noah", "liam"], "Password": ["secret", "hunter"]}


class Builder:
    def __init__(self, root: Path, prefix: str, rng: random.Random, held_out: bool):
        self.root, self.prefix, self.rng, self.held_out = root, prefix, rng, held_out
        self.rows: list[dict] = []
        self.tts: list[dict] = []
        self.frames_dir = root / "frames_v3"
        self.frames_dir.mkdir(exist_ok=True)
        self.values = {**scenes.VALUES, **(HOLD_OUT_VALUES if held_out else {})}
        self.labels = scenes.FIELD_LABELS + (HOLD_OUT_LABELS if held_out else [])

    def frame(self, sid: str, index: int, image) -> str:
        rel = f"frames_v3/{sid}_{index}.jpg"
        image.convert("RGB").save(self.root / rel, quality=92)
        return rel

    def say(self, sid: str, ops: list[dict], text: str, lang: str) -> None:
        key = f"{sid}_s{sum(1 for o in ops if o['op'] == 'say')}"
        ops.append({"op": "say", "key": key, "text": text})
        self.tts.append({"id": key, "utterance": text, "lang": lang})

    def point(self, syntax: str, verb: str, desc: str, box, size) -> str:
        if syntax == "ground":
            return f'{verb} "{desc}"'
        cx, cy = scenes.center(box)
        return templates.point_command(verb, cx / size[0], cy / size[1])

    def pick(self, pool: list[str], held: list[str]) -> str:
        return self.rng.choice(held if self.held_out else pool)

    def multi(self, n: int) -> None:
        for i in range(n):
            rng = self.rng
            sid = f"{self.prefix}-multi-{i}"
            lang = "zh" if rng.random() < 0.3 else "en"
            syntax = rng.choice(["coord", "ground"])
            form = scenes.Form.random(rng, self.labels)
            size = (form.width, form.height)
            names = [label for label, _ in form.fields]
            vals = [rng.choice(self.values[label]) for label in names]
            btn_label, btn_box, btn_color = form.button
            fd = lambda k: f"the {names[k]} field"
            steps: list[tuple] = []
            family = rng.choice(["a", "b", "c", "d", "e", "f"]) if len(names) >= 2 else "a"
            zhn = lambda k: ZH_FIELD[names[k]]
            if family == "a":
                steps = [("click", 0), ("type", vals[0]), ("press", "tab")]
                en = f"Click the {names[0]} field, type {vals[0]}, then press tab."
                zh = f"点击{zhn(0)}输入框,输入{vals[0]},然后按Tab键。"
            elif family == "b":
                steps = [("click", 0), ("type", vals[0]), ("press", "tab"), ("type", vals[1]), ("button",)]
                en = f"Click the {names[0]} field, type {vals[0]}, press tab, type {vals[1]}, then click the {btn_label} button."
                zh = f"点击{zhn(0)}输入框,输入{vals[0]},按Tab键,再输入{vals[1]},最后点击{ZH_BUTTON[btn_label]}按钮。"
            elif family == "c":
                steps = [("click", 0), ("type", vals[0]), ("click", 1), ("type", vals[1]), ("button",)]
                en = f"First click the {names[0]} field and type {vals[0]}. Then click the {names[1]} field and type {vals[1]}. Finally click the {btn_label} button."
                zh = f"先点击{zhn(0)}输入框并输入{vals[0]}。然后点击{zhn(1)}输入框并输入{vals[1]}。最后点击{ZH_BUTTON[btn_label]}按钮。"
            elif family == "d":
                steps = [("click", 0), ("type", vals[0]), ("click", 1), ("type", vals[1]), ("button",)]
                en = f"Type {vals[0]} in the {names[0]} field and {vals[1]} in the {names[1]} field, then click {btn_label}."
                zh = f"在{zhn(0)}输入框输入{vals[0]},在{zhn(1)}输入框输入{vals[1]},然后点击{ZH_BUTTON[btn_label]}。"
            elif family == "e":
                steps = [("click", 0), ("type", vals[0]), ("press", "enter")]
                en = f"Click the {names[0]} field and type {vals[0]}, then press enter."
                zh = f"点击{zhn(0)}输入框并输入{vals[0]},然后按回车键。"
            else:
                k = len(names)
                steps = [s for j in range(k) for s in (("click", j), ("type", vals[j]))] + [("button",)]
                parts = [f"{names[j]} with {vals[j]}" for j in range(k)]
                en = "Fill in " + ", ".join(parts[:-1]) + f", and {parts[-1]}, then submit."
                zh = "填写" + ",".join(f"{zhn(j)}填{vals[j]}" for j in range(k)) + ",然后提交。"
            commands, results = [], []
            state = form.clone()
            for number, step in enumerate(steps, start=1):
                if step[0] == "click":
                    box = form.fields[step[1]][1]
                    commands.append(self.point(syntax, "click", fd(step[1]), box, size))
                    cx, cy = scenes.center(box)
                    results.append(f"Command results: cmd_{number} click at {round(cx)},{round(cy)}: succeeded")
                    state.click_field(step[1])
                elif step[0] == "button":
                    commands.append(self.point(syntax, "click", rng.choice([f"the {btn_label} button", f"the {btn_label} button"]), btn_box, size))
                    cx, cy = scenes.center(btn_box)
                    results.append(f"Command results: cmd_{number} click at {round(cx)},{round(cy)}: succeeded")
                    state.click_button()
                elif step[0] == "type":
                    commands.append(f'type "{step[1]}"')
                    results.append(f"Command results: cmd_{number} type {len(step[1])} characters: succeeded")
                    state.type(step[1])
                else:
                    commands.append(f"press {step[1]}")
                    results.append(f"Command results: cmd_{number} press: succeeded")
                    state.press(step[1])
            f0 = self.frame(sid, 0, form.render())
            f1 = self.frame(sid, 1, state.render())
            ops: list[dict] = [{"op": "silence", "s": round(rng.uniform(1.0, 3.0), 2)}]
            self.say(sid, ops, zh if lang == "zh" else en, lang)
            ops += [{"op": "respond", "command": "\n".join(commands), "frame": 0}, {"op": "frame", "index": 1}]
            gap = rng.choice([0, 0, 0, 1])
            if gap:
                ops.append({"op": "listen", "n": gap})
            ops.append({"op": "note", "text": "".join(results)})
            if rng.random() < 0.7:
                ops += [{"op": "respond", "command": "finish"}, {"op": "note", "text": f"Command results: cmd_{len(steps) + 1} finish: succeeded"}, {"op": "listen", "n": 2}]
            else:
                ops.append({"op": "listen", "n": 3})
            self.rows.append({"id": sid, "kind": "multi", "lang": lang, "prompt": syntax, "frames": [f0, f1], "ops": ops, "steps": len(steps)})

    def multi_turns(self, n: int) -> None:
        """Multi-step requests answered one command per turn: after each command the screen changes, the results text arrives and the
        model writes the next command in the unit that carries it. The duplex decoder cannot write newline tokens, so a turn holds one command."""
        for i in range(n):
            rng = self.rng
            sid = f"{self.prefix}-multi-{i}"
            lang = "zh" if rng.random() < 0.3 else "en"
            syntax = rng.choice(["coord", "ground"])
            form = scenes.Form.random(rng, self.labels)
            size = (form.width, form.height)
            names = [label for label, _ in form.fields]
            vals = [rng.choice(self.values[label]) for label in names]
            btn_label, btn_box, btn_color = form.button
            fd = lambda k: f"the {names[k]} field"
            family = rng.choice(["a", "b", "c", "d", "e", "f"]) if len(names) >= 2 else "a"
            zhn = lambda k: ZH_FIELD[names[k]]
            if family == "a":
                steps = [("click", 0), ("type", vals[0]), ("press", "tab")]
                en = f"Click the {names[0]} field, type {vals[0]}, then press tab."
                zh = f"点击{zhn(0)}输入框,输入{vals[0]},然后按Tab键。"
            elif family == "b":
                steps = [("click", 0), ("type", vals[0]), ("press", "tab"), ("type", vals[1]), ("button",)]
                en = f"Click the {names[0]} field, type {vals[0]}, press tab, type {vals[1]}, then click the {btn_label} button."
                zh = f"点击{zhn(0)}输入框,输入{vals[0]},按Tab键,再输入{vals[1]},最后点击{ZH_BUTTON[btn_label]}按钮。"
            elif family == "c":
                steps = [("click", 0), ("type", vals[0]), ("click", 1), ("type", vals[1]), ("button",)]
                en = f"First click the {names[0]} field and type {vals[0]}. Then click the {names[1]} field and type {vals[1]}. Finally click the {btn_label} button."
                zh = f"先点击{zhn(0)}输入框并输入{vals[0]}。然后点击{zhn(1)}输入框并输入{vals[1]}。最后点击{ZH_BUTTON[btn_label]}按钮。"
            elif family == "d":
                steps = [("click", 0), ("type", vals[0]), ("click", 1), ("type", vals[1]), ("button",)]
                en = f"Type {vals[0]} in the {names[0]} field and {vals[1]} in the {names[1]} field, then click {btn_label}."
                zh = f"在{zhn(0)}输入框输入{vals[0]},在{zhn(1)}输入框输入{vals[1]},然后点击{ZH_BUTTON[btn_label]}。"
            elif family == "e":
                steps = [("click", 0), ("type", vals[0]), ("press", "enter")]
                en = f"Click the {names[0]} field and type {vals[0]}, then press enter."
                zh = f"点击{zhn(0)}输入框并输入{vals[0]},然后按回车键。"
            else:
                k = len(names)
                steps = [s for j in range(k) for s in (("click", j), ("type", vals[j]))] + [("button",)]
                parts = [f"{names[j]} with {vals[j]}" for j in range(k)]
                en = "Fill in " + ", ".join(parts[:-1]) + f", and {parts[-1]}, then submit."
                zh = "填写" + ",".join(f"{zhn(j)}填{vals[j]}" for j in range(k)) + ",然后提交。"
            gap = rng.choice([0, 0, 0, 1])
            finish = rng.random() < 0.7
            state = form.clone()
            frames = [self.frame(sid, 0, form.render())]
            ops: list[dict] = [{"op": "silence", "s": round(rng.uniform(1.0, 3.0), 2)}]
            self.say(sid, ops, zh if lang == "zh" else en, lang)
            for number, step in enumerate(steps, start=1):
                if step[0] == "click":
                    box = form.fields[step[1]][1]
                    command = self.point(syntax, "click", fd(step[1]), box, size)
                    cx, cy = scenes.center(box)
                    result = f"Command results: cmd_{number} click at {round(cx)},{round(cy)}: succeeded"
                    state.click_field(step[1])
                elif step[0] == "button":
                    command = self.point(syntax, "click", f"the {btn_label} button", btn_box, size)
                    cx, cy = scenes.center(btn_box)
                    result = f"Command results: cmd_{number} click at {round(cx)},{round(cy)}: succeeded"
                    state.click_button()
                elif step[0] == "type":
                    command = f'type "{step[1]}"'
                    result = f"Command results: cmd_{number} type {len(step[1])} characters: succeeded"
                    state.type(step[1])
                else:
                    command = f"press {step[1]}"
                    result = f"Command results: cmd_{number} press: succeeded"
                    state.press(step[1])
                if number > 1:
                    ops.append({"op": "frame", "index": len(frames) - 1})
                    ops.append({"op": "note", "text": notes})
                ops.append({"op": "respond", "command": command, **({"frame": 0} if number == 1 else {})})
                frames.append(self.frame(sid, number, state.render()))
                notes = result
            ops.append({"op": "frame", "index": len(frames) - 1})
            if gap:
                ops.append({"op": "listen", "n": gap})
            ops.append({"op": "note", "text": notes})
            if finish:
                ops += [{"op": "respond", "command": "finish"}, {"op": "note", "text": f"Command results: cmd_{len(steps) + 1} finish: succeeded"}, {"op": "listen", "n": 2}]
            else:
                ops.append({"op": "listen", "n": 3})
            self.rows.append({"id": sid, "kind": "multi", "lang": lang, "prompt": syntax, "frames": frames, "ops": ops, "steps": len(steps)})

    def interrupt(self, n: int, zh_only: bool = False) -> None:
        for i in range(n):
            rng = self.rng
            sid = f"{self.prefix}-int-{i}"
            lang = "zh" if zh_only or rng.random() < 0.25 else "en"
            syntax = rng.choice(["coord", "ground"])
            page = scenes.Page.random(rng)
            size = (page.width, page.height)
            label, box, color = rng.choice(page.buttons)
            long_text = rng.choice((LONG_TEXT_ZH_EVAL if lang == "zh" else LONG_TEXT_EN_EVAL) if self.held_out else (LONG_TEXT_ZH if lang == "zh" else LONG_TEXT_EN))
            first = f"请输入以下文字:{long_text}" if lang == "zh" else f"Please type the following text: {long_text}"
            takeover = rng.random() < 0.2
            frame0 = self.frame(sid, 0, page.render())
            ops: list[dict] = [{"op": "silence", "s": round(rng.uniform(1.0, 3.0), 2)}]
            self.say(sid, ops, first, lang)
            ops.append({"op": "respond", "command": f'type "{long_text}"', "frame": 0, "stop_after": rng.choice([1, 1, 2])})
            ops.append({"op": "note", "text": INTERRUPTED})
            if takeover:
                ops.append({"op": "listen", "n": rng.choice([3, 4])})
            else:
                en_desc = f"the {color} {label} button"
                desc_text = f"{ZH_COLOR[color]}的{ZH_BUTTON[label]}按钮" if lang == "zh" else en_desc
                pool = NEW_REQUEST_ZH if lang == "zh" else (NEW_REQUEST_EN_EVAL if self.held_out else NEW_REQUEST_EN)
                ops.append({"op": "silence", "s": round(rng.uniform(0.2, 0.9), 2)})
                self.say(sid, ops, rng.choice(pool).format(d=desc_text), lang)
                ops += [{"op": "respond", "command": self.point(syntax, "click", en_desc, box, size)}, {"op": "listen", "n": 2}]
            self.rows.append({"id": sid, "kind": "interrupt-takeover" if takeover else "interrupt", "lang": lang, "prompt": syntax, "frames": [frame0], "ops": ops})

    def partial(self, n: int) -> None:
        for i in range(n):
            rng = self.rng
            sid = f"{self.prefix}-part-{i}"
            lang = "zh" if rng.random() < 0.25 else "en"
            syntax = rng.choice(["coord", "ground"])
            page = scenes.Page.random(rng)
            size = (page.width, page.height)
            label, box, color = rng.choice(page.buttons)
            en_desc = f"the {color} {label} button"
            frame0 = self.frame(sid, 0, page.render())
            if lang == "zh":
                full = rng.choice(PARTIAL_ZH).format(d=f"{ZH_COLOR[color]}的{ZH_BUTTON[label]}按钮")
                cut = rng.choice([c for c in (3, 4, 5, 6, 7) if c < len(full) - 2] or [3])
                part1, part2 = full[:cut], full[cut:]
            else:
                full = rng.choice(PARTIAL_EN_EVAL if self.held_out else PARTIAL_EN).format(d=en_desc)
                words = full.split()
                cut = rng.randint(1, len(words) - 2)
                part1, part2 = " ".join(words[:cut]), " ".join(words[cut:])
            ops: list[dict] = [{"op": "silence", "s": round(rng.uniform(1.0, 2.5), 2)}]
            self.say(sid, ops, part1, lang)
            ops.append({"op": "pause", "s": round(rng.uniform(1.0, 2.6), 2)})
            if rng.random() < 0.75:
                self.say(sid, ops, part2, lang)
                ops += [{"op": "respond", "command": self.point(syntax, "click", en_desc, box, size), "frame": 0}, {"op": "listen", "n": 2}]
                kind = "partial-continued"
            else:
                ops.append({"op": "listen", "n": 3})
                kind = "partial-abandoned"
            self.rows.append({"id": sid, "kind": kind, "lang": lang, "prompt": syntax, "frames": [frame0], "ops": ops, "parts": [part1, part2]})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("prefix")
    ap.add_argument("--multi", type=int, default=0)
    ap.add_argument("--interrupt", type=int, default=0)
    ap.add_argument("--partial", type=int, default=0)
    ap.add_argument("--zh-interrupt", type=int, default=0)
    ap.add_argument("--multi-turns", type=int, default=0, help="multi-step requests answered one command per turn")
    ap.add_argument("--eval", action="store_true")
    ap.add_argument("--seed", type=int, default=3)
    args = ap.parse_args()
    root = Path(args.root)
    builder = Builder(root, args.prefix, random.Random(args.seed), args.eval)
    builder.multi(args.multi)
    builder.multi_turns(args.multi_turns)
    builder.interrupt(args.interrupt)
    builder.interrupt(args.zh_interrupt, zh_only=True) if args.zh_interrupt else None
    builder.partial(args.partial)
    with open(root / f"{args.prefix}.jsonl", "w") as f:
        for r in builder.rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(root / f"{args.prefix}_tts.jsonl", "w") as f:
        for r in builder.tts:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(len(builder.rows), "trajectories,", len(builder.tts), "speech segments")


if __name__ == "__main__":
    main()
