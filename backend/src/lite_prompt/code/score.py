"""The static score of a candidate string (design §18.2). Pure and deterministic: no I/O, no model.

Signals add points (integers, so the bands' edges never drift with float rounding), each recorded
as a short reason the page shows: `name`, `sink`, `shape`, `template` raise the score, `negative`
(SQL, markup, regex, URL, path, log / exception / UI text, JSON) lowers it. The value is the
points over 100, clamped to 0-1; `PROMPT_AT` / `DROP_BELOW` in `lite_prompt.code` cut the bands.
"""

import json
import re

from lite_prompt.code import Candidate, Scored
from lite_prompt.template import SINGLE_BRACE, TEMPLATE_LITERAL

NAME_POINTS = 35  # a name alone lands exactly on DROP_BELOW: uncertain, for the review
# a name that says "prompt" (systemPrompt, prompt): alone still uncertain; with instructions a
# prompt (calibrated on the demo repo, 2026-12-07: name + instructions had landed at 0.64)
NAME_PROMPT_POINTS = 50
SINK_POINTS = 50  # passed to an LLM call
KEYWORD_POINTS = 15  # under `system=` / `prompt=` / `instructions=` of that call
KEYWORD_ALONE_POINTS = 30  # such a keyword, the call not recognised
SHAPE_POINTS = 12  # per instruction feature
SHAPE_MAX = 45
MULTILINE_POINTS = 5  # instruction features over three or more lines
TEMPLATE_POINTS = 10  # placeholders inside instruction-like text
NEGATIVE_POINTS = 60  # per kind of non-prompt text
MAX_SHOWN = 3  # labels / placeholders named in one reason

_NAME = re.compile(r"prompt|instruction|template", re.IGNORECASE)
_NAME_SYSTEM = re.compile(r"^(?:[_$]+|[ms]_|k(?=[A-Z]))?system", re.IGNORECASE)
_UI_NAME = re.compile(
    r"(message|label|title|text|caption|tooltip|placeholder|hint|description|heading|notice"
    r"|error|warning|subtitle)s?$",
    re.IGNORECASE,
)

# The method (last segment, lower-cased, `new ` dropped) of a call that sends text to a model.
_LLM_METHODS = frozenset(
    """complete completeasync completechatasync completechat chat chatasync generate
    generateasync generate_content generatecontent generatecontentasync generatetext streamtext
    generateobject streamobject invoke invokeasync ainvoke invokepromptasync
    getchatmessagecontentasync getchatmessagecontentsasync getchatcompletionsasync
    getcompletionsasync from_template from_messages fromtemplate frommessages
    chatmessage systemchatmessage userchatmessage assistantchatmessage createsystemmessage
    createusermessage addsystemmessage addusermessage adddevelopermessage systemmessage
    humanmessage aimessage send_message sendmessage""".split()
)
# `.create(` counts only on these receivers: client.messages.create, chat.completions.create
_CREATE_ON = frozenset({"messages", "completions", "responses", "chat"})
_STRONG_KEYWORDS = frozenset(
    """system system_prompt systemprompt system_message systemmessage system_instruction
    systeminstruction instructions instruction prompt preamble""".split()
)
# a system-message constructor or adder, not any "system" (`SystemExit` is an exception)
_SYSTEM_MESSAGE = re.compile(r"system(?:chat)?message", re.IGNORECASE)
_LOG_METHODS = frozenset(
    """log logerror logwarning loginformation logdebug logtrace logcritical error warn warning
    info debug exception critical fatal trace print printf println writeline write""".split()
)

