"""Makes tasks for real programs: a program picks what is asked for and how the screen looks at the start, one model says it, another has to understand it."""

import json
import random
import re
import tomllib
import zipfile
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from copy import deepcopy
from difflib import SequenceMatcher
from itertools import product, takewhile
from pathlib import Path
from typing import Any

from desktops.desktop import CutOff
from task_maker import model as models
from task_maker import spoken
from task_maker.model import Model, Unfinished, listed, record, text

from . import browsing, colors, switches, terminal
from . import home as files
from .compare import differences, left_behind, norm, reached, same, settled
from .contents import FORM_WORDS, LANGUAGES, LOST
from .desk import Office, Shell, Window
from .files import letter
from .formulas import FORMULAS, OVER, relatives
from .functions import APPS, AWAY, CALC, FAR_DOWN, FONTS, IMPRESS, LONG, MONEY, NO_MONEY, NOTHING, PLACES, SMALL_WORDS, UNIT, WRITER, chinese, cut, does, few_words, found, hundredths, phrases, standing, without_number

SAY = tomllib.loads((Path(__file__).parent / "requests.toml").read_text(encoding="utf-8"))
NAMES = json.loads((Path(__file__).parent / "names.json").read_text(encoding="utf-8"))
# In which menu a function is, and how it is called there.
MENUS = {tuple(line.split("\t")[:2]): tuple(line.split("\t")[2:4]) for line in (Path(__file__).parent / "functions.tsv").read_text(encoding="utf-8").splitlines()[1:]}
# The share of the tasks with up to so many steps.
SHARES = [(1, 0.15), (3, 0.35), (8, 0.4), (99, 0.1)]
FUNCTIONS = {(f.app, f.id): f for f in (*CALC, *FORMULAS, *WRITER, *IMPRESS, *AWAY)}
# How often a task is about which program, and how often about two of them.
PROGRAMS = {"files": 0.18, "scalc": 0.3, "swriter": 0.13, "simpress": 0.12, "settings": 0.08, "browser": 0.07, "browsing": 0.07, "terminal": 0.07, "several": 0.12}
# The programs in which something is switched or chosen.
SWITCHED = ("settings", "browser")
# In which program the second of two changes is, after which first one.
AFTER = {"scalc": ("swriter", "simpress", "simpress", "files", "files"), "swriter": ("scalc", "simpress", "files"), "simpress": ("scalc", "swriter", "files")}
LISTS = {"bullets": "bullets", "numbers": "numbers"}
ROWS_SHOWN = 44
COLUMNS_SHOWN = 12
LINES_SHOWN = 32
SLIDES_SHOWN = 7
TRIES = 5
SOUNDS = {"enum": ["clear", "vague", "wrong", "odd"]}
# What of a file has to be selected at once, and how often.
RANGES = {"two places": 0.35, "block": 0.35, "long column": 0.2, "empty cells": 0.1}
RANGED = {"two places": ("row", "column", "cell", "words", "paragraph", "heading", "slide title", "slide body"), "block": ("some rows", "some paragraphs", "cells below each other", "block", "block of numbers", "some columns", "some columns with numbers"),
          "long column": ("column", "numbers", "large numbers", "fractions", "rest of a column", "rest of the numbers"), "empty cells": ("empty cells",)}
NEW_COLUMN = ("new column", "new column from the second row on")
# What the work with a table is made of, and that with a document or with slides, and how often it begins with which of them.
WORK = {"formula for a column": 0.24, "from another file": 0.18, "all but one": 0.12, "long column": 0.11, "formula for a cell": 0.09, "two places": 0.09, "block": 0.09, "empty cells": 0.08, "type as it is": 0.05}
TEXT_WORK = {"one place": 0.5, "two places": 0.18, "all but one": 0.2, "block": 0.12}
# The places in a table that these are about.
IN_TABLES = {"formula for a column": NEW_COLUMN, "formula for a cell": ("under a column", "beside the table"), "from another file": ("corrected cell",), "type as it is": ("cell for a code",), **RANGED}
# Which of these are the same change for two places.
DOUBLE = ("two places", "all but one")
# Which of them alter only a few points of the picture, so that something else has to follow in most tasks.
TINY = ("formula for a cell", "from another file", "empty cells", "type as it is")
# How often it takes up to three steps, up to eight, or more, but never more than LONGEST.
WORK_LENGTHS = {1: 0.15, 2: 0.5, 3: 0.35}
TEXT_LENGTHS = {1: 0.4, 2: 0.45, 3: 0.15}
LONGEST = 15
# From which share of the screen on the last change of a task is large or no longer small, and how often it is which. Models hardly notice what is smaller than half a percent.
LARGE, SMALL = 0.005, 0.001
SIZES = {"large": 0.6, "middle": 0.28, "small": 0.12}
SCREEN = 1920 * 1080
# With fewer points than that, nobody sees what has changed.
SEEN = 12
# What is done with a few words that have to be found, how often it is a single word, how often it stands in other places too, how often people say which one it is by counting, and how often there are two.
FEW_WORDS = ("Bold", "UnderlineSingle", "Strikeout", "FontDialog color", "InsertAnnotation", "InsertFootnote")
ONE_WORD, IN_SEVERAL, COUNTED, TWICE = 0.35, 0.3, 0.35, 0.3
# How many of them get a comment and a footnote.
NOTED = 16
# Which of several places is meant: the first, the second, the third or a later one.
NTH_OF_THEM = (0.3, 0.3, 0.3, 0.1)
# How often a request is about what is selected or where the cursor stands, how often it gets a second one that sounds like it but asks for something else, and how often it does without the words of the program.
HERE, PAIRED, OUTCOME = 0.1, 0.2, 0.75
# Functions that leave everything else where it is, besides formulas and those for the looks.
STAYS = ("look up", "fill the empty cells", "type as it is", "InsertAnnotation", "ColumnWidth", "RowHeight")
# What else writes into cells. In the pairs of either.py, where any cell can be meant, one name for that is enough.
ONE_CELL = ("look up", "fill the empty cells", "type as it is")
# Of two functions in the same row, the second one takes back the first.
SAME_KIND = (("CommonAlign", "LeftPara", "CenterPara", "RightPara", "JustifyPara"), ("NumberFormat",), ("Bold", "Heading"), ("Delete",), ("Underline",), ("SpacePara",), ("SuperScript", "SubScript"))
# About how many tokens of a file the reading model gets, and what is left of a longer table then: the first rows, the ones before and after a place, and three other stretches.
TOKENS_READ = 9_000
LEFT = ((10_000, 0, 0), (25, 4, 8), (8, 2, 3))
# Words without which nobody knows that this is meant, for what the reading model finds in too many requests.
NEEDS = {
    "Strikeout": r"\b(strik|cross)\w*|\bline through\b|删除线|划掉|划去|划线|横线|划一?[道条]",
    "InsertFootnote": r"\bfoot ?note|\b(bottom|foot) of the page\b|脚注|注脚|页面?的?最?(底|下|末)",
    "InsertGraphic": r"(?=.*(\b(picture|photo|image|pic)|图|照片|相片|[这那一]张(?!幻灯片|PPT)))(?=.*(\b(insert|add|put|place|drop|include|paste|attach|set|show|want|need|have)|[插加放贴添摆配]))",
    "SpacePara115": r"one point one five|一点一五",
    "SpacePara15": r"one and a half|one point five|half|一点五|[倍行]半",
    **dict.fromkeys(("FontDialog color", "FormatCellDialog color"), r"\b(text|font|letters?|lettering|words?|writing|characters?|ink|type(face)?|print)\b|字"),
    **dict.fromkeys(("FormatArea", "FormatCellDialog background"), r"\b(back ?ground|fill(ed|ing)?|shad(e|ed|ing)|cells?|behind|highlight\w*|box(es)?|area)\b|[底格框填涂铺]|背景|高亮|标[成为记]"),
    **dict.fromkeys(("FontDialog font", "FormatCellDialog font"), r"\b(font|type ?face|lettering)s?\b|字体|字型|[宋黑楷]体"),
    "FillShadow": r"\b(box|shape|frame)|框|形状",
    "SpacePara2": r"\bdoubl|\btwo\b|\btwice\b|双倍|[两二]倍|[两双]行",
    "formula ROUND": r"\bround|\bnearest\b|四舍五入",
    "ToggleSheetGrid": r"^(?!.*(边框|\bborders?\b))",
    **dict.fromkeys(("CommonAlignJustified", "JustifyPara"), r"^(?!.*分散)"),
    **dict.fromkeys(("SortAscending", "SortDescending"), r"\b(\w+est|most|least|first|last|top|bottom)\b|\b(ascend|descend|revers|alphabet|backward)\w*|\ba\W+((to|through)\W+)?z\b|\bz\W+((to|through)\W+)?a\b|最[大小高低早晚近远新旧多少长短先后贵]|从.{1,6}[到往]|[升降正倒逆]序|[倒反]|字母|拼音|[大小高低早晚新旧多少远近先后][面边]?(?=[的到在排往])"),
    "DeleteCell": r"\bup(ward\w*)?\b|\bclos(e|es|ed|ing) (the|up)\b|上[移挪]|[往向朝]上|[补顶]上",
    **dict.fromkeys(("DeleteRows", "DeleteColumns"), r"^(?!.*内容[^，。；]{0,5}(去掉|删|清))"),
    # Not a row, and not below the cell.
    "InsertCell": r"^(?!.*(\bat the (very )?top\b|最上|顶部|(插[入一个空]|空出|加|腾出|留出|添)[^，。；]{0,4}行|(格|那里|位置)的?(下[面方边]|底下)[^，。；]{0,4}[插加添空留腾]|\b(insert|add|put|need|create)\b[^.,;]{0,24}\b(row|line)\b|\b(insert|add|put|need|create)\b[^.,;]{0,30}\b(cell|space|gap|room)\b[^.,;]{0,8}\b(below|under|beneath)\b)).*(\b(down(ward\w*)?|below|make (some )?room)\b|下[移挪推]|[往向朝]下|[空腾]出|顺延)",
    "DefinePrintArea": r"\bprint(ing|able)? (area|range|region)\b|打印(区域|范围)|^(?!.*(\b(select|export)\b|选中(?!的)|导出))(?!\W*((please|could you|can you|um|i (want|need) (you )?to|just),? )*print\b(?!.*\b(set|make|so|when|if)\b))(?!\W*(请|帮我|麻烦|能|可以|我[想要])*[只仅就]?打印(?!的?时)(?!.*[设让])).*(\b(only|just|nothing (else|but))\b|只|仅|其[他它余].{0,6}[不别])",
}
# How a line through some words and a line under them are never described.
OTHER_LINE = {"Strikeout": r"(下面|底下|下方)[给它]*[划画加]一?[条道]?横?线|下划线|\bunderlin", "UnderlineSingle": r"删除线|划掉|划去|中间[给它]*[划画加]|\bstrike ?through\b|\bcross(ing)? (it|them|this|that) out\b"}
# How people say that something is not to be in the trash either.
FOR_GOOD = r"\b(permanent\w*|for good|for ?ever|completely|entirely|wip(e|ed|ing)|skip\w*|bypass\w*)\b|\b(not|no|never|without|instead of|rather than|\w+n't)\b.{0,40}\b(trash|bin)\b|彻底|永久|永远|完全|抹掉|抹除|(不|别|无需|跳过).{0,8}回收站|[不别]留"
# What goes with a folder that is deleted.
WITH_ALL = r"\b(everything|all|whole|entire|contents)\b|里面|整个|所有|全部|连同|内容"
GONE_FOR_GOOD = (*files.FOR_GOOD.values(), "view.delete-from-trash", "win.empty-trash", "rm", "rm folder", "rm several")
# Somebody who asks this wants to know, and has not said yet that it is to be done. A polite "could you" has.
A_QUESTION = r"(可以|能|要|该|用|需要)(彻底|永久|直接)?(删|清空|扔|丢)[^，。]{0,3}(吗|么|呢)|[要该]不[要该]|会怎么?样|\b(can|may|should|could|do|shall) (i|we)\b|\b(can|should) (this|that|it|these|those|they)\b|\bis it (ok|okay|fine|safe|all ?right)\b|\bwhat happens\b"
NEEDS |= dict.fromkeys((*files.FOR_GOOD.values(), "rm", "rm several"), FOR_GOOD) | {"rm folder": rf"(?=.*({FOR_GOOD})).*({WITH_ALL})"}
# How people say that something is to stand there exactly like this, by what could become of it otherwise.
AS_IT_IS = {
    "zeros": r"\b(zeros?|exactly|just like|as (it )?is|digits)\b|零|原样|完整|一字不差",
    "parts": r"\b(dates?|exactly|just like|as (it )?is|calendar)\b|日期|原样|几月|几号",
    "version": r"\b(zeros?|exactly|just like|as (it )?is|digits?)\b|零|原样|完整|一字不差",
    "month": r"\b(dates?|exactly|just like|as (it )?is|words?|text)\b",
    "place": r"\b(just|only|nothing|single|no more|nothing (else|more))\b|只|就|仅|别|不要",
}
# What says that everything from one thing to the other is meant, and what people say about something that they have selected.
A_ROW = r"\b(rows?|lines?|entry|entries|records?|whole|entire|everything|across)\b|行|[这那整一][条排]|记录|整|全部"
UP_TO = r"\b(to|through|thru|down|until|till|up|between|end\w*)\b|[到至~～—-]|开始|之间"
SELECTED = r"\b(this|these|those|that|here|selected|highlighted|marked)\b|[这那]|选中|选定|所选"
# How people leave out one of several things, and what takes away how letters look.
ALL_BUT = r"\b(except|but|apart|aside|other than|besides|excluding|without|leav(e|ing)|skip\w*|not|\w+n't|after|before|above|from|rest|remaining|others?|\w+, \w+,? and)\b|除|以外|之外|不包括|别|不[要动用必改]|跳过|留着|其[他它余]|从|开始|上[面边]|以上|第.[点条项]?[、，和]"
PLAIN_AGAIN = r"(加粗|粗体|斜体|下划线|删除线|阴影)[^，。、；]{0,4}(去[掉除]|取消|删掉|删除(?!线)|清除|拿掉|不要)|(去[掉除]|取消|清除|拿掉)[^，。、；]{0,8}(加粗|粗体|斜体|下划线|删除线|阴影)|\b(remov(e|ing)|clear|tak(e|ing) off|get rid of)\b[^.,;]{0,30}\b(bold|italics?|underlin\w*|strike\w*|shadow)\b|\btak(e|ing) [^.,;]{0,20}\b(bold|italics?|underlin\w*|strike\w*|shadow) (off|away)\b"
OTHER_END = {"largest": r"\b(lowest|smallest|least|fewest|minimum|cheapest|shortest)\b|最[小少低短]", "smallest": r"\b(largest|highest|biggest|greatest|most|top|best|maximum|longest)\b|最[大多高长]"}
TRASH = r"\b(trash|bin|rubbish|recycl\w*)\b|回收站|垃圾[桶箱]|废纸篓"
NEXT_TO = r"{0}[^，。；：、表页最]{{0,8}}(右[边侧面]|旁边|后面|后边)|\b(right of|next to|beside)( the)? {0}\b"
# How people say that something is to go as far as it can, and which of the sizes they want, not only a larger one.
MOST = r"最|尽(可能|量)|到[头底顶]|极|\b\w+est\b|\bmax\w*|\bmin(imum|imal|imize)?\b|\bas (\w+ ){1,3}as\b|\ball the way\b|\b(possible|fully)\b"
A_SIZE = r"[到成为选][“\" ]*[较更]?大|大(号|尺寸|档)|中|默认|正常|最|\b(default|normal|standard|medium|large|largest|biggest|as \w+ as)\b|\bto (the )?(larger|bigger)\b|\b(larger|bigger) (size|option|setting)\b"
SORTED = {"Documents": r"\bdocuments\b|文档", "Downloads": r"\bdownloads?\b|下载", "Pictures": r"\bpictures\b|图片"}
# How people say that a heading is still to be written, and not that it is there, and which column is not the first empty one. In Chinese nobody hears whether “次序列” ends with a word for the column.
HEADED = {
    "zh": r"(标题|题目|叫|名|表头|抬头|写(?!在)|称|标[上注为成])(?!就?是)[^，。；！？]{{0,14}}?{0}(?![’'」』 ]*[列栏])|{0}(?![’'」』 ]*[列栏])[^。；！？]{{0,8}}(标题|表头|抬头|名)(?!的?正?[下底])|[加新建插添][^，。；！？]{{0,16}}?{0}\W*([这那]一?|一)[列栏]|[列栏][^，。；！？的]{{0,3}}{0}(?![’'」』 ]*[列栏])|[加新建插添][^。；！？]{{0,30}}(标题|表头|抬头|名称?)就?是\W*{0}",
    "en": r"\b(head|titl|call|nam|label)\w*\b[^.;?!]{{0,40}}?\b{0}|\b{0}\b[^.;?!]{{0,30}}\b((head|titl|label)\w*|name|top)\b|\b(says?|saying|top|write|type|put|enter)\b[^.;?!]{{0,16}}\b{0}|\b(an?|another|new|one( more)?|extra)( new| extra| more)? {0}\W*column|\b(add|insert|create|make|include) (\w+ ){{0,2}}{0}\W*column|\bcolumn (for|of|with)( the)? {0}",
}
FIRST_COLUMN = r"(^|[，。；：、])[^，。；：、右旁后空新末]*第一[列栏](?![^，。；]{0,6}空)|\bfirst column\b(?![^.,;]{0,20}\b(right|after|next|beside|past|outside|free|empty|blank)\b)"
# The first and the last of several rows or columns, as the place names them.
FIRST_AND_LAST = r"from (?:the )?(?:row )?(?:\d+, )?“([^”]+)”,? down to (?:the )?(?:row )?(?:\d+, )?“([^”]+)”", r"columns [^“]*“([^”]+)” to “([^”]+)”"
# Which words for an order go with which kind of column.
ORDERS = {
    "days": r"从早到晚|从晚到早|从[新近旧远]到[旧远新近]|最[早晚新近旧]|\b(earliest|latest|oldest|newest|most recent)\b|\bfrom (old|new)\w* to\b",
    "numbers": r"从[大小高低多少]到[小大低高少多]|最[大小高低多少]|\b(smallest|largest|biggest|highest|lowest|greatest)\b",
    "words": r"\ba\W+((to|through)\W+)?z\b|\bz\W+((to|through)\W+)?a\b|字母|拼音|\balphabet\w*",
}
# What stands in headings and names to save room, and what people say for it. A day has to be all of the heading.
IN_FULL = {m[:3]: m for m in spoken.MONTHS if m != "May"} | {"Sept": "September", "Qty": "quantity", "Amt": "amount", "Dept": "department", "Acct": "account", "Avg": "average", "Pct": "percent", "Mgr": "manager", "Qtr": "quarter", "Hrs": "hours", "Yrs": "years", "Mth": "month", "Pcs": "pieces"}
DAY_IN_FULL = {d[:3]: d for d in spoken.DAYS["en"]} | {"Tues": "Tuesday", "Thur": "Thursday", "Thurs": "Thursday"}
# How people read units that stand there in letters.
UNITS_READ = {
    "mg": "毫克|milligrams?", "μg": "微克|micrograms?", "kg": "公斤|千克|kilo(gram)?s?", "g": "克|grams?", "t": "吨|tonnes?|tons?", "ml": "毫升|millilit(er|re)s?", "mL": "毫升|millilit(er|re)s?", "L": "升|lit(er|re)s?",
    "mm": "毫米|millimet(er|re)s?", "cm": "厘米|centimet(er|re)s?", "m": "米|met(er|re)s?", "km": "公里|千米|kilomet(er|re)s?", "m2": "平方米|square met(er|re)s?", "km2": "平方公里|平方千米|square kilomet(er|re)s?", "ha": "公顷|hectares?",
    "s": "秒|seconds?", "h": "小时|hours?", "kWh": "千瓦时|度|kilowatt[ -]hours?", "MWh": "兆瓦时|megawatt[ -]hours?", "GWh": "吉瓦时|gigawatt[ -]hours?", "TWh": "太瓦时|terawatt[ -]hours?", "kW": "千瓦|kilowatts?", "MW": "兆瓦|megawatts?", "GW": "吉瓦|gigawatts?", "℃": "摄氏度|度|degrees?( celsius)?", "°C": "摄氏度|度|degrees?( celsius)?",
}
# Characters that nobody writes in Chinese (Simplified).
TRADITIONAL = "話說請為這個們來會時國對開關點後過還進頁標題檔將與從讓應該選擇樣數據單項圖書寫讀練習電腦網視頻號碼發現問長門間"
# The numbers below a hundred million as they are said in Chinese.
DIGIT = "[一二两三四五六七八九]"
TENS = f"({DIGIT}?十{DIGIT}?|{DIGIT})"
HUNDREDS = f"({DIGIT}百(零{DIGIT}|{TENS})?|{TENS})"
THOUSANDS = f"({DIGIT}千(零{TENS}|{HUNDREDS})?|{HUNDREDS})"
A_NUMBER = f"{THOUSANDS}(万(零?{THOUSANDS})?)?"
# How people name what is around a few words, and that it is about something.
AROUND = {"zh": (r"[”’\"，, ]*的?(那|这|所在)?的?[一整]?(行|段|条|部分|内容|句子)", r"(关于|提到|讲到|说到|谈到|有关|涉及|写到|包含|含有|讲|说|带有|里有)[^，。]{0,6}$", r"[^，。]{0,4}(那?一?(句话?|行|段|条)|句子|部分|内容|地方)"),
          "en": (r"\W*(sentence|line|paragraph|section|part|bullet|point)\b", r"\b(sentences?|lines?|paragraphs?|sections?|bullets?|points?|part|bit|passage|text|one)\s+(\w+\s+){0,3}(about|where|mention\w*|regarding|contain\w*|talk\w*|saying|says|starting|reading)\b[^.,;]*$", r"")}
# What people call a window that is in the way.
IN_THE_WAY = r"\b(dialog|window|box|pop-?up|close|dismiss)\b|窗口|对话框|弹|关掉|关闭|关上"
A_DIALOG = r"对话框|弹窗|\bdialog(ue)?s?\b|\bpop-?ups?\b"
# What people call a place that has no name of its own.
WIDE = {
    "the whole document": ("whole document", "entire document", "all the text", "all text", "全文", "整篇", "整个文", "全部文字", "所有文字", "通篇"),
    "all slides": ("all slides", "all the slides", "every slide", "each slide", "所有幻灯片", "全部幻灯片", "每一页", "每页", "每张", "每一张", "所有页"),
    "the title of the document": ("the title", "document title", "标题"),
    "with the headings in": ("header row", "heading row", "headings", "headers", "top row", "表头", "标题行", "标题那", "首行"),
}
# How people count rows and columns.
ONE_OF_SEVERAL = r"\b(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|top|bottom|(row|column) (one|two|three|four|five|six|seven|eight|nine|ten|\d+))\b|第[一二三四五六七八九十\d]|最后|首[行列]|末[行列]|最[上下左右]"
# How people count paragraphs, and what they call a heading with everything below it.
ONE_PARAGRAPH = r"\b(first|second|third|fourth|fifth|last|opening|closing|final|top|bottom|(paragraph|number) (one|two|three|four|five|\d+))\b|第[一二三四五六七八九十\d]|[首末头尾]一?个?段|开头|开篇|结尾|最[后前]|段落?[一二三四五六七八九十]"
A_PART = r"\W*(section|part)\b|[”’\"]*的?[这那]?一?(部分|[段节块])(?!落)|[”’\"]*的?(下面|下方|后面)"
# How people count the places where the same words stand.
COUNTED_FROM_THE_TOP = {
    False: r"\b(first|second|third|fourth|fifth|last|final)\b(?= (time|mention|occurrence|instance|appearance|spot|place|one\b))|\b(first|last)\b(?= (appear|come|show|occur|mention|stand|pop))",
    True: r"(?:第([一二两三四五1-5])|(首|最后)一?|(头)一)(?:次|处|回|个(?!部分|段|章|节|标题|要点|小节))",
}
# How people number the paragraphs, the parts and the tables of a text.
NUMBERED = {
    "paragraph": {False: r"\b({nth}) paragraph\b|\bparagraph (?:number )?({n})\b", True: r"第({n})个?(?:自然|小)?段"},
    "part": {False: r"\b({nth}) (?:section|part|chapter)\b|\b(?:section|part|chapter) (?:number )?({n})\b(?! (?:place|position|spot|step|line|row)\b)", True: r"第({n})个?(?:大?部分|章|节(?!课)|[大小]?标题)"},
    "table": {False: r"\b({nth}) table\b(?! (?:row|column|cell|line|head)\w*)|\btable (?:number )?({n})\b", True: r"第({n})[个张]表格?(?![头示])"},
}
# How much of two requests that sound alike is the same.
ALIKE_WORDS = 0.5
# How many changes there are in the first and in the second of two files.
SPREAD = ((1, 1), (2, 1), (1, 2), (2, 2))
# In tasks about ranges, formulas and two files, no file comes up more often.
EACH_FILE = 5
# LibreOffice changes these only for the kind of page that the cursor is on.
PAGED = {"InsertPageHeader", "InsertPageFooter", "InsertPageNumberField", "FormatColumns", "PageDialog"}
# What somebody could take for a place of which a file may have only one.
ALIKE = {"numbers": "column", "large numbers": "column", "fractions": "column", "headings and above": "cell", "results": "column", "results that are numbers": "column", "results that are shares": "column", "rest of a column": "column", "rest of the numbers": "column"}
RESULTS = ("results", "results that are numbers", "results that are shares")
# The formulas for a column that give something to add up, and those that give a part of one.
AMOUNTS = ("row sum", "row average", "row largest", "plus percent", "minus percent", "product", "difference")
PARTS_OF_ONE = ("share", "growth")
# What people write in front of the last row, where the sums are.
TOTAL = re.compile(r"\s*(((grand|sub|overall)[ -]?)?totals?\W*(\w+\W*)?|sum|average|mean|合计.*|总计.*|小计.*|总和|平均值?)\s*", re.IGNORECASE)
DIALOGS = {"scalc": (["ctrl", "1"], ["ctrl", "h"], ["ctrl", "k"], ["ctrl", "f3"]), "swriter": (["ctrl", "h"], ["ctrl", "k"], ["ctrl", "f3"]), "simpress": (["ctrl", "h"], ["ctrl", "k"])}
# The ways to begin, with how often they are tried. What each of them costs is in `begin`.
BEGINNINGS = {"selected": 1.2, "cursor": 1.0, "shown": 1.5, "elsewhere": 2.5, "far": 2.5, "dialog": 0.8, "closed": 3.5, "deeper": 2.5, "behind": 3.0, "nothing": 1.5}
THIS = ("selected", "cursor")
# Where everything in a task comes from.
SOURCES = {part: f"{m['name']} {m['version'][:12]}" for part, m in (("contents", models.WRITER), ("request", models.WRITER), ("understood", models.READER))} | {"task": "a program", "license": "Apache-2.0"}
Row = dict[str, Any]


