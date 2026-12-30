"""ResourceManager 软件更新中心 v1。只有正式 EXE 会登记。"""
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import uuid
import zipfile

from Monitor import base, log, kernel

APP = 'CodexSleepMonitor'
DISPLAY = 'Codex 自动休眠'
EXE = APP+'.exe'
PROGRAM = Path(sys.executable).resolve()
FROZEN = getattr(sys, 'frozen', False)
if FROZEN:
    from ReleaseInfo import VERSION, PUBLIC_KEY
else:
    VERSION, PUBLIC_KEY = '0.0.0.0', ''

PID_ENV = 'RESOURCEMANAGER_CLIENT_PID'
FLAGS = subprocess.CREATE_NO_WINDOW
INSTANCE = hashlib.sha256((APP+'\n'+str(PROGRAM.parent)).upper().encode()).hexdigest()
STATE = base/'updates'/(INSTANCE+'.json')
_lock = None


def claim():
    global _lock
    kernel.CreateMutexW.restype = C.c_void_p
    h = kernel.CreateMutexW(None, False, 'Local\\CodexSleepInstall_'+INSTANCE)
    if not h:
        raise C.WinError()
    if C.get_last_error()==183:
        kernel.CloseHandle(C.c_void_p(h))
        return False
    _lock = h
    return True


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(uuid.uuid4().hex+'.tmp')
    try:
        with tmp.open('x',encoding='utf8') as f:
            json.dump(data,f,ensure_ascii=False)
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def processes():
    import psutil
    specified=os.environ.get(PID_ENV)
    own=C.c_ulong()
    if not kernel.ProcessIdToSessionId(os.getpid(),C.byref(own)):
        return
    for proc in psutil.process_iter(['name']):
        if (proc.info['name'] or '').lower()!='resourcemanager.exe':
            continue
        if specified is not None and str(proc.pid)!=specified:
            continue
        session=C.c_ulong()
        if kernel.ProcessIdToSessionId(proc.pid,C.byref(session)) and session.value==own.value:
            try:
                if kernel.WaitNamedPipeW(rf'\\.\pipe\FennecMomo.ResourceManager.Software.v1.{proc.pid}',100):
                    yield proc.pid,proc.exe()
            except psutil.Error:
                continue


def request(pid, command, **extra):
    message=dict(protocol=1,appId=APP,exePath=str(PROGRAM),command=command,**extra)
    name=rf'\\.\pipe\FennecMomo.ResourceManager.Software.v1.{pid}'
    with open(name,'r+b',buffering=0) as pipe:
        import msvcrt
        actual=C.c_ulong()
        if not kernel.GetNamedPipeServerProcessId(C.c_void_p(msvcrt.get_osfhandle(pipe.fileno())),C.byref(actual)) or actual.value!=pid:
            raise OSError('pipe identity')
        pipe.write(json.dumps(message).encode()+b'\n')
        data=b''
        while b'\n' not in data and len(data)<32768:
            chunk=pipe.read(4096)
            if not chunk:
                raise OSError('incomplete response')
            data+=chunk
        return json.loads(data)


