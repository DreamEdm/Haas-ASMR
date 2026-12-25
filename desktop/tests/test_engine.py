"""Local fixtures and loopback only. Never sends user files to a service."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'engine'))
import http.server
import tempfile
import json
import threading
import unittest
from io import BytesIO
from unittest.mock import patch
import time
import re
import main, jobs, library
from gateway import Gateway,address
from storage import rules
import vtt_core, translation
import streaming

def answer_ranges(messages,body='早上好！'):
    task=messages[-1]['content'].split('本轮交付范围')[-1]
    ranges=re.findall(r'\[TRACK (\d+)\] (\d+)–(\d+)',task)
    assert ranges,task
    return translation.compact({(int(i),n):body if n else '章节'+i
                                for i,start,end in ranges for n in range(int(start),int(end)+1)})

class Mock(http.server.BaseHTTPRequestHandler):
    payloads=[]
    calls=[]
    retry=True
    def log_message(self,*args):
        pass
    def answer(self,data):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_GET(self):
        self.calls.append(self.path)
        if 'after' in self.path:
            self.answer({'data':[{'id':'local2'}]})
        else:
            self.answer({'data':[{'id':'local1'}],'has_more':True,'last_id':'local1'})

    def do_POST(self):
        self.calls.append(self.path)
        payload=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.payloads.append(payload)
        messages=payload.get('input') or payload.get('messages')
        if 'secret-test' in str(messages) or str(Path(__file__).parent) in str(messages):
            self.send_error(400)
            return
        text=answer_ranges(messages)
        if Mock.retry:
            Mock.retry=False
            text='{}'
        if self.path.endswith('/responses'):
            self.answer({'output':[{'type':'message','content':[{'type':'output_text','text':text}]}]})
        elif self.path.endswith('/messages'):
            if not self.headers.get('x-api-key'):
                self.send_error(401)
                return
            self.answer({'content':[{'type':'text','text':text}]})
        elif self.headers.get('Authorization')=='Bearer secret-test':
            self.answer({'choices':[{'message':{'content':text}}]})
        else:
            self.send_error(401)

class TestEngine(unittest.TestCase):
    def setUp(self):
        quiet=patch.object(main,'emit')
        quiet.start()
        self.addCleanup(quiet.stop)
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home=Path(self.tmp.name)
        self.src=self.home/'音声 库'/'作品 [01]'
        self.src.mkdir(parents=True)
        self.v=self.src/'01.ja.vtt'
        self.body='WEBVTT\n\n00:00:00.000 --> 00:00:02.200\nおはよう！\n'
        self.v.write_text(self.body,encoding='utf8')
        main.init(self.home/'profile')

    def test_device_defaults_on_upgrade(self):
        profile=self.home/'profile'
        main.save(profile/'jobs.json',[dict(status='queued',options={'device':'cuda'})])
        for previous,expected in [('cuda','auto'),('auto','auto'),('cpu','cpu')]:
            main.save(profile/'settings.json',dict(devicePolicy=1,defaults={**main.DEFAULTS,'device':previous}))
            main.init(profile)
            self.assertEqual(main.config['defaults']['device'],expected)
            self.assertEqual(main.queue[0]['options']['device'],'auto')
        for device in ('vulkan','cpu','auto'):
            main.config['defaults']['device']=device
            main.save(profile/'settings.json',main.config)
            main.init(profile)
            self.assertEqual(main.config['defaults']['device'],device)

    def test_protocols(self):
        Mock.retry=True
        server=http.server.HTTPServer(('127.0.0.1',0),Mock)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        for protocol,fmt in zip(['chat/completions','responses','messages'],['vtt','lrc','ass']):
            main.handle(dict(cmd='settings',**{**main.public(),'base':'http://127.0.0.1:%d/v1/'%server.server_port,
                       'key':'secret-test','model':'local1','protocol':protocol}))
            self.assertNotIn('secret-test',(main.folder/'settings.json').read_text('utf8'))
            main.init(main.folder)
            self.assertEqual(Gateway(main.config).models(),['local1','local2'])
            job=library.discover([self.v],{**main.DEFAULTS,'format':fmt})
            library.plan(job,main.config)
            cache=main.folder/'cache'/job['id']
            jobs.process(job,cache,main.config,rules(),lambda:None)
            output=Path(job['outputs'][0]['path'])
            self.assertIn('早上好！',output.read_text('utf-8-sig'))
            self.assertEqual(self.body,self.v.read_text('utf8'))
            self.assertEqual(output.suffix,'.'+fmt)
            self.assertEqual(job['status'],'done')
            self.assertIn('/v1/'+protocol,Mock.calls)
            main.queue.append(job)
            main.config['retention']['batches']=0
            main.cleanup()
            self.assertTrue(output.exists() and (cache/'zh').is_dir())
            self.assertFalse((cache/'batches').exists())
        self.assertFalse(Mock.retry)

    def test_continuous_work_on_all_protocols(self):
        server=http.server.HTTPServer(('127.0.0.1',0),Mock)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        sources=[]
        for n in range(1,6):
            p=self.src/f'{n:02}.ja.vtt'
            p.write_text(self.body.replace('おはよう！',f'音声{n}です'),encoding='utf8')
            sources.append(p)
        config={**main.config,'base':f'http://127.0.0.1:{server.server_port}/v1','model':'deepseek-flash',
                'secret':main.protect('secret-test'),'effort':'medium'}
        Mock.retry=False
        for protocol in ('chat/completions','responses','messages'):
            Mock.payloads.clear()
            config['protocol']=protocol
            job=library.discover(sources,main.DEFAULTS)
            library.plan(job,config)
            cache=self.home/protocol
            jobs.process(job,cache,config,rules(),lambda:None)
            self.assertEqual(len(Mock.payloads),2)
            field='input' if protocol=='responses' else 'messages'
            first,second=[payload[field] for payload in Mock.payloads]
            self.assertEqual([x['role'] for x in first],['user'])
            self.assertEqual([x['role'] for x in second],['user','assistant','user'])
            self.assertEqual(second[:1],first)
            self.assertEqual(second[1]['content'],answer_ranges(first))
            self.assertIn('音声5です',first[0]['content'])
            self.assertNotIn('音声5です',second[-1]['content'])
            self.assertEqual(list(translation.parse(second[1]['content'],{(n,1):'' for n in (1,2,3)})),
                             [(1,1),(2,1),(3,1)])
            self.assertIn('[TRACK 04] 001–001',second[-1]['content'])
            self.assertIn('[TRACK 05] 001–001',second[-1]['content'])
            self.assertNotIn('[TRACK 03]',second[-1]['content'])
            for payload in Mock.payloads:
                self.assertTrue(payload['stream'])
                if protocol=='responses':
                    self.assertFalse(payload['store'])
                    self.assertEqual(payload['reasoning']['effort'],'medium')
                elif protocol=='messages':
                    self.assertEqual(payload['output_config']['effort'],'medium')
                else:
                    self.assertEqual(payload['reasoning_effort'],'medium')
            self.assertEqual(len(job['outputs']),5)
            self.assertFalse((cache/'summary').exists())
            # Cache replay must reproduce the exact first user and assistant messages.
            for path in (cache/'batches').glob('*.turn.json'):
                if '[TRACK 04]' in json.loads(path.read_text('utf8'))['raw']:
                    path.unlink()
            jobs.process(job,cache,config,rules(),lambda:None)
            self.assertEqual(len(Mock.payloads),3)
            self.assertEqual(Mock.payloads[-1][field],second)
            jobs.process(job,cache,config,rules(),lambda:None)
            self.assertEqual(len(Mock.payloads),3)

    def test_streamed_five_tracks_with_titles_and_original_clocks(self):
        payloads=[]
        class LocalStream(Mock):
            def do_POST(self):
                request=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                payloads.append(request)
                text=answer_ranges(request['messages'])
                self.send_response(200)
                self.send_header('Content-Type','text/event-stream')
                self.end_headers()
                for pos in range(0,len(text),113):
                    delta=dict(content=text[pos:pos+113])
                    frame=json.dumps(dict(choices=[dict(delta=delta)]),ensure_ascii=False)
                    self.wfile.write(('data: '+frame+'\n\n').encode('utf8'))
                self.wfile.write(b'data: [DONE]\n\n')
        server=http.server.HTTPServer(('127.0.0.1',0),LocalStream)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        files=[]
        for n,count in enumerate([100,176,265,156,154],1):
            p=self.src/f'{n:02}.朝の物語{n}.ja.vtt'
            cues=[]
            for i in range(count):
                clock='00:%02d:%02d'%divmod(i,60)
                cues.append(f'{clock}.100 --> {clock}.900 align:start\nおはよう！')
            p.write_text('WEBVTT\n\n'+'\n\n'.join(cues)+'\n',encoding='utf8')
            files.append(p)
        job=library.discover(files,main.DEFAULTS)
        config={**main.config,'base':f'http://127.0.0.1:{server.server_port}/v1','model':'mock'}
        library.plan(job,config)
        events=[]
        jobs.process(job,self.home/'work',config,rules(),lambda:None,events.append)
        self.assertEqual(len(payloads),2)
        self.assertEqual(payloads[0]['messages'],payloads[1]['messages'][:1])
        self.assertEqual([e['count'] for e in events if e['done']],[541,310])
        self.assertTrue(any(e['raw'] and not e['done'] for e in events))
        self.assertEqual(len(job['outputs']),5)
        for i,(p,record) in enumerate(zip(files,job['outputs']),1):
            text=Path(record['path']).read_text('utf-8-sig')
            self.assertIn(vtt_core.CHAPTER+f'章节{i:02}',text)
            self.assertEqual([r[1] for r in vtt_core.parse(text)[1]],
                             [r[1] for r in vtt_core.parse(p.read_text('utf8'))[1]])

    def test_effort_choices_and_migration(self):
        for old,new in [('none','low'),('auto','medium'),('max','high'),('high','high')]:
            main.save(main.folder/'settings.json',dict(effort=old))
            main.init(main.folder)
            self.assertEqual(main.public()['effort'],new)
        for value in ('low','medium','high'):
            for model in ('deepseek-flash','other'):
                self.assertEqual(streaming.effort_fields('chat/completions',model,value)['reasoning_effort'],value)
                self.assertEqual(streaming.effort_fields('messages',model,value)['output_config']['effort'],value)
                self.assertEqual(streaming.effort_fields('responses',model,value)['reasoning']['effort'],value)
        for invalid in ('auto','none','max'):
            with self.assertRaises(ValueError):
                main.connection({**main.public(),'effort':invalid})

    def test_context_reduction_and_summary_only_after_rejection(self):
        api=Gateway({**main.config,'base':'http://127.0.0.1:9000/v1','model':'mock'})
        entries={(1,1):{(1,1):'第一段'},(2,1):{(2,1):'第二段'}}
        session=translation.Conversation(api,rules(),entries,{1:'noscript',2:'restore'},{1:1,2:2},self.home,lambda e:None)
        calls=[]
        def reply(prompt):
            calls.append(prompt)
            if len(calls) in (2,3):
                raise streaming.ContextLimit('too long')
            if isinstance(prompt,str):
                return '备用摘要'
            return answer_ranges(prompt)
        with patch.object(api,'ask',reply):
            for source in entries.values():
                session.deliver(source,lambda *_:None)
        self.assertEqual(len(calls),5)
        self.assertEqual(len(calls[1]),3)
        self.assertEqual(len(calls[2]),1)
        self.assertIn('第一段',calls[2][0]['content'])
        self.assertTrue(calls[3].startswith('[SUMMARY]'))
        self.assertIn('备用摘要',calls[4][0]['content'])
        self.assertNotIn('第一段',calls[4][0]['content'])

    def test_alternate_edits_and_title_retry(self):
        tracks=[dict(title='01.プロローグ',pick=-1,branch='private-folder')]
        job=dict(tracks=tracks,options=main.DEFAULTS)
        groups=[[dict(text=text,versions=[]) for text in
                 (self.body,self.body.replace('02.200','03.000'),self.body.replace('おはよう！','おやすみ！'))]]
        api=Gateway({**main.config,'base':'http://127.0.0.1:9000/v1','model':'mock'})
        requests=[]
        def respond(messages):
            requests.append(messages)
            if len(requests)==1:
                return '[TRACK 01]\n001 | 漏标题'
            return answer_ranges(messages,'正文'+str(len(requests)))
        with patch.object(api,'ask',respond):
            jobs.translate_tracks(job,groups,api,rules(),self.home,main.config,lambda:None,lambda e:None)
        self.assertEqual(len(requests),3)
        self.assertNotIn('private-folder',requests[0][0]['content'])
        self.assertIn('おやすみ！',requests[0][0]['content'])
        self.assertEqual(requests[2][:1],requests[1])
        self.assertNotIn('漏标题',str(requests[2]))
        self.assertIn('版本 2',requests[2][-1]['content'])
        self.assertIn('001–001',requests[2][-1]['content'])
        self.assertIn('正文2',groups[0][1]['output'])
        self.assertIn('03.000',groups[0][1]['output'])
        self.assertIn('正文3',groups[0][2]['output'])
        for g in groups[0]:
            self.assertIn(vtt_core.CHAPTER+'章节01',g['output'])

    def test_mapping_and_conflict(self):
        opt={**main.DEFAULTS,'save':'mapped'}
        config={'library':str(self.src.parent),'mapped':str(self.home/'out')}
        target=self.home/'out'/self.src.name/'01.vtt'
        target.parent.mkdir(parents=True)
        target.write_bytes(b'old')
        for source in [self.v,self.src]:
            j=library.discover([source],opt)
            library.plan(j,config)
            version=j['tracks'][0]['versions'][0]
            self.assertTrue(version['target'].endswith('01.zh-CN.vtt'))
            jobs.publish(version,b'new',False)
            self.assertTrue(jobs.publish(version,b'new',False)['reused'])
            self.assertEqual(target.read_bytes(),b'old')
            target.with_name('01.zh-CN.vtt').unlink()

    def test_pdf_repair_scan_and_hints(self):
        from unittest.mock import Mock
        module=Mock()
        session=module.RepairSession.return_value
        pdf=self.src/'台本.pdf'
        for name in ('台本.pdf','99.pdf','other.pdf','03.pdf','02.wav','03.wav'):
            (self.src/name).touch()
        (self.src/'03.txt').write_text('本文',encoding='utf8')
        self.assertIs(main.config['pdfRepair'],True)
        raw='Track 1 \ue000\nあ\ue001\nTrack 2\nい\ue002'+'う'*90+'�'
        def repair(path,pages,factory):
            self.assertTrue(library.prep.pdf_lock.locked())
            self.assertEqual(pages,[raw])
            self.assertIsNone(factory())
            return pages,{'\ue000':['か'],'\ue001':['き','ぎ'],'\ue002':['く','ぐ']}
        session.repair.side_effect=repair
        with patch.dict(sys.modules,pdf_repair=module),patch.object(library.prep,'pdf_pages',return_value=[raw]) as extract:
            main.handle(dict(cmd='scan',paths=[str(self.src)]))
            extract.assert_called_once_with(pdf,'pymupdf')
            module.RepairSession.assert_called_once_with(main.folder/'pdf-fonts')
            session.prime.assert_not_called()
            job=main.queue[0]
            self.assertEqual([t['pick'] for t in job['tracks']],[0,-2,0])
            a,b,c=[t['scripts'][0] for t in job['tracks']]
            self.assertEqual((a['title'],a['hint'],a['pdfHints']),('か','あき',{'\ue001':['き','ぎ']}))
            self.assertEqual(b['pdfHints'],{'\ue002':['く','ぐ']})
            self.assertIn('人工检查',b['hint'])
            self.assertNotIn('pdfHints',c)
            snap=main.folder/'cache'/job['id']/'scripts'/(a['pdfText']+'.pdf.txt')
            self.assertEqual(snap.read_text('utf8'),raw)
            main.handle(dict(cmd='script',path=str(pdf),id=job['id'],track=0))
            self.assertEqual(module.RepairSession.call_count,2)
            module.RepairSession.assert_called_with(main.folder/'pdf-fonts')
            second=self.src/'02.pdf'
            second.touch()
            library.discover([self.src],main.DEFAULTS,main.pdf_reader())
            session.prime.assert_called_once_with([pdf,second])

    def test_pdf_repair_page_checks(self):
        from unittest.mock import Mock
        module=Mock()
        pages=['','(cid:123)かな','かな\0','English','１２','- 3 -','本文�','\ue000','正常']
        module.RepairSession.return_value.repair.return_value=(pages,{'\ue000':['か']})
        reader=library.prep.PdfReader(model='ndl')
        with patch.dict(sys.modules,pdf_repair=module),patch.object(library.prep,'pdf_pages',return_value=pages), \
                patch.object(reader,'recognize') as recognize:
            reader.read(self.src/'01.pdf')
            self.assertEqual(recognize.call_args.args[2],[1,2,3,4,5,6])

    def test_pdf_repair_disabled(self):
        main.handle(dict(cmd='settings',**dict(main.public(),pdfRepair=False)))
        main.init(main.folder)
        self.assertIs(main.config['pdfRepair'],False)
        with patch.dict(sys.modules,pdf_repair=None),patch.object(library.prep,'pdf_pages',return_value=['本文�']):
            with self.assertRaisesRegex(ValueError,'OCR'):
                main.pdf_reader().read(self.src/'01.pdf')

    def test_pdf_repair_lazy_ocr(self):
        from unittest.mock import Mock
        import pymupdf
        pdf=self.src/'01.pdf'
        with pymupdf.open() as doc:
            doc.new_page()
            doc.new_page()
            doc.save(pdf)
        module,ocr,store=Mock(),Mock(),Mock()
        store.operation=threading.Lock()
        reader=library.prep.PdfReader(model='ndl',store=store)
        def repair(path,pages,factory):
            self.assertEqual(pages,[])
            self.assertIs(factory(),ocr.Reader.return_value)
            self.assertTrue(store.operation.locked())
            return ['あ\ue001',''],{'\ue001':['か']}
        session=module.RepairSession.return_value
        session.repair.side_effect=repair
        ocr.Reader.return_value.page.return_value='い'
        with patch.dict(sys.modules,pdf_repair=module,script_ocr=ocr),patch.object(library.prep,'pdf_pages',return_value=[]):
            self.assertEqual(reader.read(pdf),'あ\ue001\nい')
            self.assertFalse(store.operation.locked())
            ocr.Reader.return_value.page.assert_called_once()
            session.repair.side_effect=None
            session.repair.return_value=(['正常','本文'],{})
            self.assertEqual(reader.read(pdf),'正常\n本文')
            self.assertEqual(reader.hints,{})
            ocr.Reader.assert_called_once_with(store.root,'ndl')

    def test_pdf_reader_selection_and_queued_snapshot(self):
        pdf=self.src/'台本.pdf'
        pdf.touch()
        for n in (1,2):
            (self.src/f'{n:02}.wav').touch()
        self.assertEqual((main.config['pdfEngine'],main.config['ocrModel']),('pymupdf','off'))
        settings=dict(main.public(),pdfEngine='pdfplumber')
        main.handle(dict(cmd='settings',**settings))
        main.init(main.folder)
        with patch.object(library.prep,'pdf_pages',return_value=['Track 1\nおはよう。\nTrack 2\nまた明日。']) as extract:
            main.handle(dict(cmd='scan',paths=[str(self.src)]))
            extract.assert_called_once_with(pdf,'pdfplumber')
        job=main.queue[0]
        cache=main.folder/'cache'/job['id']
        self.assertEqual(len(list((cache/'scripts').glob('*.pdf.txt'))),1)
        main.handle(dict(cmd='settings',**dict(settings,pdfEngine='pymupdf')))
        with patch.object(library.prep,'pdf_pages',return_value=['おかえり。']) as extract:
            main.handle(dict(cmd='script',path=str(pdf),id=job['id'],track=0))
            extract.assert_called_once_with(pdf,'pymupdf')
        main.init(main.folder)
        with patch.object(library.prep,'pdf_pages',side_effect=AssertionError):
            result=[jobs.script_for(t,cache).read_text('utf8') for t in main.queue[0]['tracks']]
        self.assertEqual(result,['おかえり。','また明日。'])
        with self.assertRaises(ValueError):
            main.handle(dict(cmd='settings',**dict(settings,ocrModel='ndl')))
        with self.assertRaises(ValueError):
            main.handle(dict(cmd='settings',**dict(settings,pdfEngine='unknown')))

    def test_ocr_download_integrity_and_shared_detector(self):
        import hashlib
        import ocr_models
        def asset(name):
            return ocr_models.Asset('https://example.invalid/'+name,3,hashlib.sha256(b'abc').hexdigest())
        shared=asset('detect')
        models={'ndl':(shared,asset('ndl')), 'manga':(shared,asset('manga'))}
        with patch.object(ocr_models,'DETECTOR',shared), patch.dict(ocr_models.MODELS,models), \
             patch('urllib.request.urlopen',side_effect=[BytesIO(data) for data in (b'abc',b'bad',b'abc',b'abc')]) as fetch:
            with self.assertRaisesRegex(ValueError,'校验'):
                main.handle(dict(cmd='ocrDownload',model='ndl'))
            self.assertFalse(main.ocr_store.ready('ndl'))
            self.assertFalse(list(main.ocr_store.root.glob('*.part')))
            main.handle(dict(cmd='ocrDownload',model='ndl'))
            main.handle(dict(cmd='ocrDownload',model='manga'))
            self.assertEqual(fetch.call_count,4)
            main.handle(dict(cmd='settings',**dict(main.public(),ocrModel='ndl')))
            with self.assertRaises(ValueError):
                main.handle(dict(cmd='ocrRemove',model='ndl'))
            main.handle(dict(cmd='ocrRemove',model='manga'))
            self.assertTrue(main.ocr_store.ready('ndl'))
            main.handle(dict(cmd='settings',**dict(main.public(),ocrModel='off')))
            main.handle(dict(cmd='ocrRemove',model='ndl'))
            self.assertFalse(list(main.ocr_store.root.iterdir()))

    def test_shared_script_read_once_per_scan(self):
        for n in range(1,11):
            (self.src/f'{n:02}.wav').touch()
        (self.src/'台本.txt').write_text(''.join(f'Track {n}\nおはよう{n}\n' for n in range(1,11)),encoding='utf8')
        with patch.object(library,'script_text',wraps=library.script_text) as read:
            j=library.discover([self.src],main.DEFAULTS)
            self.assertEqual(read.call_count,1)
            self.assertEqual([t['scripts'][0]['chapter'] for t in j['tracks']],list(range(1,11)))
            library.discover([self.src],main.DEFAULTS)
            self.assertEqual(read.call_count,2)

    def test_discovery(self):
        for folder in ['WAV','MP3','特典']:
            dest=self.src/folder
            dest.mkdir()
            (dest/('01.'+('mp3' if folder=='MP3' else 'wav'))).touch()
        for folder in ['台本','scripts']:
            dest=self.src/folder
            dest.mkdir()
            (dest/'01.txt').write_text('（小声）おかえり',encoding='utf8')
        j=library.discover([self.src],main.DEFAULTS)
        self.assertEqual(len(j['tracks']),2)
        self.assertEqual(len(j['tracks'][0]['versions']),2)
        self.assertEqual(j['tracks'][0]['pick'],-2)
        j['tracks'][0]['pick']=0
        self.assertEqual(jobs.script_for(j['tracks'][0],self.home).read_text('utf8'),'おかえり')

    def test_dismiss_failed_keeps_files_and_other_jobs(self):
        failed=library.discover([self.v],main.DEFAULTS)
        other=library.discover([self.v],main.DEFAULTS)
        failed.update(status='failed',error='interrupted')
        main.queue.extend([failed,other])
        cache=main.folder/'cache'/failed['id']/'ja'
        cache.mkdir(parents=True)
        output=self.src/'01.vtt'
        output.write_bytes(b'keep')
        main.handle(dict(cmd='dismiss',id=failed['id']))
        main.init(main.folder)
        self.assertEqual([j['id'] for j in main.queue if not j.get('hidden')],[other['id']])
        self.assertNotIn('tracks',main.queue[0])
        main.config['retention']['ja']=0
        main.cleanup()
        self.assertFalse(cache.exists())
        self.assertEqual(self.v.read_text('utf8'),self.body)
        self.assertEqual(output.read_bytes(),b'keep')

    def test_remove_tracks_and_versions(self):
        files=[self.src/name for name in ['01.wav','01.flac','02.wav','03.wav']]
        for p in files:
            p.write_bytes(b'audio')
        files=[p.resolve() for p in files]
        j=library.discover(files,{**main.DEFAULTS,'mode':'asr'})
        main.queue.append(j)
        j.update(status='failed',ready=3,error='old error')
        for t in j['tracks']:
            t.update(error='old error',state='处理失败',progress=100)
        def remove(*items):
            main.handle(dict(cmd='removeFiles',id=j['id'],paths=list(map(str,items))))
        remove(files[0],files[2])
        main.init(main.folder)
        edited=main.queue[0]
        self.assertEqual((edited['status'],edited['error'],edited['ready']),('draft','',0))
        self.assertEqual([v['path'] for t in edited['tracks'] for v in t['versions']],list(map(str,files[1::2])))
        self.assertTrue(all(not t['error'] and not t['progress'] for t in edited['tracks']))
        self.assertFalse(edited['planError'])
        with self.assertRaises(ValueError):
            remove(files[0],files[1])
        self.assertEqual(len(main.queue[0]['tracks']),2)
        main.handle(dict(cmd='queue',id=j['id']))
        remove(files[1])
        self.assertEqual(main.queue[0]['status'],'draft')
        remove(files[3])
        main.init(main.folder)
        self.assertEqual(main.queue,[])
        self.assertTrue(all(p.read_bytes()==b'audio' for p in files))

    def test_remove_guards_and_completed_manifest(self):
        second=self.src/'02.ja.vtt'
        second.write_text(self.body,encoding='utf8')
        j=library.discover([self.v,second],main.DEFAULTS)
        main.preview(j)
        main.queue.append(j)
        msg=dict(cmd='removeFiles',id=j['id'])
        for invalid in [[],None,'',False,[123]]:
            with self.assertRaises(ValueError):
                main.handle(dict(msg,paths=invalid))
        j['status']='running'
        for cmd in ['removeFiles','dismiss']:
            with self.assertRaises(ValueError):
                main.handle(dict(msg,cmd=cmd,paths=[str(second)]))
        targets=[t['versions'][0]['target'] for t in j['tracks']]
        j.update(status='done',finished=time.time(),outputs=[dict(path=p) for p in targets])
        main.handle(dict(msg,paths=[str(second.resolve())]))
        self.assertEqual(main.queue[0]['outputs'],[dict(path=targets[0])])
        self.assertEqual(main.queue[0]['status'],'done')

    def test_queue_resume_and_skip(self):
        main.config.update(base='http://127.0.0.1:8080/v1',model='mock')
        for n in range(3):
            path=self.src/f'{n+2}.ja.vtt'
            path.write_text('broken' if n==1 else self.body,encoding='utf8')
            j=library.discover([path],main.DEFAULTS)
            if not n:
                j['tracks'][0]['pick']=-2
            main.queue.append(j)
            main.handle(dict(cmd='queue',id=j['id']))
        main.init(main.folder)
        self.assertTrue(main.changed.is_set())
        def ask(self,prompt):
            return answer_ranges(prompt)
        with patch.object(Gateway,'ask',ask):
            main.run_queue(once=True)
            a,b,c=main.queue
            self.assertEqual([j['status'] for j in main.queue],['waiting','failed','done'])
            self.assertTrue(b['tracks'][0]['error'])
            (self.src/'3.ja.vtt').write_text(self.body,encoding='utf8')
            main.handle(dict(cmd='pick',id=a['id'],track=0,pick=-1))
            for j in [a,b]:
                main.handle(dict(cmd='queue',id=j['id']))
            main.run_queue(once=True)
            self.assertTrue(all(j['status']=='done' for j in main.queue))
            self.assertFalse(b['tracks'][0]['error'])
            target=Path(c['outputs'][0]['path'])
            main.handle(dict(cmd='dismiss',id=c['id']))
            self.assertTrue(target.is_file())

    def test_batches_and_recovery(self):
        text='WEBVTT\n\n'+'\n\n'.join(f'00:00:0{i}.000 --> 00:00:0{i}.900\nおはよう！' for i in range(5))
        class API:
            model='mock'
            calls=0
            def ask(self,prompt):
                self.calls+=1
                if self.calls==1:
                    raise streaming.LimitError('output too long')
                if self.calls==3:
                    raise ValueError('simulated interruption')
                return answer_ranges(prompt,'早安！')
        api=API()
        source={(1,i):'おはよう！' for i in range(1,6)}
        for mode in ('restore','polish','noscript'):
            api.calls=0
            def run():
                session=translation.Conversation(api,rules(),{(1,1):source},{1:mode},{1:1},self.home,lambda e:None)
                result=session.deliver(source,lambda *_:None)
                self.assertEqual([m['role'] for m in session.history],['user','assistant']*2)
                return translation.build(text,mode,[result[k] for k in source])
            with self.assertRaisesRegex(ValueError,'simulated interruption'):
                run()
            out=run()
            self.assertEqual(api.calls,4)
            self.assertEqual(out.count('早安！'),5)
            self.assertEqual([r[1] for r in vtt_core.parse(out)[1]],[r[1] for r in vtt_core.parse(text)[1]])

    def test_address_and_cache_boundary(self):
        self.assertEqual(address('https://example.org/p/v1/messages/'),'https://example.org/p/v1')
        for url in ['http://example.org','https://user:password@example.org','https://example.org/?key=x']:
            with self.assertRaises(ValueError):
                address(url)
        main.config.update(base='https://example.org/v1',secret='previous')
        self.assertFalse(main.connection(dict(base='https://example.net/v1',protocol='responses'))['secret'])
        j=library.discover([self.v],{**main.DEFAULTS,'save':'custom','target':str(main.folder/'cache')})
        main.preview(j)
        self.assertTrue(j['planError'])

    def test_mixed_and_custom(self):
        (self.src/'02.wav').touch()
        j=library.discover([self.src],{**main.DEFAULTS,'save':'custom','target':str(self.home/'custom')})
        library.plan(j,main.config)
        self.assertEqual(len(j['tracks']),2)
        self.assertEqual(Path(j['tracks'][0]['versions'][0]['target']),self.home/'custom/01.vtt')
        with patch.object(jobs,'run_haas',side_effect=ValueError('broken audio')),patch.object(Gateway,'ask') as ask:
            with self.assertRaisesRegex(ValueError,'broken audio'):
                jobs.process(j,self.home/'work',main.config,rules(),lambda:None)
            ask.assert_not_called()

    def test_invalid_rows(self):
        rows=vtt_core.rows(self.body)
        with self.assertRaises(ValueError):
            vtt_core.validate_rows(rows,[])
        with self.assertRaises(ValueError):
            vtt_core.validate_rows(rows,[json.dumps(dict(id=rows[0]['id'],zh='你好'))]*2)

    def test_chapter_translation_through_delivery(self):
        names=['01.プロローグ','02 帰り道','03']
        source_files=[]
        prompts=[]
        text=('WEBVTT\n\nNOTE 原有注释\n\nintro\n'
              '00:00:00.480 --> 00:00:02.200 align:start\nおはよう！\n')
        for name in names:
            path=self.src/(name+'.ja.vtt')
            path.write_text(text,encoding='utf8')
            source_files.append(path)
        previous=self.src/(names[0]+'.vtt')
        previous.write_text(self.body,encoding='utf8')

        def ask(self,prompt):
            prompts.append(prompt)
            output=translation.compact({(1,0):'序章',(1,1):'早上好！',(2,0):'归途',
                                        (2,1):'早上好！',(3,1):'早上好！'})
            self.output(output[:24])
            self.output(output[24:])
            return output

        job=library.discover(source_files,main.DEFAULTS)
        config={**main.config,'base':'http://127.0.0.1:9000/v1','model':'mock'}
        library.plan(job,config)
        events=[]
        cache=self.home/'work'
        with patch.object(Gateway,'ask',ask):
            jobs.process(job,cache,config,rules(),lambda:None,events.append)
            jobs.process(job,cache,config,rules(),lambda:None)
        self.assertEqual(len(prompts),1)
        prompt=prompts[0][0]['content']
        self.assertIn('[TRACK 01]\n000 | プロローグ\n001 | おはよう！',prompt)
        self.assertIn('[TRACK 02]\n000 | 帰り道\n001 | おはよう！',prompt)
        self.assertNotIn('[TRACK 03]\n000',prompt)
        self.assertNotIn(str(self.src),prompt)
        self.assertNotIn('00:00:',prompt)
        self.assertEqual((events[-1]['total'],events[-1]['count']),(3,3))
        self.assertTrue(events[-1]['done'])
        self.assertEqual(events[-1]['stage'],'翻译')
        for record,chapter in zip(job['outputs'],['序章','归途','（未命名）']):
            output=Path(record['path']).read_text('utf-8-sig')
            self.assertIn(vtt_core.CHAPTER+chapter+'\n',output)
            self.assertIn('NOTE 原有注释\n',output)
            self.assertEqual(vtt_core.parse(output)[1][0][1],vtt_core.parse(text)[1][0][1])
            self.assertTrue(record['reused'])
        self.assertEqual(previous.read_text('utf8'),self.body)

    def test_confirmed_chapter_heading_has_priority(self):
        (self.src/'01 プロローグ.wav').touch()
        (self.src/'台本.txt').write_text('Track 01 朝の訪問\nおはよう！\n',encoding='utf8')
        job=library.discover([self.src],main.DEFAULTS)
        track=next(t for t in job['tracks'] if t['title']=='01 プロローグ')
        group=dict(text=self.body.replace('WEBVTT','WEBVTT\n\nNOTE 日文章节：別の題'),
                   versions=track['versions'])
        self.assertEqual(track['pick'],0)
        self.assertEqual(jobs.chapter_source(track,group),'朝の訪問')
        track['pick']=-1
        self.assertEqual(jobs.chapter_source(track,group),'別の題')

    def test_three_track_compact_translation(self):
        class API:
            model='deepseek/deepseek-flash'
            protocol='chat/completions'
            effort='medium'
            def __init__(self):
                self.prompts=[]
            def ask(self,prompt):
                self.prompts.append(prompt[0]['content'])
                return answer_ranges(prompt,'中文')
        api=API()
        source={(1,1):'おはよう',(1,2):'待ってる',(2,1):'おかえり',(3,1):'ありがとう'}
        entries={(n,1):{k:v for k,v in source.items() if k[0]==n} for n in range(1,4)}
        session=translation.Conversation(api,rules(),entries,dict.fromkeys([1,2,3],'noscript'),
                                         dict.fromkeys([1,2,3],1),self.home,lambda e:None)
        result=session.deliver(source,lambda *_:None)
        self.assertEqual(len(api.prompts),1)
        self.assertIn('[TRACK 01]',api.prompts[0])
        self.assertIn('[TRACK 02]',api.prompts[0])
        self.assertIn('[TRACK 03]',api.prompts[0])
        self.assertNotIn('"role":',api.prompts[0])
        self.assertEqual(result[(2,1)],'中文')

    def test_preview_first_delta_and_interrupted_stream(self):
        events=[]
        api=Gateway({**main.config,'base':'http://127.0.0.1:9000/v1','model':'mock'})
        def partial(prompt):
            api.on_status('connected')
            api.output('[TRACK 04]\n001 | first')
            self.assertEqual(events[-1]['count'],1)
            self.assertFalse(events[-1]['done'])
            api.output(' part')
            raise ValueError('interrupted')
        with patch.object(api,'ask',partial):
            with self.assertRaisesRegex(ValueError,'interrupted'):
                translation.ask(api,'test',events.append,'翻译',{(4,1):'hello'})
        self.assertEqual(len({e['request'] for e in events}),1)
        self.assertEqual([e['state'] for e in events[:2]],['waiting','connected'])
        self.assertEqual(events[-1]['state'],'interrupted')
        self.assertTrue(events[-1]['done'])
        self.assertEqual(events[-1]['rows'][0]['zh'],'first part')

    def test_preview_buffered_and_local_cache(self):
        events=[]
        api=Gateway({**main.config,'base':'http://127.0.0.1:9000/v1','model':'mock','stream':False})
        def run():
            source={(4,1):'hello'}
            session=translation.Conversation(api,rules(),{(4,1):source},{4:'noscript'},{4:1},self.home/'work',events.append)
            session.deliver(source,lambda *_:None)
        with patch.object(api,'ask',return_value='[TRACK 04]\n001 | 你好') as ask:
            run()
            self.assertEqual(events[0]['state'],'buffered')
            self.assertTrue(events[-1]['done'])
            request=events[0]['request']
            events.clear()
            run()
            ask.assert_called_once()
        self.assertEqual(len(events),1)
        self.assertNotEqual(events[0]['request'],request)
        self.assertEqual(events[0]['state'],'cached')
        self.assertTrue(events[0]['done'])
        self.assertEqual(events[0]['rows'][0]['zh'],'你好')

    def test_stream_protocol_decoders_and_effort(self):
        chat=(b'data: '+json.dumps({'choices':[{'delta':{'content':'甲'}}]}).encode()+b'\n\n'
              +b'data: '+json.dumps({'choices':[{'delta':{'content':'乙'},'finish_reason':'stop'}]}).encode()+b'\n\n'
              +b'data: [DONE]\n\n')
        out=[]
        self.assertEqual(streaming.read_stream(BytesIO(chat),'chat/completions',out.append),'甲乙')
        responses=(b'data: '+json.dumps({'type':'response.output_text.delta','delta':'丙'}).encode()+b'\n\n'
                   +b'data: '+json.dumps({'type':'response.completed','response':{'status':'completed'}}).encode()+b'\n\n')
        self.assertEqual(streaming.read_stream(BytesIO(responses),'responses',lambda text:None),'丙')
        messages=(b'data: '+json.dumps({'type':'content_block_delta','delta':{'type':'text_delta','text':'丁'}}).encode()+b'\n\n'
                  +b'data: '+json.dumps({'type':'message_delta','delta':{'stop_reason':'end_turn'}}).encode()+b'\n\n'
                  +b'data: '+json.dumps({'type':'message_stop'}).encode()+b'\n\n')
        self.assertEqual(streaming.read_stream(BytesIO(messages),'messages',lambda text:None),'丁')
        self.assertEqual(streaming.effort_fields('chat/completions','deepseek/deepseek-flash','medium'),
                         {'thinking':{'type':'enabled'},'reasoning_effort':'medium'})

    def test_full_group_delivers_despite_punctuation_and_markup_changes(self):
        sources=[]
        answers={}
        for track,count in enumerate((100,176,265),1):
            path=self.src/f'{track:02}.ja.vtt'
            cues=[]
            for line in range(1,count+1):
                minute,second=divmod(line,60)
                clock=f'00:{minute:02}:{second:02}'
                body='<i>はい〜</i>' if (track,line)==(3,214) else 'はい'
                cues.append(f'cue-{line}\n{clock}.000 --> {clock}.800 align:start\n{body}')
                answers[track,line]='好～' if (track,line)==(3,214) else '好'
            path.write_text('WEBVTT\n\n'+'\n\n'.join(cues)+'\n',encoding='utf-8')
            sources.append(path)

        job=library.discover(sources,main.DEFAULTS)
        config={**main.config,'base':'http://127.0.0.1:9000/v1','model':'mock','review':'full'}
        library.plan(job,config)
        with patch.object(Gateway,'ask',return_value=translation.compact(answers)) as ask:
            jobs.process(job,self.home/'work',config,rules(),lambda:None)
        self.assertEqual(ask.call_count,1)
        self.assertTrue(ask.call_args.args[0][0]['content'].startswith('[TRANSLATE]'))
        for source,record in zip(sources,job['outputs']):
            _,original=vtt_core.parse(source.read_text('utf-8'))
            _,translated=vtt_core.parse(Path(record['path']).read_text('utf-8'))
            self.assertEqual([cue[1] for cue in original],[cue[1] for cue in translated])
        self.assertEqual(len(answers),541)
        self.assertEqual(translated[213][2],'好～')

if __name__=='__main__':
    unittest.main()
