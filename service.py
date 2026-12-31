"""Local application service. All files created at runtime live in the user's profile."""
import os, sys, json, uuid, time, threading, re, shutil, secrets, hashlib, subprocess
from pathlib import Path
from dotenv import load_dotenv
import vault
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

ROOT=Path(__file__).resolve().parent
HOME=Path(sys.executable).parent if getattr(sys,'frozen',False) else ROOT
DATA=Path(os.environ.get('ATLAS_DATA') or Path(os.environ['APPDATA'])/'PhenoAtlas').resolve()
DATA.mkdir(exist_ok=True,parents=True)
os.chdir(DATA)
for f in (ROOT/'samples').rglob('*'):
    dest=DATA/f.relative_to(ROOT/'samples')
    if f.relative_to(ROOT/'samples').as_posix() in {'simple_cases.json','test_data/demo.json','graph-connection.example.json'} and not dest.exists():
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(f,dest)
load_dotenv(DATA/'.env')
os.environ.setdefault('PHENOTYPE_GRAPH_CONFIG',str(DATA/'graph-connection.json'))
import auth, contest, extractor, datasets, graph_model, graph_store, remote, delivery
auth.init_db()
GUEST='@local'
user=GUEST
state_file=Path('session.json')
if state_file.exists():
    try:
        name,token=json.loads(state_file.read_text('utf8'))
        if auth.verify_token(name,token) and not auth.is_user_banned(name) and name!='admin': user=name
    except (ValueError,OSError): pass

def read_json(path):
    return json.loads(path.read_text('utf-8-sig'))

def save(path,obj):
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(obj,ensure_ascii=False),'utf8')
    temp.replace(path)

PREF_DEFAULTS=dict(site='auto',fragment=True)
def load_prefs():
    try:
        data=read_json(Path('prefs.json'))
        site=data.get('site','auto')
        if site not in ('auto','pmc','pubmed','europepmc','scholar'): site='auto'
        return dict(site=site,fragment=bool(data.get('fragment',True)))
    except (OSError,ValueError,TypeError):
        return PREF_DEFAULTS.copy()

def save_prefs(p):
    site=p.get('site','auto')
    if site not in ('auto','pmc','pubmed','europepmc','scholar'):
        raise ValueError('请选择文献站点')
    prefs=dict(site=site,fragment=bool(p.get('fragment',True)))
    save(Path('prefs.json'),prefs)
    return prefs

def library():
    for f in sorted(Path('test_data').glob('*.json')):
        try:
            article=read_json(f)
            if isinstance(article,dict) and isinstance(article.get('full_text'),list):
                yield f.stem,article
        except (OSError,ValueError): pass

def search(p):
    q=p.get('q','').strip().casefold()
    key=p.get('type','all')
    results=[]
    for stem,a in library():
        sections=a['full_text']
        title=next((s['text'] for s in sections if s.get('section_type')=='TITLE'),stem)
        body='\n'.join(s['text'] for s in sections)
        summary=next((s['text'] for s in sections if len(s['text'])>150),body)
        ids=[str(a.get(k,'') or '') for k in ('pmc_id','pmid')]
        entities=a.get('entities') or []
        labels=list(dict.fromkeys(e['text'] for e in entities if e.get('text')))
        entity_matches=[e['text'] for e in entities if q and q in (e['text']+' '+str(e.get('identifier',''))).casefold()]
        numbered=re.sub(r'^(pmcid|pmc|pmid)\s*:?\s*','',q) in ids
        matches={'id':numbered,'entity':bool(entity_matches),'word':q in body.casefold()}
        if q and not (any(matches.values()) if key=='all' else matches[key]): continue
        results.append(dict(key=stem,pmcid=ids[0],pmid=ids[1],title=title,abstract=summary[:300],
            count=len(entities),terms=list(dict.fromkeys(entity_matches+labels))[:5]))
    return results

