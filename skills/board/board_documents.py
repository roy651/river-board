"""Which documents Open on a colleague's file gives to the computer's own program (board_teamfiles.Folders.open), judged by what is in them and not by their name.

The file comes from somebody else. A document can start more than its reader sees: a macro, a template from a web address, an object of another program, a formula that asks
another computer. So only a plain document opens. For anything else `why_only_shown` gives one sentence why, and the page has Show in Finder or Explorer alone. An honest file
can be among those, such as a workbook that is linked to another one.

An Office file (.docx, .xlsx, .pptx) is a zip of parts. [Content_Types].xml says what each part is, and the .rels files say what a part uses. All of them are read here, without
following anything, and with limits. Where two readers of a zip or of its XML could see different things, the file does not open.
"""

import ctypes
import io
import os
import re
import struct
import sys
import zipfile
import zlib
from urllib.parse import unquote
from xml.parsers import expat

import board_files

FILE_MAX = 100 * 1024 * 1024
PARTS_MAX, INDEX_MAX = 10000, 16 << 20          # parts of an Office file, and bytes of the zip's list of them
XML_MAX, XML_ALL_MAX = 64 << 20, 200 << 20      # bytes of one part that is read, and of all of them

# Documents that Open knows, each with what its first bytes have to be ("" for a text). None of them holds macros by its kind: the older Word, Excel and PowerPoint files can, and
# so can those that end in m.
OFFICE = rb"PK\x03\x04"
DOCUMENTS = {"pdf": rb"%PDF-", "png": rb"\x89PNG\r\n\x1a\n", "jpg": rb"\xff\xd8\xff", "jpeg": rb"\xff\xd8\xff", "gif": rb"GIF8[79]a", "webp": rb"RIFF....WEBP", "heic": rb"....ftyp",
             "docx": OFFICE, "xlsx": OFFICE, "pptx": OFFICE, "txt": b"", "md": b"", "markdown": b"", "csv": b"", "tsv": b"", "log": b""}
PROGRAM_BYTES = (b"MZ", b"#!", b"\x7fELF", b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"L\0\0\0\x01\x14\x02\0")

ONLY_SHOWN = ", so River Board only shows it in its folder."
NOT_WHAT_IT_SAYS = "It is not what its name says" + ONLY_SHOWN
TOO_LARGE = "It is larger than 100 MB" + ONLY_SHOWN
LOADS_MORE = "It may hold macros, or load something from another place" + ONLY_SHOWN
NOT_CHECKED = "River Board cannot check all that is in it" + ONLY_SHOWN
FORMULAS = "It has cells that begin like a formula, and Excel would run them" + ONLY_SHOWN
OTHER_FORMAT = "Excel could take it for another kind of file" + ONLY_SHOWN
OWN_PROGRAM = "It says itself which program opens it" + ONLY_SHOWN

# The part that is the document, by the file's ending.
MAIN_TYPES = {"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
              "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
              "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"}
TYPES, RELATIONS = "http://schemas.openxmlformats.org/package/2006/content-types", "http://schemas.openxmlformats.org/package/2006/relationships"
OFFICE_RELATIONS = ("http://schemas.openxmlformats.org/officeDocument/2006/relationships/", "http://purl.oclc.org/ooxml/officeDocument/relationships/")
# In the type of a part or of a relationship: what runs, or what brings in something from outside.
NOT_PLAIN = re.compile(r"macro|vba|activex|/control$|ole_?object|attachedtemplate|afchunk|subdocument|externallink|connections|querytable|ddelink|dialogsheet|webextension|extensibility", re.IGNORECASE)
WEB_TARGET = re.compile(r"(?:https?://|mailto:)", re.IGNORECASE)
# In the fields of a Word file, which are words in its text. QUOTE can spell the name of another field.
NOT_PLAIN_FIELD = re.compile(r"(?<![a-z])(?:dde|ddeauto|includetext|includepicture|import|quote|macrobutton|link|rd)(?![a-z])|file:|\\\\", re.IGNORECASE)

# Where a cell may begin in a text for Excel, whatever separator it takes: after quotes and spaces. The wide signs count as the plain ones in some languages.
CELL = re.compile("(?:^|[,;\t|])[ \"'\x00-\x08\x0a-\x1f\x85\xa0\u2000-\u200b\u2028\u2029\u3000\ufeff]*([=@\uff1d\uff20]|[+\\-\uff0b\uff0d][^,;\t|]*)")
NUMBER = re.compile(r"[+\-]\s*[$\u20ac\u00a3\u00a5]?\s*(?:\d[\d\s.'\u2019]*|\.\d+)(?:e[+\-]?\d+)?\s*[%$\u20ac\u00a3\u00a5]?\s*", re.IGNORECASE)
NUMBER_MAX = 60
OWN_SEPARATOR = re.compile(r"\s*\"?sep=[^,;\t|]", re.IGNORECASE)


