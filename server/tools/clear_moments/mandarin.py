"""Where a step is really settled in a Mandarin request, by the last section of docs/design/clear-moments-mandarin.md. Marks only ever move to a later
character."""

import re
from collections.abc import Sequence
from typing import Any

from clear_moments.steps import COMMAND, COMMANDS, DATE, OPENS, TIME, computes

Span = tuple[int, int]

FULL = (
    "居中对齐 居中排版 居中显示 打开 开启 启动 关闭 删除 清空 清除 移除 取消 新建 创建 建立 添加 插入 输入 填写 搜索 查找 查看 选择 选中 点击 点开 勾选 "
    "切换 设置 调整 移动 拖动 拖拽 复制 粘贴 剪切 保存 另存 导出 导入 下载 上传 安装 卸载 运行 执行 播放 暂停 停止 回复 转发 发送 标记 归档 隐藏 重命名 命名 "
    "改名 合并 拆分 排序 筛选 过滤 预订 预定 安排 裁剪 旋转 加粗 放大 缩小 撤销 恢复 还原 锁定 解锁 登录 注册 退出 进入 访问 浏览 翻译 计算 生成 转换 压缩 解压 "
    "替换 订阅 关注 点赞 收藏 分享 提交 刷新 重启 查询 比较 整理 列出 更新 升级 启用 禁用 允许 (?<!横幅)显示(?!器) 看见 看到 归个档 存档 应用 填充 绘制 去掉 "
    "加购 限定 搜 合计 求和 修改 居中 对齐 保留 留下 连上 保护 打包 复印 缩进 新增 固定 清理 重置 同步 克隆 冻结 起个名字 取个名字 减小 增大 加大 检查 增加 "
    "断开 互换"
).split()
ONLY_VERBS = set(
    "居中对齐 居中排版 居中显示 打开 开启 关闭 启用 禁用 删除 清空 清除 移除 取消 去掉 居中 对齐 加粗 勾选 重命名 改名 还原 调整 固定 起个名字 取个名字 "
    "减小 增大 加大 放大 缩小".split()
)
NOUNS = "预览|记录|统计|汇总"
SHORT = "开关停翻删加凑改变换调设定移挪放存发转写填输画建搜查找选切拖标打贴收订算清弄传进念读看听归并记装拿排挂补扔丢塞连插做划涂圈藏顶拉"
DIGITS, HAN = "零一二三四五六七八九", "[\u4e00-\u9fff]"
NUMBER = f"{DIGITS}十百几两"
HOW = "[大小高低亮暗快慢长短宽窄粗细深浅](?:一点|点|些)?|[红橙黄绿青蓝紫黑白灰金粉棕]色?"
AFTER = (
    "掉|了|住|得|起来|过来|过去|上(?!午(?!餐|休|饭)|面(?!包|条|试|膜)|周(?!末|年)|个(?!人)|海(?!鲜|报|边)|月(?!度)|次|旬|半[年月场])"
    "|下(?!拉|载|午|面|周|个|一|月|次|旬|半[年月场])|出来|出|成|为|到|至|给|进|入|回到|回|作|好(?!吗|么|不)|开|完|在|去"
)
COUNT = f"一下子|一下|[{NUMBER}]+[个条份封张段行列件台把双盒瓶本只页次遍袋句项栏格组层位种横道]|[个条份封双](?!人)"
VERB = re.compile(
    rf"(?P<whole>{'|'.join(FULL)})(?P<rest>(?:{AFTER})?(?:{COUNT})?)|(?:{NOUNS})(?:(?:{AFTER})(?:{COUNT})?|{COUNT})"
    rf"|(?:[{SHORT}]|(?<![{NUMBER}半])点)(?:(?:{AFTER})(?:{COUNT})?|{COUNT}|{HOW})"
)
NOT_VERBS = re.compile(
    "切入|下载完成|收入|进出|允许在|显示(?=在|下载|搜索)|记得|删除线|对齐方式|打开方式|[预结]算|[鼠目指图坐商]标|笔记|库存|跟进|地点|经验分享|时间安排|启用(?=年|日)"
    "|(?<=[件历天格片店车个他有些置])应用|应用(?=[里的别不都也就])"
)
TO = tuple("成为到至给进入回作在上")
COMPLETE = re.compile(rf"(?:掉|了|走|起来|打开|关闭|删除|取消|居中|加粗|归档|隐藏)(?:{COUNT})?$")
NEEDS = re.compile(rf"(?:(?![找看])[{SHORT}](?:[成为到至给回作上])|(?:设置|调整|移动|标记|替换|转换|重命名)[成为到至])(?:{COUNT})?$")
CHANGES = re.compile("(?:改|变|换|设|设置|弄|做|搞)(?:成|为)")
PROPERTY = re.compile("(?:字体|字号|色|背景|距|格式|样式|版式|高度?|宽度?|大小|对齐|页眉|页脚|框|数字|文字)(?:都|也|全部|全|给我|统一)*$")

