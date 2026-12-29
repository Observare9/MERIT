"""Offline Windows checks. Add --archive PATH to rehearse a previously built ZIP."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
SUITES=('assignment_checks','os_lab_checks','recovery_checks','turn_checks','win_lab_checks','win_trace_checks',
        'win_engine_checks','win_matrix_checks','flow_census_checks','onboard_checks','desktop_resume_checks',
        'sentinel_checks','sentinel_field_checks','sentinel_link_checks','p2_checks','dialogue_checks',
        'e1_safety_checks','discussion_chaos','desktop_safety_checks','release_evidence_checks','calendar_replay_checks',
        'supervised_checks')
DESKTOP=('test_protected_text','test_crash_recovery','test_assignment_envelope','test_live_dialogue','test_desktop_assignments')
PY=(sys.executable,'-I','-B')
RUN="""import runpy,sys
from pathlib import Path
sys.path[:0]=[str(Path.cwd()/'experiments'),str(Path.cwd())]
sys.argv=sys.argv[1:]
runpy.run_path(sys.argv[0],run_name='__main__')"""
BUILD="""import subprocess,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
import verify_release
with tempfile.TemporaryDirectory() as folder:
    candidate=Path(folder)/'tested.zip'
    verify_release.build(candidate)
    subprocess.run([sys.executable,'-I','-B','experiments/release_rehearsal.py',
                    '--archive',str(candidate)],check=True,timeout=60)
print('Clean package checked')"""


def snapshot():
    sys.path[:0]=[str(HERE),str(ROOT)]
    import check_index,os_launch
    manifest=check_index.app_manifest(ROOT)
    if len(set(manifest))!=len(manifest):
        raise ValueError('Duplicate manifest entry')
    files={}
    for name in manifest:
        path=ROOT/name
        if path.resolve()!=path or not path.is_relative_to(ROOT):
            raise ValueError('Unexpected source path')
        raw=path.read_bytes()
        check_index.validate(name,'100644',raw,manifest)
        files[name]=hashlib.sha256(raw).digest()
    if os_launch.app.desktop_fingerprint(ROOT)!=os_launch.BUILD:
        raise ValueError('Runtime changed. Check the build before testing.')
    return files


def run(name,argv):
    start=time.monotonic()
    try:
        result=subprocess.run(argv,cwd=ROOT,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT,timeout=360 if name=='release' else 160)
    except subprocess.TimeoutExpired:
        return False,0,time.monotonic()-start,'Timed out'
    output=result.stdout.decode('utf8','replace')
    matches=re.findall(r'Ran (\d+) tests? in ',output)
    tests=sum(map(int,matches))
    passed=result.returncode==0 and 'skipped=' not in output and 'FAILED (' not in output
    if name in SUITES or name in DESKTOP:
        passed=passed and bool(tests) and re.search(r'^OK\s*$',output,re.M) is not None
    if name=='broker':
        passed=passed and '46 mock HTTP exchanges.' in output and output.count(' OK')==12
    if name=='release':
        passed=passed and bool(tests) and 'Clean package checked' in output
    return passed,tests,time.monotonic()-start,output[-1800:] if not passed else ''


def main():
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument('--dev',action='store_true')
    parser.add_argument('--serial',action='store_true')
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--release',action='store_true',help='Build and rehearse a disposable release')
    group.add_argument('--archive',type=Path,help='Compare the supplied ZIP with staging and rehearse rollback')
    opts=parser.parse_args()
    if sys.platform!='win32':
        raise SystemExit('Windows only.')
    import ctypes
    if ctypes.WinDLL('shell32.dll',winmode=0x800).IsUserAnAdmin():
        raise SystemExit('Use a normal session only.')
    start=time.monotonic()
    before=snapshot()
    tasks={}
    tasks['discussion_gate']=(*PY,str(HERE/'discussion_gate_check.py'),'--check')
    if not opts.release:
        candidate=('--archive',str(opts.archive.absolute())) if opts.archive else ()
        tasks['rollback']=(*PY,str(HERE/'release_rehearsal.py'),*candidate)
    node=shutil.which('node')
    if not node:
        raise SystemExit('Node.js required for the UI checks')
    if opts.release:
        tasks['release']=(*PY,'-c',BUILD)
    else:
        for module in DESKTOP:
            tasks[module]=(*PY,'-c',"import unittest,sys;sys.path.insert(0,'.');unittest.main(module=None)",
                           '-q',module)
    if opts.dev:
        import native_windows
        if not native_windows.current():
            raise SystemExit('Use --dev only in an already restricted development process')
        tasks['broker']=(*PY,str(HERE/'win_service.py'),'--dev')
    for suite in SUITES:
        tasks[suite]=(*PY,'-c',RUN,str(HERE/(suite+'.py')))
    if not opts.release:
        for name in ('team','page_action','browse','assignments'):
            tasks[name]=(node,'test_'+name+'.js')
    failures=[]
    seconds=0
    count=0
    with ThreadPoolExecutor(1 if opts.serial else 4) as pool:
        jobs={pool.submit(run,k,v):k for k,v in tasks.items()}
        for future in as_completed(jobs):
            name=jobs[future]
            ok,n,elapsed,diagnostic=future.result()
            seconds+=elapsed
            count+=n
            print('OK' if ok else 'FAILED',name,round(elapsed,2),'seconds',n or '',flush=True)
            if not ok:
                print(diagnostic,flush=True)
                failures.append(name)
    if snapshot()!=before:
        failures.append('source changed')
    print('Elapsed',round(time.monotonic()-start,2),'s. Summed job time',round(seconds,2),
          's. Python test executions',count)
    if failures:
        raise SystemExit('Incomplete: '+', '.join(failures))
    print('Offline batch passed. Check external ETW evidence separately.')


if __name__=='__main__':
    main()
