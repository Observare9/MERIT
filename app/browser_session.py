"""Ephemeral, room-scoped reader state. No OS controls, cookies or model calls.

The desktop route authenticates the owner and resolves room membership. It
supplies a vetted HTTPS reader. Automated reads must disable redirects there.
Only the owner can issue or delegate a one-link grant. The token is local UI
authority and must never be included in model context, history or events.
"""
from copy import deepcopy
from dataclasses import dataclass, field
import hashlib
import json
import math
import re
import secrets
import threading
import time
from urllib.parse import urlsplit


LEASE = 60
MAX_HISTORY = 12
MAX_EVENTS = 24
MAX_ROOMS = 16
IDLE = 1800


def _origin(url):
    if (not isinstance(url, str) or not url or len(url) > 4096 or "\\" in url
            or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url)):
        return None
    try:
        parts = urlsplit(url)
        if (parts.scheme != "https" or not parts.hostname or parts.username is not None
                or parts.password is not None or parts.port not in (None, 443)):
            return None
        return parts.hostname
    except ValueError:
        return None


_URL_LABEL = re.compile(r"(?:https?:|www\.|//|\b[\w.-]+\.[a-z]{2,}\b|[?&][\w%-]+=)", re.I)


def _eligible(page):
    origin = _origin(page["url"]) if page else None
    if not origin:
        return []
    return [i for i, link in enumerate(page["links"])
            if not _URL_LABEL.search(link.get("title","")) and _origin(link["url"]) == origin and "?" not in link["url"] and "#" not in link["url"]]


def _snapshot(page):
    """Pin the local Reader copy, including the ordered list of labels and targets."""
    if not page:
        return None
    raw=json.dumps(page,sort_keys=True,ensure_ascii=True,separators=(',',':'))
    return hashlib.sha256(raw.encode()).hexdigest()


@dataclass
class _Grant:
    member: str
    actor: str
    until: float
    epoch: str = ""
    issued: int = -1
    asked: bool = False
    pending: set[str] = field(default_factory=set, repr=False)
    unresolved: set[str] = field(default_factory=set, repr=False)
    choice: int | None = None
    binding: str | None = field(default=None, repr=False)
    snapshot: str | None = field(default=None, repr=False)
    token: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)


@dataclass
class _Room:
    touched: float
    version: int = 0
    pages: list = field(default_factory=list, repr=False)
    index: int = -1
    events: list = field(default_factory=list)
    grant: _Grant | None = None
    busy: bool = False
    stopped: bool = False
    uncertain: bool = False
    control: object = field(default=None, repr=False)

    def cancel(self):
        if self.control is not None:
            self.control.cancel()
            self.control = None

    @property
    def page(self):
        return self.pages[self.index] if self.index >= 0 else None