ITS = "(?!我|你|它|他|她)"
TAKES = re.compile(f"把|将(?!来|要|近)|(?<![发转送寄交传享留补移])给{ITS}")
NEXT = re.compile(
    f"然后|接着|随后|最后|再(?!见)|先(?!生)|并(?!列|排|行)|另外|还有|顺便|同时|以及|而且|{TAKES.pattern}|帮我|麻烦|我(?=想|要|得)"
)
NOTHING = re.compile(
    "不是|不对|说错了|是|嗯|呃|啊|哎呀|哎|呀|哦|那个|这个|就是|请问|请|你|我|能不能|能|可以|想要|想|要|给|先|直接|再|就|都|也|一下|现在|马上|赶紧|吗|吧|呗|哈|呢|啦|了"
    "|谢谢|多谢|麻烦|辛苦|行|好|成|不|对|去|来"
)
USES = re.compile("(?:嗯|呃|那个|就是|请|你|能不能|可以|想)*[在用到去进从要]")
DESCRIBES, ALL = re.compile(".{0,14}?(?<![我你他她它])的."), re.compile("[那这]些|所有|全部|[每各]")
INSIDE = re.compile(
    "(?:这|那|个|张|份|本|页|篇|部分|一|的|文件夹?|文档|演示文稿|幻灯片|表格?|工作表|标签|ppt|pdf|软件|程序|相册|频道){0,5}"
    "(?:里(?!程|约)[面头边]?|(?<![居集其当])中(?![国文心午等秋学间])|内(?![容部存衣]))"
)
KIND = re.compile(
    "(?:的|[这那]个)?(?:工作表|日历|日程|邮件|邮箱|聊天|购物车|稍后(?:购买|再买)|设置|相册|照片|图片|文档|文件夹?|表格|备注|标签|标题|音量|屏幕|桌面|商店|网页"
    "|浏览器|终端)"
)
VALUE = re.compile(
    "(?:[改变换设弄调]|设置|调整|调高|调低)[成为到至](?:百分比(?:格式|显示|形式|的?样子)?|(?:百分之)?[零一二两三四五六七八九十百千万点半]+"
    "(?:成|倍|磅|度|厘米|毫米|像素)?(?:左右)?(?![零一二两三四五六七八九十百千万点半月号分周年个位件张条列行页小]|日(?![历程])))"
)
COUNTS = re.compile("[零一二两三四五六七八九十百千万点半]{2}|[0-9一二两三四五六七八九十百千万][^吧吗呢啊嘛呗然还再并把]")
TAIL = re.compile("[的了在是和把给里个我你它这那就也都还呢吗吧啊呀一有上下为到成与及或]+$")

ACTS = re.compile(
    rf"{COMMAND}|(?:select|drag|press|hold|take|right-click|type(?!.*\bsearch))\b"
    r"|.*\b(?:cells|range|headers?|headings|fields?|to (?:start )?select\w*|context menu|menu of the right button)\b"
    "|选中|选择|选取|拖|按|输入|键入|右键|.*(?:单元格|区域)", re.I
)
EVENT, WHEN = re.compile(r".*\bfor a new event$", re.I), re.compile("日历|日程|行程|[号点天]|周[一二三四五六日]")
TYPES = re.compile(r"(?:type|enter)\b(?!.*\bsearch)|输入|键入", re.I)
SETTING = re.compile(r"choose (?:.+ (?:as|for)|the (?:color|dark|light|quantity))\b|(?:lower|raise|set) the\b", re.I)
EMPTY, INTO = re.compile(r".*\bempty cell\b", re.I), re.compile("[到进在]$")
DEEPER = re.compile(r"cell|\b(?:in|of) (?:the )?(?:settings|left sidebar of)", re.I)
SHOWS = re.compile(r"(?:go to|click(?: on)?) (?:the )?(?:tab|slide \d|sheet tab)\b|scroll|(?!right|drag).*\b(?:sheet tab|slides? panel)\b", re.I)

