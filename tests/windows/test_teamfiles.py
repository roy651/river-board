"""The rules for files in the team's shared folder, on Windows: ../test_teamfiles_rules_0640.py there, with junctions, short names, the window for choosing a
folder and the places where Box and OneDrive lie, and here what is started to open a document and to show a file.

  python -m unittest discover -s tests/windows
"""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from test_teamfiles_rules_0640 import NameTest, PointerTest, SendTest, WaysOutTest, WhereTest, FolderCase, teamfiles, board_files  # noqa: E402,F401

SHOW, START = board_files.show, teamfiles.start


@unittest.skipUnless(os.name == "nt", "Windows")
class StartTest(FolderCase):
    def test_a_document_goes_to_its_program_and_the_path_is_one(self):
        self.lies("prices & orders, new.txt", b"words")
        with mock.patch.object(os, "startfile", create=True) as started, mock.patch.object(teamfiles, "start", START):
            self.folders.act("open", {"line": self.pointer("prices & orders, new.txt", b"words")})
        started.assert_called_once_with(str(self.shared / "2026-12" / "prices & orders, new.txt"))

    def test_show_in_explorer_quotes_the_path(self):
        line = self.lies("prices & orders, new.pdf")
        with mock.patch.object(board_files.subprocess, "Popen") as started, mock.patch.object(board_files, "show", SHOW):
            started.return_value.wait.return_value = 1
            self.folders.act("show", {"line": line})
        self.assertTrue(started.call_args[0][0].endswith('explorer.exe" /select,"' + str(self.shared / "2026-12" / "prices & orders, new.pdf") + '"'), started.call_args)


if __name__ == "__main__":
    unittest.main()