class BrowserSessions:
    """Serialize mutations, release the lock during I/O and reject late results."""

    def __init__(self, clock=time.monotonic, *, require_choice=False, control_factory=None, epoch=lambda: ""):
        self._epoch = epoch
        self._control_factory = control_factory
        self._require_choice = require_choice
        self._clock = clock
        self._rooms = {}
        self._lock = threading.Lock()
        self._version = 0

    def _event(self, room, label, actor="You"):
        # Keep a process-wide sequence so reopened rooms cannot match old writes.
        self._version += 1
        room.version = self._version
        room.events.append(dict(version=room.version, label=label, actor=actor))
        del room.events[:-MAX_EVENTS]

    def _expire(self, room, members):
        grant = room.grant
        if not grant:
            return
        if grant.snapshot != _snapshot(room.page):
            label = "Page changed. Review the links again."
        elif self._clock() >= grant.until:
            label = "Control expired"
        elif grant.actor not in members or grant.member not in members or grant.epoch != self._epoch():
            label = "Control revoked after a participant change"
        else:
            return
        room.cancel()
        self._record_unresolved(room)
        room.grant = None
        room.busy = False
        self._event(room, label, "MERIT")

    def _record_unresolved(self, room):
        # Reader activity is session-only. Never add a prompt, URL or token.
        if room.grant and room.grant.unresolved:
            room.uncertain = True
            for person in sorted(room.grant.unresolved):
                self._event(room, "Delivery uncertain. A request may still reach this model.", person)

    def _view(self, room, *, issue=False):
        grant = room.grant
        result = dict(version=room.version, page=deepcopy(room.page), snapshot=_snapshot(room.page),
                      canBack=room.index > 0, canForward=room.index + 1 < len(room.pages),
                      stopped=room.stopped, busy=room.busy, events=deepcopy(room.events),
                      controller=grant.actor if grant else None,
                      remaining=max(0, math.ceil(grant.until-self._clock())) if grant else 0,
                      eligible=_eligible(room.page))
        if room.uncertain:
            result["delivery_uncertain"] = True
        if issue:
            result["token"] = grant.token
        return result

    def handle(self, data, members, fetch, *, binding=None):
        """Owner command. Resolve members from server-side room state."""
        if not isinstance(data, dict) or "actor" in data or "token" in data:
            raise ValueError("Use the participant's single-link grant.")
        return self._run(data, members, fetch, None, None, binding)

    def act(self, data, members, fetch, *, actor, token):
        """Only accept a bound link index, never an agent-generated address."""
        if (not isinstance(data, dict) or data.get("action") != "follow"
                or set(data) - {"action","run","version","index","actor","token"}
                or not isinstance(actor, str) or not actor or not isinstance(token, str)
                or not token.isascii() or len(token) > 96 or not token
                or data.get("actor", actor) != actor or data.get("token", token) != token):
            raise ValueError("Only the approved participant can follow a listed link.")
        return self._run(data, members, fetch, actor, token)

    def _active_vote(self, data, members, participant):
        """Caller holds the session lock. Check the original grant, never a cached verdict."""
        room = self._rooms.get(data["run"])
        if room:
            self._expire(room, members)
        grant = room.grant if room else None
        if (not grant or not grant.asked or not grant.token or room.busy or room.stopped
                or room.version != data["version"] or grant.actor != data["actor"]
                or participant not in members or not secrets.compare_digest(grant.token, data["token"])):
            return None
        return room

    def claim_dispatch(self, data, members, participant):
        """Order a single handoff against Stop. No lock during provider I/O."""
        with self._lock:
            room = self._active_vote(data, members, participant)
            if not room or participant not in room.grant.pending:
                return False
            room.grant.pending.remove(participant)
            room.grant.unresolved.add(participant)
            return True

    def check_isolated(self, data, members, participant, binding):
        with self._lock:
            room = self._active_vote(data, members, participant)
            if (not binding or not room or room.grant.binding != binding
                    or participant != room.grant.actor
                    or participant not in room.grant.pending | room.grant.unresolved):
                raise ValueError("Isolated Reader permission ended.")

    def returned(self, data, participant):
        """A response resolves only its own live handoff. Late replies change nothing."""
        with self._lock:
            room = self._rooms.get(data["run"])
            grant = room.grant if room else None
            if (grant and room.version == data["version"] and grant.actor == data["actor"]
                    and secrets.compare_digest(grant.token, data["token"])):
                grant.unresolved.discard(participant)

    def progress(self, data, members, participant, label):
        """Update activity without turning a status change into a new grant."""
        with self._lock:
            room = self._active_vote(data, members, participant)
            if not room:
                return False
            room.events.append(dict(version=room.version, actor=participant, label=label))
            del room.events[:-MAX_EVENTS]
            return True

    def choose(self, data, members, ask, *, binding=None):
        """One request per grant. Never expose a URL, room ID or token to ask."""
        run, actor, version = data["run"], data["actor"], data["version"]
        token = data["token"]
        def checked():
            room = self._rooms.get(run)
            if room:
                self._expire(room, members)
            grant = room.grant if room else None
            if (not grant or not grant.token or not isinstance(token, str) or not token.isascii()
                    or not secrets.compare_digest(token, grant.token)
                    or grant.actor != actor or room.busy or room.stopped or grant.binding != binding
                    or (binding and data.get("reviewers"))
                    or type(version) is not int or room.version != version):
                raise ValueError("Navigation approval expired or changed.")
            return room, grant
        with self._lock:
            room, grant = checked()
            if grant.asked:
                raise ValueError("This participant was already asked.")
            grant.pending = {actor, *data.get("reviewers", [])}
            grant.asked = True
            labels = {i: room.page["links"][i]["title"][:96] for i in _eligible(room.page)}
        try:
            answer = ask(labels)
        finally:
            # A timeout or failure closes outstanding slots on this grant only.
            with self._lock:
                grant.pending.clear()
        with self._lock:
            checked()
            choice = next((i for i in labels if str(i) == answer), None)
            if choice is None:
                raise ValueError("No valid link selected. Nothing opened.")
            grant.choice = choice
            return dict(run=run, actor=actor, version=version, index=choice)

    def _run(self, data, members, fetch, actor, token, binding=None):
        run, action = data.get("run"), data.get("action")
        if not isinstance(run, str) or not run.strip() or len(run) > 128 or not isinstance(action, str):
            raise ValueError("Choose a chat and a browser action.")
        with self._lock:
            now = self._clock()
            for key, old in list(self._rooms.items()):
                if now-old.touched >= IDLE and not old.busy:
                    del self._rooms[key]
            room = self._rooms.get(run)
            if not room:
                room = _Room(now)
                if action == "status":
                    return self._view(room)
                if len(self._rooms) >= MAX_ROOMS:
                    raise ValueError("Close another browser session before opening one.")
                if action not in ("open","stop","close","release"):
                    raise ValueError("Open a page first.")
            room.touched = now
            self._expire(room, members)
            # These controls must work even when the user sees a stale version.
            if action == "close":
                room.cancel()
                self._rooms.pop(run, None)
                return self._view(_Room(now))
            if action == "stop":
                self._rooms[run] = room
                room.cancel()
                self._record_unresolved(room)
                room.stopped, room.busy, room.grant = True, False, None
                self._event(room, "Stopped browser activity")
            if action == "release" and room.grant:
                if "version" in data and data["version"] not in (room.version, room.grant.issued):
                    raise ValueError("Control changed. Refresh the browser panel.")
                room.cancel()
                self._record_unresolved(room)
                room.grant, room.busy = None, False
                self._event(room, "Returned control to you")
            if action in ("release","stop","status"):
                return self._view(room)
            if type(data.get("version")) is not int or data["version"] != room.version:
                raise ValueError("This page changed. Refresh the browser panel.")
            if room.busy:
                raise ValueError("A page is already loading.")
            if action == "reset" and room.stopped:
                room.stopped = False
                room.uncertain = False
                self._event(room, "Resumed under your control")
                return self._view(room)
            if room.stopped:
                raise ValueError("Resume the browser before continuing.")
            grant = room.grant
            if action in ("claim","delegate"):
                delegate = action == "delegate"
                participant = data.get("child" if delegate else "member")
                if not isinstance(participant, str) or not participant or participant not in members:
                    raise ValueError("Select an available participant from this chat.")
                if not _eligible(room.page):
                    raise ValueError("This page has no eligible links for a participant.")
                if delegate:
                    if (not grant or grant.asked or grant.binding or binding
                            or grant.actor != grant.member or participant == grant.member):
                        raise ValueError("Choose a different participant for a single delegation.")
                    room.grant = _Grant(grant.member, participant, grant.until, grant.epoch,
                                        snapshot=grant.snapshot)
                elif grant:
                    raise ValueError("Release the current participant first.")
                else:
                    snapshot=_snapshot(room.page)
                    if binding and (data.get("snapshot")!=snapshot or data.get("epoch")!=self._epoch()):
                        raise ValueError("Reader changed. Review this page again.")
                    owner = data.get("via",participant)
                    if "via" in data and (not binding or not isinstance(owner,str)
                                          or owner not in members or owner==participant):
                        raise ValueError("Invalid Reader delegation.")
                    # Issue one child-only grant atomically. The parent never receives a token.
                    room.grant = _Grant(owner, participant, now+LEASE, self._epoch(),
                                        binding=binding, snapshot=snapshot)
                self._event(room, "Delegated one isolated suggestion" if binding and "via" in data else
                            "Approved one isolated suggestion" if binding else
                            "Delegated one link" if delegate else "Approved one link")
                room.uncertain = False
                room.grant.issued = room.version
                return self._view(room, issue=True)
            if actor is not None:
                if (not grant or actor != grant.actor or not grant.token or
                        ((self._require_choice or grant.asked) and (grant.choice is None or data.get("index") != grant.choice)) or
                        not secrets.compare_digest(token, grant.token)):
                    raise ValueError("Control is unavailable. Ask for a new approval.")
            elif grant:
                raise ValueError("Take back control before navigating.")
            if action in ("back","forward"):
                index = room.index + (1 if action == "forward" else -1)
                if not 0 <= index < len(room.pages):
                    raise ValueError("No page in that direction.")
                room.index = index
                self._event(room, "Went back" if action == "back" else "Went forward")
                return self._view(room)
            if action == "open":
                url = data.get("url")
            elif action == "reload" and room.page:
                url = room.page["url"]
            elif action == "follow" and room.page:
                index = data.get("index")
                if type(index) is not int or not 0 <= index < len(room.page["links"]):
                    raise ValueError("Choose a link on the current page.")
                if actor is not None and index not in _eligible(room.page):
                    raise ValueError("Approve this destination manually.")
                url = room.page["links"][index]["url"]
            else:
                raise ValueError("Open a page first.")
            if not isinstance(url, str) or not url.strip() or len(url) > 4096:
                raise ValueError("Enter a valid public address.")
            self._rooms[run] = room
            if grant:
                grant.token = ""  # Consume before I/O, including on failure.
            opts = {"automated": True} if actor is not None else {}
            if self._control_factory:
                room.control = self._control_factory(grant.until if grant else None)
                opts["control"] = room.control
            room.busy = True
            self._event(room, "Reading a page", actor or "You")
            version = room.version

        try:
            page = fetch(url, **opts)
            if (not isinstance(page, dict) or not isinstance(page.get("url"), str)
                    or not isinstance(page.get("links"), list)
                    or any(not isinstance(link, dict) or not isinstance(link.get("url"), str)
                           for link in page["links"])):
                raise ValueError("The reader returned an incomplete page.")
            if actor is not None and page["url"] != url:
                raise ValueError("Redirects require your approval.")
            page = deepcopy(page)
        except Exception:
            with self._lock:
                if self._rooms.get(run) is room and room.version == version:
                    room.busy, room.grant, room.control = False, None, None
                    self._event(room, "Page unavailable", actor or "You")
            raise
        with self._lock:
            self._expire(room, members)
            if self._rooms.get(run) is not room or room.version != version:
                raise ValueError("Navigation cancelled. No page was added.")
            room.busy, room.grant, room.control = False, None, None
            if action == "reload":
                room.pages[room.index] = page
            else:
                del room.pages[room.index+1:]
                room.pages.append(page)
                del room.pages[:-MAX_HISTORY]
                room.index = len(room.pages)-1
            self._event(room, "Read a page", actor or "You")
            return self._view(room)
