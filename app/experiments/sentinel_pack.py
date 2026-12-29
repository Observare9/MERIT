"""Build an explicitly allowlisted, reproducible Python zip application and sample reports."""
from pathlib import Path
import hashlib
import subprocess
import sys
import zipfile
import json
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sentinel_view import STYLE

HERE=Path(__file__).resolve().parent
FILES={'__main__.py':HERE/'sentinel_field.py',
       'sentinel_capture.py':HERE/'sentinel_capture.py',
       'sentinel_link.py':HERE/'sentinel_link.py',
       'sentinel_watch.py':HERE/'sentinel_watch.py',
       'sentinel_view.py':HERE/'sentinel_view.py',
       'sentinel/__init__.py':HERE.parent/'sentinel/__init__.py',
       'sentinel/telemetry.py':HERE.parent/'sentinel/telemetry.py'}


def build(dest):
    with zipfile.ZipFile(dest,'x') as z:
        for name,path in FILES.items():
            if path.resolve()!=path or path.stat().st_size>200_000:
                raise ValueError('Unexpected source')
            z.writestr(zipfile.ZipInfo(name),path.read_text('utf-8').encode('utf-8'))
    with zipfile.ZipFile(dest) as z:
        if set(z.namelist())!=set(FILES) or z.testzip() is not None:
            raise ValueError('Archive verification failed')
    return hashlib.sha256(dest.read_bytes()).hexdigest()


SCENARIOS={'recovery':'Full recovery','frozen':'Frozen sensor','collector':'Collector down',
           'flapping':'Unstable USB','fast':'Fast reconnect','healthy':'Baseline only'}


def gallery(folder):
    links=[]
    bodies=[]
    css=[]
    for name,title in SCENARIOS.items():
        source=(folder/name/'index.html').read_text('utf-8')
        report=json.loads((folder/name/'report.json').read_bytes())
        if report['source']!='Synthetic exercise' or report['messages_sent'] or report['hardware_verified']:
            raise ValueError('Only example reports belong in the gallery')
        links.append(f'<a href="#{name}">{title}</a>')
        body=source.split('<main>',1)[1].split('</main>',1)[0]
        bodies.append(f'<article id="{name}"><main>{body}</main></article>')
        css.append(f'body:has(#{name}:target) a[href="#{name}"]'+'{background:#acf1c8;color:#102721}')
    layout="""
    nav{display:flex;flex-wrap:wrap;gap:7px;padding:24px 5vw 0;max-width:1100px;margin:auto}
    nav a{color:#d1e6df;font-size:14px;border:1px solid #425852;text-decoration:none;border-radius:20px;padding:7px 13px}
    nav a:hover,nav a:focus{border-color:#acf1c8}
    article{scroll-margin-top:180px}article:not(:first-of-type){display:none}
    article:target{display:block}body:has(article:target) article:not(:target){display:none}
    body:not(:has(article:target)) nav a:first-child{background:#acf1c8;color:#102721}
    @media print{nav{display:none}}
    """
    head="""<!doctype html><html lang="en"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
    <title>Sentinel 01 · Six offline exercises</title>"""
    text=head+'<style>'+STYLE+layout+''.join(css)+'</style><body><nav aria-label="Exercises">'+''.join(links)+'</nav>'+''.join(bodies)+'</body></html>'
    (folder/'Sentinel.html').write_text(text,encoding='utf-8')


def kit(folder):
    folder.mkdir(mode=0o700)
    app=folder/'sentinel.pyz'
    digest=build(app)
    for case in SCENARIOS:
        subprocess.run([sys.executable,'-I','-B','-S',str(app),'--demo',case,
                        '--out',str(folder/case)],check=True,timeout=20)
    gallery(folder)
    (folder/'SHA256.txt').write_text(digest+'  sentinel.pyz\n',encoding='ascii')
    (folder/'README.md').write_text((HERE/'SENTINEL.md').read_text('utf-8'),encoding='utf-8')
    print('Verified',len(FILES),'source files in package',digest)


if __name__=='__main__':
    if len(sys.argv)!=2:
        raise SystemExit('Pass a new output directory')
    kit(Path(sys.argv[1]).resolve())
