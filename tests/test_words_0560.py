"""Tests of the words of 0.56.0: what the code calls an area is a board on the page and in every message to a person. Commands,
fields, documents and addresses keep the old word. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_words_0560.py
"""

import ast
import re
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path

import test_board

SKILL = Path(__file__).resolve().parent.parent / "skills" / "board"
sys.path.insert(0, str(SKILL))
import board_areas  # noqa: E402

OLD = re.compile(r"\bareas?\b", re.I)
NAMES = re.compile(r"meta/areas|`area`|/api/\S*areas?\b|--area\b|\bboard-(new-areas|area-tab)\b")
KEY = re.compile(r"-{0,2}[a-z_]+")  # one word alone: a field, an id's part, a kind
# A comment, a text in quotes, or a pattern, which may hold a quote or two slashes of its own.
JS_PIECES = re.compile(r'''//[^\n]*|/\*.*?\*/|"((?:[^"\\\n]|\\.)*)"|\'((?:[^'\\\n]|\\.)*)\'|`((?:[^`\\]|\\.)*)`|(?<=[(,=:!&|?{};\[])\s*/(?![/*])(?:[^/\\\n\[]|\\.|\[(?:[^\]\\\n]|\\.)*\])+/''', re.S)


def says_it(text):
    """Whether a text for a person has the old word in it."""
    text = NAMES.sub(" ", text)
    return bool(OLD.search(text)) and not KEY.fullmatch(text.strip())


def script_texts(script):
    """The texts in quotes of a piece of JavaScript, without its comments."""
    return [text for found in JS_PIECES.finditer(script) for text in found.groups() if text]


class PageTexts(HTMLParser):
    """The words of a page: what stands between its tags, the attributes a person sees or hears, and the texts of its scripts."""

    SEEN = {"title", "aria-label", "placeholder", "alt", "content"}

    def __init__(self):
        super().__init__()
        self.within, self.texts = "", []

    def handle_starttag(self, tag, attrs):
        self.within = tag
        self.texts += [value for name, value in attrs if name in self.SEEN and value]

    def handle_endtag(self, tag):
        self.within = ""

    def handle_data(self, data):
        if self.within == "script":
            self.texts += script_texts(data)
        elif self.within != "style":
            self.texts.append(data)


def python_texts(source):
    """The texts in a Python file, without its docstrings. The page's part that a file holds is read as a script."""
    tree = ast.parse(source)
    docstrings = {id(node.body[0].value) for node in ast.walk(tree)
                  if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body and isinstance(node.body[0], ast.Expr)}
    texts = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            texts += script_texts(node.value) if "\n(() => {" in node.value else [node.value]
    return texts


class WordsTest(unittest.TestCase):
    def test_no_page_says_area(self):
        for path in sorted(SKILL.glob("*.html")):
            with self.subTest(path.name):
                page = PageTexts()
                page.feed(path.read_text(encoding="utf-8"))
                self.assertGreater(len(page.texts), 10)
                self.assertEqual([text for text in page.texts if says_it(text)], [])

    def test_no_message_or_refusal_says_area(self):
        for path in sorted(SKILL.glob("*.py")):
            with self.subTest(path.name):
                self.assertEqual([text for text in python_texts(path.read_text(encoding="utf-8")) if says_it(text)], [])

    def test_the_search_finds_the_word_where_a_person_would_read_it(self):
        page = PageTexts()
        page.feed('<b title="New area">x</b><script>const a = "area"; // an area\nsay("Move to area..."); say(`no such area`);</script>')
        self.assertEqual([text for text in page.texts if says_it(text)], ["New area", "Move to area...", "no such area"])
        self.assertEqual([text for text in python_texts('"""An area."""\nx = {"area": 1}\nraise ValueError("no such area")') if says_it(text)], ["no such area"])

    def test_the_refusals_of_boards(self):
        entry = {"id": "lab", "name": "Lab", "session": "home"}
        self.assertEqual(board_areas.areas_problem({"areas": [entry, dict(entry, id="two")]}), "there is a board named Lab already")
        self.assertEqual(board_areas.areas_problem({"areas": [entry]}), None)

    def test_the_whole_page_is_a_workspace_where_both_stand_together(self):
        start, page = (SKILL / "start.html").read_text(encoding="utf-8"), test_board.PAGE.read_text(encoding="utf-8")
        for words in ('<h2 id="boardsHead">Workspaces</h2>', ">New workspace</button>", ">Make the workspace</button>"):
            self.assertIn(words, start)
        for words in ('<h3 id="menuBoard">Workspace</h3>', 'aria-label="New workspace title"', ">New board</button>"):
            self.assertIn(words, page)


class CommandTest(test_board.BoardTest):
    def test_new_card_takes_the_board_by_both_names(self):
        self.start_server()
        self.write({"op": "set", "collection": "meta", "doc_id": "areas", "data": {"areas": [{"id": "lab", "name": "Lab", "session": "home"}]}})
        for option in ("--area", "--board"):
            made = self.cli("new-card", "with" + option.strip("-"), "A card", option, "Lab")
            self.assertEqual(made.returncode, 0, made.stderr)
        cards = {doc["id"]: doc["data"].get("area") for doc in self.call("GET", "/api/docs/streams")[1]["docs"]}
        self.assertEqual({cards.get("witharea"), cards.get("withboard")}, {"Lab"})
        refused = self.cli("new-card", "other", "A card", "--board", "Nope")
        self.assertIn("No board named Nope. The boards: Lab.", refused.stderr)


if __name__ == "__main__":
    unittest.main()
