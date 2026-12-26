"""Where a step is really settled in a Mandarin request, by the last section of docs/design/clear-moments-mandarin.md. Marks only ever move to a later
character."""

import re
from typing import Any

FULL = (
    "打开 开启 启动 关闭 删除 清空 清除 移除 取消 新建 创建 建立 添加 插入 输入 填写 搜索 查找 查看 选择 选中 点击 点开 勾选 切换 设置 调整 移动 拖动 拖拽 复制 粘贴 剪切 保存 另存 "
    "导出 导入 下载 上传 安装 卸载 运行 执行 播放 暂停 停止 回复 转发 发送 标记 归档 隐藏 重命名 命名 改名 合并 拆分 排序 筛选 过滤 预订 预定 安排 裁剪 旋转 加粗 放大 缩小 "
    "撤销 恢复 还原 锁定 解锁 登录 注册 退出 进入 访问 浏览 翻译 计算 生成 转换 压缩 解压 替换 订阅 关注 点赞 收藏 分享 提交 刷新 重启 查询 比较 整理 列出 更新 升级 "
    "启用 禁用 允许 (?<!横幅)显示(?!器) 看见 看到 收起来 藏起来 归个档 存档 应用 填充 绘制 去掉 加购 限定 搜 合计 求和 修改 居中 保留 留下 连上"
).split()
NOUNS = "预览|记录|统计|汇总"
SHORT = "开关删加改变换调设定移挪放存发转写填画建搜查找选切拖标打贴收订算清弄传进念读看听归并记装拿排挂补扔丢塞连"
HOW = "[大小高低亮暗快慢长短宽窄粗细深浅](?:一点|点|些)?"
AFTER = "掉|了|上(?!午(?!餐|休|饭)|面(?!包|条|试|膜)|周(?!末|年)|个(?!人)|海(?!鲜|报|边)|月(?!度)|次|旬|半[年月场])|下(?!拉|载|午|面|周|个|一|月|次|旬|半[年月场])|出来|出|成|为|到|至|给|进|入|回到|回|作|好(?!吗|么|不)|开|完|在|去"
COUNT = "一下子|一下|[零一二两三四五六七八九十百几]+[个条份封张段行列件台把双盒瓶本只页次遍袋]|[个条份封](?!人)"
VERB = re.compile(rf"(?P<whole>{'|'.join(FULL)})(?P<rest>(?:{AFTER})?(?:{COUNT})?)|(?:{NOUNS})(?:(?:{AFTER})(?:{COUNT})?|{COUNT})|(?:[{SHORT}]|(?<![零一二两三四五六七八九十几半])点)(?:(?:{AFTER})(?:{COUNT})?|{COUNT}|{HOW})")
TO = ("成", "为", "到", "至", "给", "进", "入", "回", "作", "在", "上")
NEEDS = re.compile(rf"[{SHORT}](?:成|为|到|至|给|回|作|上)(?:{COUNT})?$|(?:设置|调整|移动|标记|替换|转换|重命名)(?:成|为|到|至)(?:{COUNT})?$")
OF = re.compile(r".{0,14}?(?<![我你他她它])的.")
DONE = re.compile("[吧啊呀哈呗啦嘛哦哎]|可以|行吗|好吗|谢")
TAKES = re.compile(r"把|将(?!来|要|近)|(?<![发转送寄交传享留补移])给(?!我|你|它|他|她)")
NEXT = re.compile(r"然后|接着|随后|最后|再(?!见)|先(?!生)|并(?!列|排|行)|另外|还有|顺便|同时|以及|而且|把|将(?!来|要|近)|(?<![发转送寄交传享留补移])给(?!我|你|它|他|她)|帮我|麻烦|我(?=想|要|得)")
USES = re.compile(r"(?:嗯|呃|那个|就是|请|你|能不能|可以|想)*[在用到去进从要]")
NOTHING = re.compile(
    r"嗯|呃|啊|哎呀|哎|呀|哦|那个|这个|就是|请问|请|你|我|能不能|能|可以|想要|想|要|给|先|直接|再|就|都|也|一下|现在|马上|赶紧|吗|吧|呗|哈|呢|啦|了|谢谢|多谢|麻烦|辛苦|行|好|成|不|对|去|来"
)
TYPES = re.compile("type|enter|输入|键入", re.I)
QUOTED = re.compile(r"[\"“‘'](.+?)[\"”’']")
NUMBER = re.compile("[零一二两三四五六七八九十百千万点半]{2}")
COMPOUNDS = re.compile("日历|日程|邮件|邮箱|聊天|购物车|稍后(?:购买|再买)|设置|相册|照片|图片|文档|文件夹?|表格|备注|标签|标题|音量|屏幕|桌面|商店|网页|浏览器|终端")
DIGITS, CLOCK, DATE = "零一二三四五六七八九", re.compile(r"\b(\d{1,2}):(\d\d)\b"), re.compile(r"\b\d{4}-\d\d-(\d\d)\b")
WAITS = re.compile(r"先别(?!管)|先不|别急|等等|等一下|等会|停一?下|先停|停停|继续|接着来|如果|要是|假如|若是|除非|(?<![零一二三四五六七八九十百千])万一|的话|是否")
PLACES = {
    re.compile(r"\b(?:add|move|back) to (?:\w+ )?cart\b", re.I): re.compile("购物车|购物篮|车里"),
    re.compile(r"\bsaved? for later\b", re.I): re.compile("(?:稍后|以后|下次|回头)(?:再?(?:购买|买|看|说))?|收藏夹?|待购清单|心愿单?"),
}


