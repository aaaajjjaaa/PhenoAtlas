"""Package a clean Windows onedir build with offline guides and license notices."""
from pathlib import Path
from importlib.metadata import distribution
import hashlib,sys,zipfile
root=Path(__file__).resolve().parent
build=root/'dist/PhenoAtlas'
out=root/'release'
out.mkdir(exist_ok=True)
target=out/'PhenoAtlas-v1.0.0-Windows-x64.zip'
assert (build/'PhenoAtlas.exe').is_file() and (build/'_internal').is_dir()
guides=['README.md','THIRD_PARTY.md','docs/SSH.md','docs/USAGE.md','docs/SERVER.md','docs/BUILD.md','server/evalwatch/evalwatch.py','server/evalwatch/phenox_job.py']
with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED,compresslevel=7) as z:
    for f in sorted(build.rglob('*')):
        if not f.is_file():continue
        rel=f.relative_to(build)
        if f.is_symlink() or f.name.lower() in {'.env','.auth_secret','config.json','server.json','session.json','graph-connection.json','known_hosts','pheno_api.txt'} or f.suffix.lower() in {'.db','.log','.dpapi','.key','.pem','.pub','.jsonl','.csv'}:
            raise ValueError(f'Unexpected file in build: {rel}')
        if f.suffix=='.json' and rel.as_posix() not in {'_internal/samples/simple_cases.json','_internal/samples/graph-connection.example.json','_internal/samples/test_data/demo.json'}:
            raise ValueError(rel)
        z.write(f,'PhenoAtlas/'+rel.as_posix())
    for file in guides:z.write(root/file,'PhenoAtlas/'+file)
    z.writestr('PhenoAtlas/先读我.txt',('\ufeffPhenoAtlas v1.0.0 · Windows x64\r\n请先全部解压，保留 _internal，再运行 PhenoAtlas.exe。\r\n第一次使用请注册本机账号。可跳过 DeepSeek，先选择本地词典试用。\r\n服务器没有预设账号。按 docs/SSH.md 先核对指纹，再在设置中填入个人参数。\r\nREADME.md 和 docs 中的说明文件可用记事本打开。\r\n完整教程 https://github.com/aaaajjjaaa/PhenoAtlas\r\n').encode())
    for line in (root/'requirements.txt').read_text('utf-8-sig').splitlines():
        if not line.strip():continue
        dist=distribution(line.split('==')[0])
        for item in dist.files or []:
            if '.dist-info/' in str(item) and any(k in item.name.upper() for k in ['LICENSE','COPYING','NOTICE']):
                z.write(dist.locate_file(item),'PhenoAtlas/licenses/'+str(item).split('.dist-info/')[0]+'/'+str(item).split('.dist-info/')[1])
    for l in ['LICENSE.txt','LICENSE']:
        src=Path(sys.base_prefix)/l
        if src.exists():z.write(src,'PhenoAtlas/licenses/Python.txt');break
with zipfile.ZipFile(target) as z:assert z.testzip() is None
digest=hashlib.sha256(target.read_bytes()).hexdigest()
(out/'SHA256SUMS.txt').write_text(digest+'  '+target.name+'\n',encoding='ascii')
print(target.name, target.stat().st_size, digest)
