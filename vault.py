"""Use Windows Data Protection API (CurrentUser) for the local model key."""
import os
from pathlib import Path
import ctypes as ct
from ctypes import wintypes as wt

class Blob(ct.Structure):
    _fields_=[('size',wt.DWORD),('pointer',ct.c_void_p)]

def transform(raw,decrypt=False):
    buffer=ct.create_string_buffer(raw)
    source=Blob(len(raw),ct.addressof(buffer))
    dest=Blob()
    lib=ct.WinDLL('crypt32.dll',use_last_error=True)
    fn=lib.CryptUnprotectData if decrypt else lib.CryptProtectData
    if not fn(ct.byref(source),None,None,None,None,1,ct.byref(dest)):
        raise ct.WinError(ct.get_last_error())
    try:
        return ct.string_at(dest.pointer,dest.size)
    finally:
        ct.windll.kernel32.LocalFree(ct.c_void_p(dest.pointer))

def save(directory,key):
    if not key.startswith('sk-') or not key.isascii() or any(c.isspace() for c in key):
        raise ValueError('请检查 DeepSeek 密钥格式')
    path=Path(directory)/'deepseek.dpapi'
    path.parent.mkdir(parents=True,exist_ok=True)
    data=transform(key.encode('ascii'))
    if transform(data,True)!=key.encode('ascii'): raise ValueError('密钥加密校验失败')
    tmp=path.with_suffix('.tmp')
    tmp.write_bytes(data)
    tmp.replace(path)

def load(directory):
    try:
        return transform((Path(directory)/'deepseek.dpapi').read_bytes(),True).decode('ascii')
    except (OSError,ValueError):
        return ''

if __name__=='__main__':
    from getpass import getpass
    directory=Path(os.environ['APPDATA'])/'PhenoAtlas'
    save(directory,getpass('DeepSeek API key: ').strip())
    print('DPAPI storage verified:',bool(load(directory)))