QUOTED = re.compile("[\"“‘'](.+?)[\"”’']")
UNQUOTED = re.compile(rf"(?:album|calendar|channel|folder|label|sheet) ({HAN}\S*)$|和({HAN}{{2,4}})的聊天")
CELL, PERCENT = re.compile(r"\bcell ([A-Z])(\d+)\b"), re.compile(r"\b(\d+) percent\b")
COLORS = {
    "black": "黑", "blue": "蓝", "brown": "[棕褐]", "gr[ae]y": "灰", "green": "绿", "orange": "橙|橘", "pink": "粉", "purple": "紫", "red": "红",
    "white": "白", "yellow": "黄",
}
SPOKEN = {"all-day box": "全天|整天", "day view": "只看|[这那]一?天|当天|[日天]视图"}
APPS = {
    r"\bmenu window\b": "窗口", r"\bend time\b": "[到至]|结束|小时|分钟", r"\bpreviews\b": "预览", r"\bpower mode\b": "电量|省电|节能", r"\btime zone\b": "时区",
    r"\bday, week and month\b": "视图|只看|(?:看|显示)[这那一整上下本][一整]?[天周月]", r"\bnew event\b": "[加建排定约记设]",
    r"\b(?:mails?|folder)\b": "邮(?!局|政|费|票)|封(?!面|装|闭|口)|信箱|来信|收件|归档",
    r"\b(?:chat|channel|message)\b|频道": "聊|频道|群|消息|私信|对话|回复", r"\b(?:calendar|event)\b": "日历|日程|行程", r"\bsheets?\b": "表|列|单元格",
    r"\b(?:photos|album)\b|相册": "照片|相片|相册|图片|张图", r"\b(?:shop|cart)\b": "商店|网店|购物|加购|稍后|以后再买",
    r"\bsettings?\b": "设置|音量|声音|提示音|屏幕|亮度|通知|勿扰|时区|小时制|定位|位置|蓝牙|电池|电量|夜览|外观|主题|模式", r"\bsearch\b": "搜|找|查",
}
PEOPLE = re.compile(f"{HAN}+发来的(?:邮件)?|和{HAN}+的聊天|频道|照片|相册")
PLACES = {
    re.compile(r"\b(?:add|move|back) to (?:\w+ )?cart\b", re.I): re.compile("购物车|购物篮|车里"),
    re.compile(r"\bsaved? for later\b", re.I): re.compile("(?:稍后|以后|下次|回头)(?:再?(?:购买|买|看|说))?|收藏夹?|待购清单|心愿单?"),
}
WAITS = re.compile(
    f"先别(?!管)|先不|别急|等等|等一下|等会|停一?下|先停|停停|继续|接着来|如果|要是|假如|若是|除非|(?<![{DIGITS}十百千])万一|的话|是否"
)


def spelled(words: list[dict[str, Any]]) -> tuple[str, list[int]]:
    """The whole text, and for each character the word that it is in."""
    return "".join(word["text"].lower() for word in words), [n for n, word in enumerate(words) for _ in word["text"].lower()]


def waits(words: list[dict[str, Any]]) -> bool:
    """Whether the user puts something on hold, stops and goes on, or makes it depend on something."""
    return bool(WAITS.search(spelled(words)[0]))


def names(text: str) -> bool:
    """Whether anything is named in a piece of the request, and not only words such as 那个 and 麻烦."""
    return len(NOTHING.sub("", text)) > 1


def leads_on(verb: str) -> bool:
    """Whether a place or a value follows the verb, as in 移到 and 改成."""
    return re.sub(rf"(?:{COUNT})$", "", verb).endswith(TO)


def values(text: str) -> list[int]:
    """Where each number or percentage ends that something is changed to. What comes after it is about something else, as in 改成三十七购物车里."""
    return [match.end() for match in VALUE.finditer(text)]


