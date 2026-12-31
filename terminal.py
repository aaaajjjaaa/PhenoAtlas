"""Interactive SSH and live PowerShell task output for Windows."""
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile
import time
import json
import shutil
import ctypes

# Only constant PowerShell code is executed. Configuration and the script arguments
# are loaded as data, so user input is never interpreted as PowerShell code.
PRELUDE = r"""
$utf = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = $utf
$OutputEncoding = $utf
$Host.UI.RawUI.WindowTitle = 'PhenoX | PhenoAtlas'
$spec = [IO.File]::ReadAllText($specPath,$utf) | ConvertFrom-Json
$serverArgs = @($spec.ssh)
[IO.File]::WriteAllText($spec.pidFile,[string]$PID,$utf)
"""
TASK = r"""
$journal = [IO.StreamWriter]::new($spec.log,$false,$utf)
$journal.AutoFlush = $true
function Write-AtlasLine([string]$line) {
    $journal.WriteLine($line)
    [Console]::WriteLine($line)
}
$code = 1
try {
    Write-AtlasLine ('PowerShell | ' + $spec.title)
    Write-AtlasLine ('SSH  ' + $serverArgs[-1])
    foreach ($entry in $spec.steps) {
        Write-AtlasLine ('PS > ' + $entry)
        & ssh.exe @serverArgs -tt $entry 2>&1 | ForEach-Object {
            $line = [string]$_
            Write-AtlasLine $line
            if ($line.Contains('[失败]') -or $line.Contains('Traceback (most recent call last)')) { $failed = $true }
        }
        $code = $LASTEXITCODE
        if ($code -ne 0 -or $failed) { break }
    }
    Write-AtlasLine ('PhenoX | exit ' + $code)
}
catch {
    $code = 1
    Write-AtlasLine ([string]$_)
}
finally {
    $journal.Dispose()
    [IO.File]::WriteAllText($spec.done,[string]$code,$utf)
}
if ($spec.keep) {
    if ($code -eq 0 -and -not $failed) {
        Write-Host '=== 服务器脚本执行完成，已通知 PhenoAtlas 读取结果 ===' -ForegroundColor Cyan
    } else {
        Write-Host '=== 服务器脚本执行异常，请检查上方输出 ===' -ForegroundColor Yellow
    }
    Write-Host '正在进入服务器交互终端，输入 exit 可退出。' -ForegroundColor Cyan
    & ssh.exe @serverArgs -tt 'exec bash -l'
}
"""
LOGIN = r"""
Write-Host ('PhenoX | SSH ' + $serverArgs[-1]) -ForegroundColor Cyan
$login = $spec.login
[IO.File]::WriteAllText($spec.done,'ready',$utf)
& ssh.exe @serverArgs -tt $login
"""

def launch(folder, spec, body, keep=True, env=None, use_wt=True):
    path=folder/'args.json'
    spec.update(log=str(folder/'console.log'),done=str(folder/'exit'),pidFile=str(folder/'pid'),
                keep=keep and '--test-server' not in sys.argv)
    path.write_text(json.dumps(spec,ensure_ascii=False),'utf8')
    prefix="$specPath = '"+str(path).replace("'","''")+"'\n"
    shell=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    command=[str(shell),'-NoLogo','-NoProfile']
    if spec['keep']:
        command.append('-NoExit')
    command.extend(['-Command',prefix+PRELUDE+body])
    wt=shutil.which('wt.exe')
    if wt and use_wt:
        try:
            subprocess.Popen([wt,'-w','PhenoAtlas-'+str(os.getpid()),'new-tab','--title',
                              'PhenoX · '+spec.get('title','SSH'),*command],close_fds=True,cwd=str(Path.home()),env=env)
            for _ in range(100):
                if (folder/'pid').exists(): return None
                time.sleep(.08)
        except OSError:
            pass
    return subprocess.Popen(command,creationflags=subprocess.CREATE_NEW_CONSOLE,close_fds=True,cwd=str(Path.home()),env=env)

def exited(folder,proc):
    if proc is not None: return proc.poll() is not None
    value=(folder/'pid').read_text('utf8')
    if not value: return False
    kernel=ctypes.windll.kernel32
    kernel.OpenProcess.restype=ctypes.c_void_p
    handle=kernel.OpenProcess(0x100000,False,int(value))
    if not handle: return True
    try: return kernel.WaitForSingleObject(ctypes.c_void_p(handle),0)==0
    finally: kernel.CloseHandle(ctypes.c_void_p(handle))

def login(ssh,root,env=None,use_wt=True):
    with tempfile.TemporaryDirectory(prefix='atlas_shell_') as tmp:
        folder=Path(tmp)
        p=launch(folder,dict(ssh=ssh[1:],login=f'cd {root} && exec bash -l'),LOGIN,env=env,use_wt=use_wt)
        for _ in range(140):
            if (folder/'exit').exists(): return '已启动 PowerShell 服务器终端'
            if exited(folder,p): break
            time.sleep(.1)
        raise RuntimeError('无法启动交互终端，请检查 Windows PowerShell 和 OpenSSH。')

def run(ssh,steps,title,log,env=None,use_wt=True):
    with tempfile.TemporaryDirectory(prefix='atlas_console_') as tmp:
        folder=Path(tmp)
        p=launch(folder,dict(ssh=ssh[1:],steps=steps,title=title),TASK,env=env,use_wt=use_wt)
        start=time.monotonic()
        output,done=folder/'console.log',folder/'exit'
        pos=0
        errors=[]
        while True:
            complete=done.exists() and done.stat().st_size>0
            if output.exists():
                with output.open('rb') as stream:
                    stream.seek(pos)
                    for data in stream:
                        if not complete and not data.endswith(b'\n'): break
                        pos+=len(data)
                        line=re.sub(r'\x1b\[[0-9;?]*[A-Za-z]','',data.decode('utf8','replace')).rstrip()
                        log(line)
                        if '[失败]' in line or 'Traceback (most recent call last)' in line:
                            errors.append(line)
            if complete:
                code=done.read_text('utf8').strip()
                if code!='0': raise RuntimeError(f'服务器脚本返回 {code}，请查看 PowerShell 详细输出。')
                if errors: raise RuntimeError('服务器模型执行异常，不能把失败当作零分。'+errors[0][:320])
                return
            if exited(folder,p) and not done.exists():
                raise RuntimeError('PowerShell 在任务结束前关闭，请查看服务器任务状态。')
            if time.monotonic()-start>14400:
                raise RuntimeError('等待脚本超时，请在服务器终端核对任务。')
            time.sleep(.15)

