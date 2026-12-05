"""@mentions in comments (FR-16).

"@name" mentions the project's members whose first name or e-mail name (the part before the "@") is ``name``,
written in any script and in any case: "@José", "@JOSÉ", "@محمد" and "@zoë" work like "@mia", and "@ilker" and
"@ILKER" like "@İlker". A mention is a whole name: "@mia," and "@mia's" mention Mia, while "@miami", "@mia.bob"
and "@mia_b" do not, and neither does the "@" inside an e-mail address such as "mia@lanes.test".
"""
import unicodedata

from models import Project, User

DOT_ABOVE = "\u0307"  # the combining dot that case-folding leaves after the "i" of a Turkish capital "İ"


def mention_spans(project: Project, text: str) -> list[tuple[int, int, list[User]]]:
    """Each mention in ``text``, in order and without overlaps: where it starts and ends in ``text``, and the
    members it names.

    Where several names fit, the longest wins: "@jean-luc" names Jean-Luc, not Jean.
    """
    names = _names(project)
    folded, origin = _fold(text)
    spans, end = [], 0
    for at, char in enumerate(folded):
        if at < end or char != "@" or (at > 0 and _continues_name(folded[at - 1])):
            continue
        fitting = [name for name in names if folded.startswith(name, at + 1) and _ends(folded, at + 1 + len(name))]
        if fitting:
            name = max(fitting, key=len)
            end = at + 1 + len(name)
            spans.append((origin[at], origin[end - 1] + 1, names[name]))
    return spans


def mentioned_members(project: Project, text: str) -> list[User]:
    """The members ``text`` mentions, each once, in the order of their first mention."""
    found: list[User] = []
    for _start, _end, members in mention_spans(project, text):
        found += [member for member in members if member not in found]
    return found


def _names(project: Project) -> dict[str, list[User]]:
    """The names that mention ``project``'s members (first name and e-mail name, folded), with whom they name."""
    names: dict[str, list[User]] = {}
    for user in project.members:
        for name in {_fold(user.first_name)[0], _fold(user.email.split("@")[0])[0]}:
            if name:
                names.setdefault(name, []).append(user)
    return names


def _fold(text: str) -> tuple[str, list[int]]:
    """``text`` ready to compare names whatever their case and however their accents are encoded: every character
    decomposed (NFD) and case-folded, so "JOSÉ" and "José" both become "jose" and a combining accent. A dot above
    right after an "i" is left out: "İ" folds to "i" and that dot, and keyboards without "İ" type "I" or "i", so
    "İlker", "ILKER" and "ilker" all become "ilker". Also returns, for each folded character, the index in
    ``text`` of the character it comes from."""
    folded, origin = [], []
    for index, char in enumerate(text):
        for part in unicodedata.normalize("NFD", unicodedata.normalize("NFD", char).casefold()):
            if part == DOT_ABOVE and folded and folded[-1] == "i":
                continue
            folded.append(part)
            origin.append(index)
    return "".join(folded), origin


def _continues_name(char: str) -> bool:
    """Letters and digits of every script, "_" and combining marks (accents, vowel signs) are part of a name."""
    return char.isalnum() or char == "_" or unicodedata.category(char).startswith("M")


def _ends(folded: str, index: int) -> bool:
    """Whether a name may end at ``index``: no name character follows, nor a "." or "-" that joins another name
    part ("@mia.bob", "@jean-luc"). Other punctuation, a trailing dot and an apostrophe ("@mia's") end it."""
    following = folded[index:index + 2]
    if not following:
        return True
    if _continues_name(following[0]):
        return False
    return not (following[0] in ".-" and len(following) == 2 and _continues_name(following[1]))
