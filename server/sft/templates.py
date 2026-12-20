"""Spoken request templates (English and Mandarin) and the command text each one maps to."""

import random

POINT_VERBS = [("click", 0.80), ("double", 0.08), ("rclick", 0.07), ("move", 0.05)]

EN_POINT = {
    "click": ["Click {t}.", "Please click {t}.", "Click on {t}.", "Can you click {t}?", "Press {t}.", "Hit {t}.", "Go ahead and click {t}.", "I want to click {t}.", "Select {t}.", "Open {t}."],
    "double": ["Double click {t}.", "Please double-click {t}.", "Double-click on {t}."],
    "rclick": ["Right click {t}.", "Please right-click {t}.", "Right-click on {t}."],
    "move": ["Move the mouse to {t}.", "Hover over {t}.", "Point at {t}."],
}
ZH_POINT = {
    "click": ["点击{t}。", "请点击{t}。", "帮我点一下{t}。", "点开{t}。", "麻烦点击一下{t}。", "单击{t}。", "选择{t}。"],
    "double": ["双击{t}。", "请双击{t}。"],
    "rclick": ["右键点击{t}。", "请右键单击{t}。"],
    "move": ["把鼠标移到{t}上。", "鼠标悬停在{t}。"],
}
ZH_LABELS = {
    "file": "文件", "edit": "编辑", "view": "视图", "help": "帮助", "save": "保存", "cancel": "取消", "ok": "确定", "close": "关闭",
    "settings": "设置", "search": "搜索", "home": "主页", "back": "返回", "forward": "前进", "refresh": "刷新", "open": "打开",
    "new": "新建", "delete": "删除", "copy": "复制", "paste": "粘贴", "cut": "剪切", "undo": "撤销", "redo": "重做", "print": "打印",
    "download": "下载", "upload": "上传", "login": "登录", "log in": "登录", "sign in": "登录", "sign up": "注册", "contact": "联系我们",
    "about": "关于", "menu": "菜单", "next": "下一步", "previous": "上一步", "submit": "提交", "share": "分享", "profile": "个人资料",
    "account": "账户", "notifications": "通知", "messages": "消息", "bookmarks": "书签", "history": "历史记录", "downloads": "下载",
    "extensions": "扩展", "tools": "工具", "window": "窗口", "format": "格式", "insert": "插入", "terminal": "终端", "run": "运行",
    "go": "前往", "apply": "应用", "yes": "是", "no": "否", "continue": "继续", "skip": "跳过", "more": "更多", "read more": "阅读更多",
    "shop": "商店", "cart": "购物车", "subscribe": "订阅", "news": "新闻", "videos": "视频", "images": "图片", "music": "音乐",
    "calendar": "日历", "mail": "邮件", "photos": "照片", "maps": "地图", "notes": "备忘录", "finder": "访达", "safari": "Safari",
}
TYPE_EN = ["hello world", "John Smith", "good morning", "test message", "new document", "weather today", "12345", "thank you", "meeting notes", "open source", "see you tomorrow"]
TYPE_ZH = ["你好世界", "今天天气", "测试消息", "谢谢", "早上好", "会议纪要", "明天见"]
KEYS = [("enter", "enter", "回车"), ("tab", "tab", "制表"), ("escape", "escape", "退出"), ("space", "space", "空格"), ("backspace", "backspace", "退格"),
        ("delete", "delete", "删除"), ("up", "up", "上箭头"), ("down", "down", "下箭头"), ("left", "left", "左箭头"), ("right", "right", "右箭头")]
HOTKEYS = [("copy", "cmd+c", "复制"), ("paste", "cmd+v", "粘贴"), ("select all", "cmd+a", "全选"), ("undo", "cmd+z", "撤销"), ("save", "cmd+s", "保存"),
           ("open a new tab", "cmd+t", "新建标签页"), ("close this tab", "cmd+w", "关闭当前标签页"), ("find", "cmd+f", "查找"), ("cut", "cmd+x", "剪切")]
SCROLLS = [("scroll down", "scroll 400", "向下滚动"), ("scroll up", "scroll -400", "向上滚动"), ("scroll down a little", "scroll 150", "稍微往下滚一点"),
           ("scroll down a lot", "scroll 1200", "往下翻很多"), ("scroll back up a little", "scroll -150", "往上翻一点")]
