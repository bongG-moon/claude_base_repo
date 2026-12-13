"""Build a declared ZIP from a dedicated distribution directory. No code execution."""
import argparse
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED
from package_contract import read_package
from installation_names import name_report


def prepare(source,output):
    source=Path(source).resolve();output=Path(output).resolve()
    if source.is_file() and source.suffix.lower()=='.md':
        if source.is_symlink(): raise ValueError('링크 파일은 배포할 수 없습니다.')
        if output.suffix.lower()!='.md': raise ValueError('단일 Markdown은 .md 출력 경로를 지정하세요. ZIP으로 자동 변환하지 않습니다.')
        raw=source.read_bytes(); raw.decode('utf-8-sig')
        if not raw: raise ValueError('빈 Markdown 파일입니다.')
        output.parent.mkdir(parents=True,exist_ok=True)
        with output.open('xb') as f: f.write(raw)
        return {'packageId':source.stem,'type':'Skill','format':'md',**name_report(output,'Skill')}
    if not source.is_dir(): raise ValueError('준비 폴더 또는 단일 .md 파일을 지정하세요.')
    if output.suffix.lower()!='.zip': raise ValueError('여러 파일이 든 폴더는 .zip 출력 경로를 지정하세요.')
    if output==source or source in output.parents: raise ValueError('ZIP 출력은 준비 폴더 바깥에 지정하세요.')
    if output.exists(): raise ValueError('같은 이름의 출력 파일이 있습니다. 새 이름을 지정하세요.')
    files=sorted(source.rglob('*'))
    for p in files:
        rel=p.relative_to(source)
        if p.is_symlink() or p.resolve()!=p.absolute(): raise ValueError(f'링크는 포함할 수 없습니다: {rel}')
        if any(part in {'.git','.venv','venv','node_modules','__pycache__'} for part in rel.parts) or p.name=='.env' or p.name.startswith('.env.'):
            raise ValueError(f'공유 준비 폴더에서 제외하세요: {rel}')
    files=[p for p in files if p.is_file()]
    if len(files)>2000 or sum(p.stat().st_size for p in files)>256*1024*1024:
        raise ValueError('파일 2,000개 또는 압축 해제 크기 256 MiB를 초과했습니다. 배포 파일을 나누어 주세요.')
    output.parent.mkdir(parents=True,exist_ok=True)
    created=False
    try:
        with output.open('x+b') as handle:
            created=True
            stored=set()
            for _ in range(2):
                handle.seek(0)
                handle.truncate()
                with ZipFile(handle,'w',ZIP_DEFLATED) as z:
                    for p in files:
                        name=p.relative_to(source).as_posix()
                        z.write(p,name,compress_type=ZIP_STORED if name in stored else None)
                    stored={e.filename for e in z.infolist() if e.file_size>max(1,e.compress_size)*200}
                if not stored: break
            if stored or handle.tell()>128*1024*1024:
                raise ValueError('ZIP이 128 MiB 또는 압축률 200배를 넘습니다. 배포 파일을 나누어 주세요.')
        with ZipFile(output) as z:
            package=read_package(z)
            if package is None: raise ValueError('준비 폴더 최상위에 ai-square.json이 필요합니다.')
        return {**package,**name_report(output,package['type'],package.get('entryPoint',''))}
    except Exception:
        if created: output.unlink(missing_ok=True)
        raise


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='P&T AI SQUARE 배포 ZIP 또는 단일 MD 준비')
    parser.add_argument('source',help='ai-square.json과 공유 파일을 넣은 폴더, 또는 단일 .md 파일')
    parser.add_argument('output',help='폴더는 새 .zip 경로, 단일 Markdown은 새 .md 경로')
    args=parser.parse_args()
    try:package=prepare(args.source,args.output)
    except (ValueError,OSError) as error:parser.error(str(error))
    print(f"배포 준비 완료: {args.output} ({package['packageId']})")
    identity=package['installationName']
    if identity:
        print(f"파일에 선언된 {identity['label']}: {identity['name']} ({identity['source']})")
    else:
        print(package['installationNameNotice'])
    if package.get('usageExample'):
        print('AI 사용 예시:', package['usageExample'])
    elif package.get('format') != 'md':
        print('AI 사용 예시가 없습니다. 원본에서 확인한 요청을 usageExample에 작성하거나 웹에서 입력하세요.')
    print('파일 구성만 확인했습니다. 코드 실행·의존성 설치·악성코드 검사는 하지 않았습니다.')