# Clearer names for the reading model, which goes by the name more than by the explanation.
CALLED = {"view.cut": "move to another folder", "view.copy": "copy to another folder", "view.compress": "compress", "view.rename": "rename file", "view.rename folder": "rename folder", "view.new-folder": "new folder", "view.move-to-trash": "move to trash",
          "view.restore-from-trash": "restore from trash", "view.delete-from-trash": "delete from trash", "win.empty-trash": "empty the trash", "view.delete-permanently-menu-item": "delete for good without the trash", "view.extract-to": "take everything out of a zip file into another folder", "view.extract-here": "take everything out of a zip file", "win.bookmark-current-location": "add bookmark", "Delete": "clear cells", "Add": "add tab", "Remove": "delete tab", "RenameTable": "rename tab", "Hide": "hide tab",
          "SearchDialog": "find and replace", "InsertAnnotation": "comment", "AssignLayout": "slide layout", "FormatArea": "fill box", "PageDialog": "page settings", "look up": "number from another file", "Move": "move tab", "Protect": "protect tab",
          "DataSort": "sort by two columns", "DeleteCell": "take out a cell, the ones below move up", "InsertCell": "put in a cell, the ones below move down", "DefinePrintArea": "print only this", "FreezePanes": "keep several rows at the top in sight", "FreezePanesRow": "keep the first row in sight", "FreezePanesColumn": "keep the first column in sight", "DecrementLevel": "make a point part of the one before it",
          "FormatColumns": "text in columns", "HeadingRowsRepeat": "repeat the headings on every page", "AutoFormat": "table style", "TextBodyParaStyle": "ordinary text", "PreformattedParaStyle": "preformatted text", "FillShadow": "shadow",
          "ObjectAlignLeft": "box to the left edge of the slide", "ObjectAlignRight": "box to the right edge of the slide", "AlignUp": "box to the upper edge of the slide", "AlignMiddle": "box up or down to the middle of the slide",
          "SlideSetup": "slide background", "HeaderAndFooter number": "slide numbers", "HeaderAndFooter footer": "footer on all slides",
          "FillDown": "copy the uppermost cell into the ones below", "fill the empty cells": "write the same into all empty cells of a column", "type as it is": "write into one empty cell", "InsertObjectChart": "insert chart", "DataDataPilotRun": "pivot table", "InsertGraphic": "insert picture",
          "write": "write into a cell", "no Bold": "take bold away", "no Italic": "take italic away", "no UnderlineSingle": "take the line under it away", "no Strikeout": "take the line through it away", "no CommonAlignHorizontalCenter": "back to the left", "no FormatCellDialog background": "take the background color away"}


class Bad(Exception):
    pass


def called(id: str) -> str:
    return "formula" if id.startswith("formula") else CALLED.get(id) or CALLED.get(id.removesuffix(" folder")) or id


def bucket(steps: int) -> int:
    return next(i for i, (most, _) in enumerate(SHARES) if steps <= most)


# Where something is in a file, and whether it can be seen.


