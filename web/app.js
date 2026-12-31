'use strict'
const $=q=>document.querySelector(q), $$=q=>Array.from(document.querySelectorAll(q)), main=$('#main'),modal=$('#modal')
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const icons={
 lab:'M8 3h8M10 3v6l-6 10q-1 2 2 2h12q3 0 2-2L14 9V3M8 14h8',
 book:'M12 6Q7 2 2 5v14q5-3 10 1 5-4 10-1V5q-5-3-10 1v14',
 graph:'M9 5a3 3 0 1 0 6 0 3 3 0 1 0-6 0M2 18a3 3 0 1 0 6 0 3 3 0 1 0-6 0M16 18a3 3 0 1 0 6 0 3 3 0 1 0-6 0M10 8l-4 7m8-7 4 7M8 18h8',
 settings:'M4 6h9m4 0h3M4 12h3m4 0h9M4 18h8m4 0h4M13 4v4h4V4zM7 10v4h4v-4zM12 16v4h4v-4z',
 person:'M8 8a4 4 0 1 0 8 0 4 4 0 1 0-8 0M4 21a8 7 0 0 1 16 0',
 history:'M3 12a9 9 0 1 1 2.5 6.2M3 5v7h6m3-5v6l3 2',
 paste:'M8 5H5v16h14V5h-3M9 3h6v4H9zM9 12h6M9 16h4',
 upload:'M12 15V3m-5 5 5-5 5 5M4 14v6h16v-6',
 download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
 dna:'M5 3c0 11 14 7 14 18M19 3C19 14 5 10 5 21M7 6h10M7 18h10M9 9h6M9 15h6',
 clinical:'M8 5H4v16h16V5h-4M8 3h8v4H8zM9 14h6m-3-3v6',
 next:'M9 5l7 7-7 7',back:'M20 12H4m7-7-7 7 7 7',arrow:'M4 12h16m-7-7 7 7-7 7',
 close:'M6 6l12 12M6 18 18 6',check:'M4 12l5 5L20 6',
 lock:'M5 10h14v11H5zM8 10V7a4 4 0 1 1 8 0v3M12 14v3',
 search:'M3 10a7 7 0 1 0 14 0 7 7 0 1 0-14 0m12 5 6 6',
 plus:'M12 4v16M4 12h16',fit:'M4 10V4h6M14 4h6v6M4 14v6h6M14 20h6v-6',
 terminal:'M4 6l6 6-6 6m9 0h7',play:'M6 3v18l14-9z',
 chart:'M4 19h16M6 15V9m6 6V4m6 11v-4'
}
const I=k=>k?`<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${icons[k]}"/></svg>`:''
const B=(id,label,icon='',cls='btn')=>`<button type="button" id="${id}" class="${cls}">${I(icon)}${label}</button>`
const field=(label,body)=>`<label class="field">${label}${body}</label>`
const input=(id,val='',type='text',extra='')=>`<input id="${id}" value="${esc(val)}" type="${type}" ${extra}>`
const sel=(id,options,value='')=>`<select id="${id}">${Object.entries(options).map(([k,v])=>`<option value="${esc(k)}" ${value===k?'selected':''}>${esc(v)}</option>`).join('')}</select>`
const table=(heads,rows)=>`<div class="scroll"><table><thead><tr>${heads.map(h=>`<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(row=>`<tr>${row.map(v=>`<td>${v??'—'}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`
const val=id=>$('#'+id)?.value??''
const bind=(id,fn,event='click')=>{let el=$('#'+id);if(el)el['on'+event]=async e=>{try{await fn(e)}catch(err){fail(err)}}}
let toastTimer,info,page='competition',step=1,files=[],preview,mode='auto',lastReport,options={},busy=false,network,query='',searchType='all',draft={},lastGraph
const labels={hpo:'PhenoX · HPO 表型',clinical:'Extractor · 八类实体与患者关联'}
const engines={dictionary:'本地词典',demo:'离线模拟',evalwatch:'evalwatch',phenox:'phenox_job',compare:'预测文件对比',gsc:'GSC+ 预测评测',DeepSeek:'DeepSeek'}
const apiEngines={DeepSeek:'DeepSeek'}
const concurrency={'1':'1 线程','2':'2 线程','4':'4 线程','8':'8 线程'}
function toast(t){clearTimeout(toastTimer);$('#toast').textContent=t;$('#toast').style.display='block';toastTimer=setTimeout(()=>$('#toast').style.display='none',3700)}
function fail(e){let msg=e.message||String(e),dest=modal.open?$('#dialogError'):$('#error');if(!dest)return toast(msg);dest.innerHTML=`<div class="error mt">${esc(msg)}</div>`;dest.scrollIntoView({block:'nearest'})}
async function api(route,args={}){
 const r=await fetch(route,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(args)})
 const obj=await r.json();if(obj.error)throw Error(obj.error);return obj.data
}
modal.addEventListener('close',()=>modal.querySelectorAll('input[type=password]').forEach(el=>el.value=''))
function popup(title,html){
 modal.innerHTML=`<div class="row spread mb"><h2>${title}</h2>${B('close','','close','close')}</div>${html}<div id="dialogError"></div>`
 bind('close',()=>modal.close());if(!modal.open)modal.showModal()
}
function resetSessionState(){files=[];mode='auto';draft={};step=1;lastGraph=preview=lastReport=null;options={};spaces={competition:newState(),clinical:newState()}}
function loginGate(){
 if(network){network.destroy();network=null}busy=false;page='login'
 $('#nav').innerHTML='';$('#tools').innerHTML=''
 main.innerHTML=`<section class="gate"><div class="panel gateCard"><div class="center gateBrand"><img src="logo.svg" width="52" alt=""><h1>登录 PhenoAtlas</h1><p>账号只保存在这台电脑上。登录后，评测记录与识别结果按账号分开保存。</p></div>
  <div class="col">${field('用户名',input('gateName','','text','autocomplete="username" placeholder="输入本机用户名"'))}${field('密码',input('gatePassword','','password','autocomplete="current-password" placeholder="输入密码"'))}
  <div class="row">${B('gateLogin','登录','','primary')+B('gateRegister','注册并登录')}</div>
  <small>第一次使用请先注册。程序只保存本机账号，不会上传用户名或密码。</small></div><div id="error"></div></div></section>`
 bind('gateLogin',()=>accountAction('login'))
 bind('gateRegister',()=>accountAction('register'))
 bind('gatePassword',e=>{if(e.key==='Enter')$('#gateLogin').click()},'keydown')
}
async function accountAction(action){
 const name=val('gateName').trim(),password=val('gatePassword')
 if(!name||!password)throw Error('请输入用户名和密码')
 info=await api('account',{action,name,password})
 if(info.user==='@local')throw Error('登录未成功，请重试')
 resetSessionState();modal.close();page='home';go('home');maybeDeepSeek()
}
function maybeDeepSeek(){if(info.user!=='@local'&&!info.api.DeepSeek)deepseekPrompt()}
function deepseekPrompt(){
 if(info.api.DeepSeek)return
 popup('配置 DeepSeek API Key',`<div class="col"><p>DeepSeek 用于中文病历抽取和文本识别。请填写你自己的 API Key；密钥会用 Windows 当前账户加密保存在本机，只发送给 DeepSeek 官方接口。</p>${field('DeepSeek API Key',input('onboardKey','','password','placeholder="sk-..." autocomplete="new-password"'))}<small>可在 <a href="https://platform.deepseek.com/api_keys" target="_blank" rel="noreferrer">DeepSeek 控制台</a> 获取。本地词典和 PhenoX 服务器评测不需要密钥，也可以以后在设置中配置。</small><div class="row spread">${B('onboardSkip','暂不配置')+B('onboardSave','保存密钥','check','primary')}</div></div>`)
 bind('onboardSkip',()=>modal.close())
 bind('onboardSave',async()=>{const key=val('onboardKey').trim();if(!key)throw Error('请输入 DeepSeek API Key');info=await api('settings',{config:info.config,DEEPSEEK:key});modal.close();toast('DeepSeek API Key 已保存')})
}
function askPassword(title,hint){
 return new Promise((resolve,reject)=>{
  popup(title,`<div class="col"><p>${esc(hint)}</p>${field('服务器密码',input('serverPw','','password','placeholder="输入服务器账号密码" autocomplete="current-password"'))}<div class="row spread">${B('pwCancel','取消')+B('pwOk','继续','check','primary')}</div></div>`)
  let settled=false
  const onClose=()=>{if(settled)return;settled=true;modal.removeEventListener('close',onClose);resolve(null)}
  modal.addEventListener('close',onClose)
  const finish=value=>{if(settled)return;settled=true;modal.removeEventListener('close',onClose);modal.close();resolve(value)}
  bind('pwCancel',()=>finish(null))
  bind('pwOk',()=>{const pw=val('serverPw');if(!pw)throw Error('请输入服务器密码');finish(pw)})
  $('#serverPw').focus()
 })
}
async function ensureServer(){
 info=await api('info')
 if(!info.config.host||!info.config.user)throw Error('请先打开设置 → PhenoX 服务器与 SSH，填写地址和用户，保存后再连接。')
 if(info.config.auth==='password'){
  const pw=await askPassword('连接 PhenoX 服务器',`服务器：${info.config.user}@${info.config.host}。当前设置为每次输入密码，密码不会保存。`)
  if(pw===null)throw Error('已取消服务器连接')
  await api('connect',{config:info.config,password:pw})
  return {mode:'password',password:pw}
 }
 let rejected=false
 if(info.sshKey){
  try{await api('connect',{config:info.config});return {mode:'key',password:null}}
  catch(e){if(!/认证失败|私钥|Permission denied|publickey|UNPROTECTED/i.test(e.message||''))throw e;rejected=true}
 }
 const pw=await askPassword('连接 PhenoX 服务器',`服务器：${info.config.user}@${info.config.host}。请输入服务器密码。自动模式会在本机创建或使用已有密钥对，只将公钥写入服务器。密码不会保存。`)
 if(pw===null)throw Error('已取消服务器连接')
 const res=await api('sshbootstrap',{password:pw,force:rejected})
 info=res.info
 if(res.mode==='password'){toast('私钥配置未成功，本次使用密码连接');return {mode:'password',password:pw}}
 toast('已配置本机 SSH 私钥，之后无需输入密码')
 return {mode:'key',password:null}
}
function saveFile(name,txt,type='text/plain'){
 let a=document.createElement('a');a.href=URL.createObjectURL(new Blob([txt],{type:type+';charset=utf-8'}));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),15000)
}
const jsonSave=(name,obj)=>saveFile(name,JSON.stringify(obj,null,2),'application/json')
function csv(name,rows){
 const keys=[...new Set(rows.flatMap(o=>Object.keys(o)))]
 const line=arr=>arr.map(v=>'"'+String(v??'').replace(/^[=+@\t\r-]/,c=>"'"+c).replaceAll('"','""')+'"').join(',')
 saveFile(name,'\ufeff'+[line(keys),...rows.map(r=>line(keys.map(k=>r[k])))].join('\r\n'),'text/csv')
}
async function readFiles(list){return Promise.all(Array.from(list).map(async f=>({name:f.name,content:await f.text()})))}
function pick(accept,callback,multiple=true){const el=$('#files');el.value='';el.multiple=multiple;el.accept=accept;bind('files',async()=>{if(el.files.length)await callback(await readFiles(el.files))},'change');el.click()}
const models={tagger:'PhenoTagger · bioformer',qwen:'Qwen2.5-7B-Instruct',r1:'DeepSeek-R1-Distill-Qwen-7B'}
const serverScripts={evalwatch:'evalwatch · 抽取与评测',phenox:'phenox_job · 抽取与报告',gsc:'evalwatch · GSC+ 预测文件评测',compare:'本机 · 已有预测对比',dictionary:'本机 · 小词典试跑'}
const newState=()=>({files:[],preview:null,options:{},report:null,step:1})
let spaces={competition:newState(),clinical:newState()}
function remember(){
 if(spaces[page])spaces[page]={files,preview,options,report:lastReport,step}
}
function restore(){
 if(!spaces[page])return
 ;({files,preview,options,report:lastReport,step}=spaces[page])
 mode=page==='clinical'?'clinical':'hpo'
}
function header(){
 $('#nav').innerHTML=[['home','','首页'],['competition','lab','PhenoX 评测'],['clinical','clinical','Extractor 竞赛'],['text','graph','文本识别与图谱']].map(([k,i,v])=>B('nav'+k,v,i,page===k?'on':'')).join('')
 $('#tools').innerHTML=B('history','<span>历史记录</span>','history','')+B('settings','<span>设置</span>','settings','')+B('account',info.user==='@local'?'登录':esc(info.user),'person','account')
 bind('home',()=>go('home'))
 for(let k of ['home','competition','clinical','text'])bind('nav'+k,()=>go(k))
 bind('settings',settings);bind('history',historyPage);bind('account',account)
}
function go(k){
 if(info.user==='@local')return loginGate()
 if(busy)return toast('任务正在运行，请等待完成')
 capture();remember();page=k;restore()
 if(network)network.destroy();network=null;header()
 if(spaces[k])competition();else if(k==='home')homePage();else textPage()
 window.scrollTo(0,0)
}
function shell(title,tools,body){
 main.innerHTML=`<section class="wrap workspace"><div class="pagehead row spread"><h1>${title}</h1><div class="row">${tools}</div></div>${body}</section>`
}
async function openServer(){
 const b=$('#server')
 if(b)b.disabled=true
 try{const auth=await ensureServer();toast(await api('terminal',auth.password?{password:auth.password}:{}))}finally{if(b)b.disabled=false}
}
function competition(){
 const h=page==='competition'
 const title=h?'PhenoX 表型评测':'Extractor 中文病历竞赛'
 const links=[step===3&&files.length?B('prev','返回配置','back','link'):'',lastReport&&step!==3?B('latest','查看报告','','link'):'',B('how','格式说明','book','link'),h?B('server','打开服务器终端','terminal','btn'):'' ].filter(Boolean).join('<i></i>')
 shell(title,links,'<div id="work"></div>')
 bind('how',help);bind('server',openServer)
 bind('prev',()=>{step=1;competition()})
 bind('latest',()=>{step=3;competition()})
 if(step===3&&lastReport)report(lastReport);else importPage()
}
function help(){
 popup('数据格式与评测规则',`<div class="col"><h3>PhenoX · HPO 表型</h3><p>PatientPheX 的 full_text 按段落 offset 复原，标注读取 identifier、offset、length。普通 JSON / JSONL 使用 doc_id、text 和 entities，实体包含 start、end、text、hpo。另支持块 TSV、纯文本与 Markdown。</p>${B('hpfile','下载 PhenoX 示例 JSON','download')}<h3>Extractor · 电子病历</h3><p>每行一条 JSON 或完整数组。支持 pmcid、patient_id、title、abstract、full_text 或 text。实体使用 id、type、text、offset、length，associations 通过 entity_id 与患者关联。支持症状、检查、化验、影像、药物、手术、解剖、疾病。</p>${B('cnfile','下载 Extractor 示例 JSONL','download')}<div class="hint">位置从 0 开始，end 不含结束字符。只含正文时可手动选择任务。两种标注请分批导入。</div></div>`)
 for(let [id,k] of [['hpfile','hpo'],['cnfile','clinical']])bind(id,()=>saveFile(info.samples[k].name,info.samples[k].content))
}
const accept='.json,.jsonl,.txt,.md,.tsv,.pubtator'
const isServer=()=>page==='competition'
function homePage(){
 function pane(key,h){
  const task=spaces[key],name=h?'PhenoX':'Extractor'
  return `<section class="desk ${key}" data-desk="${key}">
   <div class="row spread flow"><h2>${B('enter'+key,`<strong>${name}</strong> ${h?'文献表型评测':'病历竞赛'}${I('next')}`)}</h2>
   ${h?B('server','打开服务器终端','terminal','btn mini'):B('rules','竞赛格式','book','link')}</div>
   <p>${h?'PatientPheX 与 HPO 标注 · 服务器抽取与 evalwatch 评分':'中文病历 · 八类实体识别、患者关联与竞赛评分'}</p>
   <div class="drop" id="zone${key}">
    ${I(h?'lab':'clinical')}
    <h3>${h?'拖入文献或测试集':'拖入病历 JSON 或 JSONL'}</h3>
    <p>${h?'JSON、JSONL、TSV、PubTator、TXT、MD':'单条记录、JSON 数组或逐行记录'}</p>
    <div class="row">${B('choose'+key,'选择文件','upload','primary')+B('sample'+key,'载入示例')}</div>
   </div>
   <div class="row spread flow deskLinks">
    ${h?B('scripts','脚本与模型','','link')+B('gsc','GSC+ 预测评测','','link'):B('clinicalRun','DeepSeek 批量抽取','','link')+B('rescore','提交文件复评','','link')}
    ${B('template'+key,'下载模板','download','link')}
   </div>
   ${task.files.length||task.report?B('resume'+key,task.report?'查看上次报告':'继续处理 '+task.files.length+' 个文件','history','ghost mini'):''}
  </section>`
 }
 main.innerHTML=`<div class="wrap landing"><div class="desks">${pane('competition',true)}${pane('clinical',false)}</div>
 <section class="quick"><div class="row spread flow"><h2 class="row">${I('graph')}文本识别与图谱</h2>
 <div class="row">${B('quickPapers','打开标注文献','book','link')+B('moreText','完整编辑器','next','link')}</div></div>
 <div class="quickBody"><textarea id="quickText" placeholder="输入中文或英文文献正文。识别后，点击表型可查看来源文献或检索 PubMed。">${esc(draft.text)}</textarea>
 <div class="col">${sel('quickEngine',{...apiEngines,dictionary:'本地词典 · 同句关系'},draft.engine||(info.api.DeepSeek?'DeepSeek':'dictionary'))}
 ${B('quickRun','识别并生成关系图','graph','primary')}</div></div>
 <p id="quickTip"></p></section><div id="error"></div></div>`
 bind('server',openServer);bind('rules',help)
 bind('scripts',()=>{go('competition');step=1;competition();$('#engine').focus()})
 for(const key of ['competition','clinical']){
  const h=key==='competition',file=info.samples[h?'hpo':'clinical']
  const browse=()=>pick(h?accept:'.json,.jsonl,.txt',arr=>homeImport(arr,key))
  bind('zone'+key,e=>{if(!e.target.closest('button'))browse()})
  bind('choose'+key,browse)
  bind('sample'+key,()=>homeImport([file],key))
  bind('template'+key,()=>saveFile(file.name,file.content))
  for(const prefix of ['enter','resume'])bind(prefix+key,()=>go(key))
 }
 for(const [id,key,engine] of [['gsc','competition','gsc'],['clinicalRun','clinical','DeepSeek'],['rescore','clinical','compare']]){
  bind(id,()=>{go(key);step=1;competition();$('#engine').value=engine;$('#engine').dispatchEvent(new Event('change'))})
 }
 function quickTip(){
  $('#quickTip').textContent=val('quickEngine')==='dictionary'?'在本机匹配常见表型，连线表示同句出现。':'正文将发往 DeepSeek，请先脱敏。可在完整编辑器中指定 PMCID 或 PMID。'
 }
 quickTip()
 bind('quickEngine',()=>{draft.engine=val('quickEngine');quickTip()},'change')
 bind('quickText',()=>{draft.text=val('quickText');draft.lang=/[一-龥]/.test(draft.text)?'zh':'en';draft.pmcid=draft.pmid=''},'input')
 bind('moreText',()=>go('text'));bind('quickPapers',()=>{go('text');$('#papers').click()})
 bind('quickRun',()=>{if(!val('quickText').trim())throw Error('请先输入文献正文');draft.engine=val('quickEngine');go('text');$('#extract').click()})
}
async function homeImport(arr,key){
 if(!arr.length)return
 const data=await api('preview',{files:arr,mode:'auto'})
 const dest=data.mode==='hpo'?'competition':'clinical'
 if(!key||data.explicit)key=dest
 function apply(){
  if(modal.open)modal.close()
  go(key);reset();return addFiles(arr,true)
 }
 if(spaces[key].files.length){
  popup('替换已载入的文件',`<p>${key==='clinical'?'Extractor':'PhenoX'} 已载入 ${spaces[key].files.length} 个文件。替换输入不会删除历史报告。</p>${B('replace','替换并载入','','primary mt')}`)
  bind('replace',apply);return
 }
 return apply()
}
function importPage(){
 const h=isServer(),k=h?'hpo':'clinical',gsc=h&&options.engine==='gsc'
 const formats=gsc?'JSON、JSONL、TSV 或 PubTator':h?'PatientPheX、JSON、JSONL、TSV、TXT 或 MD':'病历 JSON 数组、单个对象或 JSONL'
 const title=gsc?'导入已有预测':h?'导入文献或测试集':'导入竞赛测试集'
 const opts=h?serverScripts:{DeepSeek:'DeepSeek · 八类实体与患者关联',demo:'离线演示 · 金标模拟',compare:'已有预测 · 本机评测'}
 $('#work').innerHTML=`<div class="bench"><div class="benchInput col">
 <div class="row spread flow"><h2>${title}</h2><div class="row">${!gsc?B(k,'载入示例','','link')+B('template','下载模板','download','link'):''}${files.length?B('clear','清空','','link'):''}</div></div>
 <div id="drop" class="drop ${files.length?'compact':''}"><h3>${files.length?'继续拖放文件':'拖放文件到此处'}</h3><p>${formats}</p><div class="row">${B('browse','选择文件','upload','primary')+B('paste','粘贴 JSON','','btn')}</div></div>
 <div id="filelist" class="row flow">${files.map((f,i)=>B('del'+i,esc(f.name)+' '+I('close'),'','ghost mini')).join('')}</div>
 <div id="preview"></div><div id="error"></div>
 </div><aside class="col options"><h2>${h?'脚本与模型':'批量抽取'}</h2>
 ${field(h?'运行脚本':'竞赛方式',sel('engine',opts,options.engine))}
 <div id="extra" class="col"></div>
 <div id="destination"></div>
 ${B('run',h?'开始检测':'开始批量抽取','play','primary')}
 ${h?`<div class="row spread">${B('checkServer','检测连接','','link')+B('configLink','服务器设置','settings','link')}</div><div id="checked" class="small"></div>`:B('configLink','模型设置','settings','link')}
 </aside></div>`
 function update(){
  const e=val('engine'),remote=h&&['evalwatch','phenox'].includes(e)
  let controls=''
  if(remote){
   controls=field('服务器模型',sel('model',models,options.model))
   if(options.model&&options.model!=='tagger')controls+=field('推理设备',sel('device',{auto:'自动选择空闲 GPU',cpu:'服务器 CPU · 较慢'},options.device))
  }
  if(gsc)controls=field('服务器金标',sel('gold',{test:'GSC+ test · 206 篇',dev:'GSC+ dev · 22 篇'},options.gold))
  if(e==='compare')controls=field('预测文件 · 按文档号匹配',input('pred','','file',`accept="${h?'.json,.jsonl,.tsv,.pubtator':'.json,.jsonl'}"`))
  if(e==='DeepSeek')controls=field('长文分块并行数',sel('threads',concurrency,options.threads||'2'))
  if(!gsc)controls+=field('处理篇数上限 · 0 表示全部',input('limit',options.limit??0,'number','min="0"'))
  $('#extra').innerHTML=controls
  for(const key of ['limit','gold','device','threads'])bind(key,()=>{options[key]=val(key)},'input')
  bind('model',()=>{options.model=val('model');update()},'change')
  let tip=remote?'数据通过 SSH 发往 PhenoX 服务器。PowerShell 实时显示原始输出，完成后保留服务器会话。':gsc?'只评测已有预测，跳过模型抽取。请使用与 GSC+ 对应的 PMID。':e==='DeepSeek'?'识别八类实体并关联患者。正文将发送至 DeepSeek API，请先脱敏。长文自动分块，按实际调用计费。':e==='demo'?'根据金标模拟预测，仅供演示。':e==='compare'?'在本机比对预测与金标。':'仅用于小范围本机试跑。'
  if(remote&&options.model&&options.model!=='tagger')tip+=' 该模型仅输出文本边界，不生成 HPO 编号，原脚本每篇最多读取前 6000 字符。'
  $('#destination').innerHTML=`<p class="tip">${tip}</p>`
  $('#run').innerHTML=I('play')+({compare:'开始对比',demo:'生成模拟结果',gsc:'评测预测文件',DeepSeek:'开始批量抽取'}[e]||'开始检测')
  $('#run').disabled=!preview
 }
 update()
 bind('configLink',settings)
 bind('checkServer',async()=>{const el=$('#checked');el.textContent='正在连接…';try{const auth=await ensureServer();el.textContent='SSH 连接成功（'+(auth.mode==='key'?'私钥':'密码')+'认证）'}catch(e){el.textContent=e.message}})
 bind('engine',()=>{
  const e=val('engine')
  if((e==='gsc')!==gsc){
   const old=options
   if(gsc){files=old.sourceFiles||[];options={...old.sourceOptions,engine:e,manual:true}}
   else{options={engine:e,sourceFiles:files,sourceOptions:old};files=[]}
   preview=null;lastReport=null;importPage();return
  }
  options.engine=e;options.manual=true;update()
 },'change')
 bind('drop',()=>pick(gsc?'.json,.jsonl,.tsv,.pubtator':h?accept:'.json,.jsonl,.txt',addFiles,!gsc))
 bind('paste',e=>{e.stopPropagation();popup('粘贴 JSON 或 JSONL',`<textarea id="pasted" rows="10" placeholder="粘贴对象、数组或多行 JSON"></textarea><div class="mt">${B('apply','导入数据','check','primary')}</div>`);$('#pasted').focus();bind('apply',()=>{const content=val('pasted');if(!content.trim())throw Error('请先粘贴数据');modal.close();return addFiles([{name:'clipboard.jsonl',content}])})})
 bind(k,()=>addFiles([info.samples[k]],true))
 bind('template',()=>saveFile(info.samples[k].name,info.samples[k].content))
 bind('clear',()=>{files=[];preview=lastReport=null;importPage()})
 files.forEach((f,i)=>bind('del'+i,()=>{files.splice(i,1);lastReport=preview=null;importPage()}))
 bind('run',async()=>{
  if(!preview)return
  const engine=val('engine'),predictions=$('#pred')?await readFiles($('#pred').files):[]
  if(engine==='compare'&&!predictions.length)throw Error('请选择预测文件')
  if(engine==='DeepSeek'&&!info.api.DeepSeek){deepseekPrompt();return}
  const limit=Number(val('limit'))
  if(limit<0||!Number.isInteger(limit))throw Error('请输入有效篇数')
  if(!gsc&&!preview.docs.some(d=>d.gold)&&['evalwatch','compare','demo'].includes(engine))throw Error(h?'没有金标，请选 phenox_job 抽取与报告。':'当前文件没有金标，不能模拟或对比。')
  await run({action:'competition',mode:k,engine,model:val('model'),device:val('device'),threads:val('threads')||2,gold:val('gold'),limit,files,predictions})
 })
 if(files.length)refreshPreview().catch(fail)
}
function reset(){step=1;files=[];preview=null;lastReport=null;options={};competition()}
async function addFiles(arr,replace=false){
 if(!arr.length)return
 if(options.engine!=='gsc'){
  const origin=page
  try{
   const result=await api('preview',{files:arr,mode:'auto'})
   if(page!==origin)return
   const route=result.mode==='hpo'?'competition':'clinical'
   if(result.explicit&&route!==origin){
    if(spaces[route].files.length){
     popup('检测到 '+labels[result.mode],`<p>该文件属于另一个任务。原任务已有输入，切换后可替换该入口的文件。</p>${B('route','切换并载入','','primary mt')}`)
     bind('route',()=>{modal.close();go(route);if(options.engine==='gsc')reset();return addFiles(arr,true)})
     return
    }
    go(route)
    if(options.engine==='gsc')reset()
    toast('已按标注格式切换至 '+labels[result.mode])
   }
  }catch(e){fail(e);return}
 }
 files=replace||options.engine==='gsc'?arr:[...files,...arr]
 step=1;lastReport=preview=null;competition()
}
async function refreshPreview(){
 const el=$('#preview'),gsc=options.engine==='gsc'
 el.innerHTML='<span class="spinner"></span>';$('#run').disabled=true
 try{
 const data=await api(gsc?'predictPreview':'preview',{files,mode:isServer()?'hpo':'clinical'})
 if($('#preview')!==el)return
 preview=data
 if(gsc){
  el.innerHTML=`<b class="green">${I('check')} 预测文件已就绪${data.records?' · '+data.records+' 篇':''}</b>`
 }else{
  const docs=data.docs,h=isServer(),gold=docs.reduce((n,d)=>n+d.gold,0),bad=docs.reduce((n,d)=>n+d.mismatches,0)
  if(h&&!options.manual){
   const next=gold?'evalwatch':'phenox'
   if(val('engine')!==next){options.engine=next;importPage();return}
  }
  el.innerHTML=`<div class="row spread mb"><h3>${esc(labels[data.mode])}</h3><b class="${bad?'muted':'green'}">${gold?'位置校验 '+(gold-bad)+' / '+gold:'仅正文 · 无金标'}</b></div>`+
  table(['文档号','字符数','金标实体',h?'位置不符':'金标关联','原文预览'],docs.map(d=>[esc(d.id),d.chars,d.gold,h?d.mismatches:d.associations,esc(d.preview)]))+
  `<p class="mt">${docs.length} 篇文档　·　${gold} 条金标${h?'':'　·　'+docs.reduce((n,d)=>n+d.associations,0)+' 条患者关联'}</p>`+
  (bad?`<div class="warn mt">${bad} 条标注与原文位置不符，请先核对正文与偏移。示例文档号 ${esc(docs.find(x=>x.mismatches).id)}</div>`:'')
 }
 $('#run').disabled=false
 }catch(e){if(el.isConnected){el.innerHTML='';fail(e)}}
}
const canImport=()=>!busy&&!modal.open&&(page==='home'||(!!spaces[page]&&step===1))
const acceptInput=(arr,key)=>page==='home'?homeImport(arr,key):addFiles(arr)
document.ondragover=e=>{e.preventDefault();if(canImport())(e.target.closest('.desk')?.querySelector('.drop')||$('#drop'))?.classList.add('drag')}
document.ondragleave=()=>$$('.drag').forEach(el=>el.classList.remove('drag'))
document.ondrop=async e=>{e.preventDefault();document.ondragleave();if(canImport())await acceptInput(await readFiles(e.dataTransfer.files),e.target.closest('.desk')?.dataset.desk)}
document.onpaste=async e=>{if(canImport()&&!e.target.matches('input,textarea')){if(e.clipboardData.files.length)await acceptInput(await readFiles(e.clipboardData.files));else if(e.clipboardData.getData('text').trim().match(/^[\[{]/))await acceptInput([{name:'clipboard.jsonl',content:e.clipboardData.getData('text')}])}}
async function run(p){
 if(busy)return
 if(p.action==='competition'&&['gsc','evalwatch','phenox'].includes(p.engine)){
  const auth=await ensureServer();if(auth.password)p.password=auth.password
 }
 await api('start',p);busy=true;modal.close()
 if(network)network.destroy();network=null
 main.innerHTML=`<section class="wrap box mt"><h2 class="row"><span class="spinner"></span> 正在运行 · ${esc(engines[p.engine]||p.engine)}${models[p.model]?' · '+esc(models[p.model]):''}</h2><pre id="logs">正在准备数据…</pre><div id="out"></div></section>`
 try{
 while(true){
 const j=await api('status')
 $('#logs').textContent=j.log.join('\n')||'正在等待引擎响应…';$('#logs').scrollTop=$('#logs').scrollHeight
 if(j.done){
 busy=false
 if(j.error)throw Error(j.error)
 let r=j.result
 if(p.action==='competition'){header();lastReport=r;step=3;competition()}
 else if(p.action==='extract'){lastGraph={record:r.record};await openGraph(lastGraph)}
 else if(p.action==='generate'||p.action==='translate'){if(p.action==='generate')draft.text=r.content;textPage();if(p.action==='translate'){popup('中文译文',`<textarea rows="14" readonly>${esc(r.content)}</textarea><div class="mt">${B('use','填入编辑区','','primary')}</div>`);bind('use',()=>{$('#text').value=r.content;modal.close();count()})}}
 else{$('#out').innerHTML=`<pre>${esc(JSON.stringify(r,null,2))}</pre><div class="row">${B('return','返回','back')+B('export','下载报告','download','primary')}</div>`;bind('export',()=>jsonSave('report.json',r));bind('return',()=>go(page))}
 break
 }
 await new Promise(res=>setTimeout(res,550))
 }
 }catch(e){const out=$('#out');if(!out)throw e;out.innerHTML=`<div class="error mb">${esc(e.message)}</div><div class="row">${B('return','返回修改','back')+B('configLink','服务设置','settings')}</div>`;bind('return',()=>go(page));bind('configLink',settings)}
 finally{busy=false}
}
const score=x=>typeof x==='number'?x.toFixed(4):'—'
const stats=obj=>`<div class="stats">${Object.entries(obj).map(([k,v])=>`<div><span>${esc(k)}</span><strong>${esc(v)}</strong></div>`).join('')}</div>`
function consoleView(r){
 const entries=r.log||[]
 const sections=['文件指纹','原始计数','官方 evaluate.py','独立复算','逐篇明细','原文高亮预览','手工核对命令']
 const jumps=sections.map(label=>[label,entries.findIndex(line=>line.trimStart().startsWith(label))]).filter(x=>x[1]>=0)
 popup('PowerShell · '+esc(engines[r.meta.engine])+' 服务器输出',`<div id="consoleView">
 <div class="row flow mb">${jumps.map(([label,i])=>B('jump'+i,label,'','link')).join('')}${B('saveLogs','保存日志','download','btn mini')}</div>
 <pre id="consoleText" tabindex="0">${entries.map((line,i)=>`<span id="line${i}" class="${line.match(/^(PS >|SSH |PowerShell)/)?'command':line.match(/^(═|─|【)/)?'separator':''}">${esc(line)}</span>`).join('\n')}</pre></div>`)
 for(const [,i] of jumps)bind('jump'+i,()=>$('#line'+i).scrollIntoView({block:'start'}))
 bind('saveLogs',()=>saveFile(r.meta.engine+'.log',entries.join('\r\n')))
}
function report(r){
 const m=r.metrics,h=r.mode==='hpo',engine=r.meta.engine,sub=r.submission||[],rows=m.per_doc||[]
 let values=h?{'F1 · Strict':score(m.strict?.F1),'F1 · Relaxed':score(m.relaxed?.F1),'预测实体':m.pred_entities,'金标实体':m.gold_entities,'总篇数':m.docs}:{'综合得分':score(m.score),'实体 F1':score(m.mention?.f1),'文档 F1':score(m.document?.f1),'关联 Micro-F1':score(m.assoc?.micro.f1),'关联 Macro-F1':score(m.assoc?.macro_f1)}
 if(m.mentions_only)values={'文本边界 F1':score(m.span_exact?.F1),'预测实体':m.pred_entities,'篇数':m.docs}
 if(!h)values={...values,'预测实体':m.pred_entities,'预测关联':sub.reduce((n,v)=>n+v.associations.length,0)}
 let metrics=h?[['Strict',m.strict],['Relaxed',m.relaxed]]:[['实体 · 严格',m.mention],['实体 · 宽松',m.mention_loose],['文档 · 严格',m.document],['文档 · 宽松',m.document_loose],['关联 · Micro',m.assoc?.micro],...Object.entries(m.assoc?.per_type||{})]
 let per=metrics.filter(e=>e[1]).map(([k,x])=>[esc(k),score(x.P??x.precision),score(x.R??x.recall),score(x.F1??x.f1),x.tp,x.fp,x.fn])
 let note=engine==='demo'?'离线模拟 · 由金标生成，不代表模型能力。':h&&['dictionary','compare'].includes(engine)?'本地评测 · Strict 比较边界和 HPO 编号，Relaxed 只比较边界。与服务器 evalwatch 口径不同。':h?'指标采用服务器返回值。':'严格按类型和位置匹配，宽松按类型和文本匹配。宽松综合得分 '+score(m.score_loose)
 if(!per.length)note='本次仅抽取，未计算分数。'
 if(m.mentions_only)note='该服务器模型仅抽取文本，不生成 HPO 编号。逐篇明细沿用服务器输出，HPO 匹配分数不代表边界识别能力。'
 if(!h&&r.docs.some(d=>d.mismatches?.length))note='该批次存在位置不符的标注，分数不可用于比较。'
 if(h&&engine==='evalwatch'&&!m.mentions_only)note='evalwatch · 总分按去嵌套后的 NEN 计算。逐篇表按服务器原始明细显示，统计口径可能不同。'
 $('#work').innerHTML=`<div class="col"><div class="row spread"><div><h2>${labels[r.mode]}</h2><p class="mt">${esc(engines[engine])}${models[r.model]?' · '+esc(models[r.model]):''}　/　${esc(r.meta.time)}　/　${r.meta.seconds} 秒</p></div>${B('reset','新建任务','plus','primary')}</div>
 <div class="${engine==='demo'?'warn':'hint'}">${note}</div>${stats(per.length?values:{'预测实体':m.pred_entities,...(h?{}:{'患者关联':values['预测关联']}),'总篇数':m.docs})}
 <div class="row flow">${(['gsc','evalwatch','phenox'].includes(engine)?B('consoleLog','完整终端输出','terminal','primary'):'')+(!h?B('submission','提交文件 JSONL','download','primary')+B('full','完整结果 JSONL','download'):'')+B('report','报告 JSON','download')+(sub.length?(h?B('submission','预测 JSONL','download'):'')+B('entitycsv','实体 CSV','download'):'')+(rows.length?B('doccsv','逐篇 CSV','download'):'')}</div>
 ${per.length?`<details><summary>精确率、召回率与分项指标</summary>${table(['口径','Precision','Recall','F1','TP','FP','FN'],per)}</details>`:''}
 <h3>逐篇明细</h3>${table(['文档','金标','预测',...(h?[]:['患者关联','未定位']),'TP','FP','FN','F1',''],rows.map((d,i)=>[esc(d.doc_id),d.gold,d.pred,...(h?[]:[d.associations,d.dropped]),d.tp,d.fp,d.fn,score(d.f1),sub.length?B('detail'+i,'查看标注','','link'):'']))}
 <details class="joblog" open><summary>运行日志</summary><pre>${esc(r.log.join('\n'))}</pre></details></div>`
 bind('consoleLog',()=>consoleView(r))
 bind('reset',reset);bind('report',()=>jsonSave('metrics.json',{...m,run:r.meta}))
 bind('full',()=>saveFile('contest_result.jsonl',sub.map((v,i)=>JSON.stringify({...v,title:r.docs[i].title,associations:v.associations.map(a=>({...a,entity_text:v.entities.find(e=>e.id===a.entity_id)?.text}))})).join('\n')+'\n'))
 bind('doccsv',()=>csv('documents.csv',rows));bind('submission',()=>saveFile(engine==='demo'?'demo_predictions.jsonl':h?'predictions.jsonl':'submission.jsonl',sub.map(o=>JSON.stringify(o)).join('\n')+'\n'))
 bind('entitycsv',()=>csv('entities.csv',sub.flatMap(d=>d.entities.map(e=>(h?{doc_id:d.doc_id,...e}:{pmcid:d.pmcid,patient_id:d.patient_id,...e})))))
 rows.forEach((row,i)=>bind('detail'+i,()=>{
 const d=r.docs.find(d=>d.pmcid==row.doc_id),pred=sub.find(d=>(d.pmcid??d.doc_id)==row.doc_id)
 const entities=pred?.entities||[]
 const origin={pmcid:d?.source_pmc,pmid:d?.pmid}
 function entitiesTable(arr){return table(['实体','类型 / 编号','起始','结束'],arr.map(e=>[h?paperLink(origin,e.text):esc(e.text),esc(e.type||e.hpo),e.offset??e.start,e.end??e.offset+e.length]))}
 function associations(arr){return table(['患者','实体','关系'],arr.map(a=>[esc(a.patient_id),esc(a.entity_text||entities.find(e=>e.id===a.entity_id)?.text),esc(a.relation_type)]))}
 const gold=d?.gold_entities||[],links=pred?.associations||[]
 popup('文档 '+esc(row.doc_id),`<div class="col" id="docDetail">${h?`<div class="row">${sourceLinks(origin)}<p>点击表型${origin.pmcid||origin.pmid?'查看原文':'检索相关文献'}</p></div>`:''}
 <div class="grid"><div class="col"><h3>预测实体 · ${entities.length}</h3>${entitiesTable(entities)}</div>
 ${h?`<div class="col"><h3>金标 · ${gold.length}</h3>${gold.length?entitiesTable(gold):'<p>本篇未提供金标</p>'}</div>`:`<div class="col"><h3>患者关联 · ${links.length}</h3>${associations(links)}</div>`}</div>
 <h3>原文</h3><div class="hint articleBody">${esc(d?.text)}</div>
 ${!h&&gold.length?`<details><summary>核对金标与患者关联</summary><div class="grid mt">${entitiesTable(gold)}${associations(d.gold_associations_resolved||[])}</div></details>`:''}</div>`)
 }))
}

function capture(){
 if(!$('#text'))return
 draft={text:val('text'),lang:val('lang'),threads:val('threads'),engine:val('textEngine'),pmcid:val('pmcid'),pmid:val('pmid'),prompt:val('prompt'),size:val('size')}
}
function count(){let t=val('text');$('#count').textContent=Array.from(t).length+' 字符　·　'+(t.trim()?t.trim().split(/\s+/).length:0)+' 词'}
function textPage(){
 shell('文本识别与图谱',B('papers','打开标注文献','book','link')+B('example','填入示例','','link')+B('txtfile','导入 TXT','upload','link')+B('empty','清空','','link'),`<div class="pad"><div class="editor"><div class="col">
 <textarea id="text" placeholder="在此粘贴中文或英文摘要、病历、文献正文…">${esc(draft.text)}</textarea>
 <div class="row spread"><small id="count"></small>${lastGraph?B('reopen','上次关系图','graph','link'):''}</div>
 <div class="grid">${field('PMCID（可选）',input('pmcid',draft.pmcid))+field('PMID（可选）',input('pmid',draft.pmid))}</div>
 </div><aside class="col"><h3 class="row gap">${I('graph')} 表型与关系抽取</h3>
 ${field('识别引擎',sel('textEngine',{...apiEngines,dictionary:'本地词典 · 同句关系'},draft.engine||(info.api.DeepSeek?'DeepSeek':'dictionary')))}
 <div class="grid">${field('文本语言',sel('lang',{en:'英文',zh:'中文'},draft.lang))+field('并行处理',sel('threads',{...concurrency,10:'10 线程',15:'15 线程',20:'20 线程'},draft.threads||'1'))}</div>
 <div id="modelTip"></div>${B('extract','识别并生成关系图','graph','primary')+B('translate','翻译为中文','','btn')}
 <details><summary>生成测试文献</summary>${field('目标字 / 词数',input('size',draft.size||300,'number','min="50" max="10000"'))}${B('generate','生成并填入','','ghost mt')}</details>
 </aside></div><div id="error"></div><details class="mt"><summary>自定义抽取提示词</summary><p class="mt">保留 {text} 作为正文占位符。留空使用当前语言的默认模板。</p><textarea id="prompt" rows="5">${esc(draft.prompt)}</textarea>${B('currentPrompt','载入当前模板','','link mt')}</details></div>`)
 function tip(){
 const local=val('textEngine')==='dictionary'
 $('#modelTip').innerHTML=local?'<div class="hint">本地匹配常见表型和患者词。连线仅表示同句出现。完整语义关系抽取请选择在线模型。</div>':`<div class="hint">正文将发送至 ${esc(val('textEngine'))}，可能产生费用。请先脱敏。${!info.api[val('textEngine')]?B('setApi','配置密钥','','link'):''}</div>`
 bind('setApi',deepseekPrompt);$('#translate').disabled=$('#generate').disabled=local
 }
 bind('textEngine',tip,'change');tip();count()
 bind('text',count,'input');bind('empty',()=>{$('#text').value='';count()})
 bind('txtfile',()=>pick('.txt,.md',arr=>{$('#text').value=arr.map(f=>f.content).join('\n\n');count()}))
 bind('papers',async()=>{
 const papers=await api('library')
 popup('已标注文献',`<div class="col">${papers.map((p,i)=>B('paper'+i,(p.pmcid?'PMC'+esc(p.pmcid):'本地')+'　'+esc(p.title),'','link break')).join('')}<p>将 PatientPheX JSON 放入数据目录下的 test_data 文件夹即可添加文献。</p>${B('folder','打开数据目录','book')}</div>`)
 bind('folder',()=>api('folder'))
 papers.forEach((p,i)=>bind('paper'+i,()=>{modal.close();return openGraph({key:p.key})}))
 })
 bind('example',()=>{$('#text').value=val('lang')==='zh'?'患者自幼有发育迟缓、肌张力低下及脊柱侧弯。检查提示肝大。':'A 3-year-old boy presented with seizures, hypotonia and developmental delay. A second patient had short stature and scoliosis.';count()})
 bind('currentPrompt',async()=>{$('#prompt').value=await api('template',{lang:val('lang')})})
 bind('reopen',()=>openGraph(lastGraph))
 for(let action of ['extract','translate','generate'])bind(action,async()=>{capture();if(action!=='generate'&&!draft.text.trim())throw Error('请先输入文本');if(action==='extract'&&draft.prompt&&!draft.prompt.includes('{text}'))throw Error('模板应包含 {text}');if(apiEngines[draft.engine]&&!info.api[draft.engine]){deepseekPrompt();return}await run({...draft,action})})
}
const colors={Phenotype:['表型','#ffedb9','#e5aa31'],Gene:['基因','#cdeeea','#30a599'],Patient:['患者','#dbe8ff','#5081d4'],Disease:['疾病','#ffdcd7','#e77c73'],Variant:['变异','#e8dfff','#9d7cd1'],Other:['其他','#e2e9ef','#8da4b7']}
const tone=t=>colors[t]||colors.Other
const siteNames={pmc:'PMC',pubmed:'PubMed',europepmc:'Europe PMC',scholar:'Google Scholar'}
function sourceIds(data){
 const pmc=String(data?.pmcid||'').trim().match(/^(?:PMC)?(\d+)$/i)?.[1]
 const pm=String(data?.pmid||'').trim().match(/^(?:PMID\s*:?\s*)?(\d+)$/i)?.[1]
 return {pmc,pm}
}
function linkPrefs(){return info?.prefs||{site:'auto',fragment:true}}
function articleUrl(site,ids,word){
 const frag=base=>linkPrefs().fragment&&word?base+'#:~:text='+encodeURIComponent(String(word).trim()).replaceAll('-','%2D'):base
 if(site==='pmc'&&ids.pmc)return frag(`https://pmc.ncbi.nlm.nih.gov/articles/PMC${ids.pmc}/`)
 if(site==='pubmed'&&ids.pm)return frag(`https://pubmed.ncbi.nlm.nih.gov/${ids.pm}/`)
 if(site==='europepmc'){
  if(ids.pmc)return `https://europepmc.org/article/PMC/PMC${ids.pmc}`
  if(ids.pm)return `https://europepmc.org/article/MED/${ids.pm}`
 }
 return ''
}
function searchUrl(site,ids,word){
 const q=ids.pmc?'PMC'+ids.pmc:ids.pm?'PMID '+ids.pm:String(word||'').trim()
 if(site==='pmc')return 'https://pmc.ncbi.nlm.nih.gov/?term='+encodeURIComponent(q)
 if(site==='europepmc')return 'https://europepmc.org/search?query='+encodeURIComponent(q)
 if(site==='scholar')return 'https://scholar.google.com/scholar?q='+encodeURIComponent(q)
 return 'https://pubmed.ncbi.nlm.nih.gov/?term='+encodeURIComponent(q)
}
function siteUrl(site,ids,word){return articleUrl(site,ids,word)||searchUrl(site,ids,word)}
function preferredSite(ids){const s=linkPrefs().site||'auto';return s==='auto'?(ids.pmc?'pmc':ids.pm?'pubmed':'pubmed'):s}
function sourceLinks(p){
 const ids=sourceIds(p)
 return (ids.pmc?`<a target="_blank" rel="noreferrer" href="https://pmc.ncbi.nlm.nih.gov/articles/PMC${ids.pmc}/">PMC${ids.pmc} ↗</a>`:'')+(ids.pm?`<a target="_blank" rel="noreferrer" href="https://pubmed.ncbi.nlm.nih.gov/${ids.pm}/">PMID ${ids.pm} ↗</a>`:'')
}
function paperUrl(data,word){
 const ids=sourceIds(data),site=preferredSite(ids)
 return siteUrl(site,ids,word)
}
function paperLink(data,word,label=word){
 if(!word)return ''
 const ids=sourceIds(data),site=preferredSite(ids)
 const kind=articleUrl(site,ids,word)?'定位文献':'检索表型'
 return `<a class="source-term" target="_blank" rel="noopener noreferrer" href="${esc(siteUrl(site,ids,word))}" title="${esc(kind+' · '+siteNames[site]+' · '+word)}">${esc(label)}</a>`
}
function siteLinkList(data,word){
 const ids=sourceIds(data)
 return Object.entries(siteNames).map(([site,name])=>`<a target="_blank" rel="noreferrer" href="${esc(siteUrl(site,ids,word))}" title="打开 ${esc(name)}">${esc(name)}</a>`).join(' · ')
}
function termLink(n,data){
 if(n.type==='Patient')return esc(n.identifier)
 return paperLink(data,n.label,n.identifier||n.label)
}
function loadVis(){
 if(window.vis)return Promise.resolve()
 return new Promise((ok,no)=>{let s=document.createElement('script');s.src='vis-network.min.js';s.onload=ok;s.onerror=()=>no(Error('图谱组件加载失败'));document.head.appendChild(s)})
}
async function openGraph(request){
 capture();if(network)network.destroy();network=null
 let back=()=>go(page)
 main.innerHTML=`<section class="wrap box mt">${B('back','返回','back')}<div class="loading">正在生成关系图…</div><div id="error"></div></section>`;bind('back',back)
 let start=$('#back')
 const [data]=await Promise.all([api('graph',request),loadVis()])
 if(!start.isConnected)return
 const g=data.graph,byId=new Map(g.nodes.map(n=>[n.id,n])),types=[...new Set(g.nodes.map(n=>n.type))],on=new Set(types)
 const counts=t=>g.nodes.filter(n=>n.type===t).length
 let rec=request.record
 if(rec?.provider==='dictionary')g.document.title='文本识别结果 · 本地词典（连线仅表示同句出现）'
 main.innerHTML=`<section class="reader col">
 <div class="row spread">${B('back','返回文本识别','back','link')}<div class="row small">${sourceLinks(data)}<span>${data.synced?'Neo4j 已同步':'本地数据 · Neo4j 未同步'}</span>${B('sync','重试同步','','link')}</div></div>
 <h2>${esc(g.document.title||'标注文献')}</h2>
 <div class="row flow gap">${types.map((t,i)=>B('filter'+i,esc(tone(t)[0])+' '+counts(t),'','filter').replace('<button',`<button style="--tone:${tone(t)[1]};--border:${tone(t)[2]}"`)).join('')}<div class="flex"></div>${(rec?'':B('toContest','导入竞赛评测','','link')+B('toText','识别全文','','link'))+B('statistics','实体统计','chart','btn mini')+B('export','下载结果','download','primary mini')}</div>
 ${g.document.diagnostics.length?`<details><summary>有 ${g.document.diagnostics.length} 条标注或关系未能匹配</summary><div class="hint mt">${esc(g.document.diagnostics.join('\n'))}</div></details>`:''}
 ${rec?.provider==='DeepSeek'&&!rec.relations.length?'<div class="hint">DeepSeek 未返回实体关系，仅显示已识别的实体。可返回文本识别页检查原文或调整提示词。</div>':''}
 <div class="reading"><div class="box"><div class="row spread mb"><h3>标注原文</h3><small>点击表型打开来源文献并联动图谱</small></div><div class="prose"></div></div>
 <div class="box"><div class="row spread mb"><h3>${I('graph')}　表型关系图</h3><div class="row gap">${B('minus','−','','btn mini')+B('plus','','plus','btn mini')+B('fit','适配全图','fit','btn mini')}</div></div>
 <div id="network"></div></div></div><div class="box" id="focus"></div>
 <details><summary>实体索引与关系明细　·　${g.nodes.length} 个节点 / ${g.edges.length} 条关系</summary><div class="grid mt">${table(['实体','类别','标准编号'],g.nodes.map((n,i)=>[B('node'+i,esc(n.label),'','link'),esc(tone(n.type)[0]),termLink(n,data)]))}${table(['起点','关系','终点'],g.edges.map(e=>[esc(byId.get(e.from)?.label),esc(e.type),esc(byId.get(e.to)?.label)]))}</div></details>
 <div id="error"></div></section>`
 window.scrollTo(0,0);bind('back',back);bind('sync',()=>openGraph(request))
 bind('toContest',()=>{go('competition');reset();return addFiles([{name:data.pmcid+'.json',content:JSON.stringify(data.raw)}],true)})
 bind('toText',()=>{draft={text:g.document.text,pmcid:data.pmcid,pmid:data.pmid,lang:'en'};go('text')})
 bind('export',()=>exportsPage(data,rec))
 bind('statistics',()=>popup('实体统计',`<div class="col">${stats({'实体节点':g.nodes.length,'原文提及':g.mentions.length,'关系':g.edges.length})}${types.map(t=>`<div>${tone(t)[0]}　${counts(t)}<div class="barstat"><i style="width:${counts(t)/g.nodes.length*100}%;background:${tone(t)[2]}"></i></div></div>`).join('')}</div>`))
 let timeout
 function focus(id,fromText=false){
  let n=byId.get(id);if(!n||!on.has(n.type))return
  clearTimeout(timeout);$$('mark.hit').forEach(m=>m.classList.remove('hit'))
  const marks=$$('mark').filter(m=>m.dataset.id===id)
  const pane=$('.prose'),mid=pane.getBoundingClientRect().top+pane.clientHeight/2
  const hit=marks.sort((a,b)=>Math.abs(a.getBoundingClientRect().top-mid)-Math.abs(b.getBoundingClientRect().top-mid))[0]
  if(hit&&!fromText)pane.scrollBy({top:hit.getBoundingClientRect().top-mid,behavior:'smooth'})
  marks.forEach(m=>m.classList.add('hit'));timeout=setTimeout(()=>marks.forEach(m=>m.classList.remove('hit')),5000)
  network.selectNodes([id]);if(fromText)network.focus(id,{scale:1.12,animation:true})
  let linked=g.edges.filter(e=>e.to===id||e.from===id)
  $('#focus').innerHTML=`<div class="row flow"><b>${esc(n.label)}</b>${termLink(n,data)}<span>${tone(n.type)[0]} · 原文 ${marks.length} 处 · ${linked.length} 条关系</span></div><div class="sitelinks">打开：${siteLinkList(data,n.label)}</div><p class="break">${esc(n.aliases.join(' / '))}</p>`
 }
 function render(){
 const nodes=g.nodes.filter(n=>on.has(n.type)),ids=new Set(nodes.map(n=>n.id))
 const edges=g.edges.filter(e=>ids.has(e.from)&&ids.has(e.to))
 let t=Array.from(g.document.text),html='',pos=0
 for(const m of g.mentions){
  if(!ids.has(m.node_id)||m.start<pos)continue
  const n=byId.get(m.node_id),[,bg,fg]=tone(n.type)
  html+=esc(t.slice(pos,m.start).join(''))+`<mark data-id="${n.id}" style="--tone:${bg};--border:${fg}" title="${esc(n.identifier)}">${n.type==='Phenotype'?paperLink(data,t.slice(m.start,m.end).join('')):esc(t.slice(m.start,m.end).join(''))}</mark>`
  pos=m.end
 }
 $('.prose').innerHTML=(html+esc(t.slice(pos).join(''))).replace(/\n{3,}/g,'\n\n')
 $$('mark').forEach(m=>m.onclick=()=>focus(m.dataset.id,true))
 if(network){network.destroy();network=null}
 $('#focus').innerHTML=`<p>${nodes.length} 个实体节点　·　${edges.length} 条关系　　${edges.length?'点击节点定位原文，拖动节点调整布局。':'当前没有可连接的关系。'}</p>`
 if(!nodes.length){$('#network').innerHTML='<div class="loading">没有可见的实体节点</div>';return}
 $('#network').innerHTML=''
 const linked=new Set(edges.flatMap(e=>[e.from,e.to]))
 const hubs=nodes.filter(n=>n.type==='Patient'&&linked.has(n.id))
 const leaves=nodes.filter(n=>n.type!=='Patient'&&linked.has(n.id))
 const isolated=nodes.filter(n=>!linked.has(n.id))
 const layout=new Map()
 if(nodes.length>=15&&hubs.length&&leaves.length>0){
  const perSide=Math.ceil(leaves.length/2)
  const height=Math.max(400,(perSide-1)*49)
  hubs.forEach((n,i)=>layout.set(n.id,{x:0,y:height*((i+1)/(hubs.length+1)-.5)}))
  leaves.forEach((n,i)=>{
   const fraction=Math.floor(i/2)/Math.max(1,perSide-1)
   layout.set(n.id,{x:(i%2?1:-1)*(215+85*Math.sin(fraction*Math.PI)),y:height*(fraction-.5)})
  })
  isolated.forEach((n,i)=>layout.set(n.id,{x:(i%4-1.5)*197,y:height/2+88+Math.floor(i/4)*53}))
 }
 const compact=layout.size>0
 const graphNodes=nodes.map(n=>{
  const title=document.createElement('span');title.textContent=n.label+' '+n.identifier
  return {id:n.id,title,label:n.label.length>17?n.label.slice(0,16)+'…':n.label,...layout.get(n.id),
   shape:compact||n.type==='Patient'?'box':'dot',size:13,
   color:{background:tone(n.type)[1],border:tone(n.type)[2],highlight:{background:tone(n.type)[1],border:'#2059d4'}}}
 })
 network=new vis.Network($('#network'),{nodes:graphNodes,edges:edges.map(e=>({...e,arrows:'to',label:edges.length<12?({co_occurs:'同句出现',suffer:'患者表型'}[e.type]||e.type):''}))},
  {layout:{randomSeed:37},interaction:{hover:true,tooltipDelay:180},nodes:{borderWidth:1.6,font:{face:'Segoe UI',size:compact?18:16,color:'#173053'},margin:9},
   edges:{color:'#82a2c4',width:1.7,smooth:false,font:{size:13},arrows:{to:{enabled:true,scaleFactor:.55}}},
   physics:compact?false:{solver:'barnesHut',barnesHut:{springLength:155,avoidOverlap:.5},stabilization:{iterations:180}}})
 const instance=network
 instance.once('stabilizationIterationsDone',()=>{if(network===instance){instance.setOptions({physics:false});instance.fit()}})
 instance.on('click',e=>{
  if(!e.nodes.length)return
  const n=byId.get(e.nodes[0])
  focus(n.id)
  if(n.type==='Phenotype')window.open(paperUrl(data,n.label),'_blank','noopener,noreferrer')
 })
 }
 types.forEach((t,i)=>bind('filter'+i,()=>{if(on.has(t))on.delete(t);else on.add(t);$('#filter'+i).classList.toggle('off',!on.has(t));render()}))
 g.nodes.forEach((n,i)=>bind('node'+i,()=>{if(!on.has(n.type))return toast('请先开启此类型筛选');$('.reading').scrollIntoView();focus(n.id,true);if(n.type==='Phenotype')window.open(paperUrl(data,n.label),'_blank','noopener,noreferrer')}))
 bind('fit',()=>network?.fit({animation:true}));for(let k of ['plus','minus'])bind(k,()=>network?.moveTo({scale:network.getScale()*(k==='plus'?1.25:.8)}))
 render()
}
function exportsPage(data,rec){
 let g=data.graph
 popup('导出结果',`<div class="col">${B('raw','完整结果 JSON','download')+B('graph','关系图 JSON','download')+B('entities','实体 CSV','download')+B('relations','关系 CSV','download')}${rec?`<div class="grid">${field('PMCID',input('outPMC',rec.pmcid))+field('PMID',input('outPM',rec.pmid))}</div>${B('delivery','生成标注 JSON','download','primary')}`:''}</div>`)
 bind('raw',()=>jsonSave('result.json',data.raw));bind('graph',()=>jsonSave('graph.json',g))
 bind('entities',()=>csv('entities.csv',data.raw.entities||g.nodes))
 bind('relations',()=>csv('relations.csv',rec?.relations||g.edges.map(e=>({head:g.nodes.find(n=>n.id===e.from)?.label,type:e.type,tail:g.nodes.find(n=>n.id===e.to)?.label}))))
 bind('delivery',async()=>jsonSave('annotation.json',await api('delivery',{...rec,pmcid:val('outPMC'),pmid:val('outPM')})))
}

