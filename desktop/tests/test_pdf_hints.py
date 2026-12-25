import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'desktop/engine'))
import jobs


class PdfHints(unittest.TestCase):
    def test_only_declared_pua(self):
        hints={'\ue000':['か','が'],'\ue001':['あ'],'字':['い']}
        raw='\ue900\ue000字\U000f0000\ue001\ue000'
        self.assertEqual(jobs.pdf_defaults(raw,hints),
                         ('\ue900か字\U000f0000あか',[dict(choices=['か','が'],positions=[1,5])]))
        self.assertEqual(jobs.pdf_defaults(raw,{}),(raw,[]))
        self.assertEqual(jobs.pdf_defaults('\ue000\ue900',{'\ue000':[]} ),('�\ue900',[]))

    def test_desktop_to_fusion(self):
        import numpy as np
        import soundfile as sf
        with tempfile.TemporaryDirectory() as folder:
            cache=Path(folder)
            raw='A: 朝の空\ue000、綺麗です。\n夜の海\ue000静かです！'
            key=jobs.digest(raw)
            jobs.write(cache/'scripts'/(key+'.pdf.txt'),raw)
            item=dict(path='example.pdf',pdfText=key,start=0,end=2)
            def prepare(hints):
                return jobs.script_for(dict(pick=0,scripts=[dict(item,pdfHints=hints)]),cache)
            script=prepare({'\ue000':['か','が']})
            audit=json.loads(script.with_suffix('.audit.json').read_text('utf8'))
            self.assertTrue(audit)
            self.assertNotIn('\ue000',str(audit))
            self.assertNotIn('朝の空',str(audit))
            data=json.loads(script.with_suffix('.json').read_text('utf8'))
            self.assertEqual(script.name,jobs.digest([script.read_text('utf8'),data])+'.pdfh.txt')
            self.assertNotEqual(script,prepare({'\ue000':['か','に']}))
            self.assertFalse(prepare({}).name.endswith('.pdfh.txt'))
            self.assertEqual(script.read_text('utf8'),'朝の空か、綺麗です。\n夜の海か静かです！')
            with patch.object(Path,'exists',return_value=True),patch.object(jobs.subprocess,'Popen') as worker:
                # Capture the actual worker environment without a model or audio decoder.
                proc=worker.return_value.__enter__.return_value
                proc.wait.return_value=0
                jobs.run_haas(cache/'ja'/'work','cpu',['--script',script],lambda *_:None)
                env=worker.call_args.kwargs['env']
            wav=cache/'test.wav'
            sf.write(wav,np.zeros(36000),12000)
            rows=[dict(a=0,b=1100,s='朝の空が綺麗です'),dict(a=1200,b=2500,s='夜の海が静かです')]
            job=cache/'job.json'
            jobs.save(job,dict(wav=str(wav),script=str(script),rows=rows,
                               audit=str(cache/'audit'),result=str(cache/'out')))
            report=jobs.subprocess.check_output([sys.executable,'-B','-X','utf8','-m','fusion',job],
                                                cwd=root/'src/fusion',env=env).decode()
            self.assertIn('changed=2',report)
            audit=(cache/'audit').read_text('utf8')
            self.assertNotIn('朝の空',audit+report)
            self.assertEqual(json.loads(audit)['pdfHints']['groups'][0]['votes'],[0,2])
            items=json.loads((cache/'out').read_text('utf8'))
            self.assertEqual(''.join(i['s'] for i in items),'朝の空が、綺麗です。夜の海が静かです！')

if __name__=='__main__':
    unittest.main()
