"""对生成的旧 EXE 与新版 ZIP 进行隔离交接，不连接资源管理器。"""
from pathlib import Path
import os, json, uuid, hashlib, tempfile, shutil, subprocess, zipfile, ctypes as C, sys
import Updates as u

def test(old, archive):
    with tempfile.TemporaryDirectory(dir='work') as root:
        root=Path(root).resolve()
        os.environ['LOCALAPPDATA']=str(root/'profile')
        os.environ['PATH']=os.environ['SystemRoot']+'/System32'
        exe=root/u.EXE
        shutil.copy2(old,exe)
        version=archive.name.split('-')[1]
        original=u.digest(exe)
        instance=hashlib.sha256((u.APP+'\n'+str(root)).upper().encode()).hexdigest()
        uid=uuid.uuid4().hex
        folder=root/'software-updates'/instance/uid
        folder.mkdir(parents=True)
        pack=folder/archive.name
        def handoff(expected):
            call=folder/uuid.uuid4().hex
            call.mkdir()
            req=call/'request.json'
            res=call/'result.json'
            req.write_text(json.dumps(dict(protocol=1,action='install',appId=u.APP,instanceId=instance,updateId=uid,
                exePath=str(exe),installRoot=str(root),packagePath=str(pack),targetVersion=version,
                restartAfterInstall=False,resultPath=str(res))))
            run=subprocess.run([str(exe),'--rm-update',str(req)],cwd=folder,timeout=40)
            if not res.exists():
                print(list(root.iterdir()))
                if (root/'profile'/u.APP/'监控日志.txt').exists():print((root/'profile'/u.APP/'监控日志.txt').read_text('utf8'))
            result=json.loads(res.read_text('utf8'))
            print(run.returncode,result)
            assert result['state']==expected
            if expected!='installed':assert u.digest(exe)==original
        with zipfile.ZipFile(archive) as src,zipfile.ZipFile(pack,'w') as out:
            for file in src.namelist():
                out.writestr(file,src.read(file) if file!='update.sig' else bytes(64))
        handoff('failed')
        shutil.copy2(archive,pack)
        u.kernel.CreateMutexW.restype=C.c_void_p
        mutex=u.kernel.CreateMutexW(None,False,'Local\\CodexSleepInstall_'+instance)
        try:handoff('busy')
        finally:u.kernel.CloseHandle(C.c_void_p(mutex))
        handoff('installed')
        assert u.file_version(exe)==version and u.digest(exe)==u.digest(archive.parent/u.EXE)
        subprocess.run([str(exe),'--self-test'],timeout=60,check=True)
        print('PASS')
if __name__=='__main__':
    test(*(Path(x).resolve() for x in sys.argv[1:]))
