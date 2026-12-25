"""Run from src/fusion with the build environment."""
from fusion import *
import tempfile
def test_top():
    # Nine events at different levels. Rank by loudness, then restore order.
    db=[-30,-10,-20,-9,-7,-30,-13,-15,-25]
    pool=[dict(a=i,db=v) for i,v in enumerate(db)]
    assert [p['a'] for p in choose(pool,5)]==[1,3,4,6,7]
    assert choose([],5)==[] and len(choose(pool,12))==9
    assert [p['a'] for p in choose(pool,8)]==[0,1,2,3,4,6,7,8]
    vals=np.full(900,-150.)
    for i,v in enumerate(db):vals[100*i+10:100*i+40]=v
    rec={}
    words=['ん♡','あ…','え♡','おっ♡','い…']
    placed=place(words,0,9000,(vals,vals,0),rec)
    assert [x['s'] for x in placed]==words
    assert rec['selected']==[1100,3100,4100,6100,7100]
    check(placed,9000)
    assert not place(words,0,9000,(vals*0-150,vals*0-150,0),{})
    fewer=place(words,0,9000,(vals,vals*0-150,0),{})
    assert ''.join(x['s'] for x in fewer)==''.join(words)
    check(fewer,9000)
def test_script():
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/'script.txt'
        p.write_text('【トラック３】\n\nはじめまして…ん♡あ♡お♡\n（SE：背景）\nさようなら。','utf8')
        s,lines=body(p)
        assert s=='はじめまして…ん♡あ♡お♡さようなら。'
        rows=[dict(a=0,b=1000,s='はじめまして'),dict(a=7500,b=8500,s='さようなら')]
        a,b,g,*_=align(s,rows,lines)
        l,r,_,_=g[1]
        assert groups(s[l:r])==['ん♡','あ♡','お♡']
        p.write_text('ん ん ん\nん\nん','utf8')
        bare,orig=body(p)
        assert gap_groups(bare,0,len(bare),orig)==['ん']*5
        try:align(s,[dict(a=0,b=2000,s='完全無関係的文章')],lines)
        except ValueError:pass
        else:raise AssertionError('unrelated script accepted')
def test_pdf_votes():
    from unittest.mock import patch
    with tempfile.TemporaryDirectory() as d:
        raw='【説明】\n朝の空 か、綺麗です。夜の海か静かです！'
        data=dict(version=1,groups=[dict(choices=['か','が'],positions=[raw.index('か'),raw.index('海')+1])])
        key=hashlib.sha256(json.dumps([raw,data],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        path=Path(d)/(key+'.pdfh.txt')
        path.write_bytes(raw.encode())
        side=path.with_suffix('.json')
        side.write_text(json.dumps(data),'utf8')
        text,lines=body(path)
        def vote(heard):
            return pdf_votes(path,text,lines,[dict(s=heard)])
        heard='朝の空ガ綺麗です夜の海が静かです'
        with patch.dict(os.environ,HAAS_PDF_SCRIPT=''):
            with patch.object(Path,'read_bytes',side_effect=AssertionError):
                assert vote(heard)==(text,None)
        with patch.dict(os.environ,HAAS_PDF_SCRIPT=str(path.resolve())):
            assert vote(heard)[0]=='朝の空が、綺麗です。夜の海が静かです！'
            for noisy in (heard[:8],heard.replace('ガ','か'),heard*2,''):
                assert vote(noisy)[0]==text
            side.write_text('{}','utf8')
            assert vote(heard)==(text,dict(status='invalid-or-missing'))
            side.unlink()
            assert vote(heard)[0]==text

test_pdf_votes()
test_top()
test_script()
print('PASS top K, order, ties, fewer candidates, silence, metadata, mismatch')
