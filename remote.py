"""OpenSSH bridge to the original deployed scripts. Never bundle credentials."""
from pathlib import Path
import json, os, re, secrets, subprocess
import terminal

MODELS=('qwen','r1')
DEFAULTS=dict(host='',port=22,user='',remote_dir='~/phenoatlas',python='python3',
              model_python='python3',key='',threshold=0.95,workers=4,auth='auto',
              qwen_path='',r1_path='',gsc_dev='',gsc_test='')
KEY_REL=Path('ssh')/'atlas_ed25519'

def settings(home):
    config=DEFAULTS.copy()
    path=Path('server.json')
    if path.exists():
        data=json.loads(path.read_text('utf-8-sig'))
        config.update({k:data[k] for k in DEFAULTS if k in data})
    return config

def validate(c,allow_empty=False):
    c={**DEFAULTS,**c}
    if not allow_empty and not (c['host'] and c['user']):
        raise ValueError('请先在设置中填写服务器地址和 SSH 用户，并保存设置')
    for field in ('qwen_path','r1_path','gsc_dev','gsc_test'):
        if c[field] and not re.fullmatch(r'(?:~/|/)[\w./-]+',c[field]):
            raise ValueError(f'{field} 必须是服务器上的绝对路径或 ~/ 路径，不能包含空格')
    for field,pattern in [('host',r'[a-zA-Z0-9][\w.-]*'),('user',r'[\w][\w.-]*'),
                          ('remote_dir',r'(?:~/|/)[\w./-]+'),('python',r'(?:~/)?[\w/][\w./-]*'),('model_python',r'(?:~/)?[\w/][\w./-]*')]:
        if allow_empty and field in ('user','host') and not c[field]: continue
        if not re.fullmatch(pattern,c[field]): raise ValueError(f'{field} 格式不正确')
    if not (0<=float(c['threshold'])<=1 and 1<=int(c['workers'])<=64 and 1<=int(c['port'])<=65535):
        raise ValueError('请检查阈值、并行数和端口')
    if c.get('auth','auto') not in ('auto','password'):
        raise ValueError('请选择服务器认证方式')
    if not isinstance(c.get('key',''),str):
        raise ValueError('私钥路径格式不正确')
    if c['key'] and not allow_empty and (not Path(c['key']).is_absolute() or not Path(c['key']).is_file() or c['key'].lower().endswith('.pub')):
        raise ValueError('请选择本机现有私钥文件的绝对路径，自动生成请留空')
    return {k:c[k] for k in DEFAULTS}

def key_path(c):
    """Private key used for authentication: configured path, else the app-created local key."""
    configured=str(c.get('key') or '').strip()
    if configured: return Path(configured)
    return Path.cwd()/KEY_REL

def key_target(c):
    """Where a newly provisioned key is written: configured path, else the app-created local key."""
    configured=str(c.get('key') or '').strip()
    return Path(configured) if configured else Path.cwd()/KEY_REL

def has_key(c):
    return key_path(c).is_file()

def askpass_file():
    folder=Path.cwd()/'ssh'
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/'askpass.cmd'
    body='@echo off\r\npowershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -Command "Write-Output $env:ATLAS_SSH_PASSWORD"\r\n'
    if not path.exists() or path.read_text('ascii',errors='ignore')!=body:
        path.write_text(body,'ascii')
    return path

def password_env(password):
    return dict(SSH_ASKPASS=str(askpass_file()),SSH_ASKPASS_REQUIRE='force',ATLAS_SSH_PASSWORD=password,DISPLAY='')

def ssh(c,password=None):
    validate(c)
    common=['ssh','-p',str(int(c['port'])),'-o','StrictHostKeyChecking=yes',
            '-o','ConnectTimeout=10','-o','ServerAliveInterval=30']
    if password is not None:
        args=common+['-o','BatchMode=no','-o','PubkeyAuthentication=no',
                     '-o','PreferredAuthentications=password,keyboard-interactive',
                     '-o','NumberOfPasswordPrompts=1']
    else:
        key=key_path(c)
        if not key.is_file(): raise ValueError('未找到 SSH 私钥，请输入服务器密码以配置本机私钥')
        args=common+['-o','BatchMode=yes','-o','IdentitiesOnly=yes','-i',str(key)]
    return args+[c['user']+'@'+c['host']]