_PHRASES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (label, re.compile(pattern, re.IGNORECASE))
    for label, pattern in (
        ("You are", r"\byou are\b"),
        ("You will", r"\byou will\b"),
        ("Your task", r"\byour (?:task|job|role|goal) is\b"),
        ("Return JSON", r"\b(?:return|output|respond with|reply with)\b[^.\n]{0,30}?\bjson\b"),
        ("Respond with", r"\brespond (?:with|in|only|using)\b"),
        ("Reply with", r"\breply (?:with|in|only|using)\b"),
        ("Answer in", r"\banswer (?:with|in|only|using)\b"),
        ("Do not", r"\b(?:do not|don't)\b"),
        ("Never", r"\bnever\b"),
        ("Always", r"\balways\b"),
        ("must", r"\bmust\b"),
        ("step by step", r"\bstep[- ]by[- ]step\b"),
        ("Use only", r"\b(?:use|using|based on) only\b|\bonly (?:use|answer|respond)\b"),
        ("Given the", r"\bgiven (?:the|a|an)\b"),
    )
)
_NUMBERED = re.compile(r"^[ \t]*\d{1,2}[.)][ \t]+\S", re.MULTILINE)
_SECTION = re.compile(
    r"^[ \t]*(?:#{1,4}[ \t]+\w|(?:context|question|answer|input|output|text|document|documents"
    r"|examples?|rules|task|instructions|schema|sources?|format|constraints|response|query|data)"
    r"[ \t]*:)",
    re.IGNORECASE | re.MULTILINE,
)
_HTML_TAGS = (
    "html|head|body|div|span|p|a|h[1-6]|table|thead|tbody|tr|td|th|ul|ol|li|br|hr|img|script"
    "|style|form|input|button|label|section|header|footer|nav|strong|em|b|i"
)
_HTML_TAG = re.compile(rf"<(?:{_HTML_TAGS})\b[^<>]*>", re.IGNORECASE)
_TAG = re.compile(r"<(/?)([A-Za-z_][\w-]*)>")
_JINJA = re.compile(r"\{\{\s*([\w.]+)\s*\}\}")
_SQL = re.compile(
    r"^\s*(?:select\s[\s\S]+?\sfrom\s|insert\s+into\s|update\s+\w+\s+set\s|delete\s+from\s"
    r"|create\s+(?:table|index|view)\s|alter\s+table\s|merge\s+into\s|with\s+\w+\s+as\s*\()",
    re.IGNORECASE,
)
_REGEX_TOKEN = re.compile(
    r"\\[dDwWsSbB.()\[\]+*?{}|^$/-]|\(\?[:<!=]|\[\^?|\]\+|\{\d+,?\d*\}|[+*]\?"
)
_URL = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://\S+$")
_PATH = re.compile(r"^(?:/|~/|\.{1,2}/|[A-Za-z]:\\)\S+$")


def score(c: Candidate) -> Scored:
    """The candidate's static score and the reasons behind it, in a fixed order: name, sink,
    shape, template, negative."""
    reasons: list[str] = []
    points = 0

    name = c.name or c.symbol.rsplit(".", 1)[-1]
    named = bool(_NAME.search(name) or _NAME_SYSTEM.search(name))
    if named:
        points += NAME_PROMPT_POINTS if "prompt" in name.lower() else NAME_POINTS
        reasons.append(f"name: {name}")

    method, receiver = _call(c.sink)
    keyword = (c.keyword or "").lower()
    # a system-message constructor (CreateSystemMessage, SystemChatMessage) says where the text goes
    # as plainly as a `system=` keyword does
    strong = keyword in _STRONG_KEYWORDS or bool(_SYSTEM_MESSAGE.search(method))
    sunk = method in _LLM_METHODS or (method == "create" and receiver in _CREATE_ON)
    if sunk:
        points += SINK_POINTS + (KEYWORD_POINTS if strong else 0)
        reasons.append(f"sink: {c.sink}" + (f" ({c.keyword})" if c.keyword else ""))
    elif strong:
        points += KEYWORD_ALONE_POINTS
        reasons.append(f"sink: {c.keyword} argument")

    labels = _shape(c.text)
    if labels:
        lines = sum(1 for line in c.text.splitlines() if line.strip())
        points += min(SHAPE_MAX, SHAPE_POINTS * len(labels))
        points += MULTILINE_POINTS if lines >= 3 else 0
        shown = ", ".join(f"'{label}'" for label in labels[:MAX_SHOWN])
        reasons.append(f"shape: instructions ({shown})")

    if named or sunk or strong or labels:
        found = _placeholders(c.text)
        if found:
            points += TEMPLATE_POINTS
            reasons.append(f"template: {', '.join(found[:MAX_SHOWN])}")

    for kind in _negatives(c.text, name, method, receiver, named or sunk or bool(labels), labels):
        points -= NEGATIVE_POINTS
        reasons.append(f"negative: {kind}")

    return Scored(value=max(0, min(100, points)) / 100, reasons=tuple(reasons))


