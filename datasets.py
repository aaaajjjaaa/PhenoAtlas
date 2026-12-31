"""Normalize inputs without changing offsets or treating the two tasks as interchangeable."""
import json
import re
from pathlib import Path
from collections import Counter
import contest

HP = re.compile(r'HP:\d{7}(?:\s*[;|,]\s*HP:\d{7})*')
VOCAB = {
    'seizures':'0001250', 'seizure':'0001250', 'hypotonia':'0001252',
    'developmental delay':'0001263', 'short stature':'0004322', 'blue sclera':'0000592',
    'cardiomyopathy':'0001638', 'macrocephaly':'0000256', 'ataxia':'0001251',
    'intellectual disability':'0001249', 'muscle weakness':'0003324',
    'hearing impairment':'0000365', 'scoliosis':'0002650', 'failure to thrive':'0001508',
    'hepatomegaly':'0002240', 'cataracts':'0000518', 'microcephaly':'0000252',
    'fever':'0001945', 'headache':'0002315', 'cough':'0012735',
    '发热':'0001945','发育迟缓':'0001263','肌张力低下':'0001252','共济失调':'0001251',
    '身材矮小':'0004322','脊柱侧弯':'0002650','肌无力':'0003324','白内障':'0000518',
    '头痛':'0002315','咳嗽':'0012735','肝大':'0002240','小头畸形':'0000252'
}

def dictionary(text):
    entities = []
    for label, code in VOCAB.items():
        pattern = re.escape(label)
        if label.isascii():
            pattern = r'(?<!\w)' + pattern + r'(?!\w)'
        for m in re.finditer(pattern, text, re.I):
            entities.append(dict(start=m.start(),end=m.end(),text=m.group(),hpo='HP:'+code))
    return sorted(entities, key=lambda e:e['start'])

def offline_text(text):
    """Only emit textual co-occurrence, never a clinical inference."""
    entities=[dict(**e,type='Phenotype',hpo_id=e['hpo']) for e in dictionary(text)]
    patterns={
        'Patient':r'\b(?:(?:a |an )?(?:\d+[- ]years?[- ]old |second |first )?(?:boy|girl|man|woman|patient|proband|infant|child|mother|father))\b|患者|患儿|病人|先证者|男孩|女孩',
        'Gene':r'\b(?:HNF1B|GNPTAB|CLCN1|SLC6A8|SNX14)\b',
        'Variant':r'\b(?:p\.[A-Z][a-z]{0,2}\d+[A-Z][a-z]{0,2}|c\.\d+\s*[ACGT]\s*>\s*[ACGT])\b',
        'Disease':r'\b(?:MODY5?|diabetes(?: mellitus)?|mucolipidosis|pneumonia)\b|糖尿病|肺炎|高血压病'
    }
    for kind,pattern in patterns.items():
        for match in re.finditer(pattern,text,re.I):
            entities.append(dict(text=match.group(),type=kind,start=match.start(),end=match.end()))
    entities.sort(key=lambda e:e['start'])
    unique={}
    edges={}
    holders=[]
    start=0
    for e in entities:
        if re.search(r'[。！？\n!?;；]|\.(?:\s|$)',text[start:e['start']]):
            holders=[]
        start=e['end']
        unique.setdefault((e['type'],e['text']),e)
        for prior in holders:
            if prior['type']==e['type'] or not {prior['type'],e['type']}.intersection({'Patient','Phenotype'}):
                continue
            a,b=(prior,e) if prior['type']=='Patient' or e['type']!='Patient' else (e,prior)
            edges[a['text'],b['text']]=dict(head=a['text'],tail=b['text'],type='co_occurs')
        holders.append(e)
    return dict(entities=list(unique.values()),relations=list(edges.values()))

def records(content, name):
    text = content.lstrip('\ufeff')
    ext = Path(name).suffix.lower()
    if not text.strip():
        raise ValueError('文件为空')
    if ext in ('.txt','.md') and not (ext=='.txt' and text.lstrip().startswith(('[','{'))):
        return [dict(doc_id=Path(name).stem,text=text)]
    if ext in ('.tsv','.pubtator'):
        rows = []
        for block in re.split(r'\n\s*\n',text.replace('\r','').strip()):
            lines = block.splitlines()
            pub = '|t|' in lines[0] or '|a|' in lines[0]
            if pub:
                did = lines[0].split('|')[0]
                body = ' '.join(s.split('|',2)[2] for s in lines if re.match(r'^.+?\|[ta]\|',s))
                annotations = [s for s in lines if not re.match(r'^.+?\|[ta]\|',s)]
            else:
                if len(lines)<2:
                    raise ValueError('块 TSV 每篇需要文档号和正文')
                did,body,annotations = lines[0],lines[1],lines[2:]
            ents = []
            for line in annotations:
                fields = line.split('\t')
                if pub: fields=fields[1:]
                if len(fields)<4: raise ValueError(f'{did} 标注列不完整')
                code=next((v.strip() for v in fields[3:] if HP.fullmatch(v.strip())),None)
                if code:
                    ents.append(dict(start=int(fields[0]),end=int(fields[1]),text=fields[2],hpo=code))
            rows.append(dict(doc_id=did,text=body,entities=ents))
        return rows
    try:
        obj = json.loads(text)
        return obj if isinstance(obj,list) else [obj]
    except json.JSONDecodeError as error:
        rows=[]
        for n,line in enumerate(text.splitlines(),1):
            if not line.strip(): continue
            try: rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                if not rows: exc=error
                raise ValueError(f'第 {max(n,exc.lineno)} 行 JSON 格式错误（列 {exc.colno}）') from exc
        return rows