def discover(client):
    # 初次发布前不知道资源 ID。仅查询当前客户端在线可见的精确同名条目。
    proc=subprocess.Popen([client,'--mcp'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,creationflags=FLAGS,encoding='utf-8')
    timer=threading.Timer(35,proc.kill)
    timer.daemon=True
    timer.start()
    def rpc(method,params):
        msg=dict(jsonrpc='2.0',method=method,params=params)
        if method!='notifications/initialized':
            msg['id']=uuid.uuid4().hex
        print(json.dumps(msg),file=proc.stdin,flush=True)
        if 'id' in msg:
            for line in proc.stdout:
                reply=json.loads(line)
                if reply.get('id')==msg['id']:
                    return reply['result']
            raise OSError('MCP offline')
    def call(tool,**args):
        result=rpc('tools/call',dict(name='resource_manager_'+tool,arguments=args))
        if result.get('isError'):
            raise OSError(tool)
        return json.loads(result['content'][0]['text'])
    try:
        rpc('initialize',dict(protocolVersion='2025-06-18',capabilities={},clientInfo=dict(name=APP,version=VERSION)))
        rpc('notifications/initialized',{})
        call('status')
        found=set()
        for server in call('list_servers')['servers']:
            if server['status']!='在线' or not server.get('supportsLibrary'):
                continue
            offset=0
            while True:
                page=call('library_search',serverId=server['id'],query=DISPLAY,offset=offset)
                for item in page['items']:
                    if item['name']==DISPLAY and any(re.fullmatch(APP+r'-(?:\d+\.){3}\d+-win-x64\.zip',v['fileName']) for v in item['versions']):
                        found.add((server['serverIdentity'],item['id']))
                offset+=len(page['items'])
                if offset>=page['total'] or not page['items']:
                    break
        return next(iter(found)) if len(found)==1 else None
    finally:
        timer.cancel()
        proc.stdin.close()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        proc.stdout.close()


def enroll():
    if not FROZEN or PROGRAM.name!=EXE:
        return False
    for pid,client in processes():
        reply=request(pid,'status')
        if reply.get('success'):
            info=reply['data']
            source=info['serverIdentity'],info['itemId']
        elif reply.get('error')=='not_registered' and PID_ENV not in os.environ:
            source=discover(client)
            if not source:
                continue
        else:
            continue
        result=request(pid,'register',resourceName=DISPLAY,displayName=DISPLAY,
                       serverIdentity=source[0],itemId=source[1])
        if result.get('success') and result['data'].get('managed'):
            data=result['data']
            atomic(STATE,{k:data[k] for k in ('instanceId','exePath','serverIdentity','itemId','installedVersion')})
            log('资源管理器已托管更新 '+data['installedVersion'])
            return True
    return False


def background():
    # RM 晚于本软件启动时重试登记。版本检查和安装策略始终由 RM 负责。
    while True:
        try:
            if enroll():
                return
        except Exception as exc:
            log('更新登记暂不可用 '+type(exc).__name__)
        time.sleep(300)


def number(version):
    if not re.fullmatch(r'(?:\d+\.){3}\d+',version):
        raise ValueError('version')
    return tuple(map(int,version.split('.')))


def digest(file):
    with file.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def file_version(path):
    api=C.windll.version
    size=api.GetFileVersionInfoSizeW(str(path),None)
    buf=C.create_string_buffer(size)
    ptr=C.POINTER(C.c_uint32)()
    length=C.c_uint()
    if not (size and api.GetFileVersionInfoW(str(path),0,size,buf)
            and api.VerQueryValueW(buf,'\\',C.byref(ptr),C.byref(length)) and length.value>=16):
        raise ValueError('FileVersion')
    return '.'.join(map(str,[ptr[2]>>16,ptr[2]&65535,ptr[3]>>16,ptr[3]&65535]))


def stage(package, target, output):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    with zipfile.ZipFile(package) as z:
        if sorted(z.namelist())!=sorted([EXE,'update.json','update.sig']):
            raise ValueError('package entries')
        if z.getinfo('update.json').file_size>4096 or z.getinfo('update.sig').file_size!=64 or z.getinfo(EXE).file_size>400_000_000:
            raise ValueError('length')
        manifest=z.read('update.json')
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(PUBLIC_KEY)).verify(z.read('update.sig'),manifest)
        meta=json.loads(manifest)
        if meta['appId']!=APP or meta['version']!=target or number(target)<=number(VERSION):
            raise ValueError('target version')
        with z.open(EXE) as src, output.open('xb') as dest:
            import shutil
            shutil.copyfileobj(src,dest)
    if digest(output)!=meta['sha256'] or file_version(output)!=target:
        raise ValueError('payload')
    return meta['sha256']