def waits(words: list[dict[str, Any]]) -> bool:
    """Whether the user puts something on hold, stops and goes on, or makes it depend on something."""
    return bool(WAITS.search("".join(word["text"] for word in words)))


def verbs(text: str) -> list[tuple[int, int]]:
    """Where each verb that says what to do begins and ends. The same characters inside a name don't count, such as 统计 in 把统计表删掉."""
    found: list[tuple[int, int]] = []
    noun = False
    for match in VERB.finditer(text):
        begins, takes = part(text, match.start(), found)
        bare = match["whole"] and not match["rest"]
        stops = [stop.start() for pattern in (NEXT, VERB) if (stop := pattern.search(text, match.end()))]
        after = text[match.end() : min(stops, default=len(text))]
        inside = takes and not leads_on(match[0]) and not DONE.match(text, match.end()) and not re.search(rf"(?:{COUNT})$", match[0]) and text[match.start() - 1] != "只"
        if inside and (OF.match(after) or bare and names(after)):
            continue
        nouned = bool(found) and found[-1][1] == match.start() and noun and names(text[part(text, found[-1][0], found[:-1])[0] : found[-1][0]])
        if nouned:
            found.pop()
        elif bare and found and found[-1][1] == match.start():
            continue
        found.append(match.span())
        noun = bool(bare) and not nouned
    return found


def part(text: str, place: int, found: list[tuple[int, int]]) -> tuple[int, bool]:
    """Where the part of the request begins that this place is in, and whether it begins with 把 or 将. A part has one verb that says what to do."""
    begins = max([match.end() for match in NEXT.finditer(text, 0, place)] + [end for _, end in found if end <= place], default=0)
    return begins, begins > 0 and bool(TAKES.match(text, begins - 1))


def leads_on(verb: str) -> bool:
    """Whether a place or a value follows the verb, as in 移到 and 改成."""
    return re.sub(rf"(?:{COUNT})$", "", verb).endswith(TO)


def object_first(text: str, verb: tuple[int, int], found: list[tuple[int, int]]) -> bool:
    """Whether what the verb acts on comes before it, as in 把咖啡删掉, and not after it, as in 打开设置. A name between two verbs belongs to the first one
    unless that one has its object already."""
    begins, takes = part(text, verb[0], found)
    last = next((span for span in found if span[1] == begins), None)
    owned = last and not leads_on(text[slice(*verb)]) and names(following(text, verb[1], found)) and (leads_on(text[slice(*last)]) or not object_first(text, last, found))
    return takes or names(text[begins : verb[0]]) and not owned


def following(text: str, place: int, found: list[tuple[int, int]]) -> str:
    stops = [match.start() for match in NEXT.finditer(text, place)] + [start for start, _ in found if start >= place]
    return text[place : min(stops, default=len(text))]


def names(text: str) -> bool:
    return len(NOTHING.sub("", text)) > 1


def name_end(text: str, place: int, found: list[tuple[int, int]]) -> int:
    """The last character of what follows the verb that ends before this place, or of the verb itself if nothing follows."""
    names_end = [start for start, _ in found] + [match.start() for match in re.finditer("在", text)]
    ends = [match.start() for match in NEXT.finditer(text, place)] + [end for end in names_end if end > place and names(text[place:end])]
    after = text[place : min(ends, default=len(text))]
    while after and (tail := re.search(rf"(?:{NOTHING.pattern})$", after)):
        after = after[: tail.start()]
    return place + len(after) - 1