def execute(c,cmd,content=None,password=None):
    try:
        env=os.environ.copy()
        if password is not None: env.update(password_env(password))
        r=subprocess.run(ssh(c,password)+[cmd],input=(content or '').encode(),capture_output=True,timeout=150,
            creationflags=subprocess.CREATE_NO_WINDOW,env=env)
        if r.returncode:
            err=r.stderr.decode('utf8','replace')
            low=err.lower()
            if 'host key verification failed' in low or 'host identification has changed' in low:
                raise ValueError('主机指纹尚未确认或已变化。请按服务器教程先在 PowerShell 核对，指纹变化请联系管理员。')
            if 'permission denied' in low or 'authentication failed' in low or 'read_passphrase' in low:
                if password is not None: raise ValueError('服务器密码验证失败，请重新输入')
                raise ValueError('SSH 私钥认证失败，请在设置中改用“每次输入密码”或重新配置本机私钥')
            if any(x in low for x in ('could not resolve hostname','connection timed out','connection refused','network is unreachable','no route to host','operation timed out')):
                raise ValueError('无法连接服务器，请确认已连接校园网或 VPN 后重试')
            raise ValueError(err[-1000:] or 'SSH 连接失败')
        return r.stdout.decode('utf8')
    except FileNotFoundError:
        raise ValueError('请先启用 Windows OpenSSH 客户端')

def _run(cmd):
    return subprocess.run(cmd,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)

def _protect(path):
    user=os.environ.get('USERNAME','').strip()
    if not user or _run(['icacls',str(path),'/inheritance:r','/grant:r',user+':R']).returncode:
        raise ValueError('无法限制本机私钥读取权限')

def _generate_key(path):
    path.parent.mkdir(parents=True,exist_ok=True)
    r=_run(['ssh-keygen','-q','-t','ed25519','-N','','-C','PhenoAtlas','-f',str(path)])
    if r.returncode:
        raise ValueError('无法生成 SSH 私钥：'+r.stderr.decode('utf8','replace')[-400:])
    _protect(path)

def _public_key(key):
    pub=key.with_name(key.name+'.pub')
    if not pub.is_file():
        r=_run(['ssh-keygen','-y','-f',str(key)])
        if r.returncode:
            raise ValueError('无法读取本机 SSH 公钥：'+r.stderr.decode('utf8','replace')[-400:])
        pub.write_text(r.stdout.decode('utf8'),'utf8')
    value=pub.read_text('utf8').strip().splitlines()[0]
    if not re.fullmatch(r'[a-zA-Z0-9@._+-]+ [a-zA-Z0-9+/]+=*', ' '.join(value.split()[:2])): raise ValueError('本机 SSH 公钥格式异常')
    return ' '.join(value.split()[:2])

def _install_pubkey(pub,password):
    cmd=("umask 077; mkdir -p ~/.ssh; chmod 700 ~/.ssh; touch ~/.ssh/authorized_keys; "
         "chmod 600 ~/.ssh/authorized_keys; "
         f"grep -qxF '{pub}' ~/.ssh/authorized_keys || printf '%s\\n' '{pub}' >> ~/.ssh/authorized_keys")
    return cmd

def _remove_pubkey(c,pub,password):
    cmd=("umask 077; if [ -f ~/.ssh/authorized_keys ]; then "
         f"grep -vxF '{pub}' ~/.ssh/authorized_keys > ~/.ssh/authorized_keys.atlas.tmp || true; "
         "chmod 600 ~/.ssh/authorized_keys.atlas.tmp 2>/dev/null; "
         "mv -f ~/.ssh/authorized_keys.atlas.tmp ~/.ssh/authorized_keys; fi")
    try: execute(c,cmd,password=password)
    except Exception: pass

def prepare(c,password=None,force=False,log=None):
    """Return (mode, changed). mode is 'key' or 'password'. Never stores the password."""
    validate(c)
    changed=False
    if c.get('auth')=='password':
        if not password: raise ValueError('需要服务器密码')
        execute(c,'true',password=password)
        return 'password',changed
    existing=key_path(c)
    if existing.is_file() and not force:
        return 'key',changed
    if not password: raise ValueError('需要服务器密码以配置本机 SSH 私钥')
    execute(c,'true',password=password)
    target=existing if existing.is_file() else key_target(c)
    generated=not target.is_file()
    pub=None
    installed=False
    if generated and target.with_name(target.name+'.pub').exists():
        raise ValueError('本机公钥已存在但缺少私钥，请备份并检查 ssh 文件夹')
    try:
        if generated:
            if log: log('生成并安装本机 SSH 私钥')
            _generate_key(target)
        pub=_public_key(target)
        execute(c,_install_pubkey(pub,password),password=password)
        installed=True
        old_key=c.get('key','')
        c['key']=old_key
        try:
            execute(c,'true')
        except Exception:
            c['key']=old_key
            raise
        c['auth']='auto'
        if log: log('本机 SSH 私钥已配置，后续连接无需输入密码')
        return 'key',True
    except Exception as exc:
        if generated:
            for p in (target,target.with_name(target.name+'.pub')):
                try: p.unlink()
                except OSError: pass
        try:
            execute(c,'true',password=password)
        except Exception:
            raise ValueError('服务器密码验证失败，或无法连接服务器') from exc
        if generated and pub and installed:
            _remove_pubkey(c,pub,password)
        c['auth']='password'
        if log: log('本机 SSH 私钥配置未成功，已改用每次输入密码')
        return 'password',True

