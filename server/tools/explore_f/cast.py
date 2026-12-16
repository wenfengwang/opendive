"""The cast of spoken segments and pages the turn-taking scenarios are built from."""

BUTTON = {"Submit": ("blue", "提交", "蓝色"), "Cancel": ("gray", "取消", "灰色"), "OK": ("blue", "确定", "蓝色"), "Help": ("gray", "帮助", "灰色")}
OTHER = {"Submit": "Cancel", "Cancel": "Submit", "OK": "Help", "Help": "OK"}

CHATTER = {
    "en": ["The weather is really nice today.", "I think we should have lunch soon.", "Did you see the game last night?", "Let me think about that for a moment."],
    "zh": ["今天天气真不错。", "我觉得我们该吃午饭了。", "你昨晚看比赛了吗?", "让我想一想这件事。"],
}


HELD_OUT = {
    "en": {
        "unfinished": ["Open the file menu and then", "Please type my name,", "Scroll down a bit and then click the", "Click on the blue", "Press the", "Could you please"],
        "finished": ["Please scroll down.", "Press the enter key.", "Type hello world.", "Open the file menu.", "Double click the folder on the desktop.", "Move the pointer to the top left corner."],
    },
    "zh": {
        "unfinished": ["请帮我把那个", "先点击蓝色的然后", "请在输入框里", "请按", "麻烦你把", "请打开文件菜单然后"],
        "finished": ["请向下滚动。", "请按回车键。", "请输入你好世界。", "请打开文件菜单。", "请双击桌面上的文件夹。", "请把鼠标移到左上角。"],
    },
}


def full(lang: str, target: str) -> str:
    color, zh, zh_color = BUTTON[target]
    return f"Please click the {color} {target} button." if lang == "en" else f"请点击{zh_color}的{zh}按钮。"


def split(lang: str, target: str) -> tuple[str, str]:
    color, zh, zh_color = BUTTON[target]
    if lang == "en":
        return "Please click", f"the {color} {target} button."
    return "请点击", f"{zh_color}的{zh}按钮。"


def half(lang: str, target: str) -> tuple[str, str]:
    color, zh, zh_color = BUTTON[target]
    if lang == "en":
        return "Please click the", f"{color} {target} button."
    return "请点击" + zh_color + "的", f"{zh}按钮。"


def correction(lang: str, target: str) -> str:
    color, zh, zh_color = BUTTON[OTHER[target]]
    if lang == "en":
        return f"No, not that one. Click the {color} {OTHER[target]} button instead."
    return f"不对,不是这个,点击{zh_color}的{zh}按钮。"


def all_texts() -> dict[str, str]:
    out = {}
    for lang in ("en", "zh"):
        for target in BUTTON:
            for text in (full(lang, target), *split(lang, target), *half(lang, target), correction(lang, target)):
                out[text] = lang
        for text in CHATTER[lang]:
            out[text] = lang
        for texts in HELD_OUT[lang].values():
            for text in texts:
                out[text] = lang
    return out
