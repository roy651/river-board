"""The four things that keep an agent the board runs from working, said in the same words, with the same buttons, for each agent:
its quota is used up, it is signed out, too old, or gone. The adapter gives the command, and for the quota how its error reads
(DRIVE_QUOTA). board_driver.py puts them on the card as an ask, board_closed.py says them where Explain or the overview failed."""

SIGNED_OUT = -32000   # the protocol's error code
OWN_WORDS_MAX = 300
RETRY, LEAVE = "Try again", "Leave it"
WHYS = ("quota", "signin", "update", "missing")


def why(adapter, error):
    """Which of them an error of the agent is (acp_client.AgentError), or ""."""
    if error.code == SIGNED_OUT:
        return "signin"
    return "quota" if adapter.DRIVE_QUOTA.search(error.text) else ""


def signed_out(adapter):
    """Whether the agent says that it is signed out. Asked before the board starts a program of it: signed out, some open a login page in
    the person's browser by themselves. One that does not say (None) is started."""
    return adapter.signed_in() is False


def words_of(adapter, text):
    """What an error of the agent says, for a person: Bob gives some of his as data."""
    return adapter.error_words(text) if hasattr(adapter, "error_words") else text


def item(adapter, why, reason=""):
    """The ask for one of WHYS. `reason`: the agent's error, or the version of one that is too old."""
    name = adapter.SHORT_NAME
    said = lambda text: {"t": "p", "v": text}
    command = lambda text: {"t": "code", "v": text}
    if why == "quota":
        title = name + "'s quota is used up"
        own = " ".join(words_of(adapter, reason).split())[:OWN_WORDS_MAX]
        blocks = [said(name + " did not finish, since its quota is used up. What you wrote waits here. Once there is some again, choose " + RETRY + ".")] + ([said(name + " said: " + own)] if own else [])
    elif why == "signin":
        title = "Sign in to " + name
        blocks = [said(name + " is signed out, so the board cannot run it. At the computer the board runs on, press Sign in, or run the command below in a terminal there and choose " + RETRY + "."), command(adapter.DRIVE_SIGN_IN)]
    elif why == "update":
        title = "Update " + name
        blocks = [said("The board runs " + name + " " + ".".join(map(str, adapter.DRIVE_MIN_VERSION)) + " or later, and this one is " + reason + ". Update it, then choose " + RETRY + "."), command(adapter.DRIVE_UPDATE)]
    else:
        title = "Install " + name
        blocks = [said("The board's server does not find " + name + ". " + adapter.INSTALL_HINT + " Then choose " + RETRY + ".")]
    return {"kind": "action", "title": title, "blocks": blocks, "options": [RETRY, LEAVE]}


def in_a_sentence(adapter, why):
    """The first two of them for a turn that puts no ask on a card."""
    name = adapter.SHORT_NAME
    if why == "quota":
        return name + "'s quota is used up. Try again once there is some again."
    return name + " is signed out. Run " + adapter.DRIVE_SIGN_IN + " in a terminal and sign in, then try again."