def hp_entities(raw,allow_blank=False):
    entities=[]
    for e in raw.get('entities') or []:
        hpo = str(e.get('hpo_id') or e.get('external_id') or e.get('identifier') or e.get('hpo') or e.get('hpoId') or e.get('id') or '').strip()
        if not HP.fullmatch(hpo) and not (allow_blank and not hpo): continue
        start = int(e.get('start',e.get('offset',-1)))
        end = int(e['end']) if 'end' in e else start+int(e.get('length',len(e.get('text',''))))
        if start<0 or end<=start: raise ValueError(f'{hpo} 缺少有效的起止位置')
        entities.append(dict(start=start,end=end,text=e.get('text',''),hpo=hpo))
    return entities

def hp_text(raw):
    sections=raw.get('full_text')
    if sections and isinstance(sections,list) and all(isinstance(s,dict) and 'offset' in s for s in sections):
        buf=[]
        for s in sorted(sections,key=lambda s:int(s['offset'])):
            i=int(s['offset'])
            if i<0 or i>len(buf)+1000000: raise ValueError('段落 offset 超出范围')
            body=s.get('text') or ''
            buf.extend(' '*(i-len(buf)))
            buf[i:i+len(body)]=body
        return ''.join(buf)
    return raw.get('text') or contest.build_doc_text(raw)

def parse(files, mode='auto', prediction=False):
    inputs=[]
    types=set()
    for f in files:
        name=f['name']
        try:
            rows=records(f['content'],name)
            if not rows: raise ValueError('没有文档')
            for i,raw in enumerate(rows,1):
                if not isinstance(raw,dict): raise ValueError(f'第 {i} 条应为 JSON 对象')
                ents=raw.get('entities') or []
                if not isinstance(ents,list) or not all(isinstance(e,dict) for e in ents):
                    raise ValueError(f'第 {i} 条 entities 应为对象数组')
                if 'association' in raw or isinstance(raw.get('patient'),list) or any(any(str(e.get(k,'')).strip().startswith('HP:') for k in ('hpo','identifier','id','hpoId','hpo_id','external_id')) for e in ents):
                    types.add('hpo')
                elif 'associations' in raw or 'patient_id' in raw or any(contest.normalize_type(e.get('type')) for e in ents):
                    types.add('clinical')
                inputs.append((name,i,raw))
        except (ValueError,TypeError) as exc:
            raise ValueError(f'{name} · {exc}') from exc
    if not inputs: raise ValueError('请先选择文件')
    if len(types)>1: raise ValueError('检测到两种标注体系，请分批导入 HPO 与八类病历。')
    if mode=='auto':
        mode=next(iter(types), 'clinical' if any(re.search('[一-龥]',contest.build_doc_text(r)) for _,_,r in inputs) else 'hpo')
    elif types and mode not in types:
        target='PhenoX（PatientPheX / HPO）' if 'hpo' in types else 'Extractor 竞赛（八类病历）'
        raise ValueError(f'标注格式属于 {target}，请切换至该入口，避免用错误的坐标和类别评分。')
    if mode not in ('hpo','clinical'): raise ValueError('未知任务类型')
    docs=[]
    ids=set()
    for name,i,raw in inputs:
        try:
            did=next((str(raw[k]) for k in ('pmcid','pmc_id','doc_id','id','pmid') if raw.get(k) not in ('',None)), f'{Path(name).stem}_{i}')
            if did in ids: raise ValueError(f'文档号 {did} 重复，请移除重复文件或更换编号')
            ids.add(did)
            if mode=='clinical':
                d=contest.normalize_doc(raw,len(docs))
                d.pop('raw')
                d['pmcid']=did
                d['gold_associations_resolved']=contest.resolve_gold_associations(d)
                if any(not a['entity_text'] for a in d['gold_associations_resolved']):
                    raise ValueError('关联中的 entity_id 找不到对应实体')
            else:
                pmc=raw.get('pmc_id') or raw.get('pmcid') or ''
                d=dict(pmcid=did,text=hp_text(raw),gold_entities=hp_entities(raw,allow_blank=prediction),
                       source_pmc=str(pmc),pmid=str(raw.get('pmid') or ''))
            if not prediction and (not isinstance(d['text'],str) or not d['text'].strip()): raise ValueError('缺少 text 或 full_text 正文')
            if raw.get('entities') and not d['gold_entities'] and (mode=='clinical' or 'full_text' not in raw):
                raise ValueError('标注与所选任务不兼容，请检查实体类型或 HPO 编号')
            if not prediction:
                mismatches=[]
                for ent in d['gold_entities']:
                    left=ent.get('start',ent.get('offset',-1))
                    right=ent.get('end',left+ent.get('length',0))
                    if ent['text'] and (left<0 or d['text'][left:right]!=ent['text']):
                        mismatches.append(left)
                d['mismatches']=mismatches
            d['name']=name
            d['explicit']=bool(types)
            docs.append(d)
        except (ValueError,TypeError,AttributeError) as exc:
            raise ValueError(f'{name} · 第 {i} 条 · {exc}') from exc
    return mode,docs

