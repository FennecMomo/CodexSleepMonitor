import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PyInstaller.utils.win32.versioninfo import (VSVersionInfo,FixedFileInfo,StringFileInfo,
    StringTable,StringStruct,VarFileInfo,VarStruct)
from Updates import APP, EXE, number, digest, file_version

ROOT=Path(__file__).resolve().parent
KEY=Path(os.environ['LOCALAPPDATA'])/APP/'publisher/key.dpapi'
PIN=ROOT/'publisher.pub'


class Blob(C.Structure):
    _fields_=[('size',C.c_uint),('data',C.c_void_p)]


def protect(data,encrypt):
    buf=C.create_string_buffer(data)
    src=Blob(len(data),C.addressof(buf))
    dst=Blob()
    api=C.windll.crypt32
    func=api.CryptProtectData if encrypt else api.CryptUnprotectData
    if not func(C.byref(src),None,None,None,None,1,C.byref(dst)):
        raise C.WinError()
    try:
        return C.string_at(dst.data,dst.size)
    finally:
        C.windll.kernel32.LocalFree(C.c_void_p(dst.data))


def publisher():
    if not KEY.exists() and not PIN.exists():
        KEY.parent.mkdir(parents=True,exist_ok=True)
        with KEY.open('xb') as f:
            f.write(protect(Ed25519PrivateKey.generate().private_bytes_raw(),True))
    key=Ed25519PrivateKey.from_private_bytes(protect(KEY.read_bytes(),False))
    public=key.public_key().public_bytes_raw().hex()
    if not PIN.exists():
        PIN.write_text(public+'\n',encoding='ascii')
    if public!=PIN.read_text('ascii').strip():
        raise ValueError('publisher mismatch')
    return key,public


def build(version,folder):
    parts=number(version)
    if any(i>65535 for i in parts) or '.'.join(map(str,parts))!=version:
        raise ValueError('version')
    key,public=publisher()
    build_dir=ROOT/'work/build'
    build_dir.mkdir(parents=True,exist_ok=True)
    info=ROOT/'ReleaseInfo.py'
    info.write_text(f'VERSION={version!r}\nPUBLIC_KEY={public!r}\n',encoding='ascii')
    details=dict(FileDescription='Codex 自动休眠',ProductName=APP,FileVersion=version,
                 ProductVersion=version,InternalName=APP,OriginalFilename=EXE)
    vi=VSVersionInfo(ffi=FixedFileInfo(filevers=parts,prodvers=parts,flags=0),
        kids=[StringFileInfo([StringTable('080404B0',[StringStruct(k,v) for k,v in details.items()])]),
              VarFileInfo([VarStruct('Translation',[2052,1200])])])
    vf=build_dir/'version.txt'
    vf.write_text(str(vi),encoding='utf8')
    from PySide6.QtGui import QImage,QPainter,QPen,QColor
    from PySide6.QtCore import Qt
    img=QImage(128,128,QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    paint=QPainter(img)
    paint.setRenderHint(QPainter.Antialiasing)
    paint.setBrush(QColor('#087a70'))
    paint.setPen(QPen(Qt.white,6))
    paint.drawEllipse(5,5,118,118)
    paint.setPen(QPen(Qt.white,11,Qt.SolidLine,Qt.RoundCap))
    paint.drawLine(64,30,64,64)
    paint.drawLine(64,64,91,78)
    paint.end()
    icon=build_dir/'clock.ico'
    if not img.save(str(icon)): raise ValueError('icon')
    subprocess.run([sys.executable,'-m','PyInstaller','--noconfirm','--windowed','--onefile',
        '--icon',str(icon),'--name',APP,'--distpath',str(folder),'--workpath',str(build_dir),'--specpath',str(build_dir),
        '--version-file',str(vf),'--add-data',str(ROOT/'tools/Control-Codex.ps1')+';tools',
        '--add-data',str(ROOT/'skills/codex-sleep-monitor')+';skills/codex-sleep-monitor',
        '--log-level','WARN','--noupx',str(ROOT/'Launch.py')],check=True,cwd=ROOT)
    exe=folder/EXE
    if file_version(exe)!=version:
        raise ValueError('version mismatch')
    subprocess.run([str(exe),'--self-test'],check=True,timeout=60)
    manifest=json.dumps(dict(appId=APP,version=version,sha256=digest(exe)),sort_keys=True).encode()
    archive=folder/f'{APP}-{version}-win-x64.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_STORED) as z:
        z.write(exe,EXE)
        z.writestr('update.json',manifest)
        z.writestr('update.sig',key.sign(manifest))
    print(archive,archive.stat().st_size,digest(archive))


if __name__=='__main__':
    build(sys.argv[1],ROOT/'work'/sys.argv[1])