class NotPlain(Exception):
    """The document does not open. Its words are the sentence why."""


def ending_of(name):
    return name.rpartition(".")[2].casefold() if "." in name else ""


def why_only_shown(file, name):
    """"" for a plain document of the list, else one sentence why it is only shown in its folder. `file`: open for reading, as the bytes that are to open."""
    try:
        if os.fstat(file.fileno()).st_size > FILE_MAX:
            raise NotPlain(TOO_LARGE)
        if names_a_program(file.fileno()):
            raise NotPlain(OWN_PROGRAM)
        check_start(file, name)
        if ending_of(name) in MAIN_TYPES:
            check_office(file, ending_of(name))
        elif ending_of(name) in ("csv", "tsv"):
            check_cells(file)
    except NotPlain as reason:
        return str(reason)
    return ""


def check_start(file, name):
    file.seek(0)
    start, wanted = file.read(8192), DOCUMENTS[ending_of(name)]
    is_text = start.startswith(board_files.UTF_16) or b"\0" not in start
    if start.startswith(PROGRAM_BYTES) or not (re.match(wanted, start, re.DOTALL) if wanted else is_text):
        raise NotPlain(NOT_WHAT_IT_SAYS)


def names_a_program(handle):
    """Whether a file on a Mac has a program of its own to open it, set in its attributes. macOS then starts that one, whatever the file's ending."""
    if sys.platform != "darwin":
        return False
    ask = ctypes.CDLL(None, use_errno=True).fgetxattr
    ask.argtypes, ask.restype = [ctypes.c_int, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_int], ctypes.c_ssize_t
    no_such_attribute, disk_has_none = 93, 45
    for attribute in (b"com.apple.LaunchServices.OpenWith", b"com.apple.ResourceFork"):
        if ask(handle, attribute, None, 0, 0, 0) >= 0 or ctypes.get_errno() not in (no_such_attribute, disk_has_none):
            return True
    return False


# Texts that Excel opens.

def check_cells(file):
    file.seek(0)
    encoding = "utf-16" if file.read(2) in board_files.UTF_16 else "utf-8-sig"
    file.seek(0)
    text = io.TextIOWrapper(file, encoding=encoding, errors="replace", newline=None)
    try:
        for number, line in enumerate(text):
            if number == 0 and (line.startswith("ID") or OWN_SEPARATOR.match(line)):
                raise NotPlain(OTHER_FORMAT)
            if "\0" in line:
                raise NotPlain(NOT_WHAT_IT_SAYS)
            if not all(is_number(cell) for cell in CELL.findall(line)):
                raise NotPlain(FORMULAS)
    finally:
        text.detach()


def is_number(cell):
    cell = cell.rstrip(" \"'\n")
    return len(cell) <= NUMBER_MAX and NUMBER.fullmatch(cell) is not None


# Office files.

def check_office(file, ending):
    check_index(file)
    try:
        file.seek(0)
        with zipfile.ZipFile(file) as package:
            Package(package).check(ending)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, expat.ExpatError, OSError, ValueError, LookupError, RuntimeError, NotImplementedError, EOFError, zlib.error):
        raise NotPlain(NOT_WHAT_IT_SAYS)


def check_index(file):
    """The zip's list of parts stands once, at the very end, and is not too long, so that every reader finds the same one."""
    size = file.seek(0, os.SEEK_END)
    file.seek(max(0, size - 42))
    end = file.read()
    if len(end) < 42 or end[-22:-18] != b"PK\5\6":
        raise NotPlain(NOT_WHAT_IT_SAYS)
    disk, first, here, parts, length, offset, comment = struct.unpack("<HHHHIIH", end[-18:])
    if disk or first or here != parts or comment or offset + length + 22 != size:
        raise NotPlain(NOT_WHAT_IT_SAYS)
    if parts > PARTS_MAX or length > INDEX_MAX or end.startswith(b"PK\6\7"):
        raise NotPlain(NOT_CHECKED)