def connect(c,password=None,log=None):
    c=validate(c)
    mode,changed=prepare(c,password,log=log)
    if mode=='key': execute(c,'true')
    return mode,changed

def prediction_file(file):
    from datasets import records, hp_entities
    suffix=Path(file['name']).suffix.lower()
    if suffix not in ('.tsv','.pubtator','.jsonl','.json'):
        raise ValueError('预测文件支持 JSON、JSONL、TSV 和 PubTator')
    content=file['content'].lstrip('\ufeff')
    if suffix in ('.tsv','.pubtator') and '|t|' not in content and '|a|' not in content:
        first=content.strip().split('\n')[0]
        if first.count('\t')>=5:
            groups={}
            for line in content.splitlines():
                if not line.strip():continue
                pmid=line.split('\t',1)[0].strip()
                groups.setdefault(pmid,[]).append(line)
            content='\n\n'.join(k+'|t|\n'+k+'|a|\n'+'\n'.join(lines) for k,lines in groups.items())
    if suffix in ('.json','.jsonl') or '|t|' in content or '|a|' in content:
        rows=[]
        for raw in records(content,file['name']):
            key=raw.get('pmid') or raw.get('doc_id') or raw.get('pmc_id') or raw.get('pmcid') or raw.get('id')
            if not key or not isinstance(raw.get('entities'),list): raise ValueError('预测记录需要文档号与 entities 数组')
            entities=hp_entities(raw,allow_blank=True)
            if raw['entities'] and not entities: raise ValueError('没有可读取的 HPO 预测')
            rows.append(json.dumps(dict(doc_id=str(key),entities=entities),ensure_ascii=False))
        if not rows: raise ValueError('预测文件为空')
        if suffix in ('.tsv','.pubtator') and '\t' in content and not any(json.loads(row)['entities'] for row in rows):
            raise ValueError('PubTator 标注中没有可读取的 HPO 编号，请检查编号列。')
        return 'prediction.jsonl',chr(10).join(rows)+chr(10)
    return 'prediction'+('.PubTator' if suffix=='.pubtator' else suffix),file['content']

def model_program(code,model,device):
    """Run the deployed job with narrow device and JSON changes in the job directory."""
    if device=='cpu':
        if 'f"cuda:{gpu}"' not in code: raise ValueError('服务器脚本已变化，无法适配 CPU。')
        code=code.replace('f"cuda:{gpu}"','"cpu"').replace('torch.bfloat16','torch.float32')
    if model=='r1':
        # R1 can exhaust the original 256-token budget before emitting an array.
        anchor='        inp = tok(ids, return_tensors='
        if anchor not in code or '        names = []' not in code:
            raise ValueError('服务器 R1 模型接口已变化，请核对脚本。')
        code=code.replace('prompt = LLM_PROMPT.format(text=text[:6000])','''prompt = ("Biomedical named entity recognition. List the signs, symptoms, and abnormal findings in the supplied passage. "
                  "Copy the shortest exact phrases. Exclude age and demographics. Return a JSON array of strings. "
                  "Example input: The woman had fever and cough. Example output: [\\\"fever\\\", \\\"cough\\\"]. "
                  "If there are no findings, return []. Passage: " + text[:6000])''')
        code=code.replace(anchor,r'''        ids += "</think>\n\nThe phenotype mentions as exact substrings are:\n" + chr(96)*3 + "json\n["
'''+anchor)
        begin=code.index('        m = re.search(',code.index(anchor))
        end=code.index('        ents, seen =',begin)
        code=code[:begin]+'''        try:
            names, _ = json.JSONDecoder().raw_decode("[" + raw)
            print(f"[R1] 解析到 {len(names)} 项候选", flush=True)
            names=[(n.get("text") or n.get("phenotype") or "") if isinstance(n,dict) else n for n in names]
        except ValueError:
            raise ValueError("R1 未生成完整 JSON 数组，请缩短单篇输入或改用其他模型。")
'''+code[end:]
    return code