def verbs(text: str) -> list[Span]:
    """Where each verb that says what to do begins and ends. The same characters inside a name don't count, such as 统计 in 把统计表删掉."""
    found: list[Span] = []
    noun, text = False, NOT_VERBS.sub(lambda match: "-" * len(match[0]), text)
    for match in VERB.finditer(text):
        begins, takes = part(text, match.start(), found)
        bare, before = match["whole"] and not match["rest"], text[begins : match.start()]
        after = text[match.end() : min((stop.start() for pattern in (NEXT, VERB) if (stop := pattern.search(text, match.end()))), default=len(text))]
        if takes and not leads_on(match[0]):
            describes = bare or match[0][-1] in "了过着" and not names(ALL.sub("", before))
            acts = match[0] in ONLY_VERBS and names(before)
            if after[:1] == "的" or describes and DESCRIBES.match(after) or bare and NOTHING.sub("", after) and not acts:
                continue
        joined = bool(found) and found[-1][1] == match.start()
        nouned = noun and joined and names(text[part(text, found[-1][0], found[:-1])[0] : found[-1][0]])
        if nouned:
            found.pop()
        elif bare and joined:
            continue
        found.append(match.span())
        noun = bool(bare) and not nouned
    return found


def part(text: str, place: int, found: list[Span], known: Sequence[Span] = ()) -> tuple[int, bool]:
    """Where the part of the request begins that this place is in, and whether it begins with 把 or 将. A part has one verb that says what to do, and ends
    with the name or number that something is changed to or put into. `found` is where the verbs are, and `known` where the names are."""
    ends = [end for _, end in found] + values(text)
    into = {end for start, end in found if leads_on(text[start:end]) and text[start] not in "找搜查看听选翻"}
    for start, end in known:
        if start in into and text[end : end + 1] not in tuple("和跟与及或"):
            kind = KIND.match(text, end)
            ends.append(kind.end() if kind else end)
    begins = max([match.end() for match in NEXT.finditer(text, 0, place)] + [end for end in ends if end <= place], default=0)
    return begins, begins > 0 and bool(TAKES.match(text, begins - 1))


def following(text: str, place: int, found: list[Span]) -> str:
    """What comes after this place up to the next verb or a word such as 然后."""
    stops = [match.start() for match in NEXT.finditer(text, place)] + [start for start, _ in found if start >= place]
    return text[place : min(stops, default=len(text))]


def object_first(text: str, verb: Span, found: list[Span], known: Sequence[Span] = ()) -> bool:
    """Whether what the verb acts on comes before it, as in 把咖啡删掉, and not after it, as in 打开设置. A name between two verbs belongs to the first one
    unless that one has its object already."""
    begins, takes = part(text, verb[0], found, known)
    before, last = text[begins : verb[0]], next((span for span in found if span[1] == begins), None)
    if takes or not names(before) or USES.match(before):
        return takes
    after = not leads_on(text[slice(*verb)]) and names(following(text, verb[1], found))
    return not (last and after and (leads_on(text[slice(*last)]) or not object_first(text, last, found, known)))


def name_end(text: str, place: int, found: list[Span]) -> int:
    """The last character of what follows the verb that ends before this place, or of the verb itself if nothing follows."""
    stops = [start for start, _ in found] + [match.start() for match in re.finditer("在|就是|(?<![不就])是|名字|标题(?=[是叫设为])", text)]
    ends = [match.start() for match in NEXT.finditer(text, place)] + [end for end in stops if end > place and names(text[place:end])]
    after = text[place : min(ends, default=len(text))]
    while after and (tail := re.search(rf"(?:{NOTHING.pattern})$", after)):
        after = after[: tail.start()]
    return place + len(after) - 1


def phrase_end(text: str, place: int) -> int:
    """The last character of what follows a verb or a word such as 的, or the same place if it isn't one."""
    found = verbs(text)
    verb = next((span for span in found if span[1] == place + 1), None)
    follows = text[place] in "的和或跟与及" or verb and (leads_on(text[slice(*verb)]) or not object_first(text, verb, found))
    return max(place, name_end(text, place + 1, found)) if follows else place