def lines(block: Row, wide: int) -> float:
    if "table" in block:
        return 1.35 * len(block["table"])
    return {"Title": 3.0}.get(block.get("style", ""), 2.4) if "style" in block else 0.2 + -(-len(block["words"]) // wide)


def depth(file: Row, index: int) -> float:
    """How many lines of a text come before a block."""
    wide = 42 if chinese(next((b["words"] for b in file["blocks"] if b.get("words")), "")) else 92
    return sum(lines(b, wide) for b in file["blocks"][:index])


def spot(file: Row, at: Row) -> Any:
    """What of the file has to be on the screen: a sheet with a row, a slide, or the line of a text."""
    if file["kind"] == "xlsx":
        first = re.search(r"\d+", at.get("cells", ""))
        return at["sheet"], at["rows"][0] if "rows" in at else int(first[0]) if first and "columns" not in at else 1
    if file["kind"] == "pptx":
        return at["slide"]
    if "table" in at:
        return next(i for i, b in enumerate(file["blocks"]) if "table" in b)
    return 0 if at["paragraphs"] == "all" else at["paragraphs"][0]


def selection(at: Row) -> Row | None:
    """How inside.py selects this place, if a person can have selected it."""
    if "sheet" in at:
        cells = at.get("cells") or ("rows" in at and f"A{at['rows'][0]}:AMJ{at['rows'][1]}") or ("columns" in at and f"{at['columns'][0]}1:{at['columns'][1]}1048576")
        return {"sheet": at["sheet"], "cells": cells} if cells else None
    if "slide" in at:
        return at
    return at | {"select": True} if at.get("paragraphs", "all") != "all" and "cursor" not in at else None


def shown(rng: random.Random, file: Row, at: Row, near: bool) -> Row | None:
    """A view of the file in which nothing that matters is selected: with the place on the screen, or on the same sheet or in the same text but out of sight."""
    where = spot(file, at)
    if file["kind"] == "xlsx":
        sheet, row = where
        t = next(t for t in file["tabs"] if t["name"] == sheet)
        last = t["top"] + len(t["rows"])
        whole = "rows" not in at and "cells" not in at and "columns" not in at
        if near:
            top = 0 if row <= ROWS_SHOWN else rng.randint(row - ROWS_SHOWN + 4, min(row - 3, last - 12))
            seen = [r for r in range(max(top + 1, t["top"] + 1), min(top + ROWS_SHOWN, last) + 1) if r != row]
            return {"sheet": sheet, "cells": f"{letter(rng.randrange(len(t['headings'])))}{rng.choice(seen)}", "row": top} if seen else None
        if whole:
            return None
        if row > ROWS_SHOWN + 2:
            return {"sheet": sheet, "cells": f"A{t['top'] + rng.randint(1, 9)}", "row": 0}
        if last > ROWS_SHOWN + 6 and row < 12:
            top = rng.randint(row + 6, last - 30)
            return {"sheet": sheet, "cells": f"A{rng.randint(top + 3, last)}", "row": top}
        return None
    if file["kind"] == "pptx":
        others = [n for n in range(len(file["slides"])) if n != where and (abs(n - where) < SLIDES_SHOWN) == near]
        return {"slide": rng.choice(others)} if others else None
    here = depth(file, where)
    others = [n for n, b in enumerate(file["blocks"]) if "words" in b and n != where and (abs(depth(file, n) - here) < LINES_SHOWN / 3 if near else depth(file, n) - here > LINES_SHOWN + 6 or here - depth(file, n) > LINES_SHOWN + 6)]
    return {"paragraphs": [rng.choice(others)] * 2} if others else None


def elsewhere(rng: random.Random, file: Row, at: Row) -> Row | None:
    """Another tab."""
    others = [t for t in file["tabs"] if t["name"] != at["sheet"]] if file["kind"] == "xlsx" else []
    if not others:
        return None
    t = rng.choice(others)
    return {"sheet": t["name"], "cells": f"{letter(rng.randrange(len(t['headings'])))}{t['top'] + rng.randint(1, len(t['rows']))}"}


def inside(rng: random.Random, file: Row, place: Row) -> Row | None:
    """A place for the cursor in a row, a column or whatever a change is about, if people say "this" to it then."""
    at, kind = place["at"][0], place["kind"]
    if file["kind"] == "xlsx" and kind in ("row", "column", "tab", "list", "table"):
        t = next(t for t in file["tabs"] if t["name"] == at["sheet"])
        r = at["rows"][0] if "rows" in at else t["top"] + rng.randint(1, min(len(t["rows"]), ROWS_SHOWN - t["top"] - 4))
        c = column(at["columns"][0]) if "columns" in at else rng.randrange(min(len(t["headings"]), COLUMNS_SHOWN))
        return in_sight({"sheet": at["sheet"], "cells": f"{letter(c)}{r}"}, r, c)
    if kind in ("paragraph", "heading", "bulleted list", "numbered list"):
        return {"paragraphs": [rng.randint(*at["paragraphs"])] * 2}
    return {k: at[k] for k in ("table", "cells")} if kind in ("whole table", "table row", "table column") else None


def in_sight(at: Row, row: int, col: int) -> Row:
    """With how far the sheet has been scrolled."""
    return at | {"row": max(0, row - 20)} | ({"column": col - 4} if col >= COLUMNS_SHOWN else {})


def begin(rng: random.Random, known: Row, path: str, changes: list[Row], how: str) -> tuple[Row, int, bool] | None:
    """The start, how many steps lead from there to where the change can be made, and whether the place is in sight at the start."""
    file, at = known["files"][path], changes[0]["place"]["at"][0]
    kind = changes[0]["place"]["kind"]
    select = 0 if kind in ("tab", "tabs", "list", "whole text", "all slides", "slide", "later slide") else 1
    parent = str(Path(path).parent)
    first = {"xlsx": {"sheet": file["tabs"][0]["name"]} if file["kind"] == "xlsx" else {}, "docx": {}, "pptx": {}}[file["kind"]]
    if how == "selected":
        there = at if kind == "whole table" else selection(at)
        if there and file["kind"] == "xlsx":
            there = in_sight(there, spot(file, at)[1], column(re.match("[A-Z]+", there["cells"])[0]))
        return ({"open": [{"file": path, "at": there}], "selected": True}, 0, True) if there else None
    if how == "cursor":
        there = inside(rng, file, changes[0]["place"])
        return ({"open": [{"file": path, "at": there}], "cursor": True}, select, True) if there else None
    if how in ("shown", "dialog"):
        there = shown(rng, file, at, near=True)
        if not there:
            return None
        start = {"open": [{"file": path, "at": there}]}
        return (start | {"keys": [rng.choice(DIALOGS[APPS[file["kind"]]])]}, select + 1, False) if how == "dialog" else (start, select + (kind in ("slide", "later slide")), True)
    if how == "elsewhere":
        there = elsewhere(rng, file, at)
        return ({"open": [{"file": path, "at": there}]}, select + 1 + (spot(file, at)[1] > ROWS_SHOWN), False) if there else None
    if how == "nothing":
        return None
    if how == "far":
        there = shown(rng, file, at, near=False)
        return ({"open": [{"file": path, "at": there}]}, select + 1 + (kind in ("slide", "later slide")), False) if there else None
    away = first and at.get("sheet") != first["sheet"] or bool(shown(rng, file, at, near=False)) and (depth(file, spot(file, at)) > LINES_SHOWN if file["kind"] == "docx" else spot(file, at) > 0 if file["kind"] == "pptx" else spot(file, at)[1] > ROWS_SHOWN)
    others = [p for p, f in known["files"].items() if f["kind"] in APPS and p != path]
    if how == "behind":
        other = rng.choice(others)
        return {"open": [{"file": path, "at": shown(rng, file, at, near=True) or {}}, {"file": other, "at": {}}]}, select + 2, False
    folder = parent if how == "closed" else str(Path(parent).parent)
    if folder == "." and how == "deeper" and parent in files.STANDARD:
        folder = ""
    return {"folder": folder}, select + (1 if how == "closed" else 2) + bool(away), False


def begin_files(rng: random.Random, known: Row, action: files.Action, place: Row) -> dict[str, tuple[Row, int, bool]]:
    """The same for the file manager, for all beginnings that there are."""
    path = place["path"]
    if action.what in ("in the trash", "whole trash"):
        select = action.what == "in the trash"
        return {"shown": ({"folder": "trash:///"}, select, True), "elsewhere": ({"folder": rng.choice(["", "Documents"])}, select + 1, False), "nothing": ({}, select + 1, False)}
    several = action.what == "several files"
    inside = several or action.id in ("view.new-folder", "win.bookmark-current-location")
    parent = path if inside else str(Path(path).parent)
    parent, select = "" if parent == "." else parent, len(place["paths"]) if several else 0 if inside else 1
    out = {"shown": ({"folder": parent}, select, True), "nothing": ({}, select + 1 + bool(parent) + ("/" in parent), False)}
    out["behind"] = {"folder": parent, "open": [{"file": rng.choice([p for p, f in known["files"].items() if f["kind"] in APPS]), "at": {}}]}, select + 1, False
    if not inside:
        out["selected"] = {"folder": parent, "chosen": path, "selected": True}, 0, True
    if parent:
        above = str(Path(parent).parent)
        out["closed"] = {"folder": "" if above == "." else above}, select + 1, False
        out["elsewhere"] = {"folder": rng.choice([p for p in ("Downloads", "Pictures", "Desktop", "Documents") if p != parent and not parent.startswith(f"{p}/")])}, select + (1 if parent in files.STANDARD else 2), False
    return out


def screen(known: Row, start: Row, changes: list[Row]) -> str:
    """What the start looks like, in words."""
    say, out = SAY["screen"], []
    for n, one in enumerate(reversed(start.get("open", ()))):
        file, at = known["files"][one["file"]], one["at"]
        name = Path(one["file"]).stem
        if n:
            out.append(say["also"].format(name=name))
            continue
        detail = say["tab"].format(tab=at["sheet"]) if "sheet" in at else say["slide"].format(n=at["slide"] + 1, title=file["slides"][at["slide"]]["title"]) if "slide" in at else ""
        out.append(say["file"].format(program=SAY["programs"][file["kind"]], name=name, at=detail))
        if start.get("keys"):
            out.append(say["dialog"])
    if "folder" in start:
        shown = say["trash"] if start["folder"] == "trash:///" else say["folder"].format(folder=start["folder"] or "Home")
        out = [*out, shown] if not out else [*out, say["behind"].format(folder=start["folder"] or "Home")]
    page = lambda app, at: next(s.page for s in switches.SWITCHES if s.app == app and s.at == at)
    if "panel" in start:
        out.append(say["settings"].format(page=page("settings", start["panel"])))
    if "terminal" in start:
        out.append(say["terminal behind" if start.get("open") else "terminal"].format(folder=start["terminal"] or "Home"))
    if "browser" in start and "web" in start:
        out.append(say["web"].format(page=browsing.shown(start["browser"], start["web"])))
    elif "browser" in start:
        out.append(say["empty page"] if start["browser"] == "about:blank" else say["browser"].format(page=page("browser", start["browser"])))
    if start.get("selected"):
        out.append(say["selected"].format(what=changes[0]["place"]["says"][0].upper() + changes[0]["place"]["says"][1:]))
    if start.get("cursor"):
        out.append(say["cursor"].format(what=changes[0]["place"]["says"].strip()))
    return " ".join(out) or say["nothing"]


# What is asked for.


class Picker:
    """Picks tasks for the computer of one person. `kept_out` names, for each program, the functions that are only for testing. No task for training needs one of them, and half of the tasks of an exam do."""

    def __init__(self, folder: Path, office: Office, rng: random.Random, kept_out: dict[str, set[str]], use: str = "training", window: Window | None = None, shell: Shell | None = None):
        self.folder, self.office, self.rng, self.kept_out, self.use, self.window, self.shell = folder, office, rng, kept_out, use, window, shell
        self.tried: Counter[tuple[str, str]] = Counter()
        self.done: Counter[Any] = Counter()
        self.used: Counter[str] = Counter()
        self.known = json.loads((folder / "files.json").read_text(encoding="utf-8"))
        if (folder / "web.json").exists():
            self.known["web"] = json.loads((folder / "web.json").read_text(encoding="utf-8"))
        for path, file in self.known["files"].items():
            if file["kind"] == "zip":
                with zipfile.ZipFile(folder / "home" / path) as z:
                    file["inside"] = z.namelist()
            for t in file.get("tabs", ()) if "source" in file else ():
                # Most of these files only say whether there is anything below the table.
                if not isinstance(t.get("below"), list):
                    t["below"] = []
                while len(t["rows"]) > 3 and any(TOTAL.fullmatch(str(v)) for v in t["rows"][-1][:2]):
                    t["below"].insert(0, t["rows"].pop())
        self.marked: dict[str, Row] = {}
        self.places: dict[str, list[Row]] = {}
        self.before: dict[str, Row] = {}
        odd = lambda file: {t["name"] for t in file.get("tabs", ()) if "source" not in file and (any(FORM_WORDS.fullmatch(str(h)) for h in t["headings"]) or any(LOST.search(str(v)) for row in [t["headings"], *t["rows"]] for v in row))}
        # Nobody who speaks English says a Chinese heading.
        said = lambda p: self.known["lang"] == "zh" or not chinese(p["says"])
        for path, file in self.known["files"].items():
            if file["kind"] in PLACES:
                try:
                    self.before[path] = office.after(folder / "home" / path, [])
                except ValueError:
                    # LibreOffice takes too long for some files from elsewhere.
                    continue
                self.places[path] = [p for p in PLACES[file["kind"]](file) if p["at"][0].get("sheet") not in odd(file) and said(p)]

    def after(self, path: str, steps: list[Row]) -> Row:
        try:
            return differences(self.before[path], self.office.after(self.folder / "home" / path, steps))
        except ValueError as problem:
            raise Bad(f"LibreOffice: {problem}") from problem

    def change(self, path: str, kept_out: bool, looks: bool = False, but: tuple[str, ...] = (), fits: Callable[[Row], bool] | None = None, only: Callable[[Any], bool] = lambda f: True, halves: bool = False) -> Row:
        """With `fits`, only these places are possible, and the function is the one that was tried least so far. Places in two halves are only for those who ask for them."""
        rng, file = self.rng, self.known["files"][path]
        some_places = [p for p in self.places[path] if (halves or "rest" not in p) and p["says"] not in but and (not fits or fits(p))]
        some = [f for (app, id), f in FUNCTIONS.items() if app == APPS[file["kind"]] and f.places and (f.looks or not looks) and only(f) and (id in self.kept_out.get(app, ())) == kept_out]
        if fits:
            there = {p["kind"] for p in some_places}
            some = [f for f in some if there & {*f.places}]
            least = min((self.tried[f.app, f.id] for f in some), default=0)
            some = [f for f in some if self.tried[f.app, f.id] == least]
        if not some:
            raise Bad("no place")
        f = rng.choices(some, [x.weight for x in some])[0]
        self.tried[f.app, f.id] += 1
        places = [p for p in some_places if p["kind"] in f.places]
        if not places:
            raise Bad("no place")
        kind = rng.choice(sorted({p["kind"] for p in places}))
        place = rng.choice([p for p in places if p["kind"] == kind])
        value = f.value(rng, self.known, file, place) if f.value else None
        if f.value and value is None:
            raise Bad("no value")
        if f.id == "NumberFormatCurrency" and not money(file, place):
            raise Bad("these numbers are no money")
        if f.id == "FillDown" and not one_for_all(file, place):
            raise Bad("nobody wants the same in all of these cells")
        if f.id in PAGED and len({k.split(".")[0] for k in self.before[path] if k.startswith("page ")}) > 1:
            raise Bad("the pages are of several kinds")
        return {"function": f.id, "place": place, "value": value}

    def too_much(self, path: str, change: Row, at: Row) -> bool:
        file = self.known["files"][path]
        if change["place"].get("but"):
            # With all but one of something, a title, the headings or the totals may come to look like the others, but nobody wants to lose them.
            return change["function"] in ("DeleteRows", "Delete") and cells_of(file, at) != cells_of(file, change["place"]["at"][0])
        return FUNCTIONS[APPS[file["kind"]], change["function"]].looks and spills(file, at)

    def steps_for(self, path: str, change: Row) -> list[Row]:
        """The steps for one change, the way that most people take if nothing else changes with it."""
        at = next(at for at in change["place"]["at"] if not self.too_much(path, change, at))
        return FUNCTIONS[APPS[self.known["files"][path]["kind"]], change["function"]].steps(at, change["value"])

    def ways(self, path: str, changes: list[Row]) -> list[list[Row]]:
        """All ways to do it that lead to different files, which is where only the first of several places matters."""
        app = APPS[self.known["files"][path]["kind"]]
        options, before, last = [], [], {}
        for some in in_halves(changes):
            c, found = some[0], []
            for ats, v in product(zip(*(x["place"]["at"] for x in some)), alike(c["function"], c["value"])):
                if any(self.too_much(path, c, at) for at in ats):
                    continue
                steps = [s for at in ats for s in FUNCTIONS[app, c["function"]].steps(at, v)]
                outcome = self.after(path, [*before, *steps])
                if outcome == last:
                    if not found:
                        raise Bad("nothing changes")
                    continue
                if all(outcome != o for o, _ in found):
                    found.append((outcome, steps))
            if c["function"].startswith("formula") and gives_nothing(found[0][0]):
                raise Bad("a formula that gives nothing")
            options.append([steps for _, steps in found])
            last, before = found[0][0], [*before, *found[0][1]]
        return [moved([s for steps in way for s in steps]) for way in product(*options)]

    def wrong(self, path: str, changes: list[Row], ways: list[list[Row]]) -> int:
        """Makes plausible mistakes and sees that none of them would pass: the same in another place, another value, and something else in the same place."""
        file = self.known["files"][path]
        app = APPS[file["kind"]]
        c = changes[0]
        f = FUNCTIONS[app, c["function"]]
        good = [self.after(path, steps) for steps in ways]
        rest = [s for x in changes[1:] for s in self.steps_for(path, x)]
        tries: list[list[Row]] = []
        at, kind = c["place"]["at"][0], c["place"]["kind"]
        others = [p for p in self.places[path] if p["kind"] == kind and p["at"][0] != at]
        if instead := others or [p for p in self.places[path] if p["kind"] == ALIKE.get(kind) and p["at"][0] != at]:
            other = self.rng.choice(instead)
            tries.append(f.steps(other["at"][0], c["value"] | {"cells": other["empty"]} if "empty" in other else c["value"]))
        if f.value:
            for _ in range(8):
                if (value := f.value(self.rng, self.known, file, c["place"])) not in (None, c["value"]) and not colors.counts(value, c["value"]):
                    tries.append(f.steps(c["place"]["at"][0], value))
                    break
        if c["function"].startswith("formula"):
            at, formula = c["place"]["at"][0], c["value"]["formula"]
            last = re.findall(r"[A-Z]\$?(\d+)\b", formula)[-1]
            if not re.search("VLOOKUP|COUNTBLANK", formula):
                tries.append(f.steps(at, c["value"] | {"formula": re.sub(rf"(?<=[A-Z$]){last}\b", str(int(last) - 1), formula)}))
            tries.append([*f.steps(at, c["value"])[:-1], {"at": at, "name": "value", "args": {"value": 1234}}])
        if c["function"] == "look up":
            tries += [f.steps(at, p["corrected"]) for p in others[:3] if p["corrected"]["value"] != c["value"]["value"]]
        if c["function"] == "type as it is":
            # LibreOffice does not go on with a word by itself here, so that one is only a mistake for whoever is at the keyboard.
            tries.append(f.steps(at, {"value": f"{c['value']['value']} 2"}) if c["value"]["kind"] == "place" else [{"at": at, "name": "typed", "args": {"words": c["value"]["value"]}}])
        if "words" in at:
            tries += [f.steps(other, c["value"]) for other in elsewhere_too(file, at)]
        if c["function"] == "fill the empty cells":
            tries.append(f.steps(at, c["value"] | {"cells": c["value"]["cells"][1:]}))
        elif f.looks or kind in RANGED["block"]:
            tries += [f.steps(near, c["value"]) for near in almost(file, at)]
        near = [g for (a, _), g in FUNCTIONS.items() if a == app and g.id != f.id and f.id != f"no {g.id}" and kind in g.places]
        for g in sorted(self.rng.sample(near, len(near)), key=lambda g: bool(g.value)):
            value = g.value(self.rng, self.known, file, c["place"]) if g.value else None
            if value is not None or not g.value:
                tries.append(g.steps(at, value))
                break
        whole = [self.steps_for(path, x) for x in changes]
        instead_of = lambda i, other: [s for j, steps in enumerate(whole) for s in (other if j == i else steps)]
        tries = [[*steps, *rest] for steps in tries] + [instead_of(i, []) for i in range(len(whole)) if len(whole) > 1]
        for i, x in enumerate(changes[1:], 1):
            if (g := FUNCTIONS[app, x["function"]]).looks:
                tries += [instead_of(i, g.steps(near, x["value"])) for near in almost(file, x["place"]["at"][0])[:1]]
        tested = 0
        for steps in tries:
            try:
                outcome = self.after(path, steps)
            except Bad:
                continue
            if any(reached(outcome, goal) for goal in good):
                raise Bad(f"a wrong solution leads to the same: {c['function']}, {json.dumps(steps[-1], ensure_ascii=False)[:120]}")
            tested += 1
        if not tested:
            raise Bad("no wrong solution could be made")
        return tested

    def measure(self, path: str, changes: list[Row]) -> None:
        """Writes into every change which share of the screen looks different after it."""
        if not self.window:
            return
        app = APPS[self.known["files"][path]["kind"]]
        try:
            points = self.window.seen(self.folder / "home" / path, [self.steps_for(path, c) for c in changes])
        except ValueError as problem:
            raise Bad(f"LibreOffice: {problem}") from problem
        for c, n in zip(changes, points):
            if n < SEEN:
                raise Bad(f"nobody can see it: {c['function']}")
            c["alters"] = round(n / SCREEN, 5)

    def right_formula(self, task: Row, change: Row, formula: str) -> bool:
        """Whether this formula gives the same as the one that was picked, in all the cells and with other numbers too."""
        f, path = FUNCTIONS["scalc", change["function"]], about(task, change)[1]
        # It may be about cells that an earlier formula has filled.
        earlier = [s for c in task["changes"][: task["changes"].index(change)] if about(task, c)[1] == path for s in FUNCTIONS["scalc", c["function"]].steps(c["place"]["at"][0], c["value"])]
        steps = lambda v: [*earlier, *f.steps(change["place"]["at"][0], change["value"] | {"formula": v})]
        try:
            # Reading models often count words with the function that only counts numbers.
            return any(self.after(path, steps(got)) == self.after(path, steps(v["formula"])) for got in {formula, re.sub(r"\bCOUNT\(", "COUNTA(", formula)} for v in alike(change["function"], change["value"]))
        except Bad:
            return False

    def free(self, *apps: str) -> list[str]:
        """The files of these programs that have not come up too often."""
        return sorted(p for p in self.places if APPS[self.known["files"][p]["kind"]] in apps and self.used[p] < EACH_FILE)

    def range_task(self, wanted: int) -> Row:
        """A change of something that takes more than one click to select."""
        rng, which = self.rng, self.rng.choices([*RANGES], [*RANGES.values()])[0]

        def fits(path: str) -> Callable[[Row], bool]:
            long = {t["name"] for t in self.known["files"][path].get("tabs", ()) if len(t["rows"]) > LONG}
            return lambda p: p["kind"] in RANGED[which] and (which != "long column" or p["at"][0]["sheet"] in long)

        paths = [p for p in self.free("scalc", "swriter") if any(map(fits(p), self.places[p]))]
        if not paths:
            raise Bad(f"no {which}")
        path = rng.choice(paths)
        file, changes = self.known["files"][path], [self.change(path, False, looks=which == "two places", fits=fits(path))]
        if which == "two places":
            others = [p for p in self.places[path] if p["kind"] == changes[0]["place"]["kind"] and distance(file, changes[0]["place"], p) > 1]
            if not others:
                raise Bad("no second place")
            changes.append(changes[0] | {"place": rng.choice(others)})
            changes.sort(key=lambda c: json.dumps(c["place"]["at"][0]))
        app = APPS[file["kind"]]
        task = {"what": "range", "range": which, "app": app, "kept_out": False, "functions": [c["function"] for c in changes], "changes": changes, "goal": {"file": path}} | ({"together": True} if which == "two places" else {})
        task = self.started(task, wanted, THIS)
        goal, tested = self.judged(app, path, changes)
        return task | {"goal": goal, "refused": tested}

    def words_task(self, wanted: int) -> Row:
        """A change of a few words, or of one, that have to be found in a text first, and sometimes a second one like it. Some of them stand in other places too."""
        rng = self.rng
        several, single, twice = rng.random() < IN_SEVERAL, self.known["lang"] == "en" and rng.random() < ONE_WORD, self.use == "training" and rng.random() < TWICE
        nth = lambda p: min(p["found"][0], len(NTH_OF_THEM))

        def least_tried() -> Any:
            f = min((FUNCTIONS["swriter", id] for id in FEW_WORDS), key=lambda f: (self.tried["swriter", f.id], rng.random()))
            self.tried["swriter", f.id] += 1
            return f

        def there(path: str, f: Any) -> list[Row]:
            return few_words(self.known["files"][path], [w for w, notes in self.marked.get(path, {}).items() if not f.typed or f.id in notes])

        def change(path: str, f: Any, place: Row) -> Row:
            words = place["at"][0]["words"]
            return {"function": f.id, "place": place, "value": self.marked[path][words][f.id] if f.typed else f.value(rng, self.known, self.known["files"][path], place) if f.value else None}

        f, which = least_tried(), rng.choices(range(1, len(NTH_OF_THEM) + 1), NTH_OF_THEM)[0]
        some = {path: places for path in self.free("swriter") if (places := [p for p in there(path, f) if (p["found"][1] > 1) == several and ("the word “" in p["says"]) == single])}
        some = {path: right for path, places in some.items() if (right := [p for p in places if nth(p) == which])} or some
        if not some:
            raise Bad("no such words")
        path = rng.choice(sorted(some))
        place = rng.choice(some[path])
        file, here, words = self.known["files"][path], *place["at"][0]["paragraphs"][:1], place["at"][0]["words"]
        changes, alone = [], {}
        if twice:
            g = f if not f.typed and rng.random() < 0.5 else least_tried()
            others = [p for p in there(path, g) if p["at"][0]["paragraphs"][0] != here and words not in p["at"][0]["words"] and p["at"][0]["words"] not in words]
            if not others:
                raise Bad("no second place")
            changes = [change(path, f, place), change(path, g, rng.choice(others))]
            if f is g:
                changes[1]["value"], alone = changes[0]["value"], {"together": True}
        elif 1 < len(every := standing(file, words)) == place["found"][1] and rng.random() < COUNTED:
            place = place | {"counted": every.index(here) + 1}
        changes = changes or [change(path, f, place)]
        # A search is opened and closed, and goes on as often as it comes across something else.
        clicks = sum(FUNCTIONS["swriter", c["function"]].clicks + 3 + c["place"]["found"][0] for c in changes)
        task = self.started({"what": "few words", "app": "swriter", "kept_out": False, "functions": [c["function"] for c in changes], "changes": changes, "goal": {"file": path}} | alone, None, THIS, clicks=clicks)
        goal, tested = self.judged("swriter", path, changes)
        return task | {"goal": goal, "refused": tested}

    def formula_task(self, wanted: int) -> Row:
        """A formula, for a whole new column more often than for one cell. Half of the people ask for a formula, and the others only for what they want to see."""
        rng, column = self.rng, self.rng.random() < 0.65
        paths = self.free("scalc")
        if not paths:
            raise Bad("no spreadsheet left")
        path = rng.choice(paths)
        changes = [self.change(path, False, fits=lambda p: p["kind"] in (NEW_COLUMN if column else ("under a column", "beside the table")))]
        task = self.started({"what": "formula", "asked": rng.choice(("formula", "result")), "app": "scalc", "kept_out": False, "functions": [changes[0]["function"]], "changes": changes, "goal": {"file": path}}, wanted)
        goal, tested = self.judged("scalc", path, changes)
        return task | {"goal": goal, "refused": tested}

    def spread_task(self, wanted: int) -> Row:
        """Changes in two files, in parts of them that are not on the screen together. In every file, the one that moves other things comes last."""
        rng, known = self.rng, self.known
        paths = self.free("scalc", "swriter", "simpress")
        if len(paths) < 2:
            raise Bad("no two files left")
        parts: list[tuple[str, str, list[Row]]] = []
        for path, many in zip(rng.sample(paths, 2), rng.choice(SPREAD)):
            file, app, some = known["files"][path], APPS[known["files"][path]["kind"]], []
            for n in range(many):
                away = lambda p: p["kind"] != "corrected cell" and all(distance(file, c["place"], p) > 9 for c in some)
                some.append(self.change(path, False, looks=n < many - 1, fits=away) | {"app": app, "file": path})
            parts.append((app, path, some))
        behind = rng.random() < 0.4
        clicks = sum(FUNCTIONS[a, c["function"]].clicks + 2 for a, _, some in parts for c in some) - 2 + (1 if behind else 3)
        changes = [c for _, _, some in parts for c in some]
        return {"what": "two files", "app": "several", "kept_out": False, "functions": [c["function"] for c in changes], "changes": changes} | self.opened(changes, clicks, wanted, behind, lambda how, seen: not seen) | self.all_judged(parts) | {"seen": False}

    def opened(self, changes: list[Row], clicks: int, wanted: int, behind: bool, fits: Callable[[str, bool], bool]) -> Row:
        """The start of a task with changes in more than one file. With `behind`, the second file is open behind the first one."""
        path, others = changes[0]["file"], [p for c in changes if (p := c.get("file")) and p != changes[0]["file"]]
        options = {how: found for how in BEGINNINGS if (found := begin(self.rng, self.known, path, changes[:1], how)) and fits(how, found[2])}
        some = sorted(how for how, (start, more, _) in options.items() if bucket(more + clicks) == wanted and not any(one["file"] in others for one in start.get("open", ())))
        how = self.beginning(some)
        start, more, seen = options[how]
        if behind and "open" in start:
            start = start | {"open": [{"file": others[0], "at": {}}, *start["open"]]}
        elif behind:
            clicks += 2
        return {"steps": more + clicks, "begins": how, "seen": seen, "start": start}

    def beginning(self, some: list[str]) -> str:
        if not some:
            raise Bad("no beginning with this many steps")
        if (here := [h for h in some if h in THIS]) and self.rng.random() < HERE:
            some = here
        return self.rng.choices(some, [BEGINNINGS[h] for h in some])[0]

    def all_judged(self, parts: list[tuple[str, str, list[Row]]]) -> Row:
        """The goal of changes in several files. The words that are typed belong to the task as a whole."""
        goals = [self.judged(*part) for part in parts]
        typed = [t for goal, _ in goals for t in goal.pop("typed", ())]
        return {"goal": {"parts": [goal for goal, _ in goals]} | ({"typed": typed} if typed else {}), "refused": sum(n for _, n in goals)}

    def work(self, kind: str, path: str, fits: Callable[[Row], bool] = lambda p: True, last: bool = True) -> list[Row]:
        """One thing of this kind in a file, which is one change, two for two places, and up to three numbers from the same other file. Only the last thing in a file may move others."""
        rng, file = self.rng, self.known["files"][path]
        app = APPS[file["kind"]]
        if kind == "all but one":
            first = self.change(path, False, looks=True, fits=lambda p: p.get("but") and fits(p), halves=True)
            place = first["place"]
            return [first | {"place": p, "app": app, "file": path} for p in ({k: v for k, v in place.items() if k != "rest"}, place.get("rest")) if p]
        if kind == "one place":
            return [self.change(path, False, looks=not last, fits=lambda p: p["kind"] != "corrected cell" and fits(p)) | {"app": app, "file": path}]
        long = {t["name"] for t in file.get("tabs", ()) if len(t["rows"]) > LONG}
        good = lambda p: p["kind"] in IN_TABLES[kind] and (kind != "long column" or p["at"][0]["sheet"] in long) and fits(p)
        first = self.change(path, False, looks=kind == "two places", fits=good, only=lambda f: last or f.looks or f.id in STAYS or f.id.startswith("formula"))
        out = [first]
        if kind == "two places":
            others = [p for p in self.places[path] if p["kind"] == first["place"]["kind"] and fits(p) and distance(file, first["place"], p) > 1]
            if not others:
                raise Bad("no second place")
            out = sorted([first, first | {"place": rng.choice(others)}], key=lambda c: json.dumps(c["place"]["at"][0]))
        if kind == "from another file":
            others = [p for p in self.places[path] if p["kind"] == "corrected cell" and p["at"] != first["place"]["at"] and p["corrected"]["path"] == first["value"]["path"]]
            out += [first | {"place": p, "value": p["corrected"]} for p in rng.sample(others, min(len(others), rng.choice((0, 0, 1, 2))))]
        return [c | {"app": app, "file": path} for c in out]

    def possible(self, shares: dict[str, float], *without: str) -> dict[str, float]:
        """These kinds of work, as far as there are files for them."""
        there = {p["kind"] for some in self.places.values() for p in some}
        return {k: share for k, share in shares.items() if k not in without and (k not in IN_TABLES or there & {*IN_TABLES[k]})}

    def more_of(self, last: Row) -> list[Row]:
        """One more thing with the same cells, or with what stands there now."""
        rng, value, place, name = self.rng, last["value"], last["place"], last["function"].removeprefix("formula ")
        app, file, sheet = last["app"], self.known["files"][last["file"]], place["at"][0].get("sheet")
        if place.get("but"):
            return []
        kind = place["kind"]
        if kind in NEW_COLUMN:
            t, cells = next(t for t in file["tabs"] if t["name"] == sheet), place["at"][0]["cells"]
            col, end, tab = re.match("[A-Z]+", cells)[0], t["top"] + len(t["rows"]), f"the new column “{value['heading']}” in the tab “{sheet}”"
            totals = t["below"][0][0] if t.get("below") else ""
            if name in AMOUNTS and (totals or not t.get("below")) and rng.random() < 0.5 and (some := [f for n in OVER if (f := FUNCTIONS.get(("scalc", f"formula {n}")))]):
                f, cell = rng.choice(some), f"{col}{end + 1}"
                where = f"the empty cell in the row “{totals}” at the end of the table, under {tab}" if totals else f"the empty cell right under {tab}"
                total = {"formula": f"={f.id.removeprefix('formula ')}({cells})", "words": f"{OVER[f.id.removeprefix('formula ')]} of this new column", "typed": []}
                # With a total under it, the row for the totals no longer is one of those that may have the formula of the column.
                place["at"] = place["at"][:1]
                return [{"function": f.id, "place": {"kind": "under a column", "at": [{"sheet": sheet, "cells": cell}], "says": where, "holds": ""}, "value": total}]
            if name in PARTS_OF_ONE:
                value.pop("hundred", None)
            kinds = ("results", *(("results that are numbers",) if name in AMOUNTS else ("results that are shares",) * 2 if name in PARTS_OF_ONE else ()))
            place = {"kind": rng.choice(kinds), "at": [{"sheet": sheet, "cells": cells}, {"sheet": sheet, "columns": [col, col]}], "says": f"the cells with the new results in {tab}", "holds": ""}
        elif app == "scalc" and kind in ("under a column", "beside the table", "corrected cell"):
            place = place | {"kind": "results", "says": "the same cell" if kind != "corrected cell" else place["says"]}
        elif kind == "empty cells":
            col = re.match("[A-Z]+", place["at"][0]["cells"])[0]
            under = [p for p in self.places[last["file"]] if p["kind"] == "under a column" and p["at"][0]["sheet"] == sheet and re.match("[A-Z]+", p["at"][0]["cells"])[0] == col]
            return [self.change(last["file"], False, fits=lambda p: p in under)] if under else []
        elif not FUNCTIONS[app, last["function"]].looks:
            return []
        some = [f for (a, id), f in FUNCTIONS.items() if a == app and f.looks and place["kind"] in f.places and family(id) != family(last["function"]) and id not in self.kept_out.get(app, ())]
        if not some:
            return []
        f = rng.choices(some, [x.weight for x in some])[0]
        return [{"function": f.id, "place": place, "value": f.value(rng, self.known, file, place) if f.value else None}]

    def another(self, changes: list[Row], kinds: list[str], together: list[int], last: bool) -> tuple[list[Row], str, int]:
        """The next thing after these, what it is, and how many steps lead there. Half of the time it is about the same cells or words, otherwise about something out of sight: in another tab, far up or down, or in another file."""
        rng, known = self.rng, self.known
        if rng.random() < 0.5 and kinds[-1] not in (*DOUBLE, "the same cells") and (more := self.more_of(changes[-1])):
            return [c | {k: changes[-1][k] for k in ("app", "file")} for c in more], "the same cells", 0
        files_of = {c["file"] for c in changes}
        other = [p for p in self.free("scalc", "swriter", "simpress") if p not in files_of] if len(files_of) < 2 and rng.random() < 0.4 else []
        there, steps = rng.choice(other) if other else changes[-1]["file"], 3 if other else 1
        away = lambda p: all(c["file"] != there or distance(known["files"][there], c["place"], p) > ROWS_SHOWN for c in changes)
        if known["files"][there]["kind"] != "xlsx":
            return self.work("one place", there, away, last), "something else", steps
        # There is only one pair of places in a task, because `together` has room for one.
        some = self.possible(WORK, *(DOUBLE if together else ()))
        kind = rng.choices([*some], [*some.values()])[0]
        return self.work(kind, there, away, last), kind, steps

    def sized(self, changes: list[Row], together: list[int], size: str) -> bool:
        """Whether the last thing alters as much of the picture as wanted. What nobody can see never does."""
        if not self.window:
            return True
        path = changes[-1]["file"]
        try:
            self.measure(path, [c for c in changes if c["file"] == path])
        except Bad:
            return False
        now = sum(changes[n]["alters"] for n in (together if len(changes) - 1 in together else (-1,)))
        return size == ("large" if now >= LARGE else "small" if now < SMALL else "middle")

    def work_task(self, wanted: int, table: bool = True) -> Row:
        """One to three things with a table, or with a document or slides, one after the other."""
        rng, known, what = self.rng, self.known, "table work" if table else "page work"
        # What fails often must not become rare, so whatever there are too few of so far comes first.
        rare = lambda shares: rng.choices([*shares], [max(0.01, share * (self.done[what] + 2) - self.done[what, k]) for k, share in shares.items()])[0]
        first, wanted, size = rare(self.possible(WORK) if table else TEXT_WORK), rare(WORK_LENGTHS if table else TEXT_LENGTHS), rare(SIZES)
        worth = lambda p: any(len(t["rows"]) >= 10 for t in known["files"][p].get("tabs", ()))
        paths = [p for p in self.free(*(("scalc", "swriter") if first == "from another file" else ("scalc",) if table else ("swriter", "simpress"))) if first == "from another file" or not table or worth(p)]
        if not paths:
            raise Bad("no file left")
        path = rng.choice(paths)
        count = rng.choice({1: (1,), 2: (1, 2) if first in ("formula for a column", "type as it is", "from another file") else (2, 2, 3), 3: (2, 3)}[wanted])
        if first in TINY and size != "small":
            wanted, count = max(2, wanted), max(2, count)
        changes, kinds, together, clicks = [], [], [], 0
        for n in range(count):
            last, problem = n == count - 1, "another size is wanted"
            for _ in range(TRIES if last else 1):
                before = deepcopy(changes)
                try:
                    more, kind, steps = self.another(before, kinds, together, last) if n else (self.work(first, path, last=last), first, 0)
                except Bad as why:
                    problem = str(why)
                    continue
                pair = [len(before), len(before) + 1] if kind in DOUBLE and len(more) == 2 else together
                clash = any(a["file"] == b["file"] and a["place"]["at"][0] != b["place"]["at"][0] and "results" not in b["place"]["kind"] and overlap(known["files"][a["file"]], a["place"], b["place"]) for i, b in enumerate(more) for a in (*before, *more[:i]))
                if not clash and (not last or self.sized([*before, *more], pair, size)):
                    break
            else:
                raise Bad(problem)
            changes, kinds, together, clicks = [*before, *more], [*kinds, kind], pair, clicks + steps
        files_of = [*dict.fromkeys(c["file"] for c in changes)]
        clicks += sum(FUNCTIONS[c["app"], c["function"]].clicks + 2 for n, c in enumerate(changes) if n not in together[1:]) - 2 + bool(together)
        clicks -= 4 * (sum(c["function"] == "look up" for c in changes) - ("from another file" in kinds))
        several = len(files_of) > 1
        if not several:
            changes = [{k: v for k, v in c.items() if k not in ("app", "file")} for c in changes]
        formulas = {"asked": rng.choice(("formula", "result"))} if any(c["function"].startswith("formula") for c in changes) else {}
        task = {"what": what, "kinds": kinds, "app": "several" if several else APPS[known["files"][path]["kind"]], "kept_out": False, "functions": [c["function"] for c in changes], "changes": changes} | formulas
        if together:
            task["together"] = True if len(changes) == 2 else together
        # Whoever has selected all but one says neither that nor which one.
        no = THIS if 0 in together or changes[0]["place"].get("but") else ()
        task = task | self.opened(changes, clicks, wanted, rng.random() < 0.4, lambda how, seen: how not in no) if several else self.started(task | {"goal": {"file": path}}, wanted, no, clicks)
        if task["steps"] > LONGEST:
            raise Bad("too long")
        if several:
            task |= self.all_judged([(APPS[known["files"][p]["kind"]], p, [c for c in changes if c["file"] == p]) for p in files_of])
        else:
            goal, tested = self.judged(task["app"], path, changes)
            task |= {"goal": goal, "refused": tested}
        self.done.update((what, *((what, k) for k in (first, wanted, size))))
        return task

    def page_task(self, wanted: int) -> Row:
        return self.work_task(wanted, table=False)

    def near(self, task: Row) -> Row:
        """A second task with the same screen and nearly the same wish, for which another function is needed. Everything but the last thing stays."""
        rng, changes, pair = self.rng, task["changes"], together(task)
        last = pair if len(changes) - 1 in pair else [len(changes) - 1]
        c = changes[last[0]]
        app, path = about(task, c)
        if app == "files" and len(changes) == 1 and (id := files.OTHER_WAY.get(c["function"])):
            other = files.BY_ID[id]
            return task | {"functions": [id], "changes": [c | {"function": id}], "steps": task["steps"] - files.BY_ID[c["function"]].clicks + other.clicks, "goal": {"ways": [files.outcome(self.known, other, c["place"], None)]}}
        if app not in APPS.values():
            raise Bad("only LibreOffice has functions that are so close")
        f, file = FUNCTIONS[app, c["function"]], self.known["files"][path]
        if f.id.startswith("formula"):
            taken = next(t for t in file["tabs"] if t["name"] == c["place"]["at"][0]["sheet"])["headings"]
            some = [(f"formula {name}", value) for name, value in sorted(relatives(rng, self.known["lang"], f.id.removeprefix("formula "), c["value"]).items()) if value.get("heading") not in taken]
        else:
            taken = {family(x["function"]) for n, x in enumerate(changes) if n not in last and x["place"]["at"] == c["place"]["at"]}
            others = [g for (a, id), g in FUNCTIONS.items() if a == app and g is not f and family(id) not in taken and c["place"]["kind"] in g.places and (g.looks or not pair) and id not in self.kept_out.get(app, ()) and close(f, g)]
            some = [(g.id, c["value"] if g.given and g.given == f.given else g.value(rng, self.known, file, c["place"]) if g.value else None) for g in others]
            some = [(id, value) for id, value in some if (value is not None or not FUNCTIONS[app, id].value) and (not id.endswith("Dialog color") or value in colors.INKS)]
        if not some:
            raise Bad("nothing is close to it")
        id, value = rng.choice(some)
        new = [{k: v for k, v in x.items() if k != "alters"} | {"function": id, "value": value} if n in last else x for n, x in enumerate(changes)]
        parts = [(about(task, x)[0], p, [y for y in new if about(task, y)[1] == p]) for p in dict.fromkeys(about(task, x)[1] for x in new) for x in [next(x for x in new if about(task, x)[1] == p)]]
        if len(parts) > 1:
            goals = self.all_judged(parts)
        else:
            goal, tested = self.judged(*parts[0])
            goals = {"goal": goal, "refused": tested}
        return task | {"functions": [x["function"] for x in new], "changes": new, "steps": task["steps"] - f.clicks + FUNCTIONS[app, id].clicks} | goals

    def some_file(self, app: str) -> str:
        return self.rng.choice(sorted(p for p in self.places if APPS[self.known["files"][p]["kind"]] == app))

    def judged(self, app: str, path: str, changes: list[Row]) -> tuple[Row, int]:
        """The goal of changes in one file, and how many wrong solutions it refuses."""
        if any("alters" not in c for c in changes):
            self.measure(path, changes)
        ways = self.ways(path, changes)
        for c in changes if app == "scalc" else ():
            cells = [f"sheet {at['sheet']}.{letter(k)}{r}" for at in c["place"]["at"][:1] for r, k in sorted(cells_of(self.known["files"][path], at) or ())]
            if any(f"{cell}.portions" in self.before[path] for cell in cells) and any(left_behind(self.before[path], self.office.after(self.folder / "home" / path, steps), cells) for steps in ways):
                raise Bad("a part of the words would keep its old look")
        tested = self.wrong(path, changes, ways)
        typed = [str(t) for c in changes if FUNCTIONS[app, c["function"]].typed for t in (c["value"]["typed"] if isinstance(c["value"], dict) else [c["value"]])]
        return {"file": path, "ways": ways} | ({"typed": typed} if typed else {}), tested

    def office_task(self, app: str, wanted: int, kept_out: bool = False) -> Row:
        rng = self.rng
        path = self.some_file(app)
        changes = [self.change(path, kept_out)]
        if changes[0]["function"] == "look up":
            # More numbers from the same file make it longer.
            others = [p for p in self.places[path] if p["kind"] == "corrected cell" and p["at"] != changes[0]["place"]["at"]]
            changes += [{"function": "look up", "place": p, "value": p["corrected"]} for p in rng.sample(others, min(len(others), (0, 0, rng.choice((0, 1)), rng.choice((2, 3)))[wanted]))]
        elif wanted == len(SHARES) - 1:
            changes = [self.change(path, kept_out, looks=True)]
            for _ in range(rng.choice((1, 2))):
                changes.append(self.change(path, kept_out, looks=True, but=tuple(c["place"]["says"] for c in changes)))
            if any(overlap(self.known["files"][path], a["place"], b["place"]) for i, a in enumerate(changes) for b in changes[:i]):
                raise Bad("two changes in the same place")
        task = self.started({"app": app, "functions": [c["function"] for c in changes], "kept_out": kept_out, "changes": changes, "goal": {"file": path}}, wanted)
        goal, tested = self.judged(app, path, changes)
        return task | {"goal": goal, "refused": tested}

    def several_task(self, wanted: int) -> Row:
        """Two changes, each in another program. The second one is among the files, or in a file that is still closed or open behind the first one."""
        rng, known = self.rng, self.known
        app = rng.choices([*AFTER], [PROGRAMS[a] for a in AFTER])[0]
        path = self.some_file(app)
        first = self.change(path, False) | {"app": app, "file": path}
        other = rng.choice(AFTER[app])
        if other == "files":
            path_b, behind = "", False
            second = self.among_files(first)
            action = files.BY_ID[second["function"]]
            clicks = 1 + second["place"]["path"].count("/") + (len(files.meant(second["place"])) if action.what != "folder" else 0) + action.clicks
        else:
            path_b, behind = self.some_file(other), rng.random() < 0.4
            second = self.change(path_b, False) | {"app": other, "file": path_b}
            clicks = (1 if behind else 3) + 1 + FUNCTIONS[other, second["function"]].clicks
        changes = [first, second]
        clicks += FUNCTIONS[app, first["function"]].clicks
        start = self.opened(changes, clicks, wanted, behind, lambda how, seen: how not in THIS)
        goals = [self.judged(app, path, [first])]
        goals.append(self.judged(other, path_b, [second]) if path_b else ({"ways": [files.outcome(known, files.BY_ID[second["function"]], second["place"], second["value"])]} | ({"typed": [second["value"]]} if files.BY_ID[second["function"]].typed else {}), 1))
        typed = [t for goal, _ in goals for t in goal.pop("typed", ())]
        return {"app": "several", "functions": [c["function"] for c in changes], "kept_out": False, "changes": changes, "goal": {"parts": [goal for goal, _ in goals]} | ({"typed": typed} if typed else {}), "refused": sum(n for _, n in goals)} | start | {"seen": False}

    def among_files(self, first: Row) -> Row:
        """What happens to a file or a folder that the first change has nothing to do with. The note in which a number was looked up is not needed any more."""
        rng, known = self.rng, self.known
        note = first["value"]["path"] if first["function"] == "look up" and first["value"]["which"] == "new" else ""
        action = rng.choices(some := [a for a in files.ACTIONS if a.what == "file" or not note and "trash" not in a.what], [a.weight for a in some])[0]
        needed = {first["file"], *(first["value"][k] for k in ("path",) if isinstance(first["value"], dict) and k in first["value"])}
        places = [p for p in files.places(known) if p["kind"] == action.what and (p["path"] == note if note else not any(n == q or n.startswith(f"{q}/") for n in needed for q in files.meant(p)))]
        if not places:
            raise Bad("no place")
        place = rng.choice(places)
        value = action.value(rng, known, files.meant(place)[0]) if action.value else None
        if action.value and value is None:
            raise Bad("no value")
        return {"function": action.id, "place": place, "value": value, "app": "files"}

    def at_home(self, known: Row, action: files.Action, but: tuple[str, ...] = ()) -> Row:
        """A change with a file or a folder that has nothing to do with these paths."""
        some = [p for p in files.places(known) if p["kind"] == action.what and not any(a == b or a.startswith(f"{b}/") or b.startswith(f"{a}/") for a in files.meant(p) for b in but)]
        if not some:
            raise Bad("no place")
        place = self.rng.choice(some)
        value = action.value(self.rng, known, files.meant(place)[0]) if action.value else None
        if action.value and value is None:
            raise Bad("no value")
        if action.given.startswith("the path") and any(value == b or value.startswith(f"{b}/") for b in but):
            raise Bad("the changes get in each other's way")
        return {"function": action.id, "place": place, "value": value}

    def home_task(self, wanted: int) -> Row:
        """One thing in the file manager, two with the same file or folder, or several with different ones."""
        rng, known = self.rng, self.known | {"trash": []}
        some_action = lambda among: rng.choices(among, [a.weight for a in among])[0]
        count, action = rng.choice(((1,), (1,), (1, 2, 2, 2), (2, 2, 3))[wanted]), some_action(files.ACTIONS)
        if "trash" in action.what:
            known["trash"] = rng.sample([p for p, f in known["files"].items() if f["kind"] not in APPS], 3)
        changes = [self.at_home(known, action)]
        belong = count == 2 and action.id in files.NEXT and rng.random() < 0.7
        if belong and action.id == "view.new-folder":
            folder = f"{changes[0]['place']['path']}/{changes[0]['value']}"
            changes.append(self.at_home(known, files.BY_ID["view.cut"]) | {"value": folder})
        elif belong:
            second = files.BY_ID[rng.choice(files.NEXT[action.id])]
            place = files.next_place(changes[0], second)
            value = second.value(rng, known, place["path"]) if second.value else None
            if second.value and (value is None or second.typed and value == changes[0]["value"]):
                raise Bad("no value")
            changes.append({"function": second.id, "place": place, "value": value})
        while len(changes) < count:
            touched = tuple(p for c in changes for p in (*files.meant(c["place"]), *([c["value"]] if files.BY_ID[c["function"]].given.startswith("the path") else [])))
            changes.append(self.at_home(known, some_action([a for a in files.ACTIONS if "trash" not in a.what or known["trash"] and a.what == "in the trash"]), touched))
        goal, typed = files.after_all(known, changes), [c["value"] for c in changes if files.BY_ID[c["function"]].typed]
        if goal is None or len({*typed}) < len(typed):
            raise Bad("the changes get in each other's way")
        ways = [goal]
        if belong and action.id == "view.rename":
            # It may just as well be moved first.
            ways = [goal | {f"files {changes[1]['value']}/{Path(changes[0]['place']['path']).name}": None}]
        task = {"app": "files", "functions": [c["function"] for c in changes], "changes": changes, "goal": {"ways": ways} | ({"typed": typed} if typed else {}), "refused": 1, "trash": known["trash"]}
        return self.started(task, wanted, () if belong or count == 1 else THIS)

    def delete_task(self, wanted: int) -> Row:
        """Something goes to the trash or is gone for good. `near` asks for the other one."""
        known = self.known | {"trash": []}
        action = files.BY_ID[self.rng.choice(("view.move-to-trash", "view.delete-permanently-menu-item")) + self.rng.choices(("", " folder", " several"), (3, 1, 1.5))[0]]
        change = self.at_home(known, action)
        task = {"app": "files", "functions": [action.id], "changes": [change], "goal": {"ways": [files.outcome(known, action, change["place"], None)]}, "refused": 1}
        return self.started(task, wanted)

    def switch_task(self, app: str, wanted: int) -> Row:
        picked, start = switches.pick(self.rng, app, self.rng.choice(((1,), (1,), (1, 2, 2), (3, 4))[wanted]))
        changes = [{"function": s.id, "place": s.place, "value": value} for s, value in picked]
        kept = {"settings": switches.LIGHT | start} if app == "settings" else {"preferences": start} if start else {}
        return self.started({"app": app, "asked": self.rng.choice(("name", "state")), "functions": [s.id for s, _ in picked], "changes": changes, "goal": {"ways": [switches.goal(picked)]}, "refused": 1, "start": kept}, wanted)

    def web_task(self, wanted: int) -> Row:
        """One to three things with the bookmarks, the history or the downloads of the web browser."""
        rng, known = self.rng, self.known
        if not wanted or "web" not in known:
            raise Bad("hardly anything there takes only one step, and there has to be something to remember")
        web, changes = browsing.remembered(rng, known), []
        for _ in range(rng.choice(((1,), (1,), (1, 2, 2), (2, 3, 3))[wanted])):
            fresh = changes and changes[-1]["function"] == "Bookmarks: Add new folder" and rng.random() < 0.6
            some = [a for a in browsing.ACTIONS if a.id in ("Bookmarks: Add new bookmark", "Bookmarks: Copy")] if fresh else browsing.ACTIONS
            action = rng.choices(some, [a.weight for a in some])[0]
            here = [p for p in browsing.places(web, known["lang"]) if p["kind"] == action.what]
            if fresh and action.what == "folder":
                here = [browsing.just_made(changes[-1])]
            if not here:
                raise Bad("no place")
            place = rng.choice(here)
            value = browsing.path_of(changes[-1]) if fresh and action.what != "folder" else action.value(rng, known, web, place) if action.value else None
            if action.value and value is None:
                raise Bad("no value")
            changes.append({"function": action.id, "place": place, "value": value})
        if browsing.clash(web, changes):
            raise Bad("the changes get in each other's way")
        typed = [w for c in changes for w in browsing.typed(c, known["lang"])]
        if len({*typed}) < len(typed):
            raise Bad("the same words twice")
        goal = {"ways": browsing.goals(web, changes)} | ({"typed": typed} if typed else {})
        return self.started({"app": "browsing", "functions": [c["function"] for c in changes], "changes": changes, "goal": goal, "refused": 1, "start": {"web": web}}, wanted)

    def terminal_task(self, wanted: int) -> Row:
        """One to three things that are done by typing commands."""
        rng, known = self.rng, self.known
        if wanted < 2 or "texts" not in known:
            raise Bad("a command, a look at what has come of it and the Enter key after each of them are four steps, and there have to be texts")
        places, changes = terminal.places(known), []
        some = lambda place, action: action.value(rng, known, place)
        for _ in range(1 if wanted == 2 else rng.choice((1, 2, 3))):
            action = rng.choices(terminal.ACTIONS, [a.weight for a in terminal.ACTIONS])[0]
            here = [p for p in places if p["kind"] == action.what]
            if not here or (value := some(place := rng.choice(here), action)) is None:
                raise Bad("no place or no value")
            changes.append({"function": action.id, "place": place, "value": value})
        typed = [w for c in changes for w in terminal.words(c)]
        if len({*typed}) < len(typed):
            raise Bad("the same words twice")
        first = [terminal.ways([c])[0][0] for c in changes]
        try:
            steps = self.shell.after(self.folder / "home", [first[: n + 1] for n in range(len(first))])
            found = self.shell.after(self.folder / "home", terminal.ways(changes))
        except ValueError as problem:
            raise Bad(str(problem)) from None
        if terminal.clash(changes, steps):
            raise Bad("the changes get in each other's way")
        goals = terminal.goals(changes, found)
        near = [changes[:n] + [c | {"place": p, "value": v}] + changes[n + 1 :] for n, c in enumerate(changes) for action in [terminal.BY_ID[c["function"]]] for p in [rng.choice([p for p in places if p["kind"] == action.what])] for v in [some(p, action)] if v is not None and (p, v) != (c["place"], c["value"])]
        refused = 0
        for wrong in ([], *(changes[:n] + changes[n + 1 :] for n in range(len(changes)) if len(changes) > 1), *near):
            try:
                there = self.shell.after(self.folder / "home", [[terminal.ways([c])[0][0] for c in wrong]])[0]
            except ValueError:
                continue
            if any({*there} == {*goal} and all(same(k, there[k], v["is"] if isinstance(v, dict) and "is" in v else v) for k, v in goal.items()) for goal in goals):
                raise Bad("another way to do it cannot be told from it")
            refused += 1
        return self.started({"app": "terminal", "functions": [c["function"] for c in changes], "changes": changes, "goal": {"ways": goals, "typed": typed}, "refused": refused}, wanted)

    def started(self, task: Row, wanted: int | None, but: tuple[str, ...] = (), clicks: int | None = None) -> Row:
        """The task with a beginning from which it takes as many steps as wanted, if that matters. `clicks` is how many it takes from where the first change can be made, if that is known."""
        changes, trash = task["changes"], task.pop("trash", None) or task.get("start", {}).get("trash", [])
        kept = {k: v for k, v in task.get("start", {}).items() if k in ("settings", "preferences", "web")} | ({"trash": trash} if trash else {})
        if task["app"] in SWITCHED:
            picked = [(switches.BY_ID[task["app"], c["function"]], c["value"]) for c in changes]
            clicks = sum(s.clicks for s, _ in picked) + switches.between(picked)
            options = switches.begin(self.rng, picked, lambda: self.rng.choice(sorted(self.places)))
        elif task["app"] == "terminal":
            options = terminal.begin(self.rng, self.known, changes, lambda: self.rng.choice(sorted(self.places)))
            commands = {how: terminal.commands(self.rng, changes, start) for how, (start, _, _) in options.items()}
            clicks, options = 0, {how: (start, more + sum(1 + ("type" in c) for c in commands[how]), seen) for how, (start, more, seen) in options.items()}
        elif task["app"] == "browsing":
            clicks, options = browsing.further(changes), browsing.begin(self.rng, kept["web"], changes, lambda: self.rng.choice(sorted(self.places)))
        elif task["app"] == "files":
            action = files.BY_ID[changes[0]["function"]]
            clicks, options = action.clicks + files.further(changes), begin_files(self.rng, self.known, action, changes[0]["place"])
        else:
            if clicks is None:
                clicks = sum(FUNCTIONS[task["app"], c["function"]].clicks for c in changes) + (2 if changes[0]["function"] != "look up" else -2) * (len(changes) - 1)
                if task.get("together"):
                    clicks = FUNCTIONS[task["app"], changes[0]["function"]].clicks + 1
            options = {how: found for how in BEGINNINGS if (found := begin(self.rng, self.known, task["goal"]["file"], changes, how))}
        some = sorted(how for how, (_, more, _) in options.items() if how not in but and wanted in (None, bucket(more + clicks)))
        how = self.beginning(some)
        start, more, seen = options[how]
        typed = {"commands": commands[how]} if task["app"] == "terminal" else {}
        return task | {"steps": more + clicks, "begins": how, "seen": seen, "start": start | kept} | typed

    def again(self, task: Row, wanted: int) -> Row:
        """The same request from another beginning, if it makes sense there: what names no file needs the file in front."""
        if task["app"] == "several":
            raise Bad("one beginning is enough")
        if task["app"] in (*SWITCHED, "browsing", "terminal"):
            return self.started(task, wanted, (task["begins"],)) | {"id": f"{task['id']}-again", "same_request": task["id"]}
        in_front = {"files": ("shown", *THIS)}.get(task["app"], ("shown", "elsewhere", "far", "dialog", *THIS))
        if task["begins"] in THIS or task["app"] == "files" and task["begins"] == "shown":
            raise Bad("it only makes sense there")
        but = [how for how in BEGINNINGS if how not in in_front] if task["begins"] in in_front else []
        return self.started(task, wanted, (*THIS, task["begins"], *but)) | {"id": f"{task['id']}-again", "same_request": task["id"]}


def family(id: str) -> Any:
    """What two functions have in common of which the second one takes back the first."""
    return next((n for n, some in enumerate(SAME_KIND) if id.startswith(some)), id)


def close(f: Any, g: Any) -> bool:
    """Whether two functions are in the same menu, get the same kind of value, or begin with the same word there."""
    (menu, name), (other, called) = (MENUS.get((x.app, x.id.split()[0]), (x.id, x.id)) for x in (f, g))
    return menu == other or bool(f.given) and f.given == g.given or name.split()[0] == called.split()[0]


def in_halves(changes: list[Row]) -> list[list[Row]]:
    """The changes one by one, but what comes before and what comes after the one thing that is left out together."""
    out: list[list[Row]] = []
    for c in changes:
        if c["place"].get("after"):
            out[-1].append(c)
        else:
            out.append([c])
    return out


def moved(steps: list[Row]) -> list[Row]:
    """These steps, with every paragraph counted as it is by then: a picture with a line of its own has moved those below it down by one."""
    out, pictures = [], []
    for step in steps:
        if isinstance(some := step["at"].get("paragraphs"), list):
            step = step | {"at": step["at"] | {"paragraphs": [n + sum(p < n for p in pictures) for n in some]}}
            pictures += [some[1]] if step.get("name") == "picture" and step["args"].get("below") else []
        out.append(step)
    return out


def elsewhere_too(file: Row, at: Row) -> list[Row]:
    """The same words in other paragraphs, as they are written there."""
    words, out = at["words"].casefold(), []
    for n in dict.fromkeys(found(file, words)):
        text = file["blocks"][n].get("words", "")
        if n != at["paragraphs"][0] and len(text.casefold()) == len(text) and (k := text.casefold().find(words)) >= 0:
            out.append({"paragraphs": [n, n], "words": text[k : k + len(words)]})
    return out


def alike(function: str, value: Any) -> list[Any]:
    """The value, and others that nobody could tell from it: capitals of a word that is only heard, standing bars where only bars are asked for, five percent as 0.05 or as 5, weeks that begin on another day, and a picture that has a line of its own or not."""
    if function == "SearchDialog":
        return [value, *(value | {"replace": v} for v in {value["replace"].lower(), value["replace"].capitalize()} - {value["replace"]})]
    if function == "InsertObjectChart" and value["type"] == "bar":
        return [value, value | {"type": "column"}]
    if function == "formula growth" and "hundred" in value:
        return [value, value | {"formula": value["hundred"]}]
    if isinstance(value, dict) and "also" in value:
        return [value, *(value | {"formula": formula} for formula in value["also"])]
    if function == "no CommonAlignHorizontalCenter":
        # The button for the middle takes it back as well.
        return [value, "the same button"]
    return [value, value | {"below": True}] if function == "InsertGraphic" else [value]


def gives_nothing(outcome: Row) -> bool:
    """Whether a new formula gives an error or an empty cell with the numbers and words that stand there."""
    return any(isinstance(now, dict) and "formula" in now and not isinstance(was, dict) and (now["formula"][0] == "" or str(now["formula"][0]).startswith("error ")) for was, now in outcome.values())


def cells_of(file: Row, at: Row) -> set[tuple[int, int]] | None:
    """The cells of a sheet that a place covers, without anything beyond the table."""
    t = next(t for t in file["tabs"] if t["name"] == at["sheet"])
    last, wide = t["top"] + len(t["rows"]), len(t["headings"])
    if "rows" in at:
        return {(r, c) for r in range(at["rows"][0], at["rows"][1] + 1) for c in range(wide)}
    if "columns" in at:
        return {(r, c) for r in range(1, last + 1) for c in range(column(at["columns"][0]), column(at["columns"][1]) + 1)}
    if "cells" not in at:
        return None
    a, _, b = at["cells"].partition(":")
    (ca, ra), (cb, rb) = (re.fullmatch(r"([A-Z]+)(\d+)", x).groups() for x in (a, b or a))
    return {(r, c) for r in range(int(ra), min(int(rb), last) + 1) for c in range(column(ca), min(column(cb), wide - 1) + 1)}


def money(file: Row, place: Row) -> bool:
    """Whether the headings say that all these numbers are amounts of money."""
    heads = next(t for t in file["tabs"] if t["name"] == place["at"][0]["sheet"])["headings"]
    names = [heads[c] for c in {c for _, c in cells_of(file, place["at"][0]) or ()} if c < len(heads)]
    return bool(names) and all(MONEY.search(name) and not NO_MONEY.search(name) for name in names)


def one_for_all(file: Row, place: Row) -> bool:
    """Whether somebody could want the same in all of these cells: the others are still empty, or it is one of a few words that come again and again in their column. Names and numbers would be lost."""
    t = next(t for t in file["tabs"] if t["name"] == place["at"][0]["sheet"])
    cells = sorted(cells_of(file, place["at"][0]))
    here, c = [t["rows"][r - t["top"] - 1][c] for r, c in cells], cells[0][1]
    words = [row[c] for row in t["rows"] if row[c] != ""]
    return all(v in ("", here[0]) for v in here) or c > 0 and all(isinstance(w, str) for w in words) and 2 * len({*words}) <= len(words)


def spills(file: Row, at: Row) -> bool:
    """Whether the letter of a column also selects the title above the table, or what stands below it."""
    if "columns" not in at:
        return False
    t = next(t for t in file["tabs"] if t["name"] == at["sheet"])
    a, b = map(column, at["columns"])
    return bool(t["title"]) and a == 0 or "source" in file and t["top"] > 1 or any(v != "" for row in t.get("below", ()) for v in row[a : b + 1])


def almost(file: Row, at: Row) -> list[Row]:
    """What somebody selects who stops too early or goes too far: one row or paragraph less or more, or only the part of a long column that is on the screen."""
    for key in ("rows", "paragraphs"):
        if key in at and at[key] != "all" and at[key][0] < at[key][1]:
            a, b = at[key]
            return [at | {key: [a, b - 1]}] + ([at | {key: [a, b + 1]}] if key == "rows" or b + 1 < len(file["blocks"]) and "words" in file["blocks"][b + 1] else [])
    if "sheet" not in at:
        return []
    out, t = [], next(t for t in file["tabs"] if t["name"] == at["sheet"])
    if "columns" in at:
        a, b = at["columns"]
        out += [at | {"columns": [a, letter(column(b) - 1)]}] if a != b else []
        return out + ([{"sheet": at["sheet"], "cells": f"{a}{t['top']}:{b}{ROWS_SHOWN - 5}"}] if len(t["rows"]) > LONG else [])
    if m := re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", at.get("cells", "")):
        a, first, b, last = m[1], int(m[2]), m[3], int(m[4])
        out += [at | {"cells": f"{a}{first}:{b}{n}"} for n in (last - 1, *([min(last - 2, first + ROWS_SHOWN)] if last - first > LONG else [])) if n > first]
        out += [at | {"cells": f"{a}{first}:{letter(column(b) - 1)}{last}"}] if a != b else []
    return out


def column(letters: str) -> int:
    return sum((ord(x) - 64) * 26**i for i, x in enumerate(reversed(letters))) - 1


def distance(file: Row, a: Row, b: Row) -> float:
    """How far two places are from each other: in rows and columns, in slides that count for ten each, or in lines of a text."""
    x, y = a["at"][0], b["at"][0]
    if file["kind"] == "xlsx":
        if x["sheet"] != y["sheet"]:
            return 99
        one, other = cells_of(file, x), cells_of(file, y)
        if not one or not other:
            return 0
        apart = lambda i: max(min(p[i] for p in other) - max(p[i] for p in one), min(p[i] for p in one) - max(p[i] for p in other))
        return max(apart(0), apart(1))
    if file["kind"] == "pptx":
        return 10 * abs(x["slide"] - y["slide"]) if a["kind"] != "all slides" != b["kind"] else 0
    if "table" in x or "table" in y or "all" in (x["paragraphs"], y["paragraphs"]):
        return 0
    return max(y["paragraphs"][0] - x["paragraphs"][1], x["paragraphs"][0] - y["paragraphs"][1])


def overlap(file: Row, a: Row, b: Row) -> bool:
    """Whether two changes of the looks would get in each other's way."""
    x, y = a["at"][0], b["at"][0]
    if file["kind"] == "xlsx":
        return x["sheet"] == y["sheet"] and bool((cells_of(file, x) or set()) & (cells_of(file, y) or set()))
    if file["kind"] == "pptx" or "table" in x or "table" in y:
        return x == y
    return "all" in (x["paragraphs"], y["paragraphs"]) or x["paragraphs"][0] <= y["paragraphs"][1] and y["paragraphs"][0] <= x["paragraphs"][1]


# How it is said and understood.


def about(task: Row, change: Row) -> tuple[str, str | None]:
    """The program and the file that a change is about. In a task with several of them, the change says it."""
    return change.get("app", task["app"]), change.get("file", task["goal"].get("file"))


def together(task: Row) -> list[int]:
    """Which two of the changes are one and the same for two places. In a task that is about nothing else, `together` is only true."""
    pair = task.get("together")
    return [0, 1] if pair is True else pair or []


def units(task: Row) -> list[list[int]]:
    """The changes one by one, and the two for two places as one."""
    out: list[list[int]] = []
    for n in range(len(task["changes"])):
        if n in together(task)[1:]:
            out[-1].append(n)
        else:
            out.append([n])
    return out


def swapped(task: Row) -> bool:
    """Whether the request names its things in another order than the one in which they are done."""
    def names(says: str) -> set[str]:
        slides = [n for x in re.findall(r"slide (\d+)", says) for n in (*(f"slide {spoken.number(int(x), 'en')}", f"第{spoken.number(int(x), 'zh')}页", f"第{spoken.number(int(x), 'zh')}张"),)]
        quoted = [x for name in re.findall("“(.*?)”", says) for x in (name, Path(name).stem)]
        return {norm(x) for x in (*quoted, *slides, *(w for wide, words in WIDE.items() if wide in says for w in words))} - {""}

    said, at = norm(task["request"]), 0
    called = [{x for i in u for x in names(task["changes"][i]["place"]["says"])} for u in units(task)]
    for n, some in enumerate(called):
        others = [y for m, other in enumerate(called) if m != n for y in other]
        there = sorted(said.find(x) for x in some if len(x) > 1 and x in said and not any(x in y or y in x for y in others))
        if there and there[-1] < at:
            return True
        at = min((m.start() for x in some for m in re.finditer(re.escape(x), said) if m.start() >= at), default=at) if not there else next(x for x in there if x >= at)
    return False


def notes(task: Row) -> str:
    """Every change as what is so afterwards."""
    out, changes = [], [*task["changes"]]
    if pair := together(task):
        one, other = (changes[n]["place"]["says"].strip() for n in pair)
        changes[pair[0]] = changes[pair[0]] | {"place": {"says": one if one == other else SAY["together"].format(one=one, other=other)}}
        changes.pop(pair[1])
    for c in changes:
        app, path = about(task, c)
        if app in SWITCHED:
            s = switches.BY_ID[app, c["function"]]
            out.append(f"- {c['place']['says']} {s.does(c['value'])}{f' ({s.about})' if s.about else ''}")
            continue
        if app == "browsing":
            out.append(f"- {c['place']['says']}: {browsing.told(c)}")
            continue
        if app == "terminal":
            out.append(f"- {c['place']['says']}: {terminal.told(c)}")
            continue
        f = files.BY_ID[c["function"]] if app == "files" else FUNCTIONS[app, c["function"]]
        where = SAY["in_file"].format(name=Path(path).stem) if task["app"] == "several" and path else ""
        so = f.does.format(value=c["value"]) if app == "files" else SAY["result"]["column" if "heading" in c["value"] else "cell"].format(**c["value"]) if task.get("asked") == "result" and c["function"].startswith("formula") else does(f, c["value"])
        out.append(f"- {where}{c['place']['says'].strip()}: {so}")
    return "\n".join(out)


def table(t: Row, places: list[Row], brief: int) -> str:
    top, last, (first, near, other) = t["top"], t["top"] + len(t["rows"]), LEFT[brief]
    rows = {n: row for n, row in enumerate(t["rows"], top + 1)}
    here = [at for at in places if at.get("sheet") == t["name"]]
    if len(rows) > first + 30:
        ends = [int(n) for at in here if "columns" not in at for n in (at.get("rows") or re.findall(r"(?<=[A-Z])\d+", at.get("cells", "")))]
        some = random.Random(t["name"]).sample(range(top + first, last - 10), 3)
        seen = {*range(top + 1, top + first + 1), *(m for n in ends for m in range(n - near, n + near + 1)), *(m for n in some for m in range(n, n + other)), last - 2, last - 1, last}
        rows = {n: rows[n] for n in sorted(seen) if n in rows}
    if brief == 2 and not here:
        rows = {}
    # The letters stand at the headings, because a model loses count of the columns.
    out, before = [f"1 | {t['title']}"] if t["title"] else [], top
    for n, row in {top: [f"{letter(c)}: {h}" for c, h in enumerate(t["headings"])], **rows}.items():
        out += ["..."] * (n > before + 1) + [f"{n} | {' | '.join(f'{v:.6g}' if isinstance(v, float) else cut(v, 40) for v in row)}"]
        before = n
    more = [f"{n} | {' | '.join(map(str, row))}" for n, row in enumerate(t.get("below", ()), last + 1)]
    return "\n".join([*out, *["..."] * (before < last), *more, f"{last + 1 + len(more)} | empty from here on"])


def paragraphs(file: Row, places: list[Row], brief: int) -> list[str]:
    """Of a long text only the parts with the places are there in full, and of a very long one only what is next to them."""
    out, nth, point, part, parts = [], 0, 0, 0, []
    for n, b in enumerate(file["blocks"]):
        part += "style" in b
        parts.append(part)
        if "table" in b:
            out.append(f"{n}: a table\n" + "\n".join(f"row {r}: {' | '.join(map(str, row))}" for r, row in enumerate(b["table"], 1)))
            continue
        nth, point = (0, 0) if "style" in b else (nth, point + 1) if "list" in b else (nth + 1, 0)
        out.append(f"{n} ({b['style'].lower() if 'style' in b else f'point {point} of a list with {LISTS[b['list']]}' if 'list' in b else f'paragraph {nth} of this part'}): {b['words']}")
    ends = [at["paragraphs"] for at in places if isinstance(at.get("paragraphs"), list)]
    full = lambda n: "style" in file["blocks"][n] or any(a - 2 <= n <= b + 2 or brief == 1 and parts[n] in parts[a : b + 1] for a, b in ends)
    return [x if not brief or full(n) else cut(x, 60) for n, x in enumerate(out)]


def shows(path: str, file: Row, places: list[Row]) -> str:
    """The contents of a file with the numbers by which the reading model names a place, shortened as far as it takes, and with what stands out in it."""
    looks = f"\n\nHow it looks: {' '.join(file['looks'])}" if file.get("looks") else ""
    if file["kind"] == "pptx":
        return f"The presentation “{path}”:\n" + "\n".join(f"{n} title: {s['title']}\n{n} text: {' / '.join(s.get('points') or [s.get('subtitle', '')])}" for n, s in enumerate(file["slides"], 1)) + looks
    for brief in range(len(LEFT)):
        extent = lambda t: f"headings in row {t['top']}, entries in rows {t['top'] + 1} to {t['top'] + len(t['rows'])}{(', and the row for the totals below them' if t['below'][0][0] else ', and something else after an empty row') if t.get('below') else ''}"
        out = "\n\n".join(f"The spreadsheet “{path}”, tab “{t['name']}”, {extent(t)}:\n{table(t, places, brief)}" for t in file["tabs"]) if file["kind"] == "xlsx" else "\n".join([f"The document “{path}”:", *paragraphs(file, places, brief)])
        # Models cut words into pieces of a few letters, but take digits and Chinese characters one by one.
        if sum(0.3 if c.isalpha() and c < "\u2e80" or c == " " else 1 for c in out) < TOKENS_READ:
            break
    return out + looks


def pages(app: str, start: Row) -> str:
    """All pages of the settings with what is on them and how it is at the start."""
    now, out = {k: v for kind in ("settings", "preferences") for k, v in start.get(kind, {}).items()}, []
    for page in dict.fromkeys(s.page for s in switches.SWITCHES if s.app == app):
        out.append(f"{switches.WHERE[app].removeprefix('in ')}, page “{page}”:")
        out += [f"- “{s.name}”{f', {s.group}' if s.group else ''}{f' ({s.about})' if s.about else ''}: {s.now(now)} (choices: {', '.join(s.options)})" for s in switches.SWITCHES if (s.app, s.page) == (app, page)]
    return "\n".join(out)


def computer(known: Row, task: Row) -> str:
    if task["app"] in SWITCHED:
        return pages(task["app"], task["start"])
    if task["app"] == "browsing":
        return browsing.listing(task["start"]["web"])
    listing = "Files and folders on the computer:\n" + "\n".join(files.paths(known | {"trash": task["start"].get("trash", [])}))
    if task["app"] == "terminal":
        return listing + terminal.listing(known, task["changes"])
    if task["app"] == "files":
        return listing + ("\n\nIn the trash:\n" + "\n".join(task["start"]["trash"]) if task["start"].get("trash") else "")
    paths = [p for c in task["changes"] for p in (about(task, c)[1], c["value"]["path"] if c["function"] == "look up" else None) if p]
    places = lambda path: [c["place"]["at"][0] for c in task["changes"] if about(task, c)[1] == path and "at" in c["place"]]
    return "\n\n".join([listing, *(shows(path, known["files"][path], places(path)) for path in dict.fromkeys(paths))])


def named(file: Row, place: Row) -> tuple[str, set[str]]:
    """The tab, and the ways in which the reading model may name this place."""
    at, kind = place["at"][0], place["kind"]
    if file["kind"] == "xlsx":
        t = next(t for t in file["tabs"] if t["name"] == at["sheet"])
        if kind in (*NEW_COLUMN, "under a column"):
            col, row = re.match(r"([A-Z]+)(\d+)", at["cells"]).groups()
            # Nothing else is in this column, or below it.
            return at["sheet"], {col, *(f"{col}{n}" for n in (range(1, int(row) + 1) if kind in NEW_COLUMN else (int(row), int(row) + 1)))}
        if kind == "empty cells":
            return at["sheet"], {re.match("[A-Z]+", at["cells"])[0]}
        first, last = t["top"] + 1, t["top"] + len(t["rows"])
        if kind in RESULTS:
            (a, _, b), col = at["cells"].partition(":"), re.match("[A-Z]+", at["cells"])[0]
            return at["sheet"], {col, at["cells"], f"{col}{first - 1}:{b}"} if b else {a}
        if kind.startswith("rest of"):
            a, b = at["cells"].split(":")
            return at["sheet"], {at["cells"], f"{a}:{b.rstrip('0123456789')}"}
        if kind.startswith("some columns"):
            a, b = at["columns"]
            return at["sheet"], {f"{a}:{b}", *([a] if a == b else []), *(f"{a}{x}:{b}{y}" for x in (1, first - 1, first) for y in (last, last + len(t.get("below", ()))))}
        if kind in ("tab", "tabs", "table", "list", "headings and above", "pivot source"):
            return "" if kind == "tabs" else at["sheet"], {"*"}
        if "columns" in at or kind in ("sorted column", "notes"):
            col = at["columns"][0] if "columns" in at else re.match("[A-Z]+", at["cells"])[0]
            return at["sheet"], {col}
        if place.get("but") and "rows" in at:
            # Whether the row with the headings belongs to all rows is left open.
            a, b = at["rows"]
            return at["sheet"], {f"{x}:{b}" for x in ((a, first - 1) if a == first else (a,))} | ({str(a)} if a == b else set())
        if "rows" in at or kind in ("header", "title row"):
            a, b = at.get("rows") or [int(re.search(r"\d+", at["cells"])[0])] * 2
            return at["sheet"], {str(a)} if a == b else {f"{a}:{b}"}
        if kind == "chart columns":
            (a, top), (b, last) = (re.fullmatch(r"([A-Z]+)(\d+)", x).groups() for x in at["cells"].split(":"))
            return at["sheet"], {at["cells"], f"{a}:{b}", f"{a}{int(top) + 1}:{b}{last}", f"{a},{b}"}
        return at["sheet"], {at["cells"]} | ({"1", f"A1:{letter(len(t['headings']) - 1)}1"} if kind == "title" else set())
    if file["kind"] == "pptx":
        n = at["slide"] + 1
        return "", {"*"} if kind == "all slides" else {f"{n} title"} if kind.startswith("slide title") else {f"{n} text"} if kind.startswith("slide body") else {str(n)}
    if at.get("paragraphs") == "all":
        return "", {"*"}
    if "table" in at:
        i = next(i for i, b in enumerate(file["blocks"]) if "table" in b)
        letters, row = re.match(r"([A-Z]+)(\d+)", at["cells"]).groups()
        return "", {"table", str(i)} if kind == "whole table" else {f"row {row}, column {ord(letters) - 64}"} if kind == "corrected cell" else {f"row {row}"} if kind == "table row" else {f"row {row}, cells 1-2"} if kind == "cells of a table" else {f"column {ord(letters) - 64}"}
    a, b = at["paragraphs"]
    everything = kind.endswith("list") and all("style" in x or not x.get("words") for n, x in enumerate(file["blocks"]) if not a <= n <= b)
    return "", {f"{a} {norm(at['words'])}"} if "words" in at else {str(a)} if a == b else {f"{a}-{b}", *(["all"] * everything)}


def understood(file: Row, place: Row, where: str) -> str:
    """The place as the reading model wrote it, in the form of `named`."""
    kind = place["kind"]
    # The reading model copies these two words from what it was told.
    where = re.sub(r"^(\d+)\W+some words\b\W*", r"\1 ", where.strip()).strip()
    if kind in ("slide", "later slide") and (m := re.fullmatch(r"(?:slide )?(\d+)\W+(?:title|text)", where.lower())):
        return m[1]
    if kind == "table column" and (m := re.search(r"(?:column|cells?) (\d+)(?!\W*-\W*(?!\1\b)\d)", where)):
        return f"column {m[1]}"
    if kind == "corrected cell" and file["kind"] == "docx" and (m := re.search(r"row (\d+)\W+(?:column|cell) (\d+)", where)):
        return f"row {m[1]}, column {m[2]}"
    if kind == "cells of a table" and (m := re.search(r"row (\d+)\W+cells? 1\D+2\b", where)):
        return f"row {m[1]}, cells 1-2"
    if file["kind"] == "xlsx":
        cells = where.upper().replace("$", "").replace("-", ":")
        if kind in NEW_COLUMN and (m := re.fullmatch(r"([A-Z]+)\d*(?::\1\d*)?", cells)) and column(m[1]) > column(first := re.match("[A-Z]+", place["at"][0]["cells"])[0]):
            # All of these columns are empty. The reading model often counts one too many.
            return first
        if kind in ("cells below each other", "chart columns") or kind.startswith(("block", "some columns")):
            return re.sub(r"\s*(,|&|AND)\s*", ",", cells)
        if (m := re.fullmatch(r"([A-Z]+)(\d+):\1(\d*)", cells)) and (kind.startswith("rest of") or int(m[2]) > next(t for t in file["tabs"] if t["name"] == place["at"][0]["sheet"])["top"] + 1 and kind not in NEW_COLUMN):
            return cells
        if kind == "empty cells" and len(columns := {*re.findall(r"[A-Z]+(?=\d|\W|$)", cells)}) == 1:
            return columns.pop()
        if kind in ("two rows", "some rows") and (m := re.fullmatch(r"[A-Z]*(\d+):[A-Z]*(\d+)", cells)) and m[1] != m[2]:
            return f"{m[1]}:{m[2]}"
        if m := re.fullmatch(r"([A-Z]+)(?:\d+)?:\1(?:\d+)?", cells):
            return m[1]
        if m := re.fullmatch(r"[A-Z]+(\d+):[A-Z]+\1|(\d+):\2", cells):
            return m[1] or m[2]
        return cells
    if file["kind"] == "docx" and (m := re.fullmatch(r"(\d+)\s*[-–]\s*(\d+)", where)):
        return f"{m[1]}-{m[2]}"
    if file["kind"] == "docx" and (m := re.fullmatch(r"(\d+)[:.,]?\s+(\S.*)", where)):
        return f"{m[1]} {norm(m[2])}"
    return where.lower().replace("slide ", "").strip()


def same_value(f: Any, wanted: Any, got: str) -> bool:
    if wanted is None:
        return True
    if f.id.startswith("formula"):
        return bool(re.search("=.+", got))
    if f.id == "write":
        number = re.sub(r"[,\s]", "", got) if isinstance(wanted["value"], int | float) else ""
        return bool(re.fullmatch(r"-?\d+(\.\d+)?", number)) and float(number) == wanted["value"] if number else norm(got) == norm(str(wanted["value"]))
    if f.id == "fill the empty cells":
        return norm(got) in ({"0", "zero", "零"} if wanted["value"] == 0 else {norm(wanted["value"])})
    if f.id == "type as it is":
        bare = lambda words: re.sub(r"[\s'\"“”‘’]", "", words).casefold()
        return bare(got) in (bare(wanted["value"]), bare(wanted["said"]))
    if f.id == "look up" and isinstance(wanted["value"], str):
        return norm(wanted["value"]) in norm(got)
    if f.id == "look up":
        numbers = re.findall(r"-?\d[\d,]*(?:\.\d+)?", got)
        return bool(numbers) and float(numbers[-1].replace(",", "")) == wanted["value"]
    if f.id == "InsertTable":
        sizes = {k: re.search(rf"(\d+)\W*{k[:3]}|{k[:3]}\w*\W*(\d+)", got.casefold()) for k in wanted}
        return all(m and int(m[1] or m[2]) == wanted[k] for k, m in sizes.items())
    if f.id == "SearchDialog":
        find, by = norm(got).find(norm(wanted["find"])), norm(got).rfind(norm(wanted["replace"]))
        return -1 < find < by
    if f.id == "InsertObjectChart":
        kinds = {"column": ("column",), "bar": ("bar", "column"), "line": ("line",), "pie": ("pie",)}[wanted["type"]]
        return any(k in got.casefold() for k in kinds) and norm(wanted["title"]) in norm(got)
    if f.id == "DataDataPilotRun":
        words = norm(got)
        return norm(wanted["rows"]) in words and norm(wanted["data"]) in words and (wanted["how"] in words or wanted["how"] == "sum" and not re.search("average|count|min|max", words))
    if f.id == "InsertGraphic":
        return norm(wanted["name"]) in norm(got)
    if f.id == "DataSort":
        return -1 < norm(got).find(norm(wanted["first"])) < norm(got).rfind(norm(wanted["second"]))
    if f.id in ("RowHeight", "ColumnWidth", "SetRowHeight"):
        m = re.search(r"([\d.]+)\s*(cm|in|厘米|英寸|\"|centi)", got)
        return bool(m) and hundredths(wanted) == hundredths(f"{m[1]} {'cm' if m[2] in ('cm', '厘米', 'centi') else 'in'}")
    if isinstance(wanted, int):
        return bool(m := re.search(r"\d+", got)) and int(m[0]) == wanted
    return norm(got) in {norm(str(wanted)), *([norm(wanted.rsplit("/", 1)[-1])] if f.given == files.BY_ID["view.cut"].given else [])}


def formula_in(got: str) -> str:
    """The formula in an answer. In JSON models write texts in single quotes, or in the ones of their language."""
    formula = re.search("=.+", re.sub("[“”„‘’]", "'", got))[0]
    return re.sub(r"'([^'!]*)'(?!!)", r'"\1"', formula)


def at_said(request: str) -> str:
    """A request with @ the way people say it. In an address it stays."""
    if chinese(request):
        return re.sub(r"(?<![A-Za-z0-9._])@\s*(?:符号|号)?(?![A-Za-z0-9._])", "艾特符号", request)
    return re.sub(r"(?<![\w.])(?:the )?@(?: symbol| sign)?(?!\w)", "the at sign", request)


def joined(answers: list[Row]) -> list[Row]:
    """One change for each place: a list of places is several, and rows, columns or paragraphs that follow each other are one."""
    out: list[Row] = []
    one = r"[A-Z]*\d*([:-][A-Z]*\d*)?"
    lists = lambda where: re.split(r"\s*(?:,|&|\band\b)\s*", where) if re.fullmatch(rf"{one}(\s*(,|&|and)\s*{one})+", where) else [where]
    span = lambda a: [int(n) for n in a["where"].replace("-", ":").split(":")] if re.fullmatch(r"\d+([:-]\d+)?", a["where"]) else []
    wide = lambda a: [column(n) for n in re.split("[:-]", a["where"])] if a["tab"] and re.fullmatch(r"[A-Z]+([:-][A-Z]+)?", a["where"]) else []
    for a in (a | {"where": where} for a in answers for where in lists(a["where"].strip())):
        last = out[-1] if out else a
        if last is not a and a["change"] == last["change"] and (a["file"], a["tab"], a["value"]) == (last["file"], last["tab"], last["value"]) and span(a) and span(last) and span(a)[0] == span(last)[-1] + 1:
            out[-1] = last | {"where": f"{span(last)[0]}{':' if a['tab'] else '-'}{span(a)[-1]}"}
        elif last is not a and a["change"] == last["change"] and (a["file"], a["tab"], a["value"]) == (last["file"], last["tab"], last["value"]) and wide(a) and wide(last) and wide(a)[0] == wide(last)[-1] + 1:
            out[-1] = last | {"where": f"{letter(wide(last)[0])}:{letter(wide(a)[-1])}"}
        else:
            out.append(a)
    return out


def left_out(known: Row, a: Row) -> list[Row]:
    """An answer about all but one of something, as what comes before that one and what comes after it. The one is known by its number, by its letter or by its name."""
    file, but = known["files"].get(a.get("file"), {}), a.get("except", "").strip()
    if not but:
        return [a]
    numbers = [int(n) for n in re.findall(r"\d+", a["where"])]
    parts = lambda first, one, last, name: [a | {"where": name(x, y)} for x, y in ((first, one - 1), (one + 1, last)) if x <= y] if first <= one <= last else [a]
    named = lambda texts: next((n for n, x in enumerate(texts) if norm(but) == norm(x)), next((n for n, x in enumerate(texts) if len(norm(but)) > 3 and norm(but) in norm(x)), None))
    number = int(m[0]) if (m := re.search(r"\d+", but)) and not re.search(r"[A-Za-z\u4e00-\u9fff]{3,}", re.sub(r"(?i)\b(row|point|paragraph|number|cell)\b", "", but)) else None
    if "blocks" in file:
        points = [n for n, b in enumerate(file["blocks"]) if "list" in b]
        first, last = (numbers * 2)[:2] if numbers else (points[0], points[-1]) if points else (0, -1)
        one = named([str(b.get("words", "")) for b in file["blocks"]]) if number is None else number if first <= number <= last else first + number - 1
        return parts(first, one, last, lambda x, y: str(x) if x == y else f"{x}-{y}") if one is not None else [a]
    t = next((t for t in file.get("tabs", ()) if t["name"] == a["tab"]), None)
    if not t:
        return [a]
    letters, top, last = re.findall(r"\b[A-Z]{1,2}(?=\d|\b)", a["where"].upper().replace("ALL", "")), t["top"], t["top"] + len(t["rows"])
    wide = column(m[1].upper()) if (m := re.fullmatch(r"(?i)(?:column )?([a-z]{1,2})(?::\1)?", but)) else named(t["headings"]) if number is None else None
    if wide is not None:
        return parts(column(letters[0]) if letters else 0, wide, column(letters[-1]) if letters else len(t["headings"]) - 1, lambda x, y: f"{letter(x)}:{letter(y)}")
    row = number if number is not None else top + 1 + n if (n := named([str(row[0]) for row in t["rows"]])) is not None else None
    # The reading model loses count of the rows of a long table, so the first and the last one only have to be about right.
    if row is None or numbers and max(numbers) - min(numbers) < 0.8 * (last - top - 1):
        return [a]
    col = letters[0] if len({*letters}) == 1 else ""
    return parts(top + 1, row, max(last, min(row, last + 1)), lambda x, y: f"{col}{x}:{col}{y}")


def only_words(known: Row, a: Row) -> Row:
    """An answer about some words of a paragraph, with these words behind its number. Whoever names nearly all of its words means the paragraph."""
    if a.get("words") and not a["value"] and not re.fullmatch(r"\d+", a["where"].strip()):
        return a | {"value": a["words"]}
    blocks, words = known["files"].get(a.get("file"), {}).get("blocks", ()), norm(a.get("words", ""))
    n = int(a["where"]) if words and re.fullmatch(r"\d+", a["where"].strip()) else len(blocks)
    return a | {"where": f"{n} {words}"} if n < len(blocks) and len(words) < 0.9 * len(norm(blocks[n].get("words", ""))) else a


def misread(known: Row, task: Row, answer: Row, check: Callable[[Row, str], bool]) -> list[str]:
    """Why what the reading model understood is not what was meant. `check` says whether a formula it wrote gives the right thing."""
    # The reading model calls many requests for a formula or for several rows vague, also when it knows exactly what is meant.
    if answer["sounds"] not in ("clear", "vague" if task.get("what") in ("range", "table work") or any(f.startswith(("formula", "look up")) for f in task["functions"]) or any(c["place"]["kind"] in ("several bookmarks", "several downloads") for c in task["changes"]) else ""):
        return [f"it sounds {answer['sounds']}"]
    left = [only_words(known, x) for a in answer["changes"] for x in left_out(known, a) if a["change"] != "open" and not (a["change"] == "other" and re.match(r"(please )?close (that|the|this) |关掉|关闭|把.{0,8}关", a.get("value", "").strip().lower()))]
    if any(c["place"]["kind"] in NEW_COLUMN for c in task["changes"]):
        # Whether the heading is said is checked with all the other words that are typed.
        headings = {norm(c["value"]["heading"]) for c in task["changes"] if c["place"]["kind"] in NEW_COLUMN}
        left = [a for a in left if norm(a["value"]) not in headings]
        # An empty column behind the last one is there already.
        ends = {(t["name"], letter(len(t["headings"]) + n)) for c in task["changes"] if (path := about(task, c)[1]) for t in known["files"][path].get("tabs", ()) for n in (-1, 0)}
        left = [a for a in left if a["change"] != "InsertColumnsAfter" or (a["tab"], re.sub(r"\d.*", "", a["where"].strip().upper())) not in ends]
    if task.get("together") or any(c["place"]["kind"] in ("two rows", *RANGED["block"]) for c in task["changes"]):
        left = joined(left)
    for c in (c for c in task["changes"] if c["function"] == "fill the empty cells"):
        # Who names every one of the empty cells means the same.
        each = [a for a in left if a["change"] == called("type as it is") and same_value(FUNCTIONS["scalc", c["function"]], c["value"], a["value"])]
        if {x for a in each for x in re.findall(r"[A-Z]+\d+", a["where"].upper())} == {*c["value"]["cells"]}:
            left = [a for a in left if a not in each] + [each[0] | {"change": called(c["function"])}]
    if any(about(task, c)[0] == "files" for c in task["changes"]):
        there = {*files.paths(known)}
        left = [a | {"file": f} for a in left for some in [re.split(r"\s*[,;]\s*|\s+and\s+", a["file"])] for f in (some if len(some) > 1 and {f.strip("/ ") for f in some} <= there else [a["file"]])]
    problems = []
    for c in (x for c in task["changes"] for x in (files.apart(c) if about(task, c)[0] == "files" else browsing.apart(c) if about(task, c)[0] == "browsing" else [c])):
        app, path = about(task, c)
        f = files.BY_ID[c["function"]] if app == "files" else browsing.BY_ID[c["function"]] if app == "browsing" else terminal.BY_ID[c["function"]] if app == "terminal" else switches.BY_ID[app, c["function"]] if app in SWITCHED else FUNCTIONS[app, c["function"]]

        def fits(a: Row) -> str:
            looked_up = c["function"] == "look up"
            # A number that is put into one cell may also be understood as =205 or as 73 -> 205.
            if a["change"] != called(c["function"]) and not (looked_up and a["change"] in ("formula", called("SearchDialog"))):
                return f"somebody who hears it does something else ({a['change']})"
            if app in SWITCHED:
                return "" if norm(a["value"]) == norm(c["value"]) else f"it does not say this clearly: {c['place']['says']} {f.does(c['value'])}"
            if app == "browsing":
                return browsing.understood(c, a)
            if app == "terminal":
                return terminal.understood(c, a)
            if app == "files":
                if a["file"].strip("/ ") not in (c["place"]["path"], *c["place"].get("also", ())) and c["place"]["kind"] != "whole trash":
                    return f"it is not clear that this is meant: {c['place']['says']}"
            else:
                file = known["files"][path]
                tab, wheres = named(file, c["place"])
                got = understood(file, c["place"], a["where"])
                if a["file"] != path or tab and a["tab"] != tab or not {"*", got, f"{got} {norm(a['value'])}"} & wheres:
                    return f"it is not clear that this is meant: {c['place']['says']}"
            # Which number it is follows from the cell and the file where it stands.
            right = looked_up and a["source"] == c["value"]["path"] or same_value(f, c["value"], a["value"]) and (not c["function"].startswith("formula") or check(c, formula_in(a["value"])))
            return "" if right else f"it does not say this clearly: {does(f, c['value']) if app != 'files' else c['value']}"

        answers = [fits(a) for a in left]
        if "" in answers:
            left.pop(answers.index(""))
        else:
            problems.append(f"{answers[0]} (understood: {json.dumps(left[0], ensure_ascii=False)})" if answers else "it leaves something out")
    return problems + [f"it asks for something else as well ({a['change']})" for a in left if not problems]


IN_DIGITS = r"(?<![A-Za-z\d])\d+([.,:]\d+)*(?![A-Za-z\d]|[.,:]\d)"


def on_the_screen(contents: str, said: str, m: re.Match[str]) -> bool:
    """Whether a number in digits is a part of a name that stands there. The more digits, the less it takes to see that. Nobody says the signs in the name of a file."""
    more, here = 1 if len(m[0]) > 2 else 2, contents + re.sub(r"[_-]", " ", contents)
    return any(len(near) >= len(m[0]) + more and near in here for near in (said[max(0, m.start() - more) : m.end()], said[m.start() : m.end() + more]))


def numbers_said(contents: str, typed: list[str], request: str, zh: bool | None = None) -> str:
    """A request with all numbers as people say them, except in the names on the screen and in what is to be typed."""
    zh = chinese(request) if zh is None else zh

    def words(m: re.Match[str]) -> str:
        there = on_the_screen(contents, m.string, m) or any(x.start() <= m.start() < x.end() for w in typed for x in re.finditer(re.escape(w), m.string))
        said = m[0] if there else spoken.aloud(m[1], m.string[: m.start()], m.string[m.end() :], "zh" if zh else "en")
        return said if there or said == m[1] or not m[3] else f"百分之{said}" if zh else f"{said} percent"

    out = re.sub(rf"({IN_DIGITS})( ?[%％])?", words, request)
    return re.sub(f"(?<=[\u4e00-\u9fff]) (?=[{spoken.DIGITS}两十百])|(?<=[{spoken.DIGITS}两十百千万]) (?=[\u4e00-\u9fff])", "", out) if zh and out != request else out


def mentions(said: str, name: str) -> bool:
    """Whether a name on the screen is in a request, as it stands there or with its numbers as people say them."""
    return any(norm(x) in norm(said) for x in (name, numbers_said("", [], name, chinese(said))))


def unspoken(known: Row, contents: str, typed: list[str], said: str) -> str:
    """What is wrong with a request that nobody would say out loud like this, or nothing. Words that stand in the files may be said as they stand there."""
    rest = said
    for words in typed:
        rest = rest.replace(words, " ")
    if (known["lang"] == "zh") != chinese(said) or re.search(r"[\[\]{}<>*#_/\\\n@]|\d{4}-\d\d", rest):
        return f"only plain {LANGUAGES[known['lang']]}: nobody says signs such as _ or /, and a name on the screen is said without them"
    if any(not on_the_screen(contents, rest, m) for m in re.finditer(IN_DIGITS, rest)):
        return "the numbers are written with digits and not as words"
    if re.search(r"\.(xlsx|docx|pptx|pdf|png|txt|zip|csv)(?![A-Za-z])", rest, re.IGNORECASE):
        return "nobody says the ending of a file"
    if (sign := re.search(r"\b(dash|hyphen|slash|underscore)\b|[横斜]杠", rest, re.IGNORECASE)) and sign[0].casefold() not in contents.casefold():
        return f"nobody says the signs in a name, such as “{sign[0]}”"
    if hit := next((n for f in known.get("files", {}).values() for n in f.get("names", ()) if (n in said if chinese(n) else re.search(rf"\b{re.escape(n)}\b", said, re.IGNORECASE))), None):
        return f"it says the name of a person, {hit}"
    me = known["me"]["name"]
    if me and any(name.casefold() in said.casefold() and name.casefold() not in contents.casefold() for name in ([me, *(me[0] + title for title in ("老师", "经理", "总", "工", "哥", "姐", "先生", "女士", "医生", "主管"))] if chinese(me) else [me, me.split()[0]])):
        return "it says the name of the person who is speaking"
    foreign = [w for w in re.findall(r"[A-Za-z]{2,}", rest) if w.casefold() not in f"{contents} {FONTS} pdf ppt excel word".casefold()] if known["lang"] == "zh" else []
    return f"these words are not {LANGUAGES[known['lang']]}: {', '.join(foreign)}" if foreign else ""


# What sounds as if a column were known, and it is the one that somebody wants to know.
LOOKED_FOR = r"{0}\s*(为|是|等于|叫)(?!什么|多少|几|谁|哪)|(根据|按照?|通过|用){0}|\b(by|using|based on|whose|where) (the |its )?{0}\b(?! (for|of|that|which)\b)"
OF_THE_ROW = r"(?:of the row|in row \d+,) “(.+?)”"
BELOW_IT = r"填[到在进入][^，。；]{{0,24}}{0}(那一?行|这一?行)?(下面|下边|底下)(?!的)|\b(under|below|beneath) (the )?(row (of|for) )?{0}\b"


def miscounted(words: str, said: str) -> str:
    """How many characters somebody says that some words have although they have more or fewer, or nothing."""
    count = {w: n for n in range(1, 21) for w in (spoken.number(n, "zh"), str(n))} | {"两": 2}
    m = re.search(rf"{re.escape(words)}[”’'\"」』]?[这那]?({'|'.join(sorted(count, key=len, reverse=True))})个字", said)
    return m[0] if m and re.fullmatch("[\u4e00-\u9fff]+", words) and count[m[1]] != len(words) else ""


def goes_on(typed: str, said: str) -> bool:
    """Whether something else follows after words that are to be typed, as if it belonged to them."""
    words = r"\W*".join(map(re.escape, re.findall(r"[\u4e00-\u9fff]|[^\W\u4e00-\u9fff]+", typed)))
    return bool(re.search(rf"{words}[”’\"']?\s*(\b(and|also|then|plus)\b|还有|然后|另外|接着|同时|以及|顺便|再把|并把|并在)", said, re.IGNORECASE))


def slip(task: Row, known: Row, said: str) -> str:
    """What the reading model lets pass although it is not so, or nothing."""
    this = next((k for k in THIS if task.get("start", {}).get(k)), "")
    if task.get("app") == "browsing" and (why := browsing.slip(task["changes"], said)):
        return why
    if task.get("app") == "terminal" and (why := terminal.slip(task["changes"], task["start"], said)):
        return why
    if m := re.search(r"[A-Z]{9,}|\d(\.\d+)?E[-+]?\d+|\d+x\d+|\d{9,}", said):
        return f"nobody can say “{m[0]}” out loud"
    if (m := re.search(r"\b(active|current|open|selected|visible) (tab|sheet)\b", said, re.IGNORECASE)) and any(norm(t["name"]) == m[1].casefold() for f in known.get("files", {}).values() for t in f.get("tabs", ())):
        return f"“{m[0]}” sounds like the one that is open, and not like one with the name “{m[1]}”"
    if any(len(name) >= (16 if chinese(name) else 59) and norm(name) in norm(said) for path in known.get("files", {}) if (name := Path(path).stem)):
        return "the name of the file is cut off at its end, and too long to be said as a whole"
    if part := next((x for path, f in known.get("files", {}).items() if (x := cut_off(path, f)) and re.search(rf"\b{x}\b", said, re.IGNORECASE)), ""):
        return f"the name of the file is cut off at its end, and “{part}” is no word"
    if re.search(r"语气|口语|随口|\bcasual|\btone\b|\bas (digits|numerals)\b|\bnot (as )?words\b", said, re.IGNORECASE):
        return "it says how it is meant to sound"
    if task.get("app") not in SWITCHED and (m := re.search(A_DIALOG, said, re.IGNORECASE)) and not task.get("start", {}).get("keys") and m[0].casefold() not in json.dumps(known, ensure_ascii=False).casefold():
        return f"it speaks of a window that is not there: {m[0]}"
    if name := next((n for path in known.get("files", {}) if path.endswith((".docx", ".pptx")) and re.search(rf"{re.escape(n := Path(path).stem)}[”’\" ]*((这|那)[个份张])?(电子)?(表(?![示明达情现演])| (spreadsheet|workbook|sheet)\b)", said, re.IGNORECASE)), ""):
        return f"“{name}” is no spreadsheet"
    if re.search(r"标题栏|\btitle bar\b", said, re.IGNORECASE):
        return "the bar at the top of the window is called that, and not a title in the document or on a slide"
    if any(c["function"] in ("view.delete-from-trash", "view.restore-from-trash") for c in task["changes"]) and task.get("start", {}).get("folder") != "trash:///" and not re.search(TRASH, said, re.IGNORECASE):
        return "it does not say that this is in the trash, which nobody sees"
    if any(c["function"] == "view.delete-from-trash" for c in task["changes"]) and re.search(rf"[连也][^，。]{{0,8}}({TRASH})|({TRASH})[^，。]{{0,6}}(也|一起|一并)|\b({TRASH})[^.,;]{{0,6}}\b(too|as well|also)\b", said, re.IGNORECASE):
        return "it sounds as if it were to be deleted somewhere else too"
    if any(c["function"] == "view.new-folder several" for c in task["changes"]) and (m := re.search(r"\b(next to|beside|alongside)\b|旁边?", said, re.IGNORECASE)):
        return f"the new folder is in the same folder as the files, and not “{m[0]}” something"
    if any(c["place"].get("says", "").startswith("what is in the zip file now") for c in task["changes"]) and (m := re.search(rf"(?:^|[，。；,.;]|\bthen\b|\band\b|然后|再)((?:(?!\bthen\b|\band\b|然后|再)[^，。；,.;])*?)(?:{TRASH})", said, re.IGNORECASE)) and re.search(r"\b(it|them|that|this)\b|它", m[1], re.IGNORECASE) and not re.search(r"原|源|文件|图|照片|文档|表|\b(original\w*|folders?|files?|pictures?|photos?|documents?|spreadsheets?|pdfs?|ones?)\b", m[1], re.IGNORECASE):
        return "it could mean the zip file, and not what was packed into it"
    if any(c["function"].startswith("view.move-to-trash") for c in task["changes"]) and "win.empty-trash" not in task["functions"] and re.search(r"清空|倒空|\bempt(y|ied|ying) (out )?(the |my |your )?(trash|bin|rubbish|recycle)", said, re.IGNORECASE):
        return "it speaks of emptying, and this only goes to the trash"
    if task.get("app") in ("files", "terminal") and (folder := unseen_folder(task, said)):
        return f"it does not name the folder “{Path(folder).name}”, which is not on the screen"
    if any(c["function"] in GONE_FOR_GOOD for c in task["changes"]) and re.search(A_QUESTION, said, re.IGNORECASE):
        return "it only asks about something that nobody can take back"
    if m := re.search(r"(?<![a-z])(xlsx?|docx|pptx)(?![a-z])", said, re.IGNORECASE):
        return f"nobody says “{m[0]}”"
    stems = [Path(p).stem for c in task["changes"] for p in c["place"].get("paths", [c["place"].get("path") or ""])] if task.get("app") == "files" else []
    if any(name and re.search(rf"{re.escape(name)}点(?![一两击开了进中右])", said) for name in stems):
        return "a dot is left of the ending of the file"
    if task.get("app") == "files" and (m := re.search(r"(\b(dot|point) |\.|点)(png|jpe?g|docx?|xlsx?|pptx?|pdf|zip|txt|log|csv)(?![a-z])", said, re.IGNORECASE)):
        return f"nobody says the ending of a file with its dot: {m[0]}"
    if {c["function"] for c in task["changes"]} <= {*files.FOR_GOOD} and re.search(rf"{FOR_GOOD}|\bgone\b|not just (deleted|removed)", said, re.IGNORECASE):
        return "it sounds as if this were to be gone for good, and it only goes to the trash"
    if why := garbled(task["changes"], known, said):
        return why
    if why := cut_short(task, known, said):
        return why
    if task.get("start") and not this and any(p.endswith(".xlsx") for p in hidden(task)) and not re.search(spoken.A_TABLE["zh" if chinese(said) else "en"], said, re.IGNORECASE):
        return "the file is not on the screen, and nothing tells that this stands in a table"
    if why := out_of_order(task, known, said):
        return why
    if (m := re.search(r"第[一二两三四五六七八九十百千零]+个[到至]第?[一二两三四五六七八九十百千零]+个", said)) and any(c["place"]["at"] and "cells" in c["place"]["at"][0] for c in task["changes"]):
        return f"“{m[0]}” counts what stands there, and the rows have other numbers"
    if lost := next((w for c in task["changes"] if c["function"] == "SearchDialog" for w in (c["value"]["find"], c["value"]["replace"]) if norm(w) not in norm(said)), ""):
        return f"the words are “{lost}”, and nothing less"
    if any(c["function"] in ("SuperScript", "SubScript") for c in task["changes"]) and (m := re.search(r"字号|字体大小|\bfont size\b", said, re.IGNORECASE)):
        return f"“{m[0]}” is one more thing that nobody asked for"
    if by := next((c["value"]["replace"] for c in task["changes"] if c["function"] == "SearchDialog" and re.search(rf"\b{re.escape(c['value']['replace'])}(?=[a-z])", said, re.IGNORECASE)), ""):
        return f"the new words are “{by}”, without another letter"
    codes = [c["value"] for c in task["changes"] if c["function"] == "type as it is"]
    if any(norm(v["said"]) not in norm(said) for v in codes):
        return f"these words are missing: {', '.join(v['said'] for v in codes)}"
    if any(not re.search(AS_IT_IS[v["kind"]], re.sub(re.escape(v["said"]), " ", said, flags=re.IGNORECASE), re.IGNORECASE) for v in codes):
        return "it does not say how this has to stay as it is"
    if (m := re.search(r"([一二两三四五六七八九十])个字", said)) and any(v["kind"] == "place" and norm(m[1]) != norm(spoken.number(len(v["value"]), "zh")).replace("二", "两" if m[1] == "两" else "二") for v in codes):
        return f"the new words do not have {m[1]} characters"
    if not codes and re.search(r"(中文|汉字|大写)数字|数字.{0,6}(写成|用|以).{0,4}(大写|汉字|中文)|(用|写成|换成)汉字|阿拉伯数字|\bin words\b|\bspell(ed)?\b.{0,12}\bout\b", said, re.IGNORECASE):
        return "it says how numbers are to be written, which nobody asked for"
    if len(re.findall(r"[\u4e00-\u9fff]|[^\W_\u4e00-\u9fff]+", said)) < (5 if chinese(said) else 3):
        return "it is too short to say what is to be done" + " and with what, such as these rows or this heading" * bool(this)
    if odd := next((w for w in re.findall(r"\b[a-z]{3,}[A-Z][a-z]+", said) if w.casefold() not in json.dumps(known, ensure_ascii=False).casefold()), ""):
        return f"“{odd}” is no word"
    if any(re.match(r"Heading\dParaStyle", c["function"]) for c in task["changes"]) and (m := re.search("[一二三四五六]号标题", said)):
        return f"“{m[0]}” sounds like a size of the letters"
    if any(c["function"].endswith("Dialog color") for c in task["changes"]) and re.search(r"\bhighlight(ing|er)?\b|高亮|荧光", said, re.IGNORECASE):
        return "to highlight something is to color what is behind it, and only the letters are meant"
    if color := next((c["value"] for c in task["changes"] if isinstance(c.get("value"), str) and c["value"] in colors.COLORS and c["value"] not in colors.said(said)), ""):
        return f"nobody would take this for {color}"
    if (m := re.search(r"第[一二三四五六七八九十]+(?=出现)", said)) and not any(m[0] in str(c["place"].get("at")) for c in task["changes"]):
        return f"it says “{m[0]}”, but not the first or second what"
    if len(lines := {c["function"] for c in task["changes"] if re.match("Underline|Strikeout", c["function"])}) == 1 and lines <= {*OTHER_LINE} and (m := re.search(OTHER_LINE[min(lines)], said, re.IGNORECASE)):
        return f"“{m[0]}” means another line"
    if any(re.match("Bold|Italic|Underline|Strikeout|FillShadow", c["function"]) for c in task["changes"]) and not any(c["function"].startswith("no ") for c in task["changes"]) and (m := re.search(PLAIN_AGAIN, re.sub("|".join(re.escape(w) for c in task["changes"] for w in re.findall("“(.+?)”", c["place"].get("says", ""))) or "^$", " ", said, flags=re.IGNORECASE), re.IGNORECASE)):
        return f"“{m[0]}” takes away what is to be there"
    if any(c["function"] in ("formula LARGE", "formula SMALL") for c in task["changes"]) and (m := re.search(r"(?<!second[ -])(?<!third[ -])(?<!2nd )(?<!3rd )\b(largest|highest|biggest|greatest|maximum|smallest|lowest|minimum)\b(?! (two|three)\b)|(?<!第[二三]个)(?<!第[二三])最[大小高低多少](?!的[两三]个)", said, re.IGNORECASE)):
        return f"“{m[0]}” is not the second or third one"
    if m := next((m for c in task["changes"] if c["function"] == "formula INDEX" for end, other in OTHER_END.items() if f"the {end} number" in c["value"]["words"] and (m := re.search(other, said, re.IGNORECASE))), None):
        return f"“{m[0]}” is the other end of what is meant"
    if any(c["function"] == "formula IF average" for c in task["changes"]) and (m := re.search(r"[列栏]的?(总数|总和|总计)|\b(total|sum) of (the|that|this) (\w+ ){0,3}column\b", said, re.IGNORECASE)):
        return f"“{m[0]}” is one number for all rows, and each row has one of its own"
    if this == "cursor" and (m := re.search(r"\b(selection|selected|highlighted)\b|选中|选定|所选|选区", said, re.IGNORECASE)):
        return f"the cursor stands there, but nothing is selected: “{m[0]}”"
    if m := re.search(r"光标(停|放|移|留|定位|落)|\b(leave|put|place|move|keep) (the |my )?cursor\b", said, re.IGNORECASE):
        return f"nobody has asked where the cursor goes: “{m[0]}”"
    if m := next((m for c in task["changes"] if "words" in (c["place"].get("at") or [{}])[0] and (m := miscounted(c["place"]["at"][0]["words"], said))), ""):
        return f"it says “{m}”, and these are more or fewer"
    if words := next((c["value"] for c in task["changes"] if c["function"] in ("InsertAnnotation", "InsertFootnote") and isinstance(c["value"], str) and goes_on(c["value"], said)), ""):
        return f"nobody can hear that “{words}” is over there"
    if part := next((c["function"] for c in task["changes"] if c["function"] in NEEDS and not re.search(NEEDS[c["function"]], said, re.IGNORECASE | re.DOTALL)), ""):
        return f"it is not clear that this is meant: {terminal.BY_ID[part].does if part in terminal.BY_ID else called(part)}"
    written = {(int(m), int(d)) for c in task["changes"] for m, d in re.findall(r"\d{4}-(\d\d)-(\d\d)", f"{c['place'].get('says')} {c.get('value')}")}
    if written and spoken.days(said, known["lang"]) - written:
        return "it names another day than the one that is meant"
    if task.get("request", said) == said and len(task["changes"]) > 1 and swapped(task | {"request": said}):
        return "it asks for things in another order than the one above"
    if task.get("asked") in ("formula", "result") and bool(re.search("formula|function|公式|函数", said, re.IGNORECASE)) != (task["asked"] == "formula"):
        return "it does not ask for a formula" if task["asked"] == "formula" else "it speaks of a formula, which this person does not know about"
    if (top := next((m for c in task["changes"] if c["function"].startswith("FreezePanes") and (m := re.match(r"row (\d+) with the headings and the \d+ rows? above", c["place"].get("says", "")))), None)) and not (this or spoken.says(said, int(top[1]), known["lang"]) or re.search(r"表头|标题|列名|抬头|\b(head(er|ing)s?|titles?)\b", said, re.IGNORECASE)):
        return f"it does not say that row {top[1]} with the headings is to stay too"
    if any(c["function"].endswith(": Blank Screen Delay") for c in task["changes"]) and re.search(r"\block|锁", said, re.IGNORECASE) and not re.search(r"\b(blank|off|dark|black|dim|sleep)|熄|黑|关|息屏|休眠", said, re.IGNORECASE):
        return "the screen goes black after this time, and whether it is locked is another matter"
    if any(c["function"].endswith(": Blank Screen Delay") for c in task["changes"]) and re.search(r"锁[^，。；]{0,10}后[^，。；]{0,6}[黑熄关]|\bafter (the screen|it) (is |gets )?lock", said, re.IGNORECASE):
        return "the screen goes black after this time without being used, and not after it is locked"
    if far := next((c["value"] for c in task["changes"] if re.fullmatch(r"as \w+ as possible", str(c.get("value"))) and not re.search(MOST, said, re.IGNORECASE)), ""):
        return f"it does not say that it is to be {far}"
    if set_here := {c["function"].partition(": ")[2] for c in task["changes"]} - {""}:
        if "Position on screen" not in set_here and (m := re.search(r"底部?的?(栏|停靠|程序坞)|\bbottom (bar|dock|panel)\b|\b(bar|dock|panel) at the bottom\b", said, re.IGNORECASE)):
            return f"the dock is not at the bottom of the screen: “{m[0]}”"
        if m := re.search(r"(保留|保持|维持)[^，。；]{0,14}(设置|不变|现状|原样)|\b(keep|leave)\b[^.,;]{0,30}\b(settings?|as (it|they) (is|are)|unchanged|alone)\b", said, re.IGNORECASE):
            return f"“{m[0]}” sounds as if it were like that already"
    if any(c["function"].endswith(": Cursor Size") for c in task["changes"]) and not any(re.search(A_SIZE, x, re.IGNORECASE) for x in re.split(r"[，。；,.;]", said) if re.search(r"光标|指针|鼠标|\b(cursor|pointer|mouse)\b", x, re.IGNORECASE)):
        return "it does not say which of the sizes the cursor gets"
    if sorts := {c["function"].rpartition(" ")[2]: c["value"] for c in task["changes"] if ": Sort the folder " in c["function"]}:
        if wrong := next((f for f, words in SORTED.items() if (f in sorts) != bool(re.search(words, said, re.IGNORECASE))), ""):
            return f"it does not say that the folder {wrong} is sorted" if wrong in sorts else f"it names the folder {wrong}, and that is not the one whose files are sorted"
        if "Z-A" in sorts.values() and not re.search(r"z|倒|反|降序|\b(revers|descend|backward)", said, re.IGNORECASE):
            return "it does not say that the names go from Z to A"
    if any(c["function"].endswith(": Auto-hide the Dock") and c["value"] == "off" for c in task["changes"]) and not re.search(r"关|停|不|别|取消|一直|始终|\b(off|stop|disable|always|don't|do not|never|no longer|keep|stay)\b", said, re.IGNORECASE):
        return "it sounds as if the dock were to be hidden, and it is to stay"
    if task.get("asked") == "state" and (names := [s.name for c in task["changes"] if " " in (s := switches.BY_ID[task["app"], c["function"]]).name and norm(s.name) in norm(said)]):
        return f"it says “{names[0]}”, and this person does not know that it is called that"
    if task.get("words") == "outcome" and (name := next((n for n in names_of(task, known["lang"]) if (n in said if chinese(n) else re.search(rf"\b{re.escape(n)}", said, re.IGNORECASE))), "")):
        return f"it says “{name}”, and this person does not know that it is called that"
    if any(isinstance(c.get("value"), dict) and (m := re.match("what stands in the column “(.+?)” for “", c["value"].get("words", ""))) and re.search(LOOKED_FOR.format(re.escape(m[1])), said, re.IGNORECASE) for c in task["changes"]):
        return "it takes what is wanted for what is looked for"
    if any(c["function"] == "look up" and (m := re.search(OF_THE_ROW, c["place"]["says"])) and re.search(BELOW_IT.format(re.escape(m[1])), said, re.IGNORECASE) for c in task["changes"]):
        return "it sounds like the cell below that row, and not like the one in it"
    if part_of_one(task) and re.search(r"per ?cent|%|百分", said, re.IGNORECASE):
        return "it speaks of percent, and what will stand there is a part of one, such as 0.35"
    if any(c["place"]["kind"] in NEW_COLUMN for c in task["changes"]) and not re.search(r"\b(each|every|all|whole|entire|down|throughout|rows|per|for the rest)\b|\bfill (it|(the|this|that)( \w+){0,3} column)\b|[每都全各逐]|整[列个]|所有|往下|列[^，。]{0,4}填[上满好]|填[上满好][这那]一?列", said, re.IGNORECASE):
        return "it does not say that every row of the table gets one"
    if any(not re.search(HEADED["zh" if chinese(said) else "en"].format(re.escape(c["value"]["heading"])), said, re.IGNORECASE) for c in task["changes"] if isinstance(c.get("value"), dict) and "heading" in c["value"]):
        return "it does not say what is to be written above the new column" + ", because the last word sounds as if it belonged to that" * chinese(said)
    if any(c["place"]["kind"] in NEW_COLUMN for c in task["changes"]) and re.search(FIRST_COLUMN, said, re.IGNORECASE):
        return "the first column is not the first empty one"
    if m := next((m for c in task["changes"] if c["place"]["kind"] in NEW_COLUMN for h in c["place"].get("holds", "").split(", ")[:-1] if h and (m := re.search(NEXT_TO.format(re.escape(h)), said, re.IGNORECASE))), None):
        return f"“{m[0]}” is not the empty column to the right of the table"
    if any(not spoken.says(said, r, known["lang"]) and not re.search(rf"(?<!\d){r}(?!\d)", said) for r in far_down(task, known)):
        return "it does not say the number of the row, which is far down in the table"
    if chinese(said) and (strange := {*re.findall(f"[{TRADITIONAL}]", said)} - {*json.dumps(known, ensure_ascii=False)}):
        return f"these are not the characters of Chinese (Simplified): {', '.join(sorted(strange))}"
    if why := next((why for n, c in enumerate(task["changes"]) if n or not this if (why := widened(c["place"], said))), ""):
        return why
    if why := misnumbered(task, known, said):
        return why
    for n, c in enumerate(task["changes"]):
        place = c["place"]
        if why := incomplete(place, known, said, bool(this) and n == 0):
            return why
        if not (this and n == 0) and "blocks" in (file := known.get("files", {}).get(about(task, c)[1], {})) and (why := one_of_them(place, file, said)):
            return why
        if "blocks" in (file := known.get("files", {}).get(about(task, c)[1], {})) and (why := of_several(place, file, c["function"], said, bool(this) and n == 0)):
            return why
        if " except " in place.get("says", "") and not re.search(ALL_BUT, said, re.IGNORECASE) and not (this and n == 0 and re.search(SELECTED, said, re.IGNORECASE)):
            return "it does not say that one of them stays as it is"
        names = [Path(path).stem for path in known.get("files", {})] + [t["name"] for f in known.get("files", {}).values() for t in f.get("tabs", ())]
        if place["kind"] == "row" and c["function"] != "DeleteRows" and not (this and n == 0) and not re.search(A_ROW, re.sub("|".join(map(re.escape, sorted(names, key=len, reverse=True))) or "^$", " ", said, flags=re.IGNORECASE), re.IGNORECASE):
            return "it does not say that the whole row is meant, and not only the cell with this name"
        if place.get("says", "").startswith("what is in the zip file now") and re.search(r"原[来始先]?的?那?个?压缩|旧的?压缩|\b(original|old|previous) (zip|archive|compressed)", said, re.IGNORECASE):
            return "what is to go is not the zip file, but what was packed into it"
        if place["kind"] == "under a column" and re.search(r"\b(under|below|beneath|underneath)\b[^.,;]{0,24}\b(header|heading)s?\b|(标题|表头|列名)的?正?(下面|下方|底下|下边)", said, re.IGNORECASE):
            return "the empty cell is under the last one of the column, and not under its heading"
        if place["kind"] == "under a column" and not re.search(r"\b(under|below|beneath|bottom|end|foot|last|empty|blank|total\w*|row|cell|here|[A-Z]{1,2}\d+)\b|下|底|末|最后|空|[合总]计|行|格|这里|[A-Z]\d", said, re.IGNORECASE):
            return "it does not say where the result is to stand"
        if ("paragraph" in place["kind"] or "words" in place.get("at", [{}])[0]) and all("table" not in o["place"]["says"] for o in task["changes"]) and re.search(r"第[一二三四五六七八九十]+行", said):
            return "a paragraph is more than one line, and nobody knows on which one of them something stands"
        if place["kind"] == "heading" and (name := re.escape(without_number(re.findall("“(.*)”", place["says"])[0]))) and not any(re.search(name, o["place"]["says"]) for o in task["changes"] if o["place"]["kind"] != "heading") \
                and re.search(rf"{name}\W*([这那]?一?(段|部分|节)|(section|part|paragraph|passage)\b)", said, re.IGNORECASE):
            return "a heading is one line, and not the text below it"
        if place["kind"].startswith("slide body") and re.search(r"[这那]行字|\bth(is|at) line\b", said):
            return "the text under a title is more than one line"
        if place["kind"] in ("table row", "table column") and not this and not (any(norm(w) and mentions(said, w) for w in re.findall("“(.*)”", place["says"])[0].split(", ")) or re.search(ONE_OF_SEVERAL, said, re.IGNORECASE)):
            return "it does not say which row or column of the table is meant"
        if c["function"] == "InsertObjectChart" and chinese(said) and re.search({"column": "条形", "bar": "柱"}.get(c["value"]["type"], "柱|条形"), said):
            return "columns that stand are 柱状图, and bars that lie are 条形图"
        if c["function"] == "InsertGraphic" and re.search(r"换成|替换|\b(replace|swap)", said):
            return "there is no picture yet that a new one could replace"
        if c["function"] == "UnderlineSingle" and re.search(r"波浪|双[下划]*线|虚线|\b(wavy|dotted|dashed)\b|\bdouble under", said, re.IGNORECASE):
            return "it asks for another kind of line than a plain one"
        if c["function"] == "AlignMiddle" and not re.search(r"上下|垂直|竖直|往[上下]|向[上下]|\b(up|down|vertical\w*|height)\b", said, re.IGNORECASE):
            return "it does not say that the box only goes up or down"
        if c["function"] == "InsertTable" and re.search(r"[这那该新]个?表|\b(this|that|the new) table\b", said, re.IGNORECASE) and any("table" in o["place"]["says"] for o in task["changes"] if o is not c):
            return "it is not clear which of the two tables is meant, the new one or the one that is there"
        if c["function"] == "MoveUp" and re.search(r"一级|级别|\blevels?\b", said, re.IGNORECASE):
            return "the point only changes its place in the list, and not its level"
        if c["function"].startswith("MoveSlide") and re.search(r"文字|\btexts?\b", said, re.IGNORECASE):
            return "the whole slide moves, and not only what is written on it"
        if c["function"] in ("MoveSlideUp", "MoveSlideDown"):
            titles, here = [norm(s["title"]) for s in known["files"][about(task, c)[1]]["slides"]], place["at"][0]["slide"]
            if any(t in norm(said) and t not in titles[here] for t in titles):
                return "it names another slide than the one that moves"
            if slides_in(said, known["lang"], len(titles)) - {here, here + (-1 if c["function"] == "MoveSlideUp" else 1)} or re.search(r"\b(before|after|above|below) (the current|this) slide|当前[这那]?一?[张页]幻?灯?片?的?[前后上下]", said, re.IGNORECASE):
                return "the slide only moves by one place, and not to where this says"
    return ""


def garbled(changes: list[Row], known: Row, said: str) -> str:
    """Why a Chinese name of what is meant is not quite said, or which long number stands nowhere, or nothing."""
    about, little = json.dumps(changes, ensure_ascii=False), "的与和及"
    here = json.dumps(known, ensure_ascii=False) + about
    for digits in re.findall(f"[{spoken.DIGITS}〇幺]{{4,}}", said):
        if "".join(str(spoken.DIGITS.index(c)) for c in digits.replace("〇", "零").replace("幺", "一")) not in re.sub(r"(?<=\d)\D(?=\d)", "", here):
            return f"the number {digits} is nowhere on the computer"
    if number := next((n for n in re.findall("[零〇一二两三四五六七八九十百千万]{4,}", said) if re.search("[十百千万]", n) and not re.fullmatch(A_NUMBER, n)), ""):
        return f"“{number}” is no number"
    for name in dict.fromkeys(re.findall(r"“([\u4e00-\u9fff]{4,})(?:\.\w+)?”", about)):
        # One character too many, too few or wrong. People do leave out or put in the little ones.
        near = "|".join(f"{name[:k]}(?:[^\\W{little}]{name[k]}?{'|' * (name[k] not in little)}){name[k + 1 :]}" for k in range(1, len(name) - 1))
        if name not in said and (m := re.search(near, said)) and m[0] not in here:
            return f"“{m[0]}” is not quite the name “{name}”"
    return ""


def rowless(task: Row, known: Row, said: str) -> str:
    """The row of a table that is meant and that a request does not name, or nothing."""
    for c in task["changes"][any(task.get("start", {}).get(k) for k in THIS) :]:
        at, row = c["place"].get("at", [{}])[0], re.search(r"(?:of the row|^row \d+,) “(.*?)”", c["place"].get("says", ""))
        if not row or "sheet" not in at:
            continue
        name, number, day = row[1], int(re.search(r"\d+", at.get("cells") or str(at.get("rows")))[0]), re.fullmatch(r"\d{4}-(\d\d)-(\d\d).*", row[1])
        whole, here = norm(name), norm(said)
        # Two Chinese characters of it are enough, or any other word.
        parts = [whole[n : n + 2] for n in range(len(whole) - 1)] if chinese(name) else [norm(w) for w in re.findall(r"[^\W\d_]{3,}", name)]
        there = (int(day[1]), int(day[2])) in spoken.days(said, known["lang"]) if day else mentions(said, name) or any(x in here for x in parts) or loosely(name).strip() in loosely(said) or re.search(ONE_OF_SEVERAL, said, re.IGNORECASE)
        if not there and not spoken.says(said, number, known["lang"]) and not re.search(rf"(?<!\d){number}(?!\d)", said):
            return name
    return ""


def incomplete(place: Row, known: Row, said: str, selected: bool) -> str:
    """Why a request does not tell how far a place goes, or nothing."""
    at, says, name = place.get("at", [{}])[0], place.get("says", ""), lambda x: re.search(re.escape(x), said, re.IGNORECASE)
    rows, columns = [int(n) for n in re.findall(r"\d+", at.get("cells", ""))] or at.get("rows", []), at.get("columns") or re.findall("[A-Z]+", at.get("cells", ""))
    for form, many in zip(FIRST_AND_LAST, ((rows[-1] - rows[0] if rows else 0), (column(columns[-1]) - column(columns[0]) if columns else 0))):
        ends = re.search(form, says)
        if ends and many > 1 and (a := name(ends[1])) and (b := name(ends[2])) and a.end() <= b.start() and not re.search(UP_TO, said[a.end() : b.start()], re.IGNORECASE) and not re.search(r"\b(between|from)\b|从", said[max(0, a.start() - 30) : a.start()], re.IGNORECASE):
            return f"it sounds as if only “{ends[1]}” and “{ends[2]}” were meant, and not everything between them too"
    if place["kind"].startswith("rest of") and not (selected and re.search(SELECTED, said, re.IGNORECASE)):
        first = next(iter(re.findall("from row \\d+, “(.*?)”", says)), "")
        if not (spoken.says(said, rows[0], known["lang"]) or re.search(rf"(?<!\d){rows[0]}(?!\d)", said) or first and any(name(w) for w in (re.findall(r"[^\W\d_]{4,}", first) if not chinese(first) else [first, first[:4], first[-4:]]))):
            return "it does not say from which row on, and only a part of the column is meant"
    return ""


def of_several(place: Row, file: Row, function: str, said: str, this: bool) -> str:
    """Why a request does not tell which of the paragraphs below a heading is meant, or nothing."""
    part = re.search("^paragraph \\d+ in the part “(.+)”$", place.get("says", ""))
    if place["kind"] not in ("paragraph", "end of a paragraph") or not part or not (name := re.search(re.escape(without_number(part[1])), said, re.IGNORECASE)):
        return ""
    if function.startswith("no ") or this and re.search(SELECTED, said, re.IGNORECASE) or re.search(ONE_PARAGRAPH, said, re.IGNORECASE) or any(norm(p) in norm(said[: name.start()] + " " + said[name.end() :]) for p in phrases(place["holds"])):
        return ""
    n = place["at"][0]["paragraphs"][0]
    below = [*takewhile(lambda b: "style" not in b, file["blocks"][n + 1 :])]
    above = [*takewhile(lambda b: "style" not in b, reversed(file["blocks"][:n]))]
    if any(b.get("words", "").strip() and "list" not in b for b in above + below):
        return "it does not say which of the paragraphs below this heading is meant"
    if below and function in ("InsertGraphic", "InsertTable") and re.match(A_PART, said[name.end() :], re.IGNORECASE):
        return "it sounds like the end of everything below this heading, and not of its paragraph"
    return ""


def one_of_them(place: Row, file: Row, said: str) -> str:
    """Why a request does not tell in which of several places these few words are meant, or nothing."""
    at = place.get("at", [{}])[0]
    if "words" not in at or len(every := standing(file, at["words"])) < 2:
        return ""
    here, words = at["paragraphs"][0], at["words"]
    k = said.casefold().find(words.casefold())
    rest, part = (said[:k] + " , " + said[k + len(words) :] if k >= 0 else said).casefold(), part_of(file, here)
    parts = [part_of(file, n) for n in every]
    # What of a heading can be told from the words themselves.
    cut_up = lambda x: {x[i : i + 2] for i in range(len(x) - 1)} if chinese(x) else {w for w in re.findall(r"[^\W\d_]{4,}", x.casefold()) if w not in SMALL_WORDS}
    pieces = lambda n: cut_up(without_number(file["blocks"][n]["words"])) if n >= 0 else set()
    if m := re.search(COUNTED_FROM_THE_TOP[chinese(said)], said, re.IGNORECASE) or re.search(rf"\b(first|second|third|fourth|fifth|last|final)\b(?= (?:words? )?\W?{re.escape(words)})", said, re.IGNORECASE):
        nth = next((x for x in m.groups() if x), "").casefold()
        number = len(every) if nth in ("last", "final", "最后") else 1 if nth in ("首", "头") else next((n for n in range(1, 10) if nth in (nth_one(n), spoken.number(n, "zh"), str(n), "两" * (n == 2))), 0)
        if number > len(every) or every[number - 1] != here:
            return f"it counts these words wrongly: this is number {every.index(here) + 1} of {len(every)}"
        return "it counts from the top of the document, so it does not name a part as well" if any(x in rest for n in parts for x in pieces(n)) else ""
    if parts.count(part) < len(parts):
        others = set().union(*(pieces(n) for n in parts if n != part))
        if not any(x in rest for x in pieces(part) - others):
            return f"it does not say in which part of the document this is, and “{words}” stands in {len(every)} places"
    same = [file["blocks"][n] for n in every if part_of(file, n) == part]
    alone = sum("words" in b and not {"style", "list"} & b.keys() for b in same) == 1 and re.search(r"\b(paragraph|text)\b|段|正文", rest, re.IGNORECASE)
    if len(same) > 1 and not alone and not re.search(ONE_PARAGRAPH, rest, re.IGNORECASE):
        return f"it does not say which paragraph of this part is meant, and “{words}” stands in {len(same)} places there"
    return ""


def misnumbered(task: Row, known: Row, said: str) -> str:
    """What number a request gives to a paragraph, a part or a table of a text although it is another one, or nothing."""
    places = [(c["place"], file) for c in task["changes"] if "blocks" in (file := known.get("files", {}).get(about(task, c)[1], {})) and c["place"].get("at")]
    here, right = chinese(said), {"paragraph": {int(n) for p, _ in places for n in re.findall(r"\bparagraph (\d+)", p.get("says", ""))}, "part": set(), "table": {str(p["at"][0]["table"] + 1) for p, _ in places if "table" in p["at"][0]}}
    for place, file in places:
        headings, at = [n for n, b in enumerate(file["blocks"]) if b.get("style", "").startswith("Heading")], place["at"][0]
        first = next(n for n, b in enumerate(file["blocks"]) if "table" in b) if "table" in at else at["paragraphs"][0] if "paragraphs" in at and at["paragraphs"] != "all" else -1
        if (n := part_of(file, first)) >= 0:
            heading = file["blocks"][n]["words"]
            said = re.sub(re.escape(without_number(heading)) or "^$", " , ", said, flags=re.IGNORECASE)
            own = re.match(r"\W*第?([一二三四五六七八九十]+|\d+)", heading) if without_number(heading) != heading.strip() else None
            right["part"].add(own[1] if own else str(headings.index(n) + 1))
    if places and (m := re.search(r"\b(?:section|part) of (?:the )?(?:\w+ paragraph|paragraph \w+)\b", said, re.IGNORECASE)):
        return f"it says “{m[0]}”, but the paragraph is the one that stands in the part"
    count, nth = {w: n for n in range(1, 21) for w in (spoken.number(n, "zh" if here else "en"), str(n))}, {nth_one(n): n for n in range(1, 21)}
    either = lambda some: "|".join(sorted(some, key=len, reverse=True))
    for what, some in right.items():
        some = {count.get(str(x), x) for x in some}
        for m in re.finditer(NUMBERED[what][here].format(n=either(count), nth=either(nth)), said, re.IGNORECASE) if some else ():
            if (count | nth)[next(filter(None, m.groups())).casefold()] not in some:
                return f"it says “{m[0]}”, and that is another {what} than the one that is meant"
    return ""


def loosely(words: str) -> str:
    """A text in which all numbers look the same, whether they are written or spoken."""
    words = words.casefold().replace("’", "'").replace("%", " percent ").replace("&", " and ")
    if chinese(words):
        return re.sub(r"[\W_]+", "", re.sub(r"(百分之)?[零一二三四五六七八九十百千万两〇点\d][零一二三四五六七八九十百千万两〇点\d.,:年月日号]*", "0", words.replace("percent", "")))
    count = "|".join([*spoken.SMALL, *spoken.TENS[2:], *spoken.ORDINAL.values(), "sixth", "seventh", "tenth", "hundred", "thousand", "million", "point", "percent", "and", "oh"])
    some = ["#" if re.fullmatch(rf"\d[\d.,:]*|({count})(-?({count}))*", w) else re.sub("'s$|'", "", w) for w in re.findall(r"[a-z']+|\d[\d.,:]*", words)]
    return " " + " ".join(w for n, w in enumerate(some) if w != "#" or some[n - 1 : n] != ["#"]) + " "


def widened(place: Row, said: str) -> str:
    """Why a request does not say just the few words of a text that are meant, or nothing. Whole sentences may be told in any way."""
    words, holds, lower = place.get("at", [{}])[0].get("words", "").strip(), place.get("holds", ""), said.casefold()
    if not words or norm(words) == norm(holds):
        return ""
    k = holds.find(words)
    before, after = holds[:k].rstrip(), holds[k + len(words) :]
    if k >= 0 and (not before or before[-1] in ".!?。！？;；:：\n") and (not after.strip() or words[-1] in ".!?。！？" or re.match(r"\s*[。！？\n]|[.!?](\s|$)", after)):
        return ""
    if loosely(words) not in loosely(said) and norm(words) not in norm(said):
        return f"it does not say the words that are meant as they stand there: {words}"
    k, (follows, about_it, part) = lower.find(words.casefold()), AROUND["zh" if chinese(said) else "en"]
    if k >= 0 and (re.match(follows, lower[k + len(words) :]) or re.search(about_it, lower[max(0, k - 60) : k]) and re.match(part, lower[k + len(words) :])):
        return f"only these words are meant, and not the sentence or the paragraph in which they stand: {words}"
    return ""


def cut_off(path: str, file: Row) -> str:
    """The rest of a word at the end of the name of a file from elsewhere, or nothing."""
    words = lambda x: re.findall(r"[^\W\d_]+", x.casefold())
    last, title = words(Path(path).stem)[-1:], words(file.get("title_of_source", ""))
    return last[0] if last and not chinese(last[0]) and last[0] not in title and any(w.startswith(last[0]) for w in title) else ""


def part_of_one(task: Row) -> bool:
    """Whether some result is shown as 0.35, and nobody asks to have it shown as a percentage."""
    parts = [c for c in task["changes"] if c["function"] in ("formula share", "formula part") or c["function"] == "formula growth" and "hundred" not in c["value"]]
    return bool(parts) and "NumberFormatPercent" not in task["functions"]


def far_down(task: Row, known: Row) -> list[int]:
    """The first rows of the places that nobody finds without a number."""
    this = any(task.get("start", {}).get(k) for k in THIS)
    some = [(known["files"][path], c["place"]) for n, c in enumerate(task["changes"]) if (n or not this) and (path := about(task, c)[1]) and path.endswith(".xlsx") and c["place"]["kind"] != "under a column" and not c["place"].get("but")]
    return [row for file, place in some if (cells := cells_of(file, place["at"][0])) and (row := min(r for r, _ in cells)) > FAR_DOWN]


def slides_in(said: str, lang: str, count: int) -> set[int]:
    """The slides that are named by their number, counted from 0."""
    if lang == "zh":
        return {n for n in range(count) if re.search(rf"第({spoken.number(n + 1, lang)}|{n + 1})[张页]", said)}
    out = set()
    for n in range(count):
        *tens, last = spoken.number(n + 1, lang).split("-")
        nth = "[- ]".join([*tens, spoken.ORDINAL.get(last, last + "th")])
        if re.search(rf"\bslides? (number )?({'[- ]'.join([*tens, last])}|{n + 1})(?![- ]?({'|'.join(spoken.SMALL[1:10])}))\b|\b{nth} (slide|one)\b", said, re.IGNORECASE):
            out.add(n)
    return out


def recognized(known: Row, path: str, said: str) -> bool:
    """Whether enough of the name of this file is said to find it: two words, or four Chinese characters in a row, and not only what other files of its kind have as well."""
    def pieces(p: str) -> set[str]:
        name = Path(p).stem.casefold()
        if chinese(name):
            name = norm(name)
            return {name[i : i + 4] for i in range(max(1, len(name) - 3))}
        return {w for w in re.findall(r"[^\W_]{3,}", name) if w not in SMALL_WORDS}

    mine, others = pieces(path), [pieces(p) for p, f in known["files"].items() if p != path and f["kind"] == known["files"][path]["kind"]]
    found = {x for x in mine if (x in norm(said) if chinese(x) else re.search(rf"(?<![a-z]){re.escape(x)}", said.casefold()))}
    return len(found) >= (1 if chinese(Path(path).stem) else min(2, len(mine))) and not any(found <= x for x in others)


def out_of_order(task: Row, known: Row, said: str) -> str:
    """What is wrong with how an order is said, or nothing: only days are early or late, only numbers are large or small, and only words go by the alphabet."""
    for c in (c for c in task["changes"] if c["function"] in ("SortAscending", "SortDescending") and known.get("files")):
        at = c["place"]["at"][0]
        t = next(t for t in known["files"][about(task, c)[1]]["tabs"] if t["name"] == at["sheet"])
        nth = column(re.match("[A-Z]+", at["cells"])[0])
        values = [str(row[nth]) for row in t["rows"] if row[nth] != ""]
        # Numbers that are written as words, such as 3/6, have a size as well.
        kinds = {"days"} if all(re.fullmatch(r"\d{4}-\d\d-\d\d", v) for v in values) else {"numbers"} if all(re.match(r"-?[\d.,/%]+$", v) for v in values) else {"words", "numbers"} if values[0][:1].isdigit() else {"words"}
        rest = re.sub(re.escape(str(t["headings"][nth])), " ", said, flags=re.IGNORECASE)
        found = {kind: m[0] for kind, words in ORDERS.items() if (m := re.search(words, rest, re.IGNORECASE))}
        if found and not kinds & {*found} and not (kinds == {"days"} and {*found} == {"numbers"}):
            return f"“{next(iter(found.values()))}” does not fit what stands in this column"
    return ""


def about_files(task: Row, known: Row) -> dict[str, Row]:
    """The files that a task is about."""
    return {p: known.get("files", {}).get(p, {}) for c in task["changes"] if (p := about(task, c)[1])}


def columns(task: Row, known: Row) -> list[str]:
    """The names of the columns of all tables in these files."""
    return [str(n).strip() for f in about_files(task, known).values() for n in (*(x for t in f.get("tabs", ()) for x in t.get("headings", ())), *(x for b in f.get("blocks", ()) if b.get("table") for x in b["table"][0]))]


def headings(task: Row, known: Row) -> list[str]:
    """The names of these files, of their tabs and of the columns of their tables, and what tells the places."""
    said = [n for c in task["changes"] for n in re.findall("“(.+?)”", c["place"].get("says", ""))]
    return said + [n.strip() for p, f in about_files(task, known).items() for n in (Path(p).stem, *(t["name"] for t in f.get("tabs", ())))] + columns(task, known)


def shortened(names: list[str]) -> dict[str, str]:
    """What is cut short in these names, and what people say for it."""
    parts, whole = {w.casefold() for n in names for w in re.findall(r"[A-Za-z]+", n)}, {n.casefold() for n in names}
    return {s: full for s, full in IN_FULL.items() if s.casefold() in parts} | {s: full for s, full in DAY_IN_FULL.items() if s.casefold() in whole}


def cut_short(task: Row, known: Row, said: str) -> str:
    """What is wrong with how a heading is said that is written in short or with its unit, or nothing."""
    for words in task.get("goal", {}).get("typed", ()):
        said = re.sub(re.escape(str(words)), " ", said, flags=re.IGNORECASE)
    names = headings(task, known)
    cut = shortened(names) if known.get("lang") == "en" else {}
    if short := next((s for s in cut if re.search(rf"\b{s}\b", said, re.IGNORECASE)), ""):
        return f"“{short}” is only written like that, and people say “{cut[short]}”"
    for name, unit in ((n[: u.start()], u["unit"]) for n in columns(task, known) if (u := UNIT.search(n)) and u.start() and u["unit"]):
        read = r"\W*(每|per)?\W*".join(f"({re.escape(part)}|{UNITS_READ.get(part, '^$')})" for part in unit.split("/"))
        if re.search(rf"{re.escape(name)}\W*{read}(?![a-z数序])", said, re.IGNORECASE):
            return f"nobody reads out the unit behind “{name}”"
    months = "|".join(m for m in spoken.MONTHS if m in {*cut.values(), *names}) if known.get("lang") == "en" else ""
    if months and (m := re.search(rf"\b({months}) of\b(?! (the (same |current |last |next )?(year|quarter)|this|last|next|twenty|two thousand|\d))", said, re.IGNORECASE)):
        return f"people say “{m[1].capitalize()} for” something in the table, and not “{m[1].capitalize()} of” it"
    return ""


def named_folder(folder: str, said: str) -> bool:
    """Whether a word of the name of this folder is said, or half of a Chinese name."""
    name = Path(folder).name.casefold()
    if chinese(name):
        pairs = {name[i : i + 2] for i in range(max(1, len(name) - 1))}
        return 2 * sum(p in norm(said) for p in pairs) >= len(pairs)
    return norm(name) in norm(said) or any(w in norm(said) for w in re.findall(r"[^\W_]{3,}", name) if w not in SMALL_WORDS)


def unseen_folder(task: Row, said: str) -> str:
    """The folder in which something is done if the screen does not show it and nobody names it, or nothing. In the home folder everybody has the same few folders."""
    start = task.get("start", {})
    around = {terminal.folder_of(c["place"]) for c in task["changes"] if c["place"].get("path") and c["place"]["kind"] not in ("in the trash", "whole trash")}
    return next((f for f in sorted(around) if f not in (start.get("terminal"), start.get("folder"), "", *files.STANDARD) and not named_folder(f, said)), "")


def hidden(task: Row) -> list[str]:
    """The files that a request has to name, because the screen does not show them: the one that is changed, and the one in which a number is looked up."""
    front = [one["file"] for one in task["start"].get("open", ())][-1:]
    paths = [path for c in task["changes"] if (path := about(task, c)[1])]
    return [*dict.fromkeys([p for p in paths if front != [p]] + [c["value"]["path"] for c in task["changes"] if c["function"] == "look up"])]


def ask(model: Model, system: str, prompt: str, form: Row, temperature: float, seed: int, tokens: int = 600) -> Row:
    for n in range(3):
        try:
            return model.ask(system, prompt, form, temperature=temperature, seed=seed + n, tokens=tokens)
        except Unfinished:
            continue
    raise Bad("no answer")


def listen(task: Row, known: Row, request: str, reader: Model, check: Callable[[Row, str], bool]) -> list[str]:
    """What keeps somebody who hears this request and sees the screen from doing what was meant. The reading model says what it takes the request for."""
    if why := unnamed(task, known, request):
        return [why]
    listing, one, where = answers(task, known)
    form = record(sounds=SOUNDS, changes=listed(one, 0, 6))
    prompt = SAY["read"].format(contents=computer(known, task), screen=screen(known, task["start"], task["changes"]), changes=listing, request=request, where=where)
    why = misread(known, task, ask(reader, SAY["reader"], prompt, form, 0.0, 0), check)
    for name in terminal.away(task) if task["app"] == "terminal" and not why else ():
        if ask(reader, SAY["reader"], SAY["into"].format(request=request, name=name), record(said={"enum": ["yes", "no"]}), 0.0, 0)["said"] == "no":
            return [f"it does not say into which folder the new file “{name}” goes"]
    if why and why[0].startswith("it sounds "):
        # Asked for right away, the reason makes the reading model find fault with more requests.
        why[0] += ": " + ask(reader, SAY["reader"], prompt + SAY["reason"].format(sounds=why[0].split()[-1]), record(reason=text(160)), 0.0, 0)["reason"]
    return why


def unnamed(task: Row, known: Row, said: str) -> str:
    return next((f"nobody can tell that the file “{Path(p).stem}” is meant" for p in hidden(task) if not recognized(known, p, said)), "")


def answers(task: Row, known: Row) -> tuple[str, Row, str]:
    """What can be done in the programs that a task is about, the form in which the reading model names one change, and how it names the place."""
    if task["app"] in SWITCHED:
        names = [s.id for s in switches.SWITCHES if s.app == task["app"]]
        return "\n".join([SAY["switch"], SAY["open"], SAY["other"]]), record(change={"enum": [*names, "open", "other"]}, value=text(80)), SAY["where"]["switched"]
    if task["app"] == "browsing":
        some = [a for a in browsing.ACTIONS if a.what in browsing.SORTS]
        listing = [f"{a.id} = {browsing.SORTS[a.what]}: {a.does}" + (f" ({a.given})" if a.given else "") for a in some]
        return "\n".join([*listing, SAY["open"], SAY["other"]]), record(change={"enum": [*(a.id for a in some), "open", "other"]}, what=text(160), where=text(60), value=text(160)), SAY["where"]["browsing"]
    if task["app"] == "terminal":
        listing = [f"{a.id} = {terminal.SORTS[a.what]}: {a.does} ({a.given})" for a in terminal.ACTIONS]
        ends = {"enum": ["", *files.SORTS]}
        return "\n".join([*listing, SAY["open"], SAY["other"]]), record(change={"enum": [*terminal.BY_ID, "open", "other"]}, path=text(200), ending=ends, name=text(80), to=text(200), line=text(160), word=text(60), number={"type": "integer", "minimum": 0, "maximum": 999}), SAY["where"]["terminal"]
    apps, either = [*dict.fromkeys(about(task, c)[0] for c in task["changes"])], task.get("what") == "either"
    options = {called(f.id): f for app in reversed(apps) for f in ([f for f in files.ACTIONS if f.what != "several files" and not f.id.endswith(" folder") or f.id == "view.rename folder"] if app == "files" else [f for (a, _), f in FUNCTIONS.items() if a == app and not f.id.startswith("formula") and (f.id not in ONE_CELL if either else f.places or f.id in task.get("functions", ()) or task.get("what") == "few words" and f.id in FEW_WORDS)])}
    listing = "\n".join([SAY["lookup"] if f.id == "look up" else f"{name} = {f.does}" + (f" (value: {f.given})" if f.given else "") for name, f in options.items()] + ([SAY["formula"]] if "scalc" in apps else []) + [SAY["open"], SAY["other"]])
    names = [*options, *(["formula"] if "scalc" in apps else []), "open", "other"]
    office = [p for p, f in known["files"].items() if f["kind"] in APPS]
    tabs = [t["name"] for p in office for t in known["files"][p].get("tabs", ())]
    source = {"source": {"enum": ["", *office]}} if "look up" in task["functions"] else {}
    more = {"words": text(160)} if "swriter" in apps else {}
    # With this for every task, the reading model leaves out rows that nobody has spoken of.
    but = any(c["place"].get("but") for c in task["changes"])
    if but:
        more["except"] = text(60)
    # A text with a longest length cannot hold quotation marks, and formulas need them.
    one = record(change={"enum": names}, **source, file=text(200) if "files" in apps else {"enum": office}, tab={"enum": ["", *dict.fromkeys(tabs)]}, where=text(120), **more, value=text())
    return listing, one, " ".join(SAY["where"][x] for x in (*apps, *(["all_but"] if but else [])))


def which_one(file: Row, place: Row) -> str:
    """How a request tells which of several places in a text is meant, where the same words stand, or nothing if there is only one."""
    at = place["at"][0]
    if "words" not in at or len(every := standing(file, at["words"])) < 2:
        return ""
    if nth := place.get("counted"):
        return SAY["by_count"].format(words=at["words"], many=len(every), nth="last" if nth == len(every) else nth_one(nth))
    here = part_of(file, at["paragraphs"][0])
    return SAY["by_paragraph" if [part_of(file, n) for n in every].count(here) > 1 else "by_part"].format(words=at["words"], many=len(every))


def nth_one(n: int) -> str:
    return spoken.ORDINAL.get(word := spoken.number(n, "en"), f"{word}th")


def part_of(file: Row, block: int) -> int:
    """The block with the heading above this one, or -1."""
    return next((n for n in range(block, -1, -1) if file["blocks"][n].get("style", "").startswith("Heading")), -1)


def made_clear(task: Row, known: Row) -> list[str]:
    """What the words have to make clear, so that somebody who does not see these notes finds the file and the place."""
    changes = task["changes"]
    looked_up = [c["value"]["path"] for c in changes if c["function"] == "look up"]
    rules = [SAY["looked_up" if p in looked_up else "file_said"].format(name=Path(p).stem) for p in hidden(task)]
    if any(p.endswith(".xlsx") for p in hidden(task)):
        rules.append(SAY["table_said"])
    if known["lang"] == "en" and (cut := shortened(headings(task, known))):
        rules.append(SAY["in_full"].format(words=", ".join(f"“{full}” for “{short}”" for short, full in cut.items())))
    if any(UNIT.search(name) for name in columns(task, known)):
        rules.append(SAY["no_units"])
    for n, place in ((n, c["place"]) for n, c in enumerate(changes) if c["function"].startswith("formula")):
        rules.append((SAY["asked"][task["asked"]] if "asked" in task else SAY["formula_said"]) + (SAY["here"] if n == 0 and task["start"].get("selected") else SAY["cell_said"].format(cell=place["at"][0]["cells"]) if place["kind"] == "beside the table" else SAY["every_row"] if place["kind"] in NEW_COLUMN else ""))
    rules += [SAY["read_out"].format(words=c["value"]["said"]) + SAY["kept"][c["value"]["kind"]] for c in changes if c["function"] == "type as it is"]
    rules += [rule for n, c in enumerate(changes) if (path := about(task, c)[1]) and (n or not any(task["start"].get(k) for k in THIS)) and (rule := which_one(known["files"][path], c["place"]))]
    if any(c["place"].get("but") and "points of the list" in c["place"]["says"] for c in changes):
        rules.append(SAY["points_only"])
    if any(known["files"][path].get("names") for c in changes if (path := about(task, c)[1])):
        rules.append(SAY["no_people"])
    if part_of_one(task):
        rules.append(SAY["part_of_one"])
    if any(c["function"].startswith("Downloads: ") for c in changes):
        rules.append(SAY["downloads_said"])
    if task["app"] == "terminal":
        rules.append(SAY["terminal_said" if terminal.seen(task["start"]) else "terminal_named"])
    return [*dict.fromkeys([*rules, *(SAY["far_down"].format(row=r) for r in far_down(task, known))])]


def names_of(task: Row, lang: str) -> list[str]:
    """What the functions of a task are called in the program."""
    return [*dict.fromkeys(n for c in task["changes"] for n in NAMES.get(f"{about(task, c)[0]} {c['function']}", {}).get(lang, ()))]


def worded(task: Row, lang: str) -> list[str]:
    names = names_of(task, lang) if task.get("words") != "name" else [*dict.fromkeys(NAMES[id][lang][0] for c in task["changes"] if NAMES.get(id := f"{about(task, c)[0]} {c['function']}", {}).get(lang))]
    return [SAY["worded"][task["words"]].format(names=", ".join(names))] if task.get("words") and names else []


def nameless(problems: list[str]) -> bool:
    """Whether the writing model finds no other words for something than its name."""
    return sum("does not know that it is called" in p for p in problems) > 1


def say(task: Row, known: Row, writer: Model, reader: Model, rng: random.Random, check: Callable[[Row, str], bool], like: str = "") -> Row:
    """Has the request written, and written again until the reading model understands exactly what was meant. With `like`, it sounds like this other request."""
    app, changes = task["app"], task["changes"]
    where, contents = screen(known, task["start"], changes), computer(known, task)
    this = next((k for k in THIS if task["start"].get(k)), "")
    rules = [SAY["switch_said"][task["asked"]] if app in SWITCHED else SAY["this"][this] + SAY["this"]["others"] * (len(changes) > 1) if this else SAY["not_chosen"], *made_clear(task, known)]
    if typed := task["goal"].get("typed", []):
        rules.append(SAY["exact"].format(words=", ".join(typed)))
    if like:
        rules.append(SAY["like"].format(request=like))
    problems: list[str] = []
    seen: list[str] = []
    style = SAY["same_style"] if like else rng.choice(SAY["styles"])
    for n in range(TRIES):
        if nameless(problems):
            task = task | {"words": "name"}
        told = "".join(f"{r}\n" for r in rules + worded(task, known["lang"]) + ([SAY["again"].format(why="; ".join(dict.fromkeys(p.split(" (understood")[0] for p in problems)))] if problems else []))
        prompt = SAY["request"].format(job=known["me"]["job"] or "an office worker", screen=where, notes=notes(task), rules=told, style=style)
        request = ask(writer, SAY["write"].format(language=LANGUAGES[known["lang"]]), prompt, record(request=text(400, 4)), 0.8, rng.randrange(1 << 30))["request"]
        request = numbers_said(contents, typed, at_said(re.sub("[“”\"]", "", request).strip()))
        missing = [w for w in typed if norm(w) not in norm(request)]
        problem = f"these words are missing: {', '.join(missing)}" if missing else unspoken(known, contents, typed, request) or slip(task, known, request) or (f"it does not say which row is meant: {row}" if (row := rowless(task, known, request)) else "") or like and unlike(like, request)
        why = [problem] if problem else listen(task, known, request, reader, check)
        if not why:
            return {"request": request, "tries": n + 1} | ({"words": task["words"]} if "words" in task else {})
        problems += why
        seen += [f"{request} -> {w}" for w in why]
    raise Bad("nobody understands it:" + "".join(f"\n        {x}" for x in seen))


def unlike(one: str, other: str) -> str:
    """Why two requests can be told apart by something else than by what they ask for, or nothing."""
    pieces = lambda x: [*norm(x)] if chinese(x) else re.findall(r"[\w']+", x.casefold())
    a, b = pieces(one), pieces(other)
    if a == b:
        return "it is the same as the other request, although something else is wanted"
    if not 0.7 < len(a) / len(b) < 1.43:
        return "it is much longer or shorter than the other request"
    return "" if SequenceMatcher(None, a, b, autojunk=False).ratio() >= ALIKE_WORDS else "it has too few words in common with the other request"


def pointless(task: Row, known: Row, *models: Model) -> str:
    """Why new words have nothing to do with their file, or why the result of a formula means nothing."""
    for c in task["changes"]:
        app, path = about(task, c)
        f = FUNCTIONS.get((app, c["function"]))
        formula = bool(f) and f.id.startswith("formula")
        if not f or not (formula or f.typed or f.id == "SearchDialog") or f.id == "fill the empty cells" and c["value"]["value"] in (0, *NOTHING[known["lang"]]):
            continue
        alone = {"app": app, "changes": [c], "goal": {"file": path}, "start": {"open": []}}
        prompt = SAY["sense"]["result" if formula else "words"].format(contents=computer(known, alone), name=Path(path).stem, note=notes(alone))
        form = record(stand_for=text(200), called=text(80), judged={"enum": ["useful", "odd", "meaningless"]}) if formula else record(file=text(160), words=text(160), judged={"enum": ["fit", "loose", "unrelated"]})
        judged = [ask(model, SAY["sense"]["judge"], prompt, form, 0.0, 1)["judged"] for model in models]
        if {"meaningless", "unrelated"} & {*judged} or not {"useful", "fit"} & {*judged} and f.id != "fill the empty cells":
            return f"{notes(alone).removeprefix('- ')[:200]} ({', '.join(judged)})"
    return ""


def marked(file: Row, model: Model, seed: int) -> Row:
    """The few words and the single words of a text that a model thinks its owner could want to mark, some of them in more than one place, and some with a comment and a footnote if there is a good one."""
    zh = chinese(texts := "\n".join(b["words"] for b in file["blocks"] if "words" in b))
    lang, clean = "zh" if zh else "en", lambda w: w.strip(" .,;:!?，。；：、！？“”\"")
    form = record(words=listed(text(40), 1, 16), again=listed(text(40), 0, 8), **({} if zh else {"single": listed(text(24), 0, 12)}))
    listing = [ask(model, SAY["marked"]["who"], SAY["marked"][lang].format(text=texts), form, 0.6, seed + n) for n in range(2)]
    out: Row = {w: {} for some in listing for group in some.values() for x in group if (w := clean(x)) in texts}
    noted = random.Random(seed).sample([*out], min(len(out), NOTED))
    asked = SAY["marked"]["notes"].format(text=texts, language=LANGUAGES[lang], words="\n".join(f"- {w}" for w in noted))
    for note in ask(model, SAY["marked"]["who"], asked, record(notes=listed(record(words=text(40), comment=text(60), footnote=text(60)), 1, NOTED)), 0.6, seed, 2000)["notes"] if noted else ():
        said = {id: clean(note[kind]) for id, kind in (("InsertAnnotation", "comment"), ("InsertFootnote", "footnote"))}
        out |= {w: {id: x for id, x in said.items() if re.fullmatch("[\u4e00-\u9fff]{4,16}" if zh else r"[A-Za-z][a-z']*( [A-Za-z][a-z']*){1,8}", x)} for w in noted if w == clean(note["words"])}
    return out


def cut_out(task: Row, model: Model) -> str:
    """The few words that nobody would pick out, because a model finds that they are a piece of something longer or mean nothing by themselves."""
    for place in (c["place"] for c in task["changes"]) if task.get("what") == "few words" else ():
        words = place["at"][0]["words"]
        if (judged := ask(model, SAY["sense"]["judge"], SAY["sense"]["whole"].format(text=place["holds"], words=words), record(judged={"enum": ["whole", "cut", "empty"]}), 0.0, 1)["judged"]) != "whole":
            return f"“{words}” ({judged})"
    return ""


def senseless(task: Row, known: Row, *models: Model) -> str:
    """Why nobody would want this with such files, if all of the models think so, or that nothing is asked for."""
    if any(ask(model, SAY["sense"]["judge"], SAY["sense"]["asks"].format(request=task["request"]), record(answer={"enum": ["ask", "tell"]}), 0.0, 1)["answer"] == "tell" for model in models):
        return "it only says how something is"
    prompt = SAY["sense"]["ask"].format(contents=computer(known, task), request=task["request"], notes=notes(task))
    for model in models:
        answer = ask(model, SAY["sense"]["judge"], prompt, record(reason=text(200), sense={"enum": ["yes", "strange", "no"]}), 0.0, 1)
        if answer["sense"] != "no":
            return ""
    return answer["reason"]


def pick(picker: Picker, count: int, seed: int, what: tuple[str, ...] = ()) -> tuple[list[Row], Counter]:
    """Tasks for one person, with as many of every length as SHARES says, and why others were given up. With `what`, only tasks of these KINDS, in turn."""
    rng, out, given_up = picker.rng, [], Counter()
    some_length = lambda: rng.choices(range(len(SHARES)), [share for _, share in SHARES])[0]
    for n in range(count):
        wanted = some_length()
        # Only the programs of LibreOffice have functions that are kept for testing.
        apps = [a for a in PROGRAMS if a in APPS.values() or picker.use == "training" and (wanted > 0 if a in SWITCHED else wanted > 1 if a == "several" else wanted > 0 and "web" in picker.known if a == "browsing" else wanted > 0 and "texts" in picker.known if a == "terminal" else True)]
        app = rng.choices(apps, [PROGRAMS[a] for a in apps])[0]
        for _ in range(60):
            try:
                task = KINDS[what[n % len(what)]](picker, some_length()) if what else picker.several_task(wanted) if app == "several" else picker.home_task(wanted) if app == "files" else picker.web_task(wanted) if app == "browsing" else picker.terminal_task(wanted) if app == "terminal" else picker.switch_task(app, wanted) if app in SWITCHED else picker.office_task(app, wanted, picker.use == "exam" and rng.random() < 0.5)
            except Bad as problem:
                given_up[str(problem)[:200]] += 1
                continue
            if all(task["changes"] != t["changes"] for t in out):
                touched = {path for c in task["changes"] if (path := about(task, c)[1])}
                picker.used.update(touched)
                # Files from elsewhere bring along where they are from.
                files_from = {path: {k: f[k] for k in ("title_of_source", "source", "version", "license")} | {k: v for k, v in f.get("record", {}).items() if k == "authors"} for path in sorted(touched) if "source" in (f := picker.known["files"][path])}
                out.append({"id": f"{picker.folder.name}-{seed}-{n:03d}", "contents": picker.folder.name, "lang": picker.known["lang"], "use": picker.use, "same_request": None, "sources": SOURCES | ({"contents": "see files", "files": files_from} if files_from else {})} | task)
                if {about(task, c)[0] for c in task["changes"]} & {*APPS.values()}:
                    out[-1]["words"] = {"formula": "name", "result": "outcome"}.get(task.get("asked", "")) or ("outcome" if rng.random() < OUTCOME else "name")
                if what and rng.random() < PAIRED:
                    try:
                        id = out[-1]["id"]
                        out.append(picker.near(out[-1]) | {"id": f"{id}-near", "pair": id})
                        out[-2]["pair"] = f"{id}-near"
                    except Bad as problem:
                        given_up[f"no pair: {str(problem)[:200]}"] += 1
                break
    return out, given_up


# What only some lists are made of.
KINDS = {"few-words": Picker.words_task, "deleting": Picker.delete_task, "ranges": Picker.range_task, "formulas": Picker.formula_task, "two-files": Picker.spread_task, "table-work": Picker.work_task, "page-work": Picker.page_task, "browsing": Picker.web_task, "terminal": Picker.terminal_task}


def tasks(folder: Path, office: Office, window: Window, shell: Shell, writer: Model, reader: Model, count: int, seed: int, kept_out: dict[str, set[str]], use: str = "training", what: tuple[str, ...] = (), at_once: int = 4) -> tuple[list[Row], list[str]]:
    """Tasks for one person with their requests, and the reasons why others have none."""
    picker = Picker(folder, office, random.Random(f"{folder.name} {seed}"), kept_out, use, window, shell)
    if "few-words" in what:
        picker.marked = {path: marked(picker.known["files"][path], writer, 10 * seed) for path in picker.free("swriter")}
    picked, given_up = pick(picker, count, seed, what)

    def one(task: Row, like: str = "") -> Row | str:
        known = picker.known | {"trash": task["start"].get("trash", [])}
        try:
            if why := cut_out(task, reader):
                raise Bad(f"nobody would pick this out: {why}")
            if why := pointless(task, known, reader, writer):
                raise Bad(f"it is good for nothing: {why}")
            said = task | say(task, known, writer, reader, random.Random(task["id"]), lambda change, formula: picker.right_formula(task, change, formula), like)
            if why := senseless(said, known, reader, writer):
                raise Bad(f"nobody would want it: {why}")
            return said
        except Bad as problem:
            return f"{task['id']} {', '.join(task['functions'])}: {problem}"

    def with_pair(task: Row) -> list[Row | str]:
        """A task, and after it the one that sounds like it. If only one of them can be understood, it stands alone."""
        done = [one(task)]
        if other := next((t for t in picked if t.get("pair") == task["id"]), None):
            done.append(one(other, done[0]["request"] if isinstance(done[0], dict) else ""))
        return done if len(done) == 2 and all(isinstance(t, dict) for t in done) else [{k: v for k, v in t.items() if k != "pair"} if isinstance(t, dict) else t for t in done]

    def once_more(task: Row) -> Row | None:
        """The same request may be unclear from another beginning, and nobody closes a window that is not there."""
        if task["begins"] == "dialog" and re.search(IN_THE_WAY, task["request"], re.IGNORECASE):
            return None
        try:
            other = picker.again(task, random.Random(task["id"]).choices(range(len(SHARES)), [share for _, share in SHARES])[0])
            unclear = slip(other, picker.known, other["request"]) or listen(other, picker.known, other["request"], reader, lambda change, formula: picker.right_formula(other, change, formula))
            return None if unclear else other
        except Bad:
            return None

    with ThreadPoolExecutor(at_once) as pool:
        done = [t for some in pool.map(with_pair, [t for t in picked if not t["id"].endswith("-near")]) for t in some]
        good = [t for t in done if isinstance(t, dict)]
        good += [t for t in pool.map(once_more, [t for t in good if "pair" not in t]) if t]
    return good, [t for t in done if isinstance(t, str)] + [f"{n} times: {why}" for why, n in given_up.most_common()]


def is_kept(name: str, homes: set[str]) -> bool:
    """A name without a letter at its end, such as en003, stands for all the contents of a person: en003b, en003c and so on."""
    return name in homes or re.sub(r"(?<=\d)[a-z]$", "", name) in homes


def folders_of(homes: Path, kept_homes: set[str], use: str) -> list[Path]:
    return sorted(p.parent for p in homes.glob("*/files.json") if use == "exam" or not is_kept(p.parent.name, kept_homes))


def by_person(out: Path, jobs: list[tuple[Any, ...]], at_once: int, what: str) -> list[Row]:
    """Does one job for each person, and writes down what comes of it as soon as it is done."""
    rows: list[Row] = []
    with ProcessPoolExecutor(at_once) as pool, out.open("w", encoding="utf-8") as file:
        for job in as_completed([pool.submit(*job) for job in jobs]):
            try:
                made, lost = job.result()
            except CutOff as problem:
                made, lost = [], [str(problem)]
            rows += made
            file.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in made)
            file.flush()
            print("\n".join([f"{made[0]['contents'] if made else 'nobody'}: {len(made)} {what}", *(f"  {why}" for why in lost)]), flush=True)
    print(f"{len(rows)} {what} for {len(jobs)} people")
    return rows


def for_one(folder: Path, *more: Any) -> tuple[list[Row], list[str]]:
    with Office() as office, Window() as window, Shell() as shell:
        return tasks(folder, office, window, shell, *more)


def write(homes: Path, out: Path, each: int, seed: int, writer: Model, reader: Model, kept_out: dict[str, set[str]], kept_homes: set[str], use: str, at_once: int, what: tuple[str, ...] = ()) -> None:
    """Tasks for everybody who has a home folder. Nothing for training is made from the homes that are kept for tests."""
    by_person(out, [(for_one, folder, writer, reader, each, seed, kept_out, use, what) for folder in folders_of(homes, kept_homes, use)], at_once, "tasks")