def summary(mode,docs):
    return dict(mode=mode,explicit=bool(docs[0]['explicit']),docs=[dict(id=d['pmcid'],name=d['name'],chars=len(d['text']),
        gold=len(d['gold_entities']),associations=len(d.get('gold_associations',[])),
        mismatches=len(d['mismatches']),preview=d['text'][:350]) for d in docs])

def hp_scores(preds,docs):
    def metric(tp,np,ng):
        return dict(P=tp/np if np else 0,R=tp/ng if ng else 0,F1=2*tp/(np+ng) if np+ng else 0)
    result={'per_doc':[]}
    for key,fields in [('strict',('start','end','hpo')),('relaxed',('start','end'))]:
        total=p=g=0
        for d,pred in zip(docs,preds):
            def counts(ents): return Counter(tuple(e[k] for k in fields) for e in ents)
            a,b=counts(pred['entities']),counts(d['gold_entities'])
            hit=(a&b).total()
            total+=hit
            p+=a.total()
            g+=b.total()
            if key=='strict':
                result['per_doc'].append(dict(doc_id=d['pmcid'],gold=b.total(),pred=a.total(),tp=hit,
                    fn=b.total()-hit,fp=a.total()-hit,f1=metric(hit,a.total(),b.total())['F1']))
        if g: result[key]=metric(total,p,g)
    result.update(docs=len(docs),pred_entities=p,gold_entities=g)
    return result

def run_local(mode,docs,opts,log):
    engine=opts['engine']
    imported={}
    if engine=='compare':
        _,rows=parse(opts.get('predictions',[]),mode,True)
        imported={r['pmcid']:r for r in rows}
        if imported.keys()!={d['pmcid'] for d in docs}:
            raise ValueError('预测和金标的文档号不一致，请检查文件与处理篇数。')
    if engine in ('compare','demo') and not any(d['gold_entities'] for d in docs):
        raise ValueError('当前任务需要金标，请选择带标注的文件。')
    preds=[]
    for i,d in enumerate(docs):
        log(f"{i+1} / {len(docs)}   {d['pmcid']}")
        if engine=='compare':
            row=imported[d['pmcid']]
            pred=dict(entities=row['gold_entities'],associations=row.get('gold_associations_resolved',[]))
        elif engine=='dictionary' and mode=='hpo':
            pred=dict(entities=dictionary(d['text']))
        elif engine=='demo' and mode=='clinical':
            pred=contest.make_demo_prediction(d,i,i%2==1)
        elif engine=='DeepSeek' and mode=='clinical':
            pred=contest.build_predictions(d,contest.extract_doc_raw(d,engine,opts['threads']))
        else: raise ValueError('引擎与任务类型不匹配')
        preds.append(pred)
    if mode=='hpo':
        return hp_scores(preds,docs),[dict(doc_id=d['pmcid'],entities=p['entities']) for p,d in zip(preds,docs)]
    gold=sum(len(d['gold_entities']) for d in docs)
    labeled=[(p,d) for p,d in zip(preds,docs) if d['gold_entities']]
    metrics=contest.evaluate_all(*zip(*labeled)) if labeled else {}
    metrics.update(docs=len(docs),gold_entities=gold,pred_entities=sum(len(p['entities']) for p in preds),
        per_doc=[dict(doc_id=d['pmcid'],pred=len(p['entities']),gold=len(d['gold_entities']),
        associations=len(p['associations']),dropped=p.get('dropped',0),**(contest.eval_mention_level([p],[d]) if d['gold_entities'] else {})) for p,d in zip(preds,docs)])
    return metrics,[contest.to_submission_record(d,p) for p,d in zip(preds,docs)]