def identify(text,record):
    manual=any(str(record.get(k) or '').strip() for k in ('pmcid','pmid'))
    for field,regex in [('pmcid',r'\bPMC(?:ID)?\s*:?\s*(\d+)'),('pmid',r'\bPMID\s*:?\s*(\d+)')]:
        m=re.search(regex,text,re.I)
        record[field]=re.sub(r'\D','',str(record.get(field,''))) or (m[1] if m and not manual else '')
    sample=' '.join(text.casefold().split())[:180]
    for stem,a in library():
        if record['pmcid'] and record['pmcid']!=str(a.get('pmc_id')): continue
        if record['pmid'] and record['pmid']!=str(a.get('pmid')): continue
        source=' '.join(datasets.hp_text(a).casefold().split())
        if record['pmcid'] or record['pmid'] or (len(sample)>35 and (sample in source or source[:180] in ' '.join(text.casefold().split()))):
            record.update(pmcid=a.get('pmc_id',''),pmid=a.get('pmid',''))
            record['source_title']=next((s['text'] for s in a['full_text'] if s.get('section_type')=='TITLE'),'')
            return

def graph(p):
    if p.get('key'):
        a=next(a for stem,a in library() if stem==p['key'])
        g=graph_model.build_sample_graph(a,p['key'])
        meta=dict(pmcid=a.get('pmc_id'),pmid=a.get('pmid'),raw=a)
    else:
        r=p['record']
        g=graph_model.build_graph(r['text'],r['entities'],r['relations'],scope=graph_model.extraction_scope(user),
              source_id=graph_model.extraction_source_id(r),title=r.get('source_title') or '文本识别结果')
        meta=dict(pmcid=r.get('pmcid'),pmid=r.get('pmid'),raw=r)
    g,synced=graph_store.resolve_graph(g)
    return dict(**meta,graph=g,synced=synced)

def jobs_dir():
    d=Path('reports')/hashlib.sha256(user.encode()).hexdigest()
    d.mkdir(exist_ok=True,parents=True)
    return d

def history():
    items=[]
    for f in jobs_dir().glob('*.meta'):
        items.append(read_json(f))
    return sorted(items,key=lambda x:x['time'],reverse=True)

def require_engine(name):
    if name=='DeepSeek' and not extractor.get_client_and_model(name)[0]:
        raise ValueError(f'请在设置中配置 {name} 密钥，再发起调用。')

def text_job(p,log):
    name=p['engine']
    text=p.get('text','')
    require_engine(name)
    if p['action']=='generate':
        return dict(content=extractor.generate_test_article(min(10000,max(50,int(p['size']))),name,p['threads'],p['lang']))
    if not text.strip(): raise ValueError('请输入正文')
    if p['action']=='translate': return dict(content=extractor.translate_text(text,name))
    log('识别文本中的实体和关系')
    if name=='dictionary':
        result=datasets.offline_text(text)
    else:
        result=extractor.extract(text,name,p['threads'],p['lang'],p.get('prompt') or None)
    record=dict(**result,text=text,graph_source_id=uuid.uuid4().hex,provider=name,
                pmcid=p.get('pmcid',''),pmid=p.get('pmid',''),threads=p['threads'])
    identify(text,record)
    return dict(record=record)

def admin_job(p,log):
    if user!='admin': raise ValueError('需要管理员权限')
    if p['action']=='optimize':
        require_engine('DeepSeek')
        import prompt_optimizer
        if not Path('eval_set.json').is_file():
            import batch_evaluate
            if not batch_evaluate.prepare_test_data()[0]: raise ValueError('请先准备测试集')
        score,template,rounds=prompt_optimizer.run_optimization_loop(read_json(Path('eval_set.json')),'zh',2,2)
        return dict(score=score,template=template,rounds=rounds)
    import batch_evaluate
    require_engine(p['engine'])
    n,msg=batch_evaluate.prepare_test_data()
    if not n: raise ValueError(msg)
    return batch_evaluate.run_batch_evaluate(p['engine'],p['lang'],lambda i,n,k,f:log(f'{i}/{n} · {k} · F1 {f}'))[0]