def run(c,docs,opt,log,password=None,on_config=None):
    c=validate(c)
    mode,changed=prepare(c,password,log=log)
    if changed and on_config: on_config(c)
    pw=password if mode=='password' else None
    def ex(cmd,content=None): return execute(c,cmd,content,password=pw)
    base=c['remote_dir'].rstrip('/')
    root=f'{base}/out/phenox_jobs/atlas_{secrets.token_hex(8)}'
    engine=opt['engine']
    model=opt.get('model') or 'tagger'
    if model not in ('tagger',*MODELS): raise ValueError('请选择服务器模型')
    if engine=='gsc':
        if len(opt['files'])!=1: raise ValueError('GSC+ 每次只评测一个预测文件')
        name,payload=prediction_file(opt['files'][0])
    if engine=='evalwatch' and not any(d['gold_entities'] for d in docs):
        raise ValueError('evalwatch 需要金标。只有正文时请选择 phenox_job 抽取与报告。')
    log('连接服务器并创建任务目录 '+root)
    ex(f'umask 077 && mkdir -p {root}')
    def put(name,content):
        log(f'上传 {name}')
        ex(f'umask 077 && cat > {root}/{name}',content)
    steps=[]
    cmd=f'cd {base}/evalwatch && '
    py=c['python']
    if engine=='gsc':
        put(name,payload)
        split='dev' if opt.get('gold')=='dev' else 'test'
        gold=c.get('gsc_'+split) or f'{base}/evalwatch/raw/gold_{split}.tsv'
    else:
        def lines(rows): return ''.join(json.dumps(r,ensure_ascii=False)+chr(10) for r in rows)
        put('texts.jsonl',lines(dict(doc_id=d['pmcid'],text=d['text']) for d in docs))
        gold=root+'/gold.jsonl'
        if any(d['gold_entities'] for d in docs) and (model=='tagger' or engine=='evalwatch'):
            put('gold.jsonl',lines(dict(doc_id=d['pmcid'],text=d['text'],entities=d['gold_entities']) for d in docs))
        params=f"--threshold {float(c['threshold'])} --workers {int(c['workers'])}"
        worker=py
        program='phenox_job.py'
        if model in MODELS:
            model_dir=c.get(model+'_path') or f'{base}/models/{model}'
            params+=f' --llm {model_dir}'
            worker=c['model_python']
            device=opt.get('device') or 'auto'
            if device=='auto':
                free=ex('nvidia-smi --query-gpu=index,memory.free --format=csv,noheader,nounits')
                choices=[(int(row.split(',')[1]),int(row.split(',')[0])) for row in free.splitlines() if ',' in row]
                if not choices or max(choices)[0]<16800:
                    raise ValueError('服务器空闲显存不足，未启动模型。请稍后重试或选择服务器 CPU。')
                worker=f'CUDA_VISIBLE_DEVICES={max(choices)[1]} '+worker
            elif device=='cpu':
                # The shared script hardcodes cuda:0. Only adapt a per-job copy.
                free=int(ex("awk '/MemAvailable/ {print $2}' /proc/meminfo"))
                if free<40*1024*1024: raise ValueError('服务器可用内存不足 40 GiB，暂未启动 CPU 模型。')
                worker="CUDA_VISIBLE_DEVICES='' OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 "+worker
            else:
                raise ValueError('请选择自动分配 GPU 或 CPU')
            if device=='cpu' or model=='r1':
                code=model_program(ex(cmd+'cat phenox_job.py'),model,device)
                put('phenox_job.py',code)
                program=root+'/phenox_job.py'
        if engine=='evalwatch': params+=' --predict-only'
        steps.append(cmd+f'{worker} -u {program} --jobdir {root} {params}')
        name='pred.jsonl'
    result='result' if engine=='phenox' else 'summary'
    if result=='summary':
        steps.append(cmd+f'{py} -u evalwatch.py all --gold {gold} --pred {root}/{name} '
                 f'--data {base}/evalwatch/raw --json-out {root}/summary.json --preview 10 --limit 30')
    log('打开 PowerShell，运行服务器脚本')
    env=None
    if pw:
        env=os.environ.copy(); env.update(password_env(pw))
    terminal.run(ssh(c,pw),steps,engine+' / '+(model if engine!='gsc' else 'GSC+'),log,env=env,use_wt=not pw)
    log('读取服务器报告与预测文件')
    pred=[] if engine=='gsc' else [json.loads(s) for s in ex(f'cat {root}/{name}').splitlines() if s.strip()]
    report=json.loads(ex(f'cat {root}/{result}.json'))
    if engine!='gsc':
        expected={str(d['pmcid']) for d in docs}
        if len(pred)!=len(docs) or {str(p['doc_id']) for p in pred}!=expected:
            raise ValueError('服务器未返回全部文档的预测，请核对终端输出和文档号。')
        if report.get('ok') is not None and int(report['ok'])!=len(docs):
            raise ValueError('服务器存在抽取失败的文档，请查看终端输出。')
    if engine=='gsc' and not report.get('docs'):
        raise ValueError('预测文件与所选 GSC+ 金标没有可匹配的文档。请检查 PMID 和 test / dev 分组。')
    if model in MODELS and engine!='gsc':
        report['mentions_only']=True
        if engine=='evalwatch':
            from datasets import hp_scores
            byid={p['doc_id']:p for p in pred}
            scores=hp_scores([byid[d['pmcid']] for d in docs],docs)
            report['span_exact']=scores.get('relaxed')
    return report,pred,changed
