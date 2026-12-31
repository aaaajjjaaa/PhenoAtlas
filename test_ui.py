"""Regression check against a source run or a packaged executable in an isolated profile."""
import os,sys,time,json,subprocess,uuid,secrets,atexit
os.environ.pop("DEEPSEEK_API_KEY",None)
password=secrets.token_urlsafe(20)
from pathlib import Path
from playwright.sync_api import sync_playwright

base=Path(__file__).resolve().parent
qa=base/'qa'/uuid.uuid4().hex
qa.mkdir(parents=True)
cmd=[str(Path(os.getenv('ATLAS_EXE',base/'dist/PhenoAtlas/PhenoAtlas.exe')))] if '--exe' in sys.argv else [sys.executable,'service.py']
server=subprocess.Popen(cmd+['--test-server'],env={**os.environ,'ATLAS_DATA':str(qa),'PYTHONUTF8':'1'})
atexit.register(server.terminate)
for i in range(200):
    if (qa/'test-url.txt').exists(): break
    time.sleep(.25)
print('server started',server.poll(),flush=True)
def snap(name):
    p.screenshot(path=str(base/'qa'/(name+'.png')),full_page=True)
def click(name):
    p.locator('#'+name).click()
with sync_playwright() as pw:
    b=pw.chromium.launch(channel='msedge',headless=True)
    p=b.new_page(viewport={'width':1360,'height':900},accept_downloads=True)
    p.set_default_timeout(6500)
    errors=[]
    p.on('pageerror',lambda err:errors.append(str(err)))
    p.on('console',lambda m:print(m.text[:300]) if m.type=='error' else None)
    try:
        p.goto((qa/'test-url.txt').read_text())
        p.wait_for_selector('#gateName')
        assert not p.query_selector('#zonecompetition'), 'unauthenticated user must see the login gate'
        p.fill('#gateName','test')
        p.fill('#gatePassword',password)
        click('gateRegister')
        p.wait_for_selector('#zonecompetition')
        p.wait_for_selector('#onboardKey')
        p.fill('#onboardKey','sk-'+secrets.token_hex(16))
        click('onboardSave')
        p.wait_for_selector('#onboardKey',state='hidden')
        click('settings')
        p.locator('summary').first.click()
        assert p.input_value('#chost')==p.input_value('#cuser')==''
        p.fill('#chost','compute.example.org')
        p.fill('#cuser','researcher')
        click('save')
        p.wait_for_selector('#chost',state='hidden')
        click('settings');p.locator('summary').first.click()
        assert p.input_value('#chost')=='compute.example.org'
        click('cancel')
        snap('home')
        p.set_viewport_size({'width':1120,'height':730})
        snap('small')
        p.set_viewport_size({'width':1360,'height':900})
        for mode,n,key in [('hpo',2,'competition'),('clinical',2,'clinical')]:
            click('sample'+key)
            p.wait_for_selector('#preview tbody tr')
            assert p.locator('#preview tbody tr').count()==n
            p.select_option('#engine','dictionary' if mode=='hpo' else 'demo')
            click('run')
            p.wait_for_selector('#submission')
            snap(mode)
            with p.expect_download() as download: click('submission')
            rows=download.value.path().read_text('utf8').strip().splitlines()
            assert len(rows)==n
            assert ('associations' if mode=='clinical' else 'doc_id') in json.loads(rows[0])
            click('detail0');click('close')
            click('reset')
            print(mode,'pass',flush=True)
            click('home')
        click('gsc')
        assert p.input_value('#engine')=='gsc'
        click('home')
        click('rescore')
        assert p.input_value('#engine')=='compare'
        click('home')
        with p.expect_download() as down: click('templateclinical')
        down.value.save_as(qa/'clinical.jsonl')
        for key,wrong,source in [('competition','clinical',base/'samples/test_data/demo.json'),('clinical','competition',None)]:
            DEMO_JSONL=(qa/'clinical.jsonl').read_text('utf8')
            payload=source.read_text('utf8') if source else DEMO_JSONL
            dt=p.evaluate_handle("""text=>{const dt=new DataTransfer();
              dt.items.add(new File([text],"dropped.json",{type:"application/json"}));return dt}""",payload)
            p.locator('#zone'+wrong).dispatch_event('drop',{'dataTransfer':dt})
            p.wait_for_selector('#preview tbody tr')
            assert p.locator('#nav'+key+'.on').count()==1
            click('clear')
            click('home')
        print('home drop routing pass',flush=True)
        click('navtext')
        click('papers')
        p.get_by_text('Patient A has fever',exact=False).first.click()
        p.wait_for_selector('#network canvas')
        p.wait_for_selector('mark a.source-term')
        assert 'pubmed.ncbi.nlm.nih.gov' in p.locator('mark a.source-term').first.get_attribute('href')
        click('filter0');click('filter0');click('fit');click('statistics');click('close')
        click('back')
        click('navtext');click('example')
        snap('text')
        p.select_option('#textEngine','dictionary')
        click('extract')
        p.wait_for_selector('#network canvas')
        assert p.locator('mark').count()>=5
        p.wait_for_timeout(640);snap('localGraph')
        click('export')
        with p.expect_download() as downloaded:click('delivery')
        assert len(json.loads(downloaded.value.path().read_text('utf8'))['entities'])>=5
        click('close');click('back')
        click('history');click('open0')
        p.wait_for_selector('#network canvas')
        click('navcompetition')
        click('settings');click('cancel')
        click('account');click('logout')
        p.wait_for_selector('#gateName')
        p.fill('#gateName','test');p.fill('#gatePassword',password)
        click('gateLogin')
        p.wait_for_selector('#zonecompetition')
        print('all UI checks passed',flush=True)
        assert not errors,errors
    except Exception:
        snap('failure')
        print('page errors',errors)
        print(p.locator('body').inner_text()[:900])
        raise
    finally:
        b.close()
