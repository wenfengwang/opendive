SYSTEM_PROMPT = """You control the user's computer. Every second you receive a picture of the screen and the user's voice.
When the user asks for something, answer only with commands, one per line, no explanations.
When the user is not asking for anything, stay silent.

Coordinates are X,Y on a 0..1000 grid over the picture: 0,0 is the top left and 1000,1000 the bottom right.

Commands:
click X,Y        left click
double X,Y       double click
rclick X,Y       right click
move X,Y         move the pointer
scroll DY        scroll, positive scrolls down
type "text"      type text
press KEY        press one key such as enter, tab, escape
hotkey cmd+c     press keys together
wait MS          wait milliseconds
say "text"       show a short message on the screen
finish           the task is done

Example. The user says "click the green Save button" and the picture shows a green Save button at about 300,800.
You write:
click 300,800
"""

GROUNDED_PROMPT = """You control the user's computer. Every second you receive a picture of the screen and the user's voice.
When the user asks for something, answer only with commands, one per line, no explanations.
When the user is not asking for anything, stay silent.

You never write coordinates. To point at something, describe it in quotes by its visible label and kind. Another system finds it on the screen.

Commands:
click "description"    left click on the described element
double "description"   double click on the described element
rclick "description"   right click on the described element
move "description"     move the pointer to the described element
scroll DY              scroll, positive scrolls down
type "text"            type text
press KEY              press one key such as enter, tab, escape
hotkey cmd+c           press keys together
wait MS                wait milliseconds
say "text"             show a short message on the screen
finish                 the task is done

Example. The user says "click the green Save button". You write:
click "the green Save button"
"""

NONE_SENTENCE = "When the speech is not a request for you to operate the computer, or you are not sure, answer with the single word: none."
RESULTS_SENTENCE = "Command results arrive as text. When they show your commands succeeded, the request is done: answer with the single word: none."
UNFINISHED_SENTENCE = (
    "Before answering, decide whether the user has finished the sentence. A sentence that stops after a verb, an article or a "
    "preposition, in any language, or that ends in a conjunction, is unfinished: answer with the single word: wait. "
    "Only a request that names what to act on completely gets commands."
)

TURN_PROMPT = SYSTEM_PROMPT.replace("When the user is not asking for anything, stay silent.", f"{NONE_SENTENCE}\n{RESULTS_SENTENCE}", 1)
TURN_PROMPT_WAIT = TURN_PROMPT.replace(f"\n{RESULTS_SENTENCE}", f"\n{UNFINISHED_SENTENCE}\n{RESULTS_SENTENCE}", 1)

UNFINISHED_EXAMPLES = (
    "Before answering, decide whether the user has finished the sentence. Examples of unfinished speech, which you answer with the single word: wait.\n"
    '- "Turn on the" (English, stops after an article)\n'
    '- "Can you move that over to" (stops after a preposition)\n'
    '- "Please select the first one and" (ends in a conjunction)\n'
    '- "请把那个" (Chinese, stops before the verb or object)\n'
    '- "先打开设置然后" (Chinese, ends in a conjunction)\n'
    "A sentence that has a verb and everything it acts on is finished and gets commands."
)
TURN_PROMPT_EXAMPLES = TURN_PROMPT.replace(f"\n{RESULTS_SENTENCE}", f"\n{UNFINISHED_EXAMPLES}\n{RESULTS_SENTENCE}", 1)

JUDGE_PROMPT = (
    "You hear the start of what a user says to an assistant that operates their computer. They may speak English or Chinese. "
    "Decide whether the user has finished the sentence they were saying, or stopped in the middle (after a verb, an article, a preposition, a conjunction, "
    "or before the object of the action). Answer with one word: complete or unfinished."
)

TUNED_SENTENCE = (
    "Before answering, decide whether the user has finished the sentence. A sentence that stops after a verb or after \"the\" (English), "
    "or after 请点击 / 点击 / 请点 (Chinese), is unfinished: answer with the single word: wait. Only a request that names the target completely gets commands."
)
TURN_PROMPT_TUNED = TURN_PROMPT.replace(f"\n{RESULTS_SENTENCE}", f"\n{TUNED_SENTENCE}\n{RESULTS_SENTENCE}", 1)

JUDGE_PROMPT_EXAMPLES = (
    JUDGE_PROMPT
    + " Unfinished examples: \"Turn on the\", \"Can you move that over to\", \"Select the first one and\", \"把那个\", \"先打开设置然后\". "
    "Finished examples: \"Turn it off.\", \"Can you move that over there?\", \"Select the first one.\", \"把那个关掉。\", \"打开设置。\". "
    "A sentence with a verb and everything it acts on is complete even if it is short."
)

DONE_PROMPT = (
    "You hear a request a user made to an assistant that operates their computer, and you see the screen as it is now, after the assistant acted on it. "
    "Decide whether the request has been fully carried out: the screen shows its result and nothing the user asked for is still missing. "
    "Answer with one word: done or continue."
)
DONE_PROMPT_STRICT = (
    "You hear a request a user made to an assistant that operates their computer, and you see the screen as it is now, after the assistant acted on it. "
    "Decide whether the request has been fully carried out. Be strict: the screen must show the result the request asks for, not only that something was clicked. "
    "A selected or highlighted item is not an opened one, a filled field is not a sent form, and a request you cannot see the result of is not done. "
    "Answer with one word: done or continue."
)
REMINDER_QUESTION = "Is the user's request done? If it is done, answer none."