def phrase_end(text: str, place: int) -> int:
    """The last character of what follows a verb or a word such as 的, or the same place if it isn't one."""
    found = verbs(text)
    follows = text[place] in "的和或跟与及" or any(end == place + 1 for _, end in found)
    return max(place, name_end(text, place + 1, found)) if follows else place


def details(step: str) -> list[str]:
    """Patterns for how the user would say what is in a step: its names and texts in quotation marks, its times and its dates."""
    out = [re.escape(re.sub(r"\s", "", quoted).lower()) for quoted in QUOTED.findall(step)]
    for hour, minute in CLOCK.findall(step):
        hours = {number(int(hour)), number(int(hour) % 12 or 12)} | ({"两"} if int(hour) % 12 == 2 else set())
        minutes = {0: "(?![半一二三四五])", 15: "(?:一刻|十五)", 30: "(?:半|三十)", 45: "(?:三刻|四十五)"}.get(int(minute), f"零?{number(int(minute))}")
        out.append(f"(?<![一二三四五六七八九十])(?:{'|'.join(hours)})点{minutes}")
    return out + [f"(?<![一二三四五六七八九十]){number(int(day))}[号日]" for day in DATE.findall(step)]


def number(n: int) -> str:
    tens, ones = divmod(n, 10)
    return ("" if tens < 2 else DIGITS[tens]) + ("十" if tens else "") + (DIGITS[ones] if ones or not tens else "")


def whole(step: str, text: str, place: int) -> int:
    """The last character of the word, number or name that this place is in, and of the names, texts, times and dates in the step."""
    name = re.sub(r"\s", "", step).lower()
    while place + 1 < len(text) and (text[place - 1 : place + 2] in name or NUMBER.fullmatch(text[place : place + 2])):
        place += 1
    place = next((match.end() - 1 for match in COMPOUNDS.finditer(text) if match.start() <= place < match.end()), place)
    return max(place, *(min((match.end() - 1 for match in re.finditer(detail, text)), default=0) for detail in details(step)), 0)


def named(step: str, text: str) -> list[tuple[int, int]]:
    """Where the user says a name in the step. Steps are mostly in English, so whatever is in Mandarin there is a name."""
    names = re.findall(r"[\u4e00-\u9fff]{3,}", step) if step[0].isascii() else QUOTED.findall(step)
    return [match.span() for name in names for match in re.finditer(re.escape(name), text)]


def acted_on(step: str, text: str, place: int) -> int:
    """The character from which the user has said both what to do and what to do it with, or the length of the text if they never do."""
    known = named(step, text)
    found = [span for span in verbs(text) if not any(a < span[0] and span[1] <= b for a, b in known)]
    begins, takes = part(text, place + 1, found)
    if on := next((span for span in found if span[0] <= place < span[1] and not any(a == span[0] for a, _ in known)), None):
        value_follows = TYPES.match(step) and leads_on(text[slice(*on)])
        return name_end(text, on[1], found) if value_follows or not object_first(text, on, found) else max(place, on[1] - 1)
    if takes or names(text[begins : place + 1]) and not USES.match(text, begins) and not any(end == begins for _, end in found):
        return next((end - 1 for start, end in found if start > place), len(text))
    end = next((end for start, end in found if start > place and not names(text[place + 1 : start])), place + 1)
    return end - 1 if NEEDS.search(text[place + 1 : end]) else place


def settled(step: str, words: list[dict[str, Any]], place: int, listed: bool = True) -> tuple[int, int]:
    """The word at which the user has said both what to do and what to do it with, and the one at which they have also said where it goes. The second
    is after the last word if they never say it."""
    text, at = "".join(word["text"].lower() for word in words), [n for n, word in enumerate(words) for _ in word["text"].lower()]
    known = acted_on(step, text, whole(step, text, max(n for n, word in enumerate(at) if word == place)))
    if not listed and known < len(text) - 1:
        known = phrase_end(text, known)
    late = known
    for pattern, place_names in PLACES.items():
        if pattern.search(step) and known < len(text) and not place_names.search(text, 0, known + 1):
            late = next((match.end() - 1 for match in place_names.finditer(text, known + 1)), len(text))
    return tuple(at[n] if n < len(text) else len(words) for n in (known, late))