WAITS = [(1, "一"), (2, "两"), (3, "三"), (5, "五"), (10, "十")]
FINISH = [("That's all, thanks.", "finish"), ("We're done.", "finish"), ("That is everything.", "finish"), ("好了,就这样。", "finish"), ("已经完成了,谢谢。", "finish")]
SILENT = ["Hmm, let me think about this.", "What a nice day today.", "I wonder what time the meeting starts.", "Oh, that reminds me of something.", "I'll be right back.",
          "Where did I put my coffee?", "好的,让我想一想。", "今天天气真不错。", "嗯,我再看看。", "等一下,有人敲门。"]


def weighted(rng: random.Random, items: list[tuple[str, float]]) -> str:
    return rng.choices([i for i, _ in items], [w for _, w in items])[0]


def point_command(verb: str, x: float, y: float) -> str:
    return f"{verb} {min(1000, max(0, round(x * 1000)))},{min(1000, max(0, round(y * 1000)))}"


def click_utterance(label: str, rng: random.Random, lang: str) -> tuple[str, str]:
    verb = weighted(rng, POINT_VERBS)
    if lang == "zh":
        zh = ZH_LABELS.get(label.lower())
        target = zh if zh and rng.random() < 0.7 else (f"“{label}”" if rng.random() < 0.5 else label)
        return verb, rng.choice(ZH_POINT[verb]).format(t=target)
    return verb, rng.choice(EN_POINT[verb]).format(t=f"the {label}" if rng.random() < 0.3 else label)


def raw_utterance(instruction: str) -> str:
    return instruction[0].upper() + instruction[1:] + ("" if instruction.endswith((".", "?")) else ".")


def text_command_samples(frames: list[str], rng: random.Random, n: int, prefix: str = "cmd") -> list[dict]:
    rows = []
    for i in range(n):
        lang = "zh" if rng.random() < 0.3 else "en"
        kind = rng.choice(["type", "type", "scroll", "press", "hotkey", "wait", "finish"])
        if kind == "type":
            text = rng.choice(TYPE_ZH if lang == "zh" else TYPE_EN)
            spoken, command = (f"输入{text}。", f'type "{text}"') if lang == "zh" else (rng.choice([f"Type {text}.", f"Please type {text}.", f"Write {text}."]), f'type "{text}"')
        elif kind == "scroll":
            en, command, zh = rng.choice(SCROLLS)
            spoken = zh + "。" if lang == "zh" else rng.choice([en.capitalize() + ".", "Please " + en + "."])
        elif kind == "press":
            key, command_key, zh = rng.choice(KEYS)
            spoken = f"按{zh}键。" if lang == "zh" else rng.choice([f"Press {key}.", f"Press the {key} key.", f"Hit {key}."])
            command = f"press {command_key}"
        elif kind == "hotkey":
            en, combo, zh = rng.choice(HOTKEYS)
            spoken = zh + "。" if lang == "zh" else rng.choice([en.capitalize() + ".", f"Please {en}."])
            command = f"hotkey {combo}"
        elif kind == "wait":
            sec, zh = rng.choice(WAITS)
            spoken = f"等{zh}秒。" if lang == "zh" else f"Wait {sec} seconds."
            command = f"wait {sec * 1000}"
        else:
            spoken, command = rng.choice(FINISH)
            lang = "zh" if any("一" <= c <= "鿿" for c in spoken) else "en"
        rows.append({"id": f"{prefix}-{i}", "source": "synthetic-text", "frame": rng.choice(frames), "size": None, "lang": lang, "target": "", "box": None,
                     "utterance": spoken, "command": command, "kind": "text", "split": "train" if prefix == "cmd" else "eval"})
    return rows


def silent_samples(frames: list[str], rng: random.Random, n: int, prefix: str = "sil") -> list[dict]:
    rows = []
    for i in range(n):
        spoken = "" if i % 3 == 0 else rng.choice(SILENT)
        lang = "zh" if any("一" <= c <= "鿿" for c in spoken) else "en"
        rows.append({"id": f"{prefix}-{i}", "source": "synthetic-silent", "frame": rng.choice(frames), "size": None, "lang": lang, "target": "", "box": None,
                     "utterance": spoken, "command": "", "kind": "silent", "split": "train" if prefix == "sil" else "eval"})
    return rows