def run_job(p,job):
    start=time.monotonic()
    log=job['log'].append
    try:
        p['threads']=min(20,max(1,int(p.get('threads',2))))
        title=p['action']
        if title=='competition':
            mode='hpo'
            docs=[]
            engine=p['engine']
            if engine!='gsc':
                mode,docs=datasets.parse(p['files'],p['mode'])
                docs=docs[:max(0,int(p.get('limit',0))) or None]
                if any(d['mismatches'] for d in docs) and engine in ('compare','demo','evalwatch'):
                    raise ValueError('实体位置与原文不一致，已停止评测。请核对导入预览中的偏移。')
                if mode=='clinical' and engine not in ('DeepSeek','demo','compare'):
                    raise ValueError('Extractor 竞赛请使用独立的病历抽取方式。')
                if mode=='hpo' and engine not in ('evalwatch','phenox','compare','dictionary'):
                    raise ValueError('PhenoX 只使用服务器模型或本机文件对比。')
            require_engine(engine)
            if engine in ('gsc','evalwatch','phenox'):
                if mode!='hpo': raise ValueError('请选择 HPO 任务')
                config=remote.settings(HOME)
                metrics,sub,_=remote.run(config,docs,p,log,password=p.get('password'),
                                         on_config=lambda cfg: save(Path('server.json'),cfg))
            else:
                metrics,sub=datasets.run_local(mode,docs,p,log)
            result=dict(metrics=metrics,submission=sub,docs=docs,mode=mode,model=p.get('model',''),gold=p.get('gold',''))
            title=p['files'][0]['name']+(' 等' if len(p['files'])>1 else '')
        elif title in ('optimize','batch'):
            result=admin_job(p,log)
        else:
            result=text_job(p,log)
            title=p.get('text','')[:38]
        meta=dict(id=uuid.uuid4().hex,time=time.strftime('%Y-%m-%d %H:%M:%S'),title=title,
                  engine=p.get('engine',''),action=p['action'],seconds=round(time.monotonic()-start,2))
        log('任务完成')
        result.update(meta=meta,log=job['log'])
        if p['action'] in ('competition','extract'):
            save(jobs_dir()/(meta['id']+'.json'),result)
            save(jobs_dir()/(meta['id']+'.meta'),meta)
        job.update(result=result)
    except Exception as e:
        msg=str(e)
        msg=re.sub(r'sk-[a-zA-Z0-9_-]+','[已隐藏]',msg)
        job.update(error=msg[:1400] or '任务失败，请检查文件与模型配置')
    finally:
        job['done']=True

lock=threading.Lock()
job={'done':True,'log':[]}
def info():
    config=remote.settings(HOME)
    return dict(user=user,config=config,sshKey=remote.has_key(config),prefs=load_prefs(),
        data=str(DATA),neo=bool(graph_store.load_connection()),
        api={'DeepSeek':bool(extractor.deepseek_client)},model=extractor.MODEL,
        samples={'hpo':dict(name='simple_cases.json',content=Path('simple_cases.json').read_text('utf-8-sig')),
                 'clinical':dict(name='clinical.jsonl',content=contest.DEMO_JSONL)})