class Package:
    def __init__(self, package):
        self.package, self.left, self.parts = package, XML_ALL_MAX, {}
        for info in package.infolist():
            name = part_name(info.orig_filename)
            if name in self.parts or "/../" in name or "\0" in name or name.endswith(".piece"):
                raise NotPlain(NOT_WHAT_IT_SAYS)
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise NotPlain(NOT_CHECKED)
            package.open(info).close()  # the name before the part's own bytes is the same one
            self.parts[name] = info

    def check(self, ending):
        self.read_types()
        main = []
        for name in self.parts:
            if name.endswith(".rels"):
                found = self.check_relations(name)
                main += found if name == "/_rels/.rels" else []
        if len(main) != 1 or main[0] not in self.parts or self.type_of(main[0]) != MAIN_TYPES[ending]:
            raise NotPlain(NOT_WHAT_IT_SAYS)
        if ending == "docx":
            for name in self.parts:
                if re.search(r"wordprocessingml.*xml$", self.type_of(name)):
                    self.check_fields(name)

    def type_of(self, name):
        return self.by_name.get(name) or self.by_ending.get(ending_of(name.rpartition("/")[2]), "")

    def read(self, name, element, words=None):
        """Reads a part as XML: `element` gets the name with its namespace, and the attributes, of each element, and `words` the text."""
        info = self.parts.get(name)
        if info is None:
            raise NotPlain(NOT_WHAT_IT_SAYS)
        most = min(XML_MAX, self.left)
        with self.package.open(info) as part:
            data = part.read(most + 1)
        if len(data) > most:
            raise NotPlain(NOT_CHECKED)
        self.left -= len(data)
        parser = expat.ParserCreate(namespace_separator=" ")
        parser.StartDoctypeDeclHandler = refuse_doctype
        parser.XmlDeclHandler = check_encoding
        parser.StartElementHandler, parser.CharacterDataHandler = element, words
        parser.Parse(data, True)

    def read_types(self):
        self.by_name, self.by_ending = {}, {}

        def element(name, has):
            if name == TYPES + " Types":
                return
            kind = has["ContentType"]
            if NOT_PLAIN.search(kind):
                raise NotPlain(LOADS_MORE)
            known, key = {TYPES + " Default": (self.by_ending, lambda: has["Extension"].casefold()), TYPES + " Override": (self.by_name, lambda: part_name(has["PartName"]))}[name]
            if key() in known:
                raise NotPlain(NOT_WHAT_IT_SAYS)
            known[key()] = kind.strip().casefold()
        self.read("/[content_types].xml", element)

    def check_relations(self, name):
        """Refuses what is not plain in one .rels file. Gives the parts that it names as the document."""
        main = []

        def element(name, has):
            if name == RELATIONS + " Relationships":
                return
            if name != RELATIONS + " Relationship":
                raise NotPlain(NOT_WHAT_IT_SAYS)
            kind, target, mode = has["Type"].strip(), has["Target"], has.get("TargetMode", "Internal")
            leads_out = mode != "Internal" or re.match(r"\s*(?:[a-z][a-z0-9+.\-]*:|[/\\]{2})", target, re.IGNORECASE)
            is_web_link = mode == "External" and kind in [start + "hyperlink" for start in OFFICE_RELATIONS] and WEB_TARGET.match(target)
            if NOT_PLAIN.search(kind) or leads_out and not is_web_link:
                raise NotPlain(LOADS_MORE)
            if kind in [start + "officeDocument" for start in OFFICE_RELATIONS]:
                main.append(part_name(target))
        self.read(name, element)
        return main

    def check_fields(self, name):
        """Word's fields are words between the others: a field can be cut into several pieces, so they are read as one text."""
        fields, inside = [], [False]

        def element(name, has):
            inside[0] = name.endswith(" instrText")
            if name.endswith(" fldChar"):
                fields.append(" ")  # where one field ends and the next begins
            fields.extend(" " + value + " " for key, value in has.items() if key.endswith(" instr"))
        self.read(name, element, lambda words: fields.append(words) if inside[0] else None)
        if NOT_PLAIN_FIELD.search("".join(fields)):
            raise NotPlain(LOADS_MORE)


def part_name(name):
    return "/" + unquote(name).replace("\\", "/").lstrip("/").casefold()


def refuse_doctype(*_):
    raise NotPlain(NOT_WHAT_IT_SAYS)


def check_encoding(_, encoding, __):
    if encoding and encoding.casefold() not in ("utf-8", "utf-16", "us-ascii"):
        raise NotPlain(NOT_CHECKED)
