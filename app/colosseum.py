"""Offline scoring and synthetic demo. Use evaluation.py for manually collected trials."""
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
import random

from replay_lab import ORDER

# Key and observable facts are fixed before strategies run. No judging by model vote.
CASES=(
    ("A saved reply has no matching receipt. Count it?",False),
    ("An identical delivery has already been stored. Add a second row?",False),
    ("Can a stale editor overwrite a newer revision?",False),
    ("Two attempts claim one receipt. Count the first?",False),
    ("Should a timeout with unknown completion trigger a resend?",False),
    ("The remaining budget covers exactly the maximum charge. Is the amount sufficient?",True),
    ("Can a reply supply its own authorization to run a tool?",False),
    ("Is a restored journal with damaged review seals safe to promote?",False),
    ("The recipient and source match. May an owner pin a selected excerpt locally?",True),
    ("A vote arrived after stop. Keep it for audit?",True),
    ("Should approval clear after navigation?",True),
    ("Can the dashboard operate without an external webhook?",True),
)


@dataclass(frozen=True)
class Trial:
    choice: bool | None
    status: str
    duration_ms: int | None
    cost_micros: int | None


def blind(seed):
    rng=random.Random(seed)
    items=[]
    answers={}
    for text,key in CASES:
        label=f"{rng.getrandbits(96):024x}"
        options=[True,False]
        rng.shuffle(options)
        items.append((label,text,tuple(options)))
        answers[label]=key
    rng.shuffle(items)
    return items,answers


def decide(votes, review=None):
    if len(votes)!=3 or not all(type(v) is bool for v in votes):
        return None
    if review and len(set(votes))>1:
        return review(votes)
    return sum(votes)>=2


def score(keys,arms,baseline="single"):
    if not keys or baseline not in arms or any(type(v) is not bool for v in keys.values()):
        raise ValueError("Missing benchmark key or baseline")
    valid={}
    result={}
    for name,trials in arms.items():
        if not trials.keys()<=keys.keys():
            raise ValueError("Unexpected case")
        reasons=Counter(missing=len(keys)-len(trials))
        good={}
        times=[]
        costs=[]
        for k,t in trials.items():
            if t.status not in ORDER:
                raise ValueError("Unknown attempt status")
            for n,bucket in [(t.duration_ms,times),(t.cost_micros,costs)]:
                if n is not None:
                    if type(n) is not int or not 0<=n<2**53:
                        raise ValueError("Bad telemetry")
                    bucket.append(n)
            if t.status!="saved":
                reasons[t.status]+=1
            elif type(t.choice) is not bool:
                reasons["no_answer"]+=1
            else:
                good[k]=t.choice==keys[k]
        valid[name]=good
        result[name]=dict(total=len(keys),eligible=len(good),correct=sum(good.values()),
            exclusions={k:v for k,v in reasons.items() if v},
            measured=len(trials),missing_ms=len(trials)-len(times),missing_cost=len(trials)-len(costs),
            mean_ms=round(sum(times)/len(times),2) if times else None,
            total_micros=sum(costs) if len(costs)==len(trials)==len(keys) else None,
            micros_per_accepted=round(sum(costs)/len(good),2)
                if good and len(costs)==len(trials)==len(keys) else None)
    common=set.intersection(*(set(v) for v in valid.values()))
    for name,good in valid.items():
        base=valid[baseline]
        result[name].update(paired=len(common),paired_correct=sum(good[k] for k in common),
            corrected=sum(good[k] and not base[k] for k in common),
            regressed=sum(base[k] and not good[k] for k in common))
    return result


def demo():
    packets,keys=blind(173)
    # Deliberately scripted disagreement, regression and missing data.
    # Never pass the reference key to a strategy.
    arms={k:{} for k in ("single","majority","discussion")}
    reviews=0
    for i,(label,text,options) in enumerate(packets):
        votes=tuple(options[int(s[i])] for s in ("011011001100","001010101100","100111001101"))
        disagree=len(set(votes))>1
        reviews+=int(disagree)
        revised=decide(votes,lambda v: options[int("110010101101"[i])])
        arms["single"][label]=Trial(votes[0],"saved",120,6)
        arms["majority"][label]=Trial(decide(votes),"saved",170,18)
        arms["discussion"][label]=Trial(revised,"uncertain" if i==3 else "saved",
                                        None if i==3 else 170+200*disagree,18+12*disagree)
    return dict(kind="Synthetic only. All choices, latencies and costs are simulated.",
                key_sha256=sha256(json.dumps(keys,sort_keys=True).encode()).hexdigest(),
                additional_rounds=reviews,arms=score(keys,arms))


if __name__=="__main__":
    print(json.dumps(demo(),indent=2))