def number(n: int) -> str:
    tens, ones = divmod(n, 10)
    return ("" if tens < 2 else DIGITS[tens]) + ("十" if tens else "") + (DIGITS[ones] if ones or not tens else "")


def details(step: str) -> list[str]:
    """Patterns for how the user would say what is in a step: names, texts, cells, times, dates, colors, percentages and what a formula computes."""
    out = [re.escape(re.sub(r"\s", "", name).lower()) for name in QUOTED.findall(step) + ["".join(found) for found in UNQUOTED.findall(step)]]
    out += [f"{column.lower()}(?:{row}|{number(int(row))})" for column, row in CELL.findall(step) if int(row) < 100]
    for hour, minute in TIME.findall(step):
        hours = {number(int(hour)), number(int(hour) % 12 or 12)} | ({"两"} if int(hour) % 12 == 2 else set())
        minutes = {0: "(?![半一二三四五])", 15: "(?:一刻|十五)", 30: "(?:半|三十)", 45: "(?:三刻|四十五)"}.get(int(minute), f"零?{number(int(minute))}")
        out.append(f"(?<![一二三四五六七八九十])(?:{'|'.join(hours)})点{minutes}")
    out += [f"(?<![一二三四五六七八九十]){number(int(day))}[号日]" for day in DATE.findall(step)]
    out += [f"百分之{number(n)}|{number(n // 10)}成|(?<![一二三四五六七八九十]){number(n)}" for n in map(int, PERCENT.findall(step)) if 0 < n < 100]
    out += [f"(?:{spoken})色?" for color, spoken in COLORS.items() if re.search(rf"\b{color}\b", step, re.I)]
    return out + [spoken for shown, spoken in SPOKEN.items() if shown in step] + computes(step, "zh")


def whole(step: str, text: str, place: int, pieces: list[int]) -> int:
    """The last character of the word, number or name that this place is in, and of the details in the step that the user says anywhere. `pieces` is where
    each piece of the text ends that the model's tokenizer cuts it into, which are mostly whole words."""
    name = re.sub(r"\s", "", step).lower()
    while place + 1 < len(text) and place + 1 not in values(text) and (text[place - 1 : place + 2] in name or COUNTS.fullmatch(text[place : place + 2])):
        place += 1
    begins, ends = max((end for end in pieces if end <= place), default=0), min((end for end in pieces if end > place), default=0)
    place = max(place, begins + len(TAIL.sub("", text[begins:ends])) - 1)
    return max([place, *(match.end() - 1 for detail in details(step) if (match := re.search(detail, text)))])


def name_said(step: str, words: list[dict[str, Any]], place: int, pieces: list[int]) -> int:
    """The word at which the user has also said the names and other details in the step."""
    text, at = spelled(words)
    return at[whole(step, text, max(n for n, word in enumerate(at) if word == place), pieces)]


def anything(words: list[dict[str, Any]], place: int, since: int) -> bool:
    """Whether the user has named anything after the word `since` and up to this one. A verb alone doesn't say what is meant, and 然后 only that more
    is coming."""
    text, start = spelled(words[: place + 1])[0], len(spelled(words[: since + 1])[0]) if since < place else 0
    if any(match.end() == len(text) for match in NEXT.finditer(text)):
        return False
    for begins, ends in reversed(verbs(text)):
        text = text[:begins] + "，" * (ends - begins) + text[ends:]
    return names(NEXT.sub("", text[start:]).replace("，", ""))


def halves(step: str) -> list[str]:
    """Every two characters of the names in a step, because the user may say only half of one. People don't count: they are in the mails and the chats."""
    found = [name[n : n + 2] for name in re.findall(f"{HAN}{{2,}}", PEOPLE.sub(" ", step)) for n in range(len(name) - 1)]
    return [half for half in found if NOTHING.sub("", half)]


