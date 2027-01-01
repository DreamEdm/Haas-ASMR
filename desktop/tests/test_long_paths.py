"""Run with the embedded Python. Optional HAAS_TEST_AUDIO enables real inference."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path as NativePath

sys.path.insert(0,str(NativePath(__file__).resolve().parents[1]/'engine'))
import library, jobs, main, vtt_core
from storage import Path, ROOT, display_path, write

class LongPaths(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.deep=self.base
        for i in range(10):
            self.deep/=str(i)+'【長い作品名】中文 こんにちは 🌙'*5
        self.deep.mkdir(parents=True)

    def test_paths(self):
        p=self.deep/'01 音声.wav'
        write(p,b'audio')
        self.assertTrue(os.fspath(p).startswith('\\\\?\\'))
        self.assertEqual(str(p),display_path(os.fspath(p)))
        unc=Path(r'\\server\share')/p.relative_to(self.base)
        self.assertTrue(os.fspath(unc).startswith('\\\\?\\UNC\\'))
        self.assertEqual(str(unc),display_path(os.fspath(unc)))
        job=library.discover([str(self.deep)],dict(main.DEFAULTS,mode='asr'))
        library.plan(job,{})
        version=job['tracks'][0]['versions'][0]
        self.assertEqual(version['path'],str(p))
        self.assertEqual(version['target'],str(p.with_suffix('.vtt')))
        self.assertFalse(version['shortened'])
        self.assertEqual(jobs.publish(version,b'out',True)['path'],version['target'])
        self.assertEqual(Path(version['target']).read_bytes(),b'out')

    def test_scripts_and_custom_directory(self):
        import pymupdf
        p=self.deep/'01 音声.wav'
        write(p,b'audio')
        dest=self.deep/'字幕'
        options=dict(main.DEFAULTS,mode='asr',save='custom',target=str(dest))
        for ext in ('.pdf','.txt'):
            script=p.with_suffix(ext)
            if ext=='.pdf':
                with pymupdf.open() as doc:
                    doc.new_page().insert_text((50,50),'おはようございます。',fontname='japan')
                    write(script,doc.tobytes())
            else:
                write(script,'おはようございます。')
            job=library.discover([str(p)],options,cache_root=self.base/'cache')
            library.plan(job,{})
            track=job['tracks'][0]
            self.assertEqual(track['pick'],0)
            self.assertEqual(track['scripts'][0]['path'],str(script))
            self.assertEqual(track['versions'][0]['target'],str(dest/'01 音声.vtt'))
            script.unlink()

    def test_limit_and_conflicts(self):
        original=self.deep/('音'+'🌙'*125+'.vtt')
        write(original,b'keep')
        for japanese in (True,False):
            version=dict(base=str(original))
            a=jobs.publish(version,b'first',japanese)
            self.assertTrue(version['shortened'])
            self.assertLessEqual(len(Path(a['path']).name.encode('utf-16-le')),510)
            self.assertTrue(jobs.publish(version,b'first',japanese)['reused'])
            b=jobs.publish(version,b'second',japanese)
            self.assertNotEqual(a['path'],b['path'])
            self.assertEqual(Path(a['path']).read_bytes(),b'first')
        self.assertEqual(original.read_bytes(),b'keep')
        self.assertFalse(list(self.deep.glob('*.tmp')))

    @unittest.skipUnless(os.environ.get('HAAS_TEST_AUDIO'),'set HAAS_TEST_AUDIO to a speech clip')
    def test_real_audio(self):
        # Use an isolated copy of the CLI so its logs never replace personal history.
        root=self.base/'app'
        (root/'models').mkdir(parents=True)
        shutil.copytree(ROOT/'bin',root/'bin')
        shutil.copyfile(ROOT/'config.default.json',root/'config.json')
        model='haas-ja-v1.5-f16.gguf'
        shutil.copyfile(ROOT/'models'/model,root/'models'/model)
        source=Path(os.environ['HAAS_TEST_AUDIO']).resolve(strict=True)
        device=os.environ.get('HAAS_TEST_DEVICE','cpu')
        results=[]
        for kind in ('short','long','desktop'):
            folder=self.base/kind if kind=='short' else self.deep/kind
            folder.mkdir()
            p=folder/(('01' if kind=='short' else '01 '+'あ'*244+'🌙')+source.suffix)
            shutil.copyfile(source,p)
            out=p.with_suffix('.vtt')
            if kind!='desktop':
                cmd=[root/'bin'/'Haas.exe','--'+device,'--formats','vtt,srt,lrc','--postprocess','off',str(folder)]
                result=subprocess.run(cmd,capture_output=True,timeout=180)
                self.assertEqual(result.returncode,0,(root/'logs'/'latest.log').read_text('utf-8-sig')[-600:])
                self.assertTrue(all(p.with_suffix(ext).stat().st_size for ext in ('.srt','.lrc')))
            else:
                with patch.object(main,'emit'):
                    main.init(self.base/'profile')
                    main.handle(dict(cmd='scan',paths=[str(p)]))
                    job=main.queue[0]
                    main.handle(dict(cmd='options',id=job['id'],changes=dict(device=device,mode='asr')))
                    main.handle(dict(cmd='queue',id=job['id']))
                    main.run_queue(once=True)
                self.assertEqual(job['status'],'done',job['error'])
                self.assertEqual(job['outputs'][0]['path'],str(out))
            text=out.read_text('utf-8-sig')
            cues=vtt_core.parse(text)[1]
            self.assertTrue(cues)
            print(kind,device,len(str(p).encode('utf-16-le'))//2,len(cues),file=sys.stderr)
            results.append(text)
        self.assertEqual(results[0],results[1])
        self.assertEqual(results[0],results[2])

if __name__=='__main__':
    unittest.main()
