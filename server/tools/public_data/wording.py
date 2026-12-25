"""Lets an open model word the goals of AgentNet tasks the way someone would say them to the computer.

An English goal keeps its words, and only numbers and signs are written out. A Chinese request is told anew, with all names
as they are on the screen. The model gives several versions of each, and `chosen` takes the first one that passes the checks.
"""

import json
import re
from collections.abc import Iterable

from public_data.sample import rank

VERSIONS = 4
COMPUTER = {"en": {"Windows": "a Windows computer", "Darwin": "a Mac", "Ubuntu": "an Ubuntu computer"}, "zh": {"Windows": "Windows 电脑", "Darwin": "Mac", "Ubuntu": "Ubuntu 电脑"}}

ENGLISH = """This is what someone wants done on {computer}: {goal}

Write it down the way this person says it aloud.
- Keep every word, in the same order. Don't correct, shorten or add anything.
- Write numbers the way they are said: 14 is "fourteen", 3.5 is "three point five", 2048 is "two thousand forty-eight", 12:30PM is "twelve thirty PM".
- Write signs as words where someone says them: 20% is "twenty percent", $5 is "five dollars", yamaha.com is "yamaha dot com", me@site.org is "me at site dot org", report_v2.docx is "report v two dot docx". Leave out signs that nobody says.
- Use only letters, spaces, apostrophes, hyphens and the marks , . ? !

Answer in JSON. "spoken": the request as it is said."""

CHINESE = """下面是一个人想在 {computer} 上做的事，原文多半是英文：
{goal}

把它改成这个人对着电脑随口说出来的中文，让电脑去做。

- 意思和原文一样：要做的事、先后顺序、数字、条件，不能少，也不能多。原文没说清楚的，不替他补。
- 屏幕上的英文名称照原样说，不翻译：软件、网站、菜单、按钮、选项、文件名、要输入的字。{keep}
- 像平时说话，用短句和常用词。不用“请您”“进行”“将”“以及”“并且”“该”“此”“点击以”这类书面说法。
- {style}

写两遍：
"request"：数字、文件名、网址用平常的写法。
"spoken"：同一句话，写成念出来的样子，不能有数字和符号，标点只用 ，。？！、。例如 14 写成“十四”，3.5 写成“三点五”，20% 写成“百分之二十”，2024 年写成“二零二四年”，report_v2.docx 写成“report v 二点 docx”，yamaha.com 写成“yamaha 点 com”，me@site.org 写成“me at site 点 org”。

用 JSON 回答。"""

STYLES = (
    "直接说要做什么，不加开头。",
    "直接说要做什么，不加开头。",
    "用“帮我”开头。",
    "说成一句问话，例如用“能不能”或者“可以……吗”。",
    "先说在哪个软件、网站或文件里，再说要做什么。",
    "语气随便一点，可以带上“一下”“吧”“就行”。",
    "像边想边说，拆成几个短句，用“然后”“再”“最后”连起来。",
)

SHAPES = {
    "en": {"type": "object", "required": ["spoken"], "additionalProperties": False, "properties": {"spoken": {"type": "string", "maxLength": 1200}}},
    "zh": {"type": "object", "required": ["request", "spoken"], "additionalProperties": False,
           "properties": {"request": {"type": "string", "maxLength": 600}, "spoken": {"type": "string", "maxLength": 600}}},
}


def names(task: dict) -> list[str]:
    """What has to stay as it is: text in quotes, and typed text that the goal gives."""
    goal = " ".join(task["goal"].split())
    found = [next(filter(None, quoted)) for quoted in re.findall(r"[\"“]([^\"“”]{1,80})[\"”]|(?<!\w)['‘]([^'‘’]{1,80})['’](?!\w)", goal)]
    for text in {action["text"].strip() for step in task["steps"] for action in step["actions"] or [] if action["kind"] == "type"}:
        if len(text) > 1 and (said := re.search(rf"(?<!\w){re.escape(text)}(?!\w)", goal, re.I)):
            found.append(said[0])
    return sorted({name.strip(" .,;:") for name in found} - {""}, key=goal.find)


def question(row: dict) -> str:
    """A row has the id, the goal, the system, the language and the names that have to stay."""
    if row["lang"] == "en":
        return ENGLISH.format(computer=COMPUTER["en"][row["system"]], goal=row["goal"])
    keep = f"这几处一个字也不能改：{'，'.join(f'“{name}”' for name in row['names'])}。" if row["names"] else ""
    return CHINESE.format(computer=COMPUTER["zh"][row["system"]], goal=row["goal"], keep=keep, style=STYLES[int(rank(f"style/{row['id']}", 56), 16) % len(STYLES)])


def answers(llm, asked: list[str], lang: str, count: int = VERSIONS) -> Iterable[list[dict]]:
    from vllm import SamplingParams
    from vllm.sampling_params import StructuredOutputsParams

    params = SamplingParams(n=count, temperature=0.7, top_p=0.9, max_tokens=900, structured_outputs=StructuredOutputsParams(json=SHAPES[lang]))
    for result in llm.chat([[{"role": "user", "content": text}] for text in asked], params, use_tqdm=False, chat_template_kwargs={"enable_thinking": False}):
        versions = []
        for output in result.outputs:
            try:
                versions.append(json.loads(output.text))
            except ValueError:
                pass
        yield versions