def touched(words: list[dict[str, Any]], place: int, coming: list[str], before: list[str], since: int, listed: bool, pieces: list[int]) -> int | None:
    """For a step that the user doesn't mention: the first word from this one on by which they have named something that it is for, after the word `since`.
    For a step that opens an app, a menu or a window that is a word for it, or a name in the steps up to the next one that they do mention."""
    app = next((name for name in APPS if re.search(name, coming[0], re.I)), None)
    if not app or not OPENS.match(coming[0]):
        return place if anything(words, place, since) else None
    text, at = spelled(words)

    def said(spoken: str, used: bool) -> int:
        return min((at[match.end() - 1] for match in re.finditer(spoken, text) if at[match.end() - 1] > since or not used), default=len(words))

    done, first = "\n".join(before), said(APPS[app], True)
    name, step = min(((said(half, half in done or coming[0] in before), step) for step in coming for half in halves(step)), default=(len(words), ""))
    places = [(first, "")]
    if name < first:
        places.append((settled(coming, words, name, listed, pieces)[0] if name > place else place, step))
    found = min((name_said(step, words, n, pieces) for n, step in places if n < len(words)), default=None)
    return None if found is None else max(place, found)


def named(steps: list[str], text: str) -> list[Span]:
    """Where the user says a name in the steps. Steps are mostly in English, so whatever is in Mandarin there is a name."""
    found = {name for step in steps for name in (re.findall(f"{HAN}{{3,}}", step) if step[0].isascii() else QUOTED.findall(step))}
    return [match.span() for name in found for match in re.finditer(re.escape(name), text)]


def acted_on(steps: list[str], text: str, place: int) -> int:
    """The character from which the user has said both what to do and what to do it with, or the length of the text if they never do. The first of the
    steps is the one that this is about."""
    step, known = steps[0], named(steps, text)
    acts = bool(ACTS.match(step) or EVENT.match(step))
    every = [span for span in verbs(text) if not any(a < span[0] and span[1] <= b for a, b in known)]
    found = [span for span in every if not acts or TYPES.match(step) or text[span[0]] not in "找看"]

    def told(verb: Span) -> int:
        said = text[slice(*verb)]
        if EVENT.match(step) and WHEN.search(text, 0, verb[1]):
            return verb[1] - 1
        open_ended = COMMANDS.match(step) and CHANGES.match(said) and not PROPERTY.search(text, 0, verb[0])
        filled = (TYPES.match(step) or SETTING.match(step)) and said.endswith(TO) or EMPTY.match(step) and INTO.search(said)
        follows = open_ended or filled or not object_first(text, verb, found, known)
        return name_end(text, verb[1], found) if follows else verb[1] - 1

    begins, takes = part(text, place + 1, every, known)
    if on := next((span for span in found if span[0] <= place < span[1] and not any(a == span[0] for a, _ in known)), None):
        return max(place, told(on))
    said = text[begins : place + 1]
    last = next((span for span in found if span[1] == begins), None)
    goes_on = last and not (COMPLETE.search(text[slice(*last)]) and part(text, last[0], found, known)[1])
    if takes or names(said) and (acts or not USES.match(said)) and (acts and re.search("(?<![潜现存实])在", said) or not goes_on):
        verb = next((span for span in found if span[0] > place), None)
        return told(verb) if verb else len(text)
    end = next((end for start, end in found if start > place and not names(text[place + 1 : start])), place + 1)
    return end - 1 if NEEDS.search(text[place + 1 : end]) else place


def settled(steps: list[str], words: list[dict[str, Any]], place: int, listed: bool, pieces: list[int]) -> tuple[int, int]:
    """The word at which the user has said both what to do and what to do it with, and the one at which they have also said where it goes. The second
    is after the last word if they never say it. The way to a place is settled as soon as they say that something is in it, as in 下载文件夹里."""
    step, (text, at) = steps[0], spelled(words)
    place = whole(step, text, max(n for n, word in enumerate(at) if word == place), pieces)
    if not ACTS.match(step) and not DEEPER.search(step) and (inside := INSIDE.match(text, place + 1)):
        known = inside.end() - 1
    elif SHOWS.match(step) and names(text[: place + 1]):
        known = place
    else:
        known = acted_on(steps, text, place)
        if not listed and known == place < len(text) - 1:
            known = phrase_end(text, known)
    late = known
    for pattern, place_names in PLACES.items():
        if pattern.search(step) and known < len(text) and not place_names.search(text, 0, known + 1):
            late = next((match.end() - 1 for match in place_names.finditer(text, known + 1)), len(text))
    return tuple(at[n] if n < len(text) else len(words) for n in (known, late))
