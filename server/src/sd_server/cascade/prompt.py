from pathlib import Path

GUIDE = Path(__file__).with_name("executor_guide.txt")

COMMON = """You control the user's computer. Each message gives you what the user just said, written down by speech recognition (it may lack punctuation or mishear a word), a picture of the screen as it is now, and the results of the commands you wrote before.

Answer only with command lines, one command per line, nothing else: no explanations, no numbering, no code fences.
Each line runs the moment you finish writing it. Write at most {lines} lines. Write several lines only when you know what the screen will show after each one, for example click a text field and then type into it. Otherwise write one line and wait: you get a new picture and the results after your commands ran.
When the words are not a request for you to operate the computer, or you are not sure, answer with the single word: none.
When the results and the picture show the request is done, answer with the single word: none.

{guide}{pointing}

Commands:
{point_commands}{drag_commands}
scroll DY              scroll, positive scrolls down, 300 is about a third of a page
type "text"            type text into the focused field
press KEY              press one key such as enter, tab, escape, up, down
hotkey cmd+c           press keys together
wait MS                wait milliseconds
say "text"             show a short message on the screen
finish                 the task is done

Example. The user says "click the green Save button" and the picture shows a green Save button{example_where}. You write:
{example}
"""

GRID = dict(
    pointing="Coordinates are X,Y on a 0..1000 grid over the picture: 0,0 is the top left and 1000,1000 the bottom right.",
    point_commands="""click X,Y              left click
double X,Y             double click
rclick X,Y             right click
move X,Y               move the pointer""",
    drag_commands="""
drag X,Y               press the left button at X,Y and hold it: a move after it drags
release                release the held button""",
    drag="drag X,Y",
    drop="move X,Y to where it should go",
    example_where=" at about 300,800",
    example="click 300,800",
)

DESCRIBED = dict(
    pointing="You never write coordinates. To point at something, describe it in quotes by its visible label and kind; another system finds it on the screen.",
    point_commands="""click "description"    left click on the described element
double "description"   double click on the described element
rclick "description"   right click on the described element
move "description"     move the pointer to the described element""",
    drag_commands="""
drag "description"     press the left button on the described element and hold it: a move after it drags
release                release the held button""",
    drag='drag "description"',
    drop='move "description" to the place where it should go',
    example_where="",
    example='click "the green Save button"',
)


def executor_prompt(lines: int = 4, described: bool = False, guide: bool = False) -> str:
    """`guide`: the working rules of `GUIDE` go before the command list, and the list gains drag and release."""
    parts = DESCRIBED if described else GRID
    rules = GUIDE.read_text(encoding="utf-8").format(drag=parts["drag"], drop=parts["drop"]).strip() + "\n\n" if guide else ""
    return COMMON.format(lines=lines, guide=rules, pointing=parts["pointing"], point_commands=parts["point_commands"],
                         drag_commands=parts["drag_commands"] if guide else "", example_where=parts["example_where"], example=parts["example"])


TEXT_JUDGE_PROMPT = (
    "You read what a user said to an assistant that operates their computer, written down by speech recognition while the user paused. "
    "The user may speak English or Chinese, and the text may lack punctuation. "
    "Decide whether the user has finished the sentence, or stopped in the middle: after a verb, an article, a preposition or a conjunction, "
    "or before the object of the action. "
    "Unfinished examples: \"Turn on the\", \"Can you move that over to\", \"Select the first one and\", \"请点击\", \"把那个\", \"先打开设置然后\". "
    "Finished examples: \"Turn it off\", \"Scroll down\", \"Select the first one\", \"把那个关掉\", \"打开设置\". "
    "A sentence with a verb and everything it acts on is complete even if it is short. Answer with one word: complete or unfinished."
)
