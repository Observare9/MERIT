"""Rehearse a journal upgrade on a temporary copy, without emitting row data."""
import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
import re
from pathlib import Path
import tempfile

import merit
import operations
import workspace_app


def inventory(path):
    with closing(merit.connect(path)) as db:
        result={}
        for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
            safe='"'+name.replace('"','""')+'"'
            result[name]=Counter(sha256(repr(tuple(r)).encode()).digest()
                                 for r in db.execute("SELECT * FROM "+safe))
        return result


def content_digest(path):
    # Order independent. Repeated rows retain their multiplicity.
    content=inventory(path)
    rows=[(name,[(key.hex(),count) for key,count in sorted(counts.items())])
          for name,counts in sorted(content.items())]
    return sha256(json.dumps(rows,separators=(",",":")).encode()).hexdigest()


def verify_match(path,expected):
    if type(expected) is not str or not re.fullmatch("[a-f0-9]{64}",expected) or content_digest(path)!=expected:
        raise ValueError("Journal contents differ from the expected snapshot.")
    return operations.check_copy(path)


def rehearse(source,expected=None):
    with tempfile.TemporaryDirectory(prefix=".upgrade-",dir=source.parent) as td:
        work=Path(td)/"copy.db"
        operations.copy_db(source,work)
        if expected is not None:
            verify_match(work,expected)
        original_digest=content_digest(work)
        before=inventory(work)
        workspace_app.setup(work)
        after=inventory(work)
        if any(after.get(name)!=rows for name,rows in before.items()):
            raise ValueError("Original table contents changed. Review migration privately.")
        workspace_app.setup(work)
        if inventory(work)!=after:
            raise ValueError("Upgrade was not repeatable.")
        if operations.check_copy(work)!=operations.drill(work):
            raise ValueError("Restore report changed.")
        return dict(tables=len(before),rows=sum(r.total() for r in before.values()),
                    new_tables=len(after)-len(before),snapshot_digest=original_digest)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("journal",type=Path,help="Existing trusted MERIT database")
    p.add_argument("--expect",help="Previously recorded content digest for this exact snapshot")
    args=p.parse_args()
    print(rehearse(args.journal,args.expect))
