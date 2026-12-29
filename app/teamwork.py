"""Offline planning only. Only /consult can dispatch, once per reviewed stage."""
import json
import re

import consult
import merit
import rooms
import routing

PREFIX = "MERIT task · "
LIMIT = 12000


def plain(text):
    if not text.startswith(PREFIX):
        return text
    try:
        q = json.loads(text.split("\n", 1)[0][len(PREFIX):])
        return q if isinstance(q, str) else ""
    except ValueError:
        return ""


def decorate(ctx, data, shared=""):
    """Add the chosen workflow once. Keep the plain question for bounded recall."""
    key = data.get("skill_id")
    if not (shared or key):
        return ctx
    question = data["question"].strip()
    parts = [PREFIX + json.dumps(question, ensure_ascii=False)]
    if key:
        _, _, body, _, version = routing._skill(key)
        parts.append(f"Workflow · {key} · {version}\n{body}")
    if ctx["prompt"] != question:
        parts.append(ctx["prompt"])
    if shared:
        parts.append(shared)
    text = "\n\n".join(parts)
    if len(text) > LIMIT:
        raise ValueError("Shorten the message or remove context before sharing.")
    return dict(ctx, prompt=text)


def family(p):
    return {"claude":"anthropic","chatgpt":"openai","codex":"openai","agy":"gemini"}.get(
        p["provider"], p["provider"])


def plan(db, data, providers, profiles):
    rid = data["run"]
    room = rooms.describe(db, rid, providers)
    if not room or room["mode"] == "archive":
        raise ValueError("Create a chat with selected participants first.")
    q = merit.clean(data["question"], 3200).strip()
    method = routing.route(q, skill_id=data.get("skill_id") or None)
    skill = method["skill"]
    configured = {x["name"].casefold(): x for x in profiles}
    candidates, native, records = [], [], {}
    for index, key in enumerate(room["members"]):
        p = consult.describe(key,providers[key])
        if p["provider"]=="hermes":
            continue
        if p["access"] not in ("plan","local","agent"):
            continue
        profile = next((configured[v.casefold()] for v in (key,p["name"],p["model"])
                        if v.casefold() in configured), None)
        if profile:
            if (not profile.get("available",True) or not profile.get("allowed",True)
                    or profile.get("remaining")==0 or skill not in profile.get("skills",())):
                continue
            # Connection IDs can be longer than a routing profile name and
            # may contain opaque registration IDs. Compare short local aliases.
            records[key]=dict(profile, name=f"participant-{index}")
        if p["access"] == "agent":
            native.append(p)
        else:
            candidates.append(p)
    # Only explicit roles can put a native agent in charge. A stale override
    # never silently changes recipient, and only the router can choose defaults.
    roles = data.get("assignments", {})
    if not isinstance(roles, dict) or set(roles)-{"lead","reviewer","task","check"}:
        raise ValueError("Invalid assignments.")
    eligible = {p["id"]:p for p in candidates + native}
    first, second = (roles.get(k, "") for k in ("lead","reviewer"))
    if any(not isinstance(k,str) or (k and k not in eligible) for k in (first,second)):
        raise ValueError("An assigned participant is unavailable in this chat. Review roles.")
    if first and first == second:
        raise ValueError("Choose a different reviewer.")
    task, check = (roles.get(k, "") for k in ("task","check"))
    if any(not isinstance(v,str) or len(v)>480 for v in (task,check)):
        raise ValueError("Use up to 480 characters per assignment.")
    task, check = task.strip(), check.strip()
    for value in (task,check):
        if value:
            consult.check_text(value)
    if not candidates and not first:
        raise ValueError("No eligible subscription or local text model. Choose a participant directly to review native permissions or API usage.")
    # Profiles win when grounded in user-rated outcomes. Cold starts use task
    # and model class, not a fixed vendor. No provider spends tokens bidding.
    complexity = bool(method["risk"] or len(q)>300 or skill!="research"
                      or re.search(r"\b(design|analy[sz]e|compare|prove|plan)\b",q,re.I))
    def rank(p):
        light = bool(re.search(r"mini|flash|haiku|luna|nano",p["model"],re.I))
        return (p["access"]=="plan", light != complexity,
                bool(re.search("astra|opus|pro($|-)",p["model"],re.I)) if complexity else False)
    def choose(pool):
        measured = [records[p["id"]] for p in pool
                    if p["id"] in records and records[p["id"]].get("attempts")]
        if measured:
            choice = routing.route(q, candidates=measured, skill_id=skill)
            if choice["candidate"]:
                return next(p for p in pool if records.get(p["id"], {}).get("name")
                            == choice["candidate"]), choice["reason"]
            pool = [p for p in pool if not records.get(p["id"],{}).get("attempts")]
        if not pool:
            return None,""
        return max(pool,key=rank),("No comparable acceptance data. Using a general-purpose model for a complex task."
                                   if complexity else "No comparable acceptance data. Preferring a lighter model for this question.")
    if first:
        lead, why = eligible[first], "You chose the lead."
    else:
        lead, why = choose([p for p in candidates if p["id"] != second])
    if not lead:
        raise ValueError("No successful route in the supplied profiles. Review participants.")
    others = [p for p in candidates if p!=lead]
    reviewer = eligible.get(second)
    if not reviewer:
        reviewer,_ = choose([p for p in others if family(p)!=family(lead)])
    if not reviewer:
        # The UI must collect native_consent independently for this one turn.
        reviewer,_ = choose([p for p in native if p!=lead and family(p)!=family(lead)])
    if not reviewer:
        reviewer,_ = choose([p for p in others if family(p)==family(lead)])
    if first and not reviewer:
        reviewer,_ = choose([p for p in native if p!=lead])
    if check and not reviewer:
        raise ValueError("Assign an available reviewer for the review instructions.")
    native_reviewer = bool(reviewer and reviewer["access"] == "agent")
    if second:
        why += " You chose the reviewer."
    elif native_reviewer:
        why += " Native review needs separate approval."
    elif reviewer:
        why += (" Independent review is available from a different provider." if family(reviewer)!=family(lead)
                else " Another model from the same provider can review.")
    else:
        why += " No second eligible text model."
    if method["kind"] == "direct":
        why = "A direct lookup may answer this without using model quota. " + why
    mode = data.get("review","auto")
    if mode not in ("auto","one","check","critical"):
        raise ValueError("Unknown review preference.")
    calls = {"one":1,"check":2,"critical":3,
             "auto":3 if method["risk"] else 2 if complexity else 1}[mode]
    if second or check:
        calls = max(2,calls)
    max_calls = 3
    if not reviewer:
        max_calls = 1
    elif native_reviewer or lead["access"]=="agent" or records.get(lead["id"],{}).get("remaining")==1:
        max_calls = 2
    calls = min(calls, max_calls)
    payload = dict(data,skill_id=skill if data.get("skill_id") or complexity else None)
    tag = rooms.scope(lead["id"], providers[lead["id"]])
    shared = rooms.context(db, rid, tag) if data.get("history") is True else ""
    import context_pack
    ctx=context_pack.prepare(db,dict(data,scope=None if shared else tag))
    if task:
        shared = ("Lead assignment · " + task + "\n\n" + shared).strip()
    out=decorate(ctx,payload,shared)
    return dict(out,lead=lead["id"],reviewer=reviewer["id"] if reviewer else None,
                calls=calls,skill=payload["skill_id"],reason=why,method=method["title"],
                full_review=bool(method["risk"] or mode=="critical"),
                native_reviewer=native_reviewer, native_lead=lead["access"]=="agent", review_task=check, max_calls=max_calls)