def install(path):
    if not path.is_absolute() or path.resolve()!=path or path.name!='request.json' or path.stat().st_size>32768:
        return 2
    msg=json.loads(path.read_text('utf-8-sig'))
    folder=path.parent.parent
    result=path.with_name('result.json')
    uid=msg['updateId']
    if not (msg['protocol']==1 and msg['action']=='install' and msg['appId']==APP
            and PROGRAM.name==EXE and Path(msg['exePath'])==PROGRAM and Path(msg['installRoot'])==PROGRAM.parent
            and msg['instanceId']==INSTANCE==folder.parent.name and folder.parent.parent.name=='software-updates'
            and re.fullmatch('[0-9a-f]{32}',uid) and folder.name==uid and re.fullmatch('[0-9a-f]{32}',path.parent.name)
            and Path(msg['resultPath'])==result and not result.exists()):
        return 2
    def finish(state,why,version=VERSION):
        atomic(result,dict(protocol=1,updateId=uid,state=state,message=why,installedVersion=version))
    if not claim():
        finish('busy','主程序仍在运行，等待退出')
        return 1
    target=msg['targetVersion']
    temp=PROGRAM.with_name(uuid.uuid4().hex+'.exe')
    backup=PROGRAM.with_name('.'+APP+'-'+uid+'.old')
    moved=False
    try:
        number(target)
        package=folder/f'{APP}-{target}-win-x64.zip'
        if Path(msg['packagePath'])!=package or package.resolve()!=package or file_version(PROGRAM)!=VERSION:
            raise ValueError('request')
        expected=stage(package,target,temp)
        PROGRAM.rename(backup)
        moved=True
        temp.rename(PROGRAM)
        # Windows 在旧进程中可能按已加载的同名映像返回旧版本。
        # 临时文件已验证版本，替换后复核完整哈希并由新进程执行版本及加载自检。
        if digest(PROGRAM)!=expected:
            raise ValueError('verify')
        env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT='1')
        subprocess.run([str(PROGRAM),'--self-test'],env=env,creationflags=FLAGS,timeout=45,check=True)
        atomic(STATE.with_suffix('.cleanup'),dict(file=backup.name,sha256=digest(backup)))
        finish('installed','安装完成',target)
    except Exception as exc:
        state='failed'
        if moved:
            os.replace(backup,PROGRAM)
            state='rolledBack'
        finish(state,'更新未安装 '+type(exc).__name__)
        return 1
    finally:
        temp.unlink(missing_ok=True)
    if msg.get('restartAfterInstall') is True:
        env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT='1')
        env.pop(PID_ENV,None)
        kernel.CloseHandle(C.c_void_p(_lock))
        subprocess.Popen([str(PROGRAM)],env=env,creationflags=FLAGS)
    return 0


def cleanup():
    marker=STATE.with_suffix('.cleanup')
    if marker.exists():
        info=json.loads(marker.read_text())
        old=PROGRAM.with_name(info['file'])
        if re.fullmatch(r'\.'+APP+r'-[0-9a-f]{32}\.old',old.name) and old.is_file() and old.resolve()==old and digest(old)==info['sha256']:
            old.unlink()
        marker.unlink()


def entry():
    cmd=sys.argv[1] if len(sys.argv)>1 else ''
    if cmd=='--rm-update':
        return install(Path(sys.argv[2]))
    if cmd=='--rm-enroll':
        return 0 if enroll() else 1
    if cmd=='--rm-status':
        for pid,_ in processes():
            status=request(pid,'status')
            log('软件更新状态 '+json.dumps(status,ensure_ascii=False))
            return 0 if status.get('success') else 1
        return 1
    if cmd=='--self-test':
        from PySide6.QtWidgets import QApplication
        from App import Window
        import Guard
        app=QApplication([])
        window=Window()
        if not Guard.worker.is_file() or file_version(PROGRAM)!=VERSION or window.running:
            return 1
        window.close()
        return 0
    return None
