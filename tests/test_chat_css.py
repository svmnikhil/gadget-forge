"""Chat bubbles must not borrow a layout from an unrelated style: a class on a bubble is only ever styled together with
.msg, and every bubble is laid out by the one flex rule. A clash squeezed the question card's answers to one letter wide."""
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "api" / "static"


def test_every_class_on_a_chat_bubble_is_only_styled_as_part_of_the_bubble():
    html = (STATIC / "index.html").read_text()
    css = (STATIC / "forge.css").read_text()
    names = set()
    for m in re.finditer(r'class="msg ([^"$]*)', html):
        names |= {n for n in m.group(1).split() if n not in ("user", "assistant") and re.fullmatch(r"[a-z][\w-]*", n)}
    assert names, "no chat bubble classes found"
    clashes = [n for n in names if re.search(rf"(^|[}},\s])\.{re.escape(n)}(?=[\s{{:.,\[>])", css, re.M)]
    assert not clashes, f"styled outside .msg, so they can change a bubble's layout: {clashes}"


def test_bubbles_are_one_flex_column_whose_rows_wrap_instead_of_squeezing():
    css = (STATIC / "forge.css").read_text()
    assert re.search(r"\.log \.msg\{display:flex;flex-direction:column;[^}]*min-width:0", css)
    assert re.search(r"\.log \.msg :is\(\.opts,\.row,\.cost>div\)\{display:flex;flex-wrap:wrap", css)
    assert re.search(r"\.log \.msg :is\(\.opts,\.row,\.cost>div\)>\*\{flex:0 0 auto;max-width:100%\}", css)
    assert re.search(r"\.chip\{flex:0 0 auto;max-width:100%;white-space:normal", css)
