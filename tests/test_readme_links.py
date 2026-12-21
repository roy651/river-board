"""Every link from README.md to a section of docs/reference.md names a heading that exists there, by GitHub's anchor
rules. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_readme_links.py
"""

import re
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
README = PLUGIN / "README.md"
REFERENCE = PLUGIN / "docs" / "reference.md"


def github_anchor(heading):
    """The anchor GitHub gives a heading: lowercase, punctuation dropped (hyphens and underscores kept), each space a
    hyphen."""
    text = heading.strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def reference_anchors():
    """The anchors of every heading in reference.md, outside code fences. A repeated heading gets -1, -2 and so on, as
    on GitHub."""
    anchors, seen, in_fence = set(), {}, False
    for line in REFERENCE.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        heading = re.match(r"#{1,6} +(.+?) *#* *$", line)
        if in_fence or not heading:
            continue
        anchor = github_anchor(heading.group(1))
        count = seen.get(anchor, 0)
        seen[anchor] = count + 1
        anchors.add(anchor if count == 0 else f"{anchor}-{count}")
    return anchors


def readme_reference_links():
    return re.findall(r"docs/reference\.md#([^)\s\"'>]+)", README.read_text(encoding="utf-8"))


class ReadmeLinksTest(unittest.TestCase):
    def test_anchor_rules(self):
        self.assertEqual(github_anchor("Board on the phone"), "board-on-the-phone")
        self.assertEqual(github_anchor("Read-only copy on claude.ai"), "read-only-copy-on-claudeai")
        self.assertEqual(github_anchor("Tracking and blocked by"), "tracking-and-blocked-by")

    def test_every_reference_link_names_a_heading(self):
        links = readme_reference_links()
        self.assertGreater(len(links), 10, "the README should link to the reference's sections")
        anchors = reference_anchors()
        missing = sorted({link for link in links if link not in anchors})
        self.assertEqual(missing, [], "README links to headings that docs/reference.md does not have")


if __name__ == "__main__":
    unittest.main()
