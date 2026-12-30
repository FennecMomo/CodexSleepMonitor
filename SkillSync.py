"""Install only known templates. Preserve edited or newer copies."""
import hashlib
import json
import os
from pathlib import Path
import sys
from Monitor import assets, log
from Updates import VERSION, atomic, number

NAME = 'codex-sleep-monitor'
FILES = ('SKILL.md', 'agents/openai.yaml', 'scripts/Monitor.ps1')
LEGACY = ('1ec2d342496a79826d1afd051658c4f2bc005a5d65b36b74645b52d91ecca003',
          '50569017eeb0e80b0ebc767e61f122c09a381720546882e48744900ff29f3103',
          '23327426d806c09e785fae643616ecfbdda08861574c537770542fb75b74f638')


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def sync():
    root = Path(os.environ.get('CODEX_HOME') or Path.home()/'.codex')/'skills'/NAME
    marker = root/'.managed.json'
    if root.is_symlink() or root.is_junction():
        return 'custom'
    previous = json.loads(marker.read_text('utf8')) if marker.exists() else {}
    if number(previous.get('version','0.0.0.0')) > number(VERSION):
        return 'newer'
    content = {name:(assets/'skills'/NAME/name).read_bytes() for name in FILES}
    hashes = {name:checksum(data) for name,data in content.items()}
    changes = []
    for name,legacy in zip(FILES,LEGACY):
        dest = root/name
        if dest.is_symlink() or dest.parent.is_symlink() or dest.parent.is_junction():
            return 'custom'
        if dest.exists():
            old = checksum(dest.read_bytes())
            if old == hashes[name]:
                continue
            if old not in (legacy,previous.get('hashes',{}).get(name)):
                return 'custom'
        changes.append(name)
    for name in changes:
        dest = root/name
        dest.parent.mkdir(parents=True,exist_ok=True)
        import tempfile
        with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as f:
            f.write(content[name])
        os.replace(f.name,dest)
    meta = dict(version=VERSION,hashes=hashes,exe=sys.executable)
    if previous != meta:
        atomic(marker,meta)
    return 'updated' if changes else 'current'


def install():
    try:
        result=sync()
        if result!='current':
            log('Skill '+result)
        return result
    except Exception as exc:
        log('Skill 安装失败 '+type(exc).__name__)
        return 'failed'