async function historyPage(){
 if(busy)return toast('当前任务运行中')
 const rows=await api('history')
 popup('历史记录',rows.length?table(['任务','时间','引擎',''],rows.map((r,i)=>[esc(r.title.slice(0,22)),esc(r.time),esc(engines[r.engine]),B('open'+i,'查看','','link')])):'<p>暂无记录，完成评测或文本识别后将在此保存。</p>')
 rows.forEach((row,i)=>bind('open'+i,async()=>{
 const r=await api('report',{id:row.id})
 modal.close();capture()
 if(row.action==='competition'){remember();page=r.mode==='clinical'?'clinical':'competition';restore();lastReport=r;step=3;header();competition()}
 else{remember();page='text';header();draft={...r.record,engine:r.record.provider};lastGraph={record:r.record};await openGraph(lastGraph)}
 }))
}
function settings(){
 const c=info.config
 let names={host:'服务器地址',port:'SSH 端口',user:'SSH 用户',python:'评测 Python 命令',model_python:'R1 / Qwen Python 路径',remote_dir:'远程项目目录',key:'私钥路径（留空自动生成）',threshold:'识别阈值（0 – 1）',workers:'并行数',qwen_path:'Qwen 模型目录（可选）',r1_path:'R1 模型目录（可选）',gsc_dev:'GSC+ dev 金标路径（可选）',gsc_test:'GSC+ test 金标路径（可选）'}
 const cfg=()=>({...Object.fromEntries(Object.keys(names).map(k=>[k,val('c'+k)])),auth:val('cauth')})
 popup('服务设置',`<div class="col">${field('DeepSeek　'+esc(info.model)+'　'+(info.api.DeepSeek?'已配置':'未配置'),input('deep','','password','placeholder="API Key · 留空保持不变" autocomplete="new-password"'))}<small>密钥使用 Windows 当前账户加密保存，仅用于 DeepSeek 官方接口。</small>
 <details><summary>PhenoX 服务器与 SSH</summary>
 <div class="grid mt">${field('连接方式',sel('cauth',{auto:'自动：优先私钥；没有时输入密码并生成私钥',password:'每次输入密码'},c.auth||'auto'))}</div>
 <div class="grid mt">${Object.entries(names).map(([k,n])=>field(n,input('c'+k,c[k]))).join('')}</div>
 <p class="small mt">修改后请先保存。首次连接前请按服务器教程在 PowerShell 中核对主机指纹。测试连接使用已保存的设置。模型与金标路径可留空使用默认布局。</p>
 <div class="row mt">${B('test','测试连接','check','btn mini')+B('terminal','打开已保存的 SSH 终端','terminal','btn mini')}</div><p id="tested"></p></details>
 <details><summary>文献链接</summary><div class="grid mt">${field('默认打开站点',sel('site',{auto:'自动：有 PMC 用 PMC，否则 PubMed',pmc:'PMC 全文',pubmed:'PubMed',europepmc:'Europe PMC',scholar:'Google Scholar'},info.prefs.site))}${field('词句定位',`<span class="checkline"><input type="checkbox" id="fragment" ${info.prefs.fragment?'checked':''}> 打开页面时尝试定位到表型词句</span>`)}</div><p class="mt">点击表型默认按这里的站点打开；图谱节点详情里也可以直接选择 PMC、PubMed、Europe PMC 或 Google Scholar。部分网站不支持词句定位，可关闭此选项。</p></details>
 <details><summary>数据、账号与 Neo4j</summary><p class="mt">${esc(info.data)}</p><p>在数据目录中编辑 .env 配置管理员密码，按 graph-connection.example.json 创建 graph-connection.json 即可同步图谱。修改文件后重启应用。</p>${B('folder','打开数据目录','book','link mt')}</details>
 <div class="row spread">${B('cancel','取消')+B('save','保存设置','check','primary')}</div></div>`)
 bind('folder',()=>api('folder'));bind('cancel',()=>modal.close())
 bind('terminal',async()=>{modal.close();await openServer()})
 bind('test',async()=>{
  const el=$('#tested');if(el)el.textContent='正在连接…'
  try{const auth=await ensureServer();const msg='连接成功（'+(auth.mode==='key'?'私钥':'密码')+'认证）';const now=$('#tested');if(now)now.textContent=msg;else toast(msg)}
  catch(e){const now=$('#tested');if(now)now.textContent=e.message;else toast(e.message)}
 })
 bind('save',async()=>{capture();info=await api('settings',{config:cfg(),DEEPSEEK:val('deep'),prefs:{site:val('site'),fragment:$('#fragment').checked}});$('#deep').value='';modal.close();toast('配置已保存');if(page==='home')homePage();else if($('#text'))textPage();else if($('#engine'))importPage()})
}
function account(){
 if(info.user==='@local')return loginGate()
 if(busy)return toast('请等当前任务完成')
 const admin=info.user==='admin'
 popup(esc(info.user),`<div class="col"><p>当前账号的评测报告与识别结果保存在本机。</p>${admin?B('admin','用户管理和模型评估','settings'):''}${B('logout','退出登录')}</div>`)
 bind('admin',administration)
 bind('logout',async()=>{info=await api('account',{action:'logout'});modal.close();resetSessionState();loginGate()})
}
async function administration(){
 const rows=await api('users')
 popup('管理员工具',`<div class="col">${table(['用户','状态','操作'],rows.map((r,i)=>[esc(r.username),r.is_banned?'已停用':'正常',B('ban'+i,r.is_banned?'启用':'停用','','link')]))}<h3>模型评估</h3><div class="warn">批量评估将发送本地文献，提示词优化将调用 DeepSeek 并保存最佳模板，可能产生多次调用费用。</div>${'<p>DeepSeek</p>'}${sel('adminLang',{en:'英文',zh:'中文'})}${B('batch','运行批量评估')+B('optimize','优化中文提示词 · DeepSeek')}</div>`)
 rows.forEach((r,i)=>bind('ban'+i,async()=>{await api('users',{name:r.username,ban:!r.is_banned});await administration()}))
 for(let action of ['batch','optimize'])bind(action,()=>run({action,engine:'DeepSeek',lang:val('adminLang')}))
}
window.addEventListener('unhandledrejection',e=>fail(e.reason))
;(async()=>{
 info=await api('info')
 if(info.user==='@local')loginGate()
 else{go('home');maybeDeepSeek()}
 setInterval(()=>api('ping').catch(()=>{}),15000)
})()


