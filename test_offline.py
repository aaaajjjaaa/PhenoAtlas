"""Offline smoke tests. No external server, model, real key or real data needed."""
import json, os, secrets, subprocess, sys, tempfile, threading, unittest
from pathlib import Path
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler,HTTPServer
import remote

ROOT=Path(__file__).resolve().parent

class FakeTagger(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_POST(self):
        assert self.path=='/extract'
        v=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        assert v['model_type']=='bioformer'
        body=json.dumps({'success':True,'entities':[{'start':0,'end':5,'text':'Fever','hpo_id':'HP:0001945'}]}).encode()
        self.send_response(200)
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)

class Offline(unittest.TestCase):
    def test_settings(self):
        self.assertEqual(remote.validate({},allow_empty=True)['host'],'')
        with self.assertRaises(ValueError):remote.validate({})
        c=dict(remote.DEFAULTS,user='demo',host='lab.example.org')
        self.assertIn('StrictHostKeyChecking=yes',remote.ssh(c,'temporary'))
        for field,invalid in [('host','a b'),('user','-bad'),('qwen_path','/a;echo'),('port',70000)]:
            with self.assertRaises(ValueError):remote.validate(dict(c,**{field:invalid}))

    def test_auth_flow(self):
        c=dict(remote.DEFAULTS,user='demo',host='lab.example.org')
        pw=secrets.token_urlsafe()
        with tempfile.TemporaryDirectory() as td, patch('remote.execute') as run, patch('remote._protect'):
            key=Path(td)/'test_key'
            with patch('remote.key_path',return_value=key),patch('remote.key_target',return_value=key):
                run.side_effect=ValueError('denied')
                with self.assertRaises(ValueError):remote.prepare(c,pw)
                self.assertFalse(key.exists())
                run.reset_mock();run.side_effect=None
                self.assertEqual(remote.prepare(c,pw),('key',True))
                self.assertEqual(run.call_count,3)
                self.assertTrue(key.exists())
                self.assertIn('ssh-ed25519 ',run.call_args_list[1].args[1])
                self.assertNotIn(pw,str(c))
                self.assertNotIn(pw,str(remote.ssh(c,pw)))
                run.reset_mock()
                self.assertEqual(remote.connect(c),('key',False))
                run.assert_called_once_with(c,'true')
                c['auth']='password'
                self.assertEqual(remote.prepare(c,pw),('password',False))

    def test_evalwatch(self):
        tools=ROOT/'server/evalwatch'
        program=tools/'phenox_job.py'
        for model in ('qwen','r1'):
            for device in ('cpu','auto'):
                compile(remote.model_program(program.read_text('utf-8'),model,device),'model_program','exec')
        with tempfile.TemporaryDirectory() as td,HTTPServer(('127.0.0.1',0),FakeTagger) as http:
            threading.Thread(target=http.serve_forever,daemon=True).start()
            base=Path(td)
            first=json.loads((ROOT/'samples/simple_cases.json').read_text('utf8'))[0]
            first['entities']=first['entities'][:1]
            for name in ['texts','gold']:
                obj=first if name=='gold' else {k:first[k] for k in ['doc_id','text']}
                (base/(name+'.jsonl')).write_text(json.dumps(obj)+'\n',encoding='utf8')
            env=dict(os.environ,PHENO_API=f'http://127.0.0.1:{http.server_port}',NO_PROXY='127.0.0.1',PYTHONUTF8='1')
            try:
                for cmd in [[program,'--jobdir',td],[tools/'evalwatch.py','all','--gold','gold.jsonl','--pred','pred.jsonl','--json-out','summary.json']]:
                    q=subprocess.run([sys.executable,*cmd],env=env,cwd=td,capture_output=True,timeout=30)
                    self.assertEqual(q.returncode,0,q.stderr.decode('utf8','replace'))
                for name in ['result','summary']:
                    result=json.loads((base/(name+'.json')).read_text('utf8'))
                    self.assertEqual(result['docs'],1)
                    self.assertEqual(result['strict']['F1'],1,(result,(base/'pred.jsonl').read_text('utf8')))
            finally:http.shutdown()

if __name__=='__main__':unittest.main()
