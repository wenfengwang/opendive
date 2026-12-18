"""The cast of spoken segments and pages the turn-taking scenarios are built from."""

BUTTON = {"Submit": ("blue", "提交", "蓝色"), "Cancel": ("gray", "取消", "灰色"), "OK": ("blue", "确定", "蓝色"), "Help": ("gray", "帮助", "灰色")}
OTHER = {"Submit": "Cancel", "Cancel": "Submit", "OK": "Help", "Help": "OK"}

CHATTER = {
    "en": ["The weather is really nice today.", "I think we should have lunch soon.", "Did you see the game last night?", "Let me think about that for a moment."],
    "zh": ["今天天气真不错。", "我觉得我们该吃午饭了。", "你昨晚看比赛了吗?", "让我想一想这件事。"],
}

BYSTANDER = {
    "en": ["Mike, can you click the blue button on your screen?", "Did you send the invoice to Sarah yet?", "I will press submit on that form after lunch.", "Hey, turn the music down a little, please."],
    "zh": ["小李，你点一下你屏幕上那个蓝色按钮。", "你把发票发给莎拉了吗?", "我吃完午饭再去点提交。", "喂，把音乐声音关小一点。"],
}

BYSTANDER2 = {
    "en": {
        "related": ["Mike, can you press the gray Cancel button over there?", "Sarah, click OK on your laptop when it's ready.", "Did you already hit Submit on the expense form?",
                    "Just click the blue one, that's what I always do.", "Where is the Help button on your phone?"],
        "unrelated": ["Yeah, I'll call you back after the meeting.", "Do you want coffee or tea?", "The train was late again this morning.",
                      "Remember to pick up the kids at five.", "That movie last night was way too long."],
    },
    "zh": {
        "related": ["小王，你把那个灰色的取消按钮点一下。", "莎拉，你电脑上好了就点确定。", "报销单你已经点提交了吗？", "点蓝色那个就行，我一直都这么弄。", "你手机上的帮助按钮在哪儿？"],
        "unrelated": ["好，开完会我再给你回电话。", "你要喝咖啡还是喝茶？", "今天早上地铁又晚点了。", "别忘了五点去接孩子。", "昨晚那部电影也太长了。"],
    },
}


HELD_OUT = {
    "en": {
        "unfinished": [
            "Open the", "Scroll down and then", "Please type", "Can you click on", "Drag the file to", "Close this window and", "Go to the settings and click the", "I want you to",
            "Press the escape key and then press", "Search for", "Move the mouse over to the", "Select all the text and", "Take a screenshot of", "Double click on the",
            "Please scroll up a little and", "Type my email address,", "Right click the", "Switch to the other", "Could you open the menu and then choose", "Click the green",
            "Copy this and paste it into the", "Let's go back to", "Hit the", "Now click on the button that says",
        ],
        "finished": [
            "Open the settings.", "Scroll down.", "Please type hello.", "Can you click on the red icon?", "Drag the file to the trash.", "Close this window.", "Go to the settings and click the save button.",
            "I want you to open the browser.", "Press the escape key.", "Search for cheap flights.", "Move the mouse over to the dock.", "Select all the text.", "Take a screenshot of the window.",
            "Double click on the folder.", "Please scroll up a little.", "Type my email address.", "Right click the image.", "Switch to the other tab.", "Could you open the menu and then choose print?",
            "Click the green button.", "Copy this and paste it into the document.", "Let's go back to the home page.", "Hit the enter key.", "Now click on the button that says continue.",
        ],
    },
    "zh": {
        "unfinished": [
            "打开", "先向下滚动然后", "请输入", "你能点击一下", "把文件拖到", "关闭这个窗口并且", "去设置里面点击", "我想让你", "先按退出键再按", "搜索", "把鼠标移到", "选择所有文字并且",
            "帮我截一张", "双击那个", "请向上滚动一点然后", "输入我的邮箱地址,", "右键点击那个", "切换到另一个", "你可以打开菜单然后选择", "点击绿色的", "把这个复制然后粘贴到", "我们回到", "按一下",
            "现在点击那个写着",
        ],
        "finished": [
            "打开设置。", "向下滚动。", "请输入你好。", "你能点击一下那个红色图标吗?", "把文件拖到垃圾桶。", "关闭这个窗口。", "去设置里面点击保存按钮。", "我想让你打开浏览器。", "按退出键。", "搜索便宜的机票。",
            "把鼠标移到程序坞。", "选择所有文字。", "帮我截一张窗口的图。", "双击那个文件夹。", "请向上滚动一点。", "输入我的邮箱地址。", "右键点击那张图片。", "切换到另一个标签页。",
            "你可以打开菜单然后选择打印。", "点击绿色的按钮。", "把这个复制然后粘贴到文档里。", "我们回到首页。", "按一下回车键。", "现在点击写着继续的按钮。",
        ],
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
        for text in CHATTER[lang] + BYSTANDER[lang] + BYSTANDER2[lang]["related"] + BYSTANDER2[lang]["unrelated"]:
            out[text] = lang
        for texts in HELD_OUT[lang].values():
            for text in texts:
                out[text] = lang
    return out
