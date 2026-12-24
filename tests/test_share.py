"""Tests for a card's shared form on a team board (board_share.py): what is shared and what is left out, the secret
check with its false-positive corpus, the size cap and the one serialization. Standard library only.

Run from the plugin folder:
  python3 -m unittest tests.test_share
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "board"))
import board_share  # noqa: E402


def cards():
    return {
        "w1": {"no": 1, "title": "Collector batch limit", "state": "running", "summary": "Raised to 4 MB.", "news": "Testing on the VM.",
               "next": "Watch the log.", "running": "Load test", "blocked": None, "updatedAt": "2026-12-17T10:00:00Z", "owner": "home",
               "readAt": "2026-12-17T10:00:00Z", "titleBy": "you", "order": 3, "pins": 2,
               "blocks": [{"t": "p", "v": "Done: the raise."}, {"t": "note", "v": "Hi Avery, can you check?", "label": "To Avery"},
                          {"t": "code", "v": "kafka-configs --alter", "label": "Command"}, {"t": "list", "v": ["one", "two"]},
                          {"t": "table", "v": [["Run", "Result"], ["1", "ok"]]}, {"t": "unknown", "v": "dropped"}]},
        "w2": {"no": 2, "title": "Waiting on IT", "state": "parked", "due": "2026-12-20T08:00:00Z", "waitingOn": "IT ticket", "repeat": None},
        "w3": {"no": 3, "title": "Finished", "state": "done"},
        "w4": {"no": 4, "title": "Archived", "state": "done", "archived": True},
        "w5": {"no": 5, "title": "Private parent", "state": "running", "private": True},
        "w5a": {"no": 5, "sub": 1, "parent": "w5", "title": "Child", "state": "idle"},
        "w5b": {"no": 5, "sub": 2, "parent": "w5a", "title": "Grandchild", "state": "idle", "private": False},
        "w6": {"no": 6, "title": "Archived parent", "state": "done", "archived": True},
        "w6a": {"no": 6, "sub": 1, "parent": "w6", "title": "Child of an archived parent", "state": "running"},
        "note-n1": {"no": 7, "title": "From Alice: check", "state": "idle", "team": {"noteId": "n1", "role": "recipient"}},
        "w7a": {"no": 7, "sub": 1, "parent": "note-n1", "title": "Under a taken note", "state": "running"},
        "dig": {"no": 8, "title": "Morning digest", "state": "parked", "repeat": {"every": "daily", "by": "server"}},
        "dig1": {"no": 8, "sub": 1, "parent": "dig", "title": "Digest of today", "state": "you"},
        "w9": {"no": 9, "title": "Daily check", "state": "parked", "repeat": {"every": "daily", "by": "session"}, "due": "2026-12-18T09:00:00Z"},
    }


ITEMS = [
    {"stream": "w1", "kind": "question", "status": "open", "title": "Which size?", "reply": "secret reply text"},
    {"stream": "w1", "kind": "action", "status": "open", "title": "Restart the collector"},
    {"stream": "w1", "kind": "decision", "status": "closed", "title": "Kafka message size", "options": ["4 MB", "8 MB"],
     "choice": "4 MB", "reply": "and tell Iris", "repliedAt": "2026-12-17T09:00:00Z", "files": [{"id": "f1", "name": "x.png"}]},
]


class ExclusionTest(unittest.TestCase):
    def excluded(self, card_id, meta=None, visibility="public", data=None):
        return board_share.exclusion(card_id, data or cards(), meta or {"digestCard": "dig"}, visibility)

    def test_each_row(self):
        self.assertIsNone(self.excluded("w1"))
        self.assertIsNone(self.excluded("w3"))  # done cards are shared until archived
        self.assertEqual(self.excluded("w4"), "archived")
        self.assertEqual(self.excluded("note-n1"), "a team note")
        self.assertEqual(self.excluded("w7a"), "under a team note")
        self.assertEqual(self.excluded("dig"), "the digest card")
        self.assertEqual(self.excluded("dig1"), "under the digest card")
        self.assertIsNone(self.excluded("w6a"))  # an archived parent does not exclude its children

    def test_the_named_digest_card_excludes_its_results_even_when_deleted(self):
        data = cards()
        del data["dig"]
        self.assertEqual(self.excluded("dig1", data=data), "under the digest card")
        self.assertEqual(self.excluded("gone"), "deleted")

    def test_digest_card_without_meta_is_the_first_server_run_card(self):
        self.assertEqual(self.excluded("dig", meta={"lastNo": 9}), "the digest card")
        self.assertEqual(self.excluded("dig1", meta={"lastNo": 9}), "under the digest card")
        self.assertIsNone(self.excluded("w9", meta={"lastNo": 9}))  # a session's recurring card is shared

    def test_a_private_parent_makes_two_levels_of_children_private(self):
        self.assertEqual(self.excluded("w5"), "private")
        self.assertEqual(self.excluded("w5a"), "private through W5")
        # An explicit public tick on a grandchild does not escape its private ancestor.
        self.assertEqual(self.excluded("w5b"), "private through W5")

    def test_team_default(self):
        self.assertEqual(self.excluded("w1", visibility="private"), "private")
        data = cards()
        data["w1"]["private"] = False
        self.assertIsNone(self.excluded("w1", visibility="private", data=data))
        data["w3"]["private"] = True
        self.assertEqual(self.excluded("w3", visibility="public", data=data), "private")


class FormTest(unittest.TestCase):
    def test_shared_and_left_out_fields(self):
        form = board_share.shared_form("w1", cards()["w1"], ITEMS, "public")
        self.assertEqual(sorted(form), sorted(["id", "label", "title", "state", "summary", "news", "next", "running", "blocked", "due", "waitingOn",
                                               "recurring", "updatedAt", "parent", "blocks", "asks", "decisions", "private", "sharedUnder"]))
        self.assertEqual((form["label"], form["title"], form["state"], form["news"], form["asks"], form["private"], form["sharedUnder"]),
                         ("W1", "Collector batch limit", "running", "Testing on the VM.", 2, False, "public"))
        self.assertEqual(form["decisions"], [{"title": "Kafka message size", "choice": "4 MB", "at": "2026-12-17T09:00:00Z"}])
        self.assertEqual(form["blocks"], [{"t": "p", "v": "Done: the raise."}, {"t": "p", "v": board_share.NOTE_PLACEHOLDER},
                                          {"t": "code", "v": "kafka-configs --alter", "label": "Command"}, {"t": "list", "v": ["one", "two"]},
                                          {"t": "table", "head": ["Run", "Result"], "rows": [["1", "ok"]]}])
        flat = board_share.canonical(form).decode()
        for personal in ("Hi Avery", "secret reply text", "and tell Iris", "x.png", "Which size?", "Restart the collector", "home", "titleBy", "readAt", "pins"):
            self.assertNotIn(personal, flat)
        self.assertIsNone(form["due"])

    def test_parked_card_due_and_waiting_on(self):
        form = board_share.shared_form("w2", cards()["w2"], [], "public")
        self.assertEqual((form["due"], form["waitingOn"], form["recurring"], form["asks"], form["decisions"]), ("2026-12-20T08:00:00Z", "IT ticket", False, 0, []))
        self.assertTrue(board_share.shared_form("w9", cards()["w9"], [], "public")["recurring"])

    def test_child_keeps_its_parent_id_and_decisions_are_capped(self):
        data = cards()["w6a"]
        many = [{"stream": "w6a", "kind": "decision", "status": "closed", "title": "D" + str(n), "choice": "x" * 400,
                 "repliedAt": "2026-12-%02dT00:00:00Z" % (n + 1)} for n in range(25)]
        form = board_share.shared_form("w6a", data, many, "private")
        self.assertEqual((form["parent"], form["label"], form["sharedUnder"]), ("w6", "W6.1", "private"))
        self.assertEqual(len(form["decisions"]), 20)
        self.assertEqual(form["decisions"][0]["title"], "D24")  # newest first
        self.assertEqual(len(form["decisions"][0]["choice"]), 300)


# Made-up secrets are put together from parts, so that secret scanners do not take them for real ones.
MADE_UP = "hunter" + "2"
PASS_WORD = "pass" + "word"
BEARER = "Bear" + "er"

SECRETS = {
    "a private key": "-----BEGIN RSA " + "PRIVATE KEY-----\nMIIE...",
    "a GitHub token": "token ghp_" + "a1B2c3D4e5" * 3 + "a1B2c3",
    "a GitLab token": "glpat-" + "x1Y2z3W4v5U6t7S8r9Q0",
    "a Slack token": "xo" + "xb-1234567890-abcdef",
    "an Anthropic key": "sk-ant-" + "api03-" + "Ab1" * 11,
    "an API key": "OPENAI key sk-proj-" + "Ab1Cd2Ef3Gh4Ij5Kl6Mn7Op8Qr9St0Uv1W",
    "a Stripe key": "sk_live_" + "4eC39HqLyjWDarjtT1zdp7dc",
    "a Hugging Face token": "hf_" + "AbCdEfGhIjKlMnOpQrStUvWxYz12345678",
    "a Google API key": "AIza" + "SyD-1234567890abcdefghijklmnopqrstu",
    "an AWS key": "AKIA" + "IOSFODNN7EXAMPLE",
    "a JWT": "ey" + "JhbGciOiJIUzI1NiJ9.ey" + "JzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
    "a Bearer token": "curl -H 'Authorization: " + BEARER + " abcdefghij0123456789xyz'",
    "a Basic auth header": "Authorization: Ba" + "sic dXNlcjpwYXNzd29yZDEyMw==",
    "credentials in an address": "git clone https://roy" + ":" + MADE_UP + "pass@github.example.com/repo.git",
    "an invite link": "http://team-hub:8790/join/" + "Zm9vYmFyYmF6cXV4cXV1eGNvcmdl",
    "a key or password": "api" + "key: " + "0123456789abcdefABCDEF0123456789abcdefABCD",
    "an npm token": "npm_" + "Ab1Cd2Ef3Gh4Ij5Kl6Mn7Op8Qr9St0Uv1Wx2",
    "a Google OAuth token": "ya29." + "a0AfB_byC1d2E3f4G5h6I7j8K9l0M",
    "a river token": "curl -H 'X-River-Token: " + "Qx7Lm2Pz9Rt4Vw8Ky3Nb6Hj1" + "' http://hub/api/members",
}
SECRETS_ALSO = [
    ("a private key", "-----BEGIN PGP " + "PRIVATE KEY BLOCK-----"),
    ("a GitHub token", "github_pat_" + "11ABCDEFG0" * 7),
    ("credentials in an address", "https://" + "ghp0123456789abcdefghij" + "@github.com/x"),
    ("a key or password", "IBMCLOUD_API_KEY=" + "Ab1Cd2Ef3G" * 4 + "h4Ij"),  # an IBM Cloud key is caught only as an assignment
    ("a key or password", "IBMCLOUD_TOKEN=" + "0123456789abcdef0123"),
    ("a key or password", PASS_WORD + "=" + "MyExamplePass2024!"),  # a placeholder word counts only as the whole value
    # Measured on review: each of these must be held.
    ("a key or password", "aws_secret_access_key = " + "wJalrXUtnFEMI/K7MDENG/bPxRfiCYzq8Rk2LmN4"),
    ("a key or password", "AWS_SECRET_ACCESS_KEY: " + "wJalrXUtnFEMI/K7MDENG/bPxRfiCYzq8Rk2LmN4"),
    ("an API key", "LITELLM_MASTER_KEY: sk-" + "Ab1Cd2Ef3Gh4Ij5Kl6Mn7Op8Qr9St0Uv1W"),
    ("a Bearer token", "Authorization: Bearer\t" + "abcdefghij0123456789xyzQ"),
    ("a key or password", PASS_WORD + "=" + "$ecretPa55w0rd"),  # a $ before text that is not an environment name is no placeholder
    ("a key or password", '{"token": "' + "Zt8Kq2Wm5Rx9Lp3Vn7Bc4Hd6" + '"}'),
    ("a key or password", "token=" + "Zt8Kq2Wm5Rx9Lp3Vn7Bc4Hd6"),
]

# Synthetic lines of the shapes that occur on real boards and must pass.
FALSE_POSITIVES = [
    "Task sk-12 and sk-abc123 and sk-a1b2c3 are done.", "see task-sk-0042 in the tracker", "ri" + "sk-1234567890abcdefghij is a run id",
    "The hub needs a Bearer token in phase 3.", "Pass the Bearer token; see below.", "the token: see below", "secret: none yet",
    "Our secret sauce is the gate.", "Basic setup is done.", "api_key=<your key>", "api_key=<your-api-key-here>", "OPENAI_API_KEY=sk-xxxx",
    "OPENAI_API_KEY=${OPENAI_API_KEY}", "LITELLM_KEY=$LITELLM_KEY", PASS_WORD + ": ********", PASS_WORD + ": changeme-later-now", "SECRET_KEY=" + "xxxxxxxxxxxxxxxx",
    "api" + "key: see the example file", "token", "secret", "token:", "secret:",
    "9902c39", "3c8f1b2a9e7d6c5b4a3f2e1d0c9b8a7f6e5d4c3b", "e0be391", "f190f70a1b", "181d8ed", "bcb8379", "73097b5", "eaef2db", "9f6e263",
    "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678", "card w20-team-phase2 and note-abcdefghij0123456789",
    "id Zm9vYmFyYmF6cXV4cXV1eGNvcmdlZ3JhdWx0Z2Fy1234 with no assignment",
    "Run http://team-hub:8790/api/members to check.", "eyJ alone is fine", "AKIA is a prefix",
    # Measured on review: each of these must pass.
    "task s" + "k-20261218-gaia-l3-run", "the s" + "k-proj-island-collector-v2 id", "MAX_TOKEN=128000000000", "CACHE_KEY=trace-ids-per-tenant",
    "UPSTREAM_KEY=llm-gateway.ai-models", "api_key: " + "rotated-2026-11-18-by-Avery", PASS_WORD + ": in-the-1Password-vault-entry",
    "Basic internationalization/localization", "postgres://island" + ":5432@db",
]


class SecretTest(unittest.TestCase):
    def test_each_rule_has_a_positive_case(self):
        found = {name: board_share.secret_in(text) for name, text in SECRETS.items()}
        self.assertEqual(found, {name: name for name in SECRETS})
        for name, text in SECRETS_ALSO:
            self.assertEqual(board_share.secret_in(text), name, text)
        self.assertEqual(board_share.secret_in("the hub token is Qw3rtyUiop0p here", own_tokens=["Qw3rtyUiop0p"]), "this board's own token")

    def test_false_positive_corpus_passes(self):
        for line in FALSE_POSITIVES:
            self.assertIsNone(board_share.secret_in(line), line)

    def test_a_secret_holds_the_whole_card_with_where_it_was(self):
        data = dict(cards()["w1"], blocks=[{"t": "code", "v": "export GH=ghp_" + "a1B2c3D4e5" * 3 + "a1B2c3"}])
        doc = {"id": "w1", "version": 4, "data": data}
        form = board_share.shared_form("w1", data, [], "public")
        status, reason, found = board_share.verdict(doc, form)
        self.assertEqual((status, reason, [f["approvable"] for f in found]), ("held", "looks like a GitHub token in a code block", [True]))
        # Share anyway approves the findings shown, by id, whatever later writes do to the card's version.
        doc["data"] = dict(data, shareAnyway={"at": "2026-12-17T10:00:00Z", "findings": [found[0]["id"]]})
        doc["version"] = 9
        self.assertEqual(board_share.verdict(doc, form), ("shared", None, []))
        # A decision answered later is a new finding: held again.
        answered = [{"kind": "decision", "title": "Which token?", "choice": "use ghp_" + "Zz9Yy8Xx7W" * 3 + "Zz9Yy8", "repliedAt": "2026-12-17T11:00:00Z"}]
        self.assertEqual(board_share.verdict(doc, board_share.shared_form("w1", doc["data"], answered, "public"))[:2], ("held", "looks like a GitHub token in a decision"))

    def test_approving_one_finding_never_approves_another(self):
        # The review's probe: a false-positive Bearer paragraph approved, then a GitHub token in a code block.
        data = dict(cards()["w1"], blocks=[{"t": "p", "v": "Bearer " + "abcdefghij0123456789xyzQ"}])
        doc = {"id": "w1", "version": 4, "data": data}
        found = board_share.verdict(doc, board_share.shared_form("w1", data, [], "public"))[2]
        data = dict(data, shareAnyway={"at": "2026-12-17T10:00:00Z", "findings": [found[0]["id"]]},
                    blocks=data["blocks"] + [{"t": "code", "v": "export GH=ghp_" + "a1B2c3D4e5" * 3 + "a1B2c3"}])
        doc = {"id": "w1", "version": 5, "data": data}
        self.assertEqual(board_share.verdict(doc, board_share.shared_form("w1", data, [], "public"))[:2], ("held", "looks like a GitHub token in a code block"))

    def test_this_boards_own_token_can_never_be_shared_anyway(self):
        data = dict(cards()["w1"], blocks=[{"t": "p", "v": "token Qw3rtyUiop0pAs"}])
        form = board_share.shared_form("w1", data, [], "public")
        found = board_share.verdict({"id": "w1", "version": 1, "data": data}, form, ["Qw3rtyUiop0pAs"])[2]
        self.assertEqual([(f["reason"], f["approvable"]) for f in found], [("looks like this board's own token in a paragraph", False)])
        data["shareAnyway"] = {"at": "x", "findings": [found[0]["id"]]}
        self.assertEqual(board_share.verdict({"id": "w1", "version": 2, "data": data}, form, ["Qw3rtyUiop0pAs"])[0], "held")

    def test_the_check_reads_the_text_before_it_is_cut(self):
        token = "ghp_" + "a1B2c3D4e5" * 3 + "a1B2c3"
        for field, limit in (("title", board_share.TITLE_MAX), ("summary", board_share.TEXT_MAX)):
            data = dict(cards()["w3"], **{field: "x" * (limit - 10) + " " + token})
            form = board_share.shared_form("w3", data, [], "public")
            self.assertNotIn(token, form[field])
            self.assertIsNone(board_share.secret_reason(form))  # the cut form alone shows only a stub
            whole = board_share.shared_form("w3", data, [], "public", whole=True)
            self.assertEqual(board_share.verdict({"id": "w3", "version": 1, "data": data}, form, (), whole)[0], "held", field)
        decision = [{"kind": "decision", "title": "Key", "choice": "x" * 290 + " password=" + "Zt8Kq2Wm5Rx9Lp3", "repliedAt": "2026-12-17T11:00:00Z"}]
        form = board_share.shared_form("w3", cards()["w3"], decision, "public")
        whole = board_share.shared_form("w3", cards()["w3"], decision, "public", whole=True)
        self.assertEqual(board_share.verdict({"id": "w3", "version": 1, "data": cards()["w3"]}, form, (), whole)[0], "held")

    def test_a_secret_in_a_title_or_a_decision(self):
        data = dict(cards()["w3"], title="Rotate AKIA" + "IOSFODNN7EXAMPLE")
        self.assertEqual(board_share.secret_reason(board_share.shared_form("w3", data, [], "public")), "looks like an AWS key in the title")


class SizeTest(unittest.TestCase):
    def test_cap_counts_bytes(self):
        data = dict(cards()["w3"], blocks=[{"t": "p", "v": "א" * 33000}])  # 33,000 characters, 66,000 bytes
        form = board_share.shared_form("w3", data, [], "public")
        self.assertLess(len(board_share.cut_text(data["blocks"][0]["v"], 10 ** 6)), board_share.CARD_MAX)
        self.assertEqual(board_share.verdict({"id": "w3", "version": 1, "data": data}, form), ("too large", "too large (65 KB)", []))

    def test_canonical_is_stable_across_key_order_and_keeps_non_ascii(self):
        one = {"b": "שלום", "a": "café 🚀"}
        two = {"a": "café 🚀", "b": "שלום"}
        self.assertEqual(board_share.canonical(one), board_share.canonical(two))
        self.assertEqual(board_share.canonical(one), '{"a":"café 🚀","b":"שלום"}'.encode("utf-8"))
        self.assertEqual(len(board_share.form_hash(one)), 64)


if __name__ == "__main__":
    unittest.main()
