"""Synthetic fixtures only. No OCR models, profile or media library required."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'engine'))
import library as lib


class Matching(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.root=self.base/'work'
        self.reader=Mock(hints={},read=Mock(return_value='サンプル'))
        self.cache=self.base/'cache'

    def files(self,folder,*names):
        directory=self.root/folder
        directory.mkdir(parents=True,exist_ok=True)
        paths=[directory/name for name in names]
        for p in paths:
            p.write_text('例文' if p.suffix=='.txt' else '',encoding='utf8')
        return paths

    def scan(self,*paths):
        return lib.discover(paths or [self.root],{'mode':'asr'},self.reader,self.cache)['tracks']

    def picks(self,expected,*paths):
        tracks=self.scan(*paths)
        self.assertEqual([t['pick'] for t in tracks],expected)
        return tracks

    def test_versions_subsets_and_manual_pdf(self):
        for d in ('本編','本編SE無し'):
            audio=self.files(d,*(f'#{i} A.wav' for i in range(1,17)))
            self.files(d,*(f'#{i} A.vtt' for i in range(1,17)))
        fw=str.maketrans('0123456789','０１２３４５６７８９')
        txt=self.files('元になった小説/テキスト',*(f'【トラック{i}】.txt'.translate(fw) for i in range(1,17)))
        pdf=self.files('元になった小説/PDF',*(f'{i}.pdf'.translate(fw) for i in range(1,17)))
        self.files('.','跟踪日志.txt','角色.txt','曲目表.txt')
        tracks=self.picks([0]*16)
        self.assertEqual([len(t['versions']) for t in tracks],[2]*16)
        for inputs,expected in [([audio[0].parent],txt),([audio[9]],[txt[9]]),(audio[::4],txt[::4])]:
            subset=self.picks([0]*len(expected),*inputs)
            self.assertEqual([Path(t['scripts'][0]['path']) for t in subset],expected)
        self.reader.read.assert_not_called()
        rows=lib.match_script_folder(tracks,pdf[0].parent,self.reader,self.cache)
        self.assertEqual([Path(row[0]['path']) for row in rows],pdf)
        self.reader.prime.assert_called_once_with(pdf)
        self.assertEqual(self.reader.read.call_count,16)
        for row in rows:
            self.assertFalse(row[0]['uncertain'])
            self.assertTrue((self.cache/(row[0]['pdfText']+'.pdf.txt')).is_file())

    def test_custom_audio_sibling_and_different_titles(self):
        audio=self.files('任意の録音','#01 标题A.wav','第２話 标题C.wav','音声 Chapter 03.wav')
        self.files('台本','01 标题B.txt','Chapter 02 标题D.txt','異名【トラック３】.txt')
        self.picks([0,0,0])
        self.picks([0],audio[0])
        self.picks([0,0,0],audio[0].parent)

    def test_manual_order_and_missing_number(self):
        self.files('本編','#1 A.wav','#2 B.wav','#3 C.wav')
        tracks=self.picks([-1,-1,-1])[::-1]
        docs=self.files('../manual','01 异名.txt','03 其他.txt')
        rows=lib.match_script_folder(tracks,docs[0].parent,self.reader,self.cache)
        self.assertEqual([Path(row[0]['path']) if row else None for row in rows],[docs[1],None,docs[0]])
        self.assertEqual([t['pick'] for t in tracks],[-1]*3)

    def test_main_excludes_other_nested_audio_branch(self):
        self.files('本編','01.wav')
        self.files('extra/本編','01.wav')
        self.files('extra/台本','01.txt')
        self.picks([-1,0])

    def test_independent_collection_and_subset(self):
        audio=self.files('本編','#01 标题A.wav','#2 标题C.wav')
        self.files('別冊','01 标题B.txt','02 标题D.txt','readme.txt')
        self.picks([0,0])
        self.picks([0],audio[1])

    def test_local_mismatch_and_metadata(self):
        self.files('.','#01 A.wav','01 B.txt','跟踪日志.txt','角色.txt','曲目表.txt')
        with patch.object(lib,'script_text',wraps=lib.script_text) as read:
            self.picks([-2])
            self.assertEqual(read.call_count,1)

    def test_no_shift_and_duplicates(self):
        self.files('本編','01 A.wav','02 B.wav','03 C.wav')
        self.files('台本','01 A.txt','第１話.txt','03.txt')
        tracks=self.picks([-2,-1,0])
        self.assertEqual(len(tracks[0]['scripts']),2)

    def test_natural_order_review_and_title(self):
        self.files('音声','02 A.wav','10 B.wav')
        docs=self.files('台本','Page2.txt','Page10.txt')
        tracks=self.picks([-2,-2])
        self.assertEqual([Path(t['scripts'][0]['path']) for t in tracks],docs)
        exact=self.files('../manual','B.txt','A.txt')
        rows=lib.match_script_folder(tracks,exact[0].parent,self.reader,self.cache)
        self.assertEqual([Path(row[0]['path']) for row in rows],exact[::-1])
        self.assertFalse(any(row[0]['uncertain'] for row in rows))

    def test_separate_branches(self):
        for d in ('左','右'):
            self.files(d+'/本編','01.wav')
        self.files('左/台本','01.txt')
        self.files('台本','01.txt')
        tracks=self.scan()
        self.assertEqual({t['branch']:t['pick'] for t in tracks},{'左':0,'右':-1})

    def test_shared_pdf_and_depth(self):
        self.files('本編','01.wav','02.wav')
        self.files('別/深/奥/台本','01.txt')
        pdf,=self.files('PDF','台本.pdf')
        self.reader.read.return_value='Chapter 1\n例一\nChapter 2\n例二'
        tracks=self.picks([0,0])
        self.reader.read.assert_called_once_with(pdf)
        self.assertEqual([t['scripts'][0]['chapter'] for t in tracks],[1,2])

    def test_no_neighboring_work(self):
        self.files('.','01.wav')
        self.files('../foreign/台本','01.txt')
        self.picks([-1])

    def test_local_complete_number_sets(self):
        self.files('.','#01 A.wav','#02 B.wav','01 C.txt','02 D.txt','01 C.pdf','02 D.pdf')
        self.picks([0,0])
        self.reader.read.assert_not_called()
        self.files('second','01 X.wav','02 Y.wav','01 E.pdf','02 F.pdf')
        self.picks([0,0],self.root/'second')
        self.assertEqual(self.reader.read.call_count,2)

    def test_shared_prefix_position_fallback(self):
        self.files('.','01.wav','02.wav')
        docs=self.files('.','台本甲.txt','台本乙.txt')
        with patch.object(lib,'script_text',wraps=lib.script_text) as read:
            tracks=self.picks([-2,-2])
            self.assertEqual(read.call_count,2)
        self.assertEqual([Path(t['scripts'][0]['path']) for t in tracks],sorted(docs))

    def test_numbered_scripts_plain_audio(self):
        self.files('.','Take10.wav','Take2.wav')
        self.files('台本','02.txt','01.txt')
        tracks=self.picks([-2,-2])
        self.assertEqual({t['title']:Path(t['scripts'][0]['path']).stem for t in tracks},
                         {'Take2':'01','Take10':'02'})

    def test_pdf_beats_positional_and_invalid_only(self):
        self.files('.','01.wav','02.wav','03.wav')
        self.files('テキスト','a.txt','b.txt','c.txt')
        good,bad=self.files('台本','01.txt','02.txt')
        bad.write_bytes(bytes([0x81]))  # Incomplete UTF-8 and CP932 sequence.
        pdf=self.files('PDF','01.pdf','02.pdf','03.pdf')
        tracks=self.picks([0,0,0])
        self.assertEqual([Path(t['scripts'][0]['path']) for t in tracks],[good,*pdf[1:]])
        self.reader.prime.assert_called_once_with(pdf[1:])
        self.assertEqual(self.reader.read.call_count,2)

    def test_explicit_external_paths_and_dedup(self):
        audio=self.files('本編','01.wav','02.wav','03.wav')
        txt,pdf=self.files('../other/volume','01.txt','02.pdf')
        local,=self.files('台本','03.txt')
        tracks=self.picks([0,0,0],*audio,txt,pdf,txt,pdf,local)
        self.assertEqual([Path(t['scripts'][0]['path']) for t in tracks],
                         [txt.resolve(),pdf.resolve(),local])
        self.reader.read.assert_called_once_with(pdf.resolve())

    def test_explicit_subset_in_unmarked_sibling(self):
        audio=self.files('本編','01.wav','02.wav')
        txt,=self.files('別冊','02.txt')
        self.picks([-1,0],*audio,txt,txt)

    def test_invalid_text_without_alternative_stays_visible(self):
        self.files('.','01.wav')
        bad,=self.files('台本','01.txt')
        bad.write_bytes(bytes([0x81]))
        self.assertTrue(self.picks([-2])[0]['scripts'][0]['invalid'])


if __name__=='__main__':
    unittest.main()
