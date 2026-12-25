from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'engine'))
import main


class FolderIntegration(unittest.TestCase):
    def test_auto_txt_to_pdf(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(main,'emit'))
        main.init(root/'profile')
        work=root/'work'
        audio=work/'本編'
        txt=work/'元になった小説'/'テキスト'
        pdf=txt.parent/'PDF'
        for d in (audio,txt,pdf):
            d.mkdir(parents=True)
        for i in range(1,17):
            n=str(i).translate(str.maketrans('0123456789','０１２３４５６７８９'))
            (audio/f'#{i} 異名.wav').touch()
            (txt/f'【トラック{n}】.txt').write_text('テストです。',encoding='utf8')
            (pdf/f'{n}.pdf').touch()
        main.handle(dict(cmd='scan',paths=[str(audio)]))
        job=main.queue[0]
        self.assertEqual(len(job['tracks']),16)
        def selected():
            return [Path(t['scripts'][t['pick']]['path']).suffix if t['pick']>=0 else None
                    for t in job['tracks']]
        self.assertEqual(selected(),['.txt']*16)
        with patch.object(main.library.prep,'pdf_pages',return_value=['テストです。']):
            main.handle(dict(cmd='scriptFolder',id=job['id'],path=str(pdf)))
        self.assertEqual(selected(),['.pdf']*16)


class FolderCommand(unittest.TestCase):
    def setUp(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.emit=self.enterContext(patch.object(main,'emit'))
        self.enterContext(patch.object(main.library,'plan'))
        self.match=self.enterContext(patch.object(main.library,'match_script_folder',create=True))
        main.init(root/'profile')
        self.msg=dict(cmd='scriptFolder',id='work',path=str(root))
        self.job=dict(id='work',home=str(root),status='draft',options={},
                      tracks=[dict(versions=[],scripts=[dict(path='auto.txt')],pick=0) for _ in range(6)])
        main.queue.append(self.job)
        self.match.return_value=[[dict(path=f'{i}.pdf')] for i in range(6)]

    def test_merge_and_reopen(self):
        for i,pick in [(1,0),(2,-1)]:
            main.handle(dict(cmd='pick',id='work',track=i,pick=pick))
        with patch.object(main.library,'candidates',return_value=[dict(path='manual.txt')]):
            main.handle(dict(cmd='script',id='work',track=3,path='manual.txt'))
        main.init(main.folder)
        self.match.return_value[4]=[]
        self.match.return_value[5].append(dict(path='other.pdf'))
        message=main.handle(self.msg)['message']
        for part in ('候选 3','匹配 1','待确认 1','未匹配 1','保留手选 3'):
            self.assertIn(part,message)
        main.init(main.folder)
        job=main.queue[0]
        self.assertEqual(job['status'],'waiting')
        self.assertEqual([t['pick'] for t in job['tracks']],[0,0,-1,0,0,-2])
        self.assertEqual([t['scripts'][0]['path'] for t in job['tracks']],
                         ['0.pdf','auto.txt','auto.txt','manual.txt','auto.txt','5.pdf'])
        self.match.return_value[5].pop()
        main.handle(self.msg)
        self.assertEqual(job['status'],'draft')

    def test_empty_and_failure_leave_job_intact(self):
        before=deepcopy(self.job)
        with patch.object(main,'save',side_effect=OSError):
            with self.assertRaises(OSError):
                main.handle(self.msg)
            self.match.return_value=[[]]*6
            self.assertIn('未匹配 6',main.handle(self.msg)['message'])
            self.match.return_value=[]
            with self.assertRaises(ValueError):
                main.handle(self.msg)
        self.assertEqual(main.queue,[before])
        self.assertFalse(main.reading_scripts)

    def test_concurrent_edits(self):
        started,release=threading.Event(),threading.Event()
        def scan(tracks,path,reader,snapshots):
            tracks[0]['pick']=-1
            started.set()
            self.assertTrue(release.wait(5))
            return self.match.return_value
        self.match.side_effect=scan
        with ThreadPoolExecutor(1) as pool:
            future=pool.submit(main.handle,self.msg)
            try:
                self.assertTrue(started.wait(5))
                self.assertEqual(self.job['tracks'][0]['pick'],0)
                for cmd in ('scriptFolder','script','pick','queue','dismiss','removeFiles'):
                    with self.assertRaisesRegex(ValueError,'等待'):
                        main.handle(dict(self.msg,cmd=cmd,track=0))
                main.handle(dict(cmd='reference',id='work',track=0,checked=True))
            finally:
                release.set()
            future.result()
        self.assertTrue(self.job['tracks'][0]['reference'])

    def test_dispatch_and_editability(self):
        for state in ('queued','running','done'):
            self.job['status']=state
            with self.assertRaises(ValueError):
                main.handle(self.msg)
        self.match.assert_not_called()
        self.job['status']='failed'
        main.dispatch(dict(self.msg,seq=7))
        events=[c.kwargs for c in self.emit.call_args_list]
        self.assertEqual([e['delta'] for e in events if e['type']=='scan'],[1,-1])
        self.assertEqual(events[-2]['seq'],7)
        self.assertEqual(self.job['status'],'draft')


if __name__=='__main__':
    unittest.main()