def dispatch(path,p):
    global user,job
    if path not in ('ping','info','account') and user==GUEST:
        raise ValueError('请先登录本机账号')
    if path=='ping': return True
    if path=='status':
        return job if job['done'] else dict(done=False,log=job['log'][-100:])
    if path=='info': return info()
    if path=='preview': return datasets.summary(*datasets.parse(p['files'],p.get('mode','auto')))
    if path=='predictPreview':
        if len(p['files'])!=1: raise ValueError('GSC+ 每次接收一个预测文件')
        name,content=remote.prediction_file(p['files'][0])
        return dict(name=name,records=len(content.splitlines()) if name.endswith('jsonl') else None)
    if path=='library': return search(p)
    if path=='graph': return graph(p)
    if path=='delivery': return delivery.generate_delivery_json(p['text'],p.get('pmcid',''),p.get('pmid',''),p['entities'],p['relations'])
    if path=='history': return history()
    if path=='report' and re.fullmatch('[0-9a-f]{32}',p['id']): return read_json(jobs_dir()/(p['id']+'.json'))
    if path=='connect':
        c=remote.validate(p['config'])
        mode,_=remote.connect(c,p.get('password'))
        return 'SSH 连接成功（'+('私钥' if mode=='key' else '密码')+'认证）'
    if path=='sshbootstrap':
        password=p.get('password') or ''
        if not password: raise ValueError('请输入服务器密码')
        c=remote.settings(HOME)
        mode,changed=remote.prepare(c,password,force=bool(p.get('force')))
        if changed: save(Path('server.json'),c)
        return dict(mode=mode,info=info())
    if path=='terminal':
        c=remote.settings(HOME)
        mode,changed=remote.prepare(c,p.get('password'))
        if changed: save(Path('server.json'),c)
        pw=p.get('password') if mode=='password' else None
        env={**os.environ,**remote.password_env(pw)} if pw else None
        return remote.terminal.login(remote.ssh(c,pw),c['remote_dir'].rstrip('/'),env=env,use_wt=not pw)
    if path=='folder':
        os.startfile(DATA)
        return True
    if path=='users' and user=='admin':
        if 'ban' in p: (auth.ban_user if p['ban'] else auth.unban_user)(p['name'])
        return auth.get_all_users()
    if path=='template':
        return extractor.load_current_prompt(p['lang'])
    with lock:
        if not job['done']: raise ValueError('请等当前任务结束')
        if path=='start':
            job=dict(done=False,log=[])
            threading.Thread(target=run_job,args=(p,job),daemon=True).start()
            return True
        if path=='settings':
            save(Path('server.json'),remote.validate(p['config'],allow_empty=True))
            if 'prefs' in p: save_prefs(p['prefs'])
            key=p.get('DEEPSEEK','').strip()
            if key:
                vault.save(DATA,key)
                extractor.deepseek_client=extractor.create_client(key)
            return info()
        if path=='account':
            action=p['action']
            name=p.get('name','').strip()
            password=p.get('password','')
            if action!='logout':
                if not re.fullmatch(r'[\w.-]{1,60}',name) or not password: raise ValueError('请填写有效用户名和密码')
                if action=='register':
                    ok,msg=auth.register_user(name,password)
                    if not ok: raise ValueError(msg)
                ok,banned=auth.login_user(name,password)
                if not ok or banned: raise ValueError('账号密码错误或账号已停用')
            user=GUEST if action=='logout' else name
            state_file.unlink(missing_ok=True)
            if user not in ('admin',GUEST): save(state_file,[user,auth.generate_token(user)])
            job={'done':True,'log':[]}
            return info()
    raise ValueError('操作不可用')

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def allowed(self):
        return self.headers.get('Host')==self.server.host and self.path.startswith('/'+self.server.token+'/')
    def send(self,body,mime='application/json; charset=utf-8'):
        self.send_response(200)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; object-src 'none'")
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        name=self.path.split('/')[-1] or 'index.html'
        if not self.allowed() or name not in ('index.html','app.js','style.css','vis-network.min.js','logo.svg'):
            return self.send_error(404)
        mime={'html':'text/html','js':'application/javascript','css':'text/css','svg':'image/svg+xml'}
        self.send((ROOT/'web'/name).read_bytes(),mime[name.split('.')[-1]]+'; charset=utf-8')
    def do_POST(self):
        if not self.allowed() or self.headers.get('Origin')!='http://'+self.server.host:
            return self.send_error(403)
        self.server.last=time.monotonic()
        try:
            size=int(self.headers['Content-Length'])
            if size>300*1024**2: raise ValueError('单次请求超过 300 MB，请分批导入')
            obj=dispatch(self.path.split('/')[-1],json.loads(self.rfile.read(size)))
            payload=dict(data=obj)
        except Exception as exc:
            payload=dict(error=str(exc) or '请求失败')
        self.send(json.dumps(payload,ensure_ascii=False).encode('utf8'))

def main():
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    server.host='127.0.0.1:'+str(server.server_port)
    server.token=secrets.token_urlsafe(32)
    url=f'http://{server.host}/{server.token}/'
    server.timeout=1
    server.last=time.monotonic()
    if '--test-server' in sys.argv:
        (DATA/'test-url.txt').write_text(url,'utf8')
    else:
        for var,exe in [('ProgramFiles(x86)','Microsoft/Edge/Application/msedge.exe'),('ProgramFiles','Google/Chrome/Application/chrome.exe')]:
            path=Path(os.environ.get(var,''))/exe
            if path.is_file():
                subprocess.Popen([str(path),'--app='+url,'--no-first-run','--no-default-browser-check',
                    '--user-data-dir='+str(DATA/'Browser'),'--start-maximized','--start-fullscreen'])
                break
        else: os.startfile(url)
    while time.monotonic()-server.last<95 or not job['done']:
        server.handle_request()
    server.server_close()

if __name__=='__main__':
    try: main()
    except Exception:
        import ctypes,traceback
        ctypes.windll.user32.MessageBoxW(0,traceback.format_exc(),'PhenoAtlas',16)