def _call(sink: str | None) -> tuple[str, str]:
    """(method, receiver) of a call as written, lower-cased: "client.messages.create" →
    ("create", "messages"); "new SystemChatMessage" → ("systemchatmessage", "")."""
    if not sink:
        return "", ""
    text = re.sub(r"^\s*(?:new|await)\s+", "", sink.strip()).lower()
    text = re.sub(r"<[^<>]*>|\(.*$", "", text)  # generic arguments, a trailing argument list
    parts = [p for p in re.split(r"\?\.|\.|::|->", text) if p]
    if not parts:
        return "", ""
    return parts[-1], parts[-2] if len(parts) > 1 else ""


def _first_tag_pair(text: str) -> int | None:
    """Where the first `<name>` (not an HTML tag) that is closed later by `</name>` opens; one
    linear pass (a back-referencing regex was quadratic on many unclosed tags)."""
    opens: list[tuple[int, int, str]] = []
    last_close: dict[str, int] = {}
    for m in _TAG.finditer(text):
        name = m[2]
        if _HTML_TAG.fullmatch(f"<{name}>"):
            continue
        if m[1]:
            last_close[name] = m.start()
        else:
            opens.append((m.start(), m.end(), name))
    return next((start for start, end, name in opens if last_close.get(name, -1) >= end), None)


def _shape(text: str) -> list[str]:
    """Instruction features in the order they first appear."""
    found: list[tuple[int, str]] = []
    for label, pattern in _PHRASES:
        match = pattern.search(text)
        if match:
            found.append((match.start(), label))
    numbered = list(_NUMBERED.finditer(text))
    if len(numbered) >= 2:
        found.append((numbered[0].start(), "numbered rules"))
    pair = _first_tag_pair(text)
    if pair is not None:
        found.append((pair, "<tags>"))
    section = _SECTION.search(text)
    if section:
        found.append((section.start(), "sections"))
    return [label for _, label in sorted(found)]


def _placeholders(text: str) -> list[str]:
    """`{{ x }}`, `${x}` and `{x}` placeholders, in the order they appear, each once (the
    single-brace grammar is the variables panel's: template.placeholders)."""
    found: list[tuple[int, str]] = []
    found += [(m.start(), f"{{{{ {m[1]} }}}}") for m in _JINJA.finditer(text)]
    found += [(m.start(), f"${{{m[1]}}}") for m in TEMPLATE_LITERAL.finditer(text)]
    found += [(m.start(), f"{{{m[1]}}}") for m in SINGLE_BRACE.finditer(text)]
    seen: dict[str, None] = {}
    for _, shown in sorted(found):
        seen.setdefault(shown, None)
    return list(seen)


def _negatives(
    text: str, name: str, method: str, receiver: str, prompt_like: bool, labels: list[str]
) -> list[str]:
    """The kinds of non-prompt text this is. SQL, markup and JSON are recognised by what the text
    starts with or is, so a prompt that mentions SELECT or shows a JSON example is not one."""
    kinds: list[str] = []
    stripped = text.strip()
    single = "\n" not in stripped
    instructed = bool(labels)
    if _SQL.match(stripped):
        kinds.append("SQL")
    lowered = stripped.lower()
    if (
        lowered.startswith(("<!doctype", "<html", "<?xml"))
        or (len(_HTML_TAG.findall(stripped)) >= 2 and not instructed)
        or (stripped.startswith("<") and stripped.endswith(">") and not instructed)
    ):
        kinds.append("HTML / XML markup")
    if single and " " not in stripped:
        if _URL.match(stripped):
            kinds.append("URL")
        elif _PATH.match(stripped):
            kinds.append("file path")
        elif len(_REGEX_TOKEN.findall(stripped)) >= 3:
            kinds.append("regex")
    if _is_json(stripped) and not instructed:
        kinds.append("JSON")
    if method in _LOG_METHODS or receiver in ("console", "logger", "log", "_logger"):
        kinds.append("log message")
    elif method.lower().endswith(("exception", "error", "exit")) and method not in _LLM_METHODS:
        kinds.append("exception message")
    if not prompt_like and _UI_NAME.search(name):
        kinds.append("UI copy")
    return kinds


def _is_json(text: str) -> bool:
    if not (text[:1] in "{[" and text[-1:] in "}]" and len(text) > 1):
        return False
    try:
        json.loads(text)
    except ValueError:
        return text.startswith('{"') and text.count('":') >= 2
    return True
