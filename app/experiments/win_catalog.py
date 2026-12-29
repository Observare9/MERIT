"""Repeat synthetic client diagnostics for explicit Codex model IDs in disposable processes."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import agy_probe
import consult
import protected_text


def check(model):
    if model not in consult._OPENAI:
        raise ValueError('Unknown model')
    # This override exists only in a lab process. Never touch the desktop's check state.
    with patch.object(protected_text,'CHECK_MODELS',{'codex':model}):
        rows=agy_probe.audit(development=True)['audit']
    if [r['case'] for r in rows]!=['allowed','queued-stop','stream-stop','fresh','long']:
        raise ValueError('Missing case')
    if any(r['route']!=model or r['client']!='codex' or
           r['accepted']!=(r['case'] in ('allowed','fresh','long')) for r in rows):
        raise ValueError('Wrong model or disposition')
    return model,{k:sum(row[k] for row in rows) for k in
                  ('requests','secondary','copied','unexpected','retries','play','other','errors')}


if __name__=='__main__':
    if sys.platform!='win32' or sys.argv[1:2]!=['--dev'] or not sys.argv[2:]:
        raise SystemExit('Use --dev MODEL [MODEL ...] inside a restricted Windows development session.')
    import native_windows
    models=list(dict.fromkeys(sys.argv[2:]))
    if not native_windows.current() or not set(models)<=consult._OPENAI.keys():
        raise SystemExit('Requires a restricted session and reviewed model IDs.')
    flagged=[]
    with ProcessPoolExecutor(max_workers=2) as pool:
        for model,counts in pool.map(check,models):
            print(model,counts,flush=True)
            if counts['requests']!=5 or any(v for k,v in counts.items() if k!='requests'):
                flagged.append(model)
    if flagged:
        raise SystemExit('Review extra activity for '+', '.join(flagged))
    print('Synthetic cases',5*len(models),'Inherited restriction only. No packet or live access claim.')
