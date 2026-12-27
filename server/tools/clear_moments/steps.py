"""Tells steps apart by their text, whatever language the user speaks."""

import re

MENUS = "(?-i:Edit|Insert|Format|Styles|Table|Tools|Sheet|Data|Slide|Rows?|Columns?)"
COMMAND = (
    rf"(?:open the menu|choose|click(?: on)?(?: the)?) {MENUS}\b(?! \d)|.*(?:\b{MENUS} menu|submenu)\b"
    r"|click\b.*\bbutton\b.* (?:in|on) the (?:side|tool)bar\b"
)
COMMANDS, SUBMENU = re.compile(COMMAND, re.I), re.compile("open [A-Z]")
BUTTONS = "ok|next|open|finish|save|insert|apply|done|create|rename|select|add|yes|continue|confirm|replace"
ENTERS = re.compile(r"(?:enter|paste|type)\b|输入|键入", re.I)
DATE, TIME = re.compile(r"\b\d{4}-\d\d-(\d\d)\b"), re.compile(r"\b(\d{1,2}):(\d\d)\b")
CLOSES = re.compile(r"close\b|press escape", re.I)
CONFIRMS = re.compile(
    rf"\b(?:{BUTTONS}) button\b|\bbutton (?:{BUTTONS})\b|^(?:press (?:enter|return)|take what|click (?:ok|done|save(?! as| for later)))\b", re.I
)
FORMULA = re.compile(r"[\"“]=([A-Z]+)")
COMPUTES = {
    "en": {
        "AVERAGE": "average|mean", "COUNT": "count|many|number", "LARGE": "biggest|highest|largest|most",
        "MAX": "biggest|highest|largest|latest|longest|max|most", "MEDIAN": "median|middle",
        "MIN": "cheapest|earliest|fewest|least|lowest|min|shortest|smallest", "SUM": "add|sum|total",
    },
    "zh": {
        "AVERAGE": "平均|均值", "COUNT": "多少|几|计数|统计|[个行条次]数|数量", "LARGE": "第.[大高多]", "MAX": "最[大高多晚长贵]", "MEDIAN": "中位",
        "MIN": "最[小低少早短便]", "SUM": "合计|总|和|加",
    },
}
OPENS = re.compile(
    r"(?:open|go to) (?-i:[A-Z][a-z]+)$|open the (?:end time|menu for|menu with)\b"
    r"|(?:open|go (?:back )?to|click) (?:the )?(?:cart|folder|front page|label menu|list of|menu Window$|orders|search|settings|sheet)\b"
    r"|.*\bfor a new event$", re.I
)


def computes(text: str, language: str) -> list[str]:
    """How people say what a formula in a step computes."""
    return [spoken for function in FORMULA.findall(text) for name, spoken in COMPUTES[language].items() if name in function]
