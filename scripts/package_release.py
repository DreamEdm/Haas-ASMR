"""Assemble new directories from explicit inputs. No user profiles or sample media."""
import argparse
import hashlib
from pathlib import Path
import re
import shutil

ROOT=Path(__file__).resolve().parents[1]
BATS=['运行(转录)(CPU).bat','运行(转录)(GPU).bat','运行(转录)(GPU)(输出到当前文件夹).bat','运行环境检测.bat']
COMMON=['README.md','models/.gitkeep','desktop/engine/.gitignore','使用说明.md',*BATS,'licenses/EULA.txt','licenses/FFmpeg-GPLv3.txt','licenses/ffmpeg-version.txt','licenses/Haas.txt','licenses/LICENSE','licenses/Liquid-Glass.txt','licenses/sources.txt','licenses/ThirdPartyNotices.txt','licenses/fusion/*.txt','licenses/desktop/*.txt','licenses/desktop/*-LICENSE','desktop/engine/*.py','desktop/engine/rules/summary.md','desktop/engine/rules/*/prompt.md','desktop/engine/rules/*/translation.md']
SOURCE=['.gitignore','config.default.json','ui/index.html','ui/package*.json','ui/tsconfig.json','ui/vite.config.ts','ui/src/*.tsx','ui/src/*.ts','ui/src/style.css','ui/src/Haas-wave.svg','ui/src/components/liquid-glass/**/*.ts*','desktop/host/Program.cs','desktop/host/HaasDesktop.csproj','desktop/host/Haas-ASMR.ico','desktop/tests/test_engine.py','src/Haas.cs','src/worker.cpp','src/fusion/*.py','src/fusion/requirements.txt','patches/events.diff','scripts/package_release.py','licenses/sha256.txt']
SOURCE.extend('scripts/'+s+'.ps1' for s in 'build-desktop build-fusion package zip compile cpu release rebuild manifest batcheck analyze-hour cancel cases fault fftest hour layout sample verify'.split())
PORTABLE=['Haas-ASMR.exe','desktop/site/index.html','desktop/site/assets/*.css','desktop/site/assets/*.js','desktop/runtime/python313._pth','desktop/runtime/python313.zip','desktop/runtime/python.exe','desktop/runtime/*.dll','desktop/runtime/*.pyd','desktop/runtime/LICENSE.txt','desktop/runtime/pypdf/**/*.py','desktop/runtime/pypdf-6.11.0.dist-info/licenses/LICENSE','desktop/runtime/pypdf-6.11.0.dist-info/METADATA']

def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest().upper()

def normalize_diagnostics(p):
    # Only in our own native worker copies. Preserve offsets and source filenames.
    pattern=re.compile(rb'[a-zA-Z]:[\\/][ -~]{1,240}?[\\/](?=(?:ggml-src|ggml-\d+\.\d+\.\d+)[\\/]src[\\/])')
    import mmap
    with p.open('r+b') as f, mmap.mmap(f.fileno(),0) as image:
        for m in pattern.finditer(image):
            prefix=m[0]
            if b'%' in prefix or b'"' in prefix:
                raise ValueError('Unexpected diagnostic format')
            image[m.start():m.end()]=b'./'+b'_'*(len(prefix)-3)+b'/'

def package(dest,source):
    dest.mkdir(parents=True,exist_ok=False)
    def copy(p,rel=None):
        if p.is_symlink() or not p.is_file() or not p.resolve().is_relative_to(ROOT):
            raise ValueError(str(p))
        target=dest/(rel or p.relative_to(ROOT))
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(p,target)
        return target
    for mask in COMMON+SOURCE+([] if source else PORTABLE):
        files=list(ROOT.glob(mask))
        if not files:
            raise FileNotFoundError(mask)
        for p in files:
            if p.name.startswith('.') and p.name not in ('.gitignore','.gitkeep'):
                continue
            if p.suffix.lower() in ('.pyc','.log','.wav','.map','.vtt','.tmp'):
                raise ValueError(str(p))
            copy(p)
    if source:
        return
    copy(ROOT/'config.default.json','config.json')
    for line in (ROOT/'licenses/sha256.txt').read_text('utf-8-sig').splitlines():
        digest,file=line.split('  ',1)
        if file.replace('/','\\').lower().startswith('models\\'):
            continue
        if not re.fullmatch(r'bin\\(?:HaasFusion\\[^:/]+|[^\\/:]+\.(?:dll|exe))|models\\[^\\/:]+\.gguf',file,re.I) or '..' in Path(file).parts:
            raise ValueError(file)
        out=copy(ROOT/file)
        if sha(out)!=digest:
            raise ValueError('Check native manifest: '+file)
        if out.name in ('haas-worker.exe','haas-cpu.exe','haas-vulkan.exe'):
            normalize_diagnostics(out)
    for exe in ('Haas.exe','Haas-DesktopWorker.exe','haas-worker.exe','haas-vulkan.exe','haas-cpu.exe'):
        if not (dest/'bin'/exe).is_file():
            raise FileNotFoundError('Incomplete native manifest: '+exe)
    listing=[sha(p)+'  '+str(p.relative_to(dest)) for p in sorted(dest.rglob('*')) if p.is_file()]
    (dest/'licenses/portable-sha256.txt').write_text('\n'.join(listing)+'\n',encoding='utf-8')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('destination',type=Path)
    parser.add_argument('--source',action='store_true')
    args=parser.parse_args()
    package(args.destination.resolve(),args.source)


