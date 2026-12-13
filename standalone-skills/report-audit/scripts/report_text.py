"""Read local report text without Office automation, network or active content."""
from dataclasses import dataclass
import csv
import datetime
import html
from html.parser import HTMLParser
import io
import json
import os
from pathlib import Path
import re
import sys
from xml.parsers import expat
import zipfile

LIMIT = 32 * 1024 * 1024


def local(path):
    if path.anchor.startswith(("//", "\\\\")):
        raise ValueError("로컬 파일 경로를 사용하세요.")
    path = path.absolute()
    for item in (*reversed(path.parents), path):
        if item.is_symlink() or (os.path.lexists(item) and getattr(item.lstat(), "st_file_attributes", 0) & 0x400):
            raise ValueError("연결된 경로는 지원하지 않습니다.")
    return path


def read(path, limit=LIMIT):
    path = local(path)
    if not path.is_file():
        raise ValueError(f"입력 파일을 찾을 수 없습니다. {path.name}")
    with path.open("rb") as f:
        buf = f.read(limit + 1)
    if len(buf) > limit:
        raise ValueError(f"파일 한도 {limit:,}바이트 초과. 필요한 부분만 지정하세요.")
    return buf


def records(path, allowed, required):
    raw = read(path, 2 * 1024 * 1024).decode("utf-8-sig")
    if path.suffix.lower() == ".csv":
        reader = csv.DictReader(io.StringIO(raw, newline=""), strict=True)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError("CSV 머리글이 비었거나 중복되었습니다.")
        rows = list(reader)
    elif path.suffix.lower() == ".json":
        def unique(pairs):
            if len(dict(pairs)) != len(pairs):
                raise ValueError("JSON에 중복 속성이 있습니다.")
            return dict(pairs)
        rows = json.loads(raw, object_pairs_hook=unique, parse_float=str, parse_int=str)
    else:
        raise ValueError("UTF-8 CSV 또는 JSON 배열을 사용하세요.")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 1000:
        raise ValueError("입력은 1~1,000개 항목의 목록이어야 합니다.")
    for i, row in enumerate(rows, 1):
        if (not isinstance(row, dict) or not required <= row.keys() <= allowed or
                any(not isinstance(v, str) or len(v) > 4000 for v in row.values())):
            raise ValueError(f"{i}번째 자료의 열 이름과 값을 확인하세요. 필수 열 {', '.join(sorted(required))}")
    return rows


def output_path(skill, stem, extension, explicit=None):
    now = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    return local(explicit or Path(skill) / "outputs" / f"{stem}-{now}{extension}")


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    local(path)
    with path.open("xb") as f:
        try:
            f.write(data)
            f.flush()
        except OSError:
            f.close()
            path.unlink(missing_ok=True)
            raise


def save_json(path, data):
    save(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf8"))


def cli(run):
    try:
        result = run()
    except (ValueError, OSError, csv.Error, RecursionError, expat.ExpatError, zipfile.BadZipFile,
            NotImplementedError, OverflowError, RuntimeError) as e:
        if isinstance(e, FileExistsError):
            msg = "이미 존재하는 출력입니다. 새 파일명을 지정하세요."
        elif isinstance(e, UnicodeError):
            msg = "인코딩을 확인하세요. UTF-8 파일만 지원합니다."
        elif isinstance(e, (expat.ExpatError, zipfile.BadZipFile, NotImplementedError)):
            msg = "지원하는 일반 Office 파일인지 확인하세요. 보호 문서는 승인된 앱에서 확인하세요."
        else:
            msg = str(e)[:280]
        print(json.dumps(dict(status="failed", complete=False, message=msg), ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


@dataclass
class Span:
    part: str
    start: int
    end: int
    text: str
    group: int
    cell: int


class Markup(HTMLParser):
    """Capture text spans only. Never edit attributes or evaluate script."""
    hidden = {"script", "style", "template", "noscript", "svg", "textarea", "title", "iframe"}
    blocks = {"p", "div", "br", "section", "li", "tr", "table", "article", "header", "footer",
              "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self, source, part, add):
        super().__init__(convert_charrefs=False)
        self.source, self.part, self.add = source, part, add
        self.starts = [0] + [m.end() for m in re.finditer("\n", source)]
        self.group = self.cell = self.row = 0
        self.skip = []
        self.last = None
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag in self.hidden:
            self.skip.append(tag)
        if self.skip:
            return
        if tag == "tr":
            self.row += 1
        if tag in {"td", "th"}:
            self.cell += 1
        if tag == "tr" or (tag in self.blocks and not self.row):
            self.group += 1

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.pop()
            return
        if tag == "tr":
            self.row = max(0, self.row - 1)
        if tag in self.blocks and not self.row:
            self.group += 1

    def handle_data(self, data):
        if self.skip or not data:
            return
        line, col = self.getpos()
        start = self.starts[line - 1] + col
        end = start + len(data)
        if self.source[start:end] != data:
            raise ValueError("HTML 문자 위치가 원본과 다릅니다.")
        if self.last and self.last.end == start:
            self.last.end = end
            self.last.text += html.unescape(data)
        else:
            self.last = Span(self.part, start, end, html.unescape(data), self.group, self.cell)
            self.add(self.last)

    def handle_entityref(self, name):
        self._entity("&" + name)

    def handle_charref(self, name):
        self._entity("&#" + name)

    def _entity(self, value):
        line, col = self.getpos()
        end = self.starts[line - 1] + col + len(value)
        self.handle_data(value + (";" if self.source[end:end+1] == ";" else ""))


def office_spans(data, part, add):
    if b"\x00" in data or b"<!DOCTYPE" in data or b"<!ENTITY" in data or b"<![CDATA[" in data:
        raise ValueError("지원하지 않는 XML 구조입니다.")
    parser = expat.ParserCreate("UTF-8", namespace_separator="|")
    group = row = cell = 0
    start = None
    def opening(name, attrs):
        nonlocal group, row, cell, start
        local_name = name.rsplit("|", 1)[-1]
        if local_name == "tr":
            group += 1
            row += 1
        elif local_name == "tc":
            cell += 1
        elif local_name in {"p", "br"} and not row:
            group += 1
        if local_name == "t" and ("/wordprocessingml/" in name or "/drawingml/" in name):
            marker = data.index(b">", parser.CurrentByteIndex)
            if data[marker-1:marker] != b"/":
                start = marker + 1

    def closing(name):
        nonlocal start, row
        local_name = name.rsplit("|", 1)[-1]
        if local_name == "tr":
            row -= 1
        if local_name == "t" and start is not None:
            end = parser.CurrentByteIndex
            raw = data[start:end]
            if b"<" in raw:
                raise ValueError("하나의 문구에 중첩된 XML은 지원하지 않습니다.")
            add(Span(part, start, end, html.unescape(raw.decode("utf8")), group, cell))
            start = None
    parser.StartElementHandler = opening
    parser.EndElementHandler = closing
    parser.Parse(data, True)


class Document:
    def __init__(self, path, data):
        self.data, self.path = data, path
        self.ext = path.suffix.lower()
        self.office = self.ext in {".docx", ".pptx"}
        self.html = self.ext in {".html", ".htm"}
        self.parts, self.spans = {}, []
        part = "body"
        if self.office:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                items = z.infolist()
                if (len(items) > 4000 or sum(i.file_size for i in items) > LIMIT * 3 or
                        len(set(z.namelist())) != len(items) or any(i.flag_bits & 1 for i in items)):
                    raise ValueError("암호화, 중복 파일명 또는 압축 해제 크기 제한을 확인하세요.")
                if any("_xmlsignatures/" in n.lower() or n.lower().endswith("vbaproject.bin") for n in z.namelist()):
                    raise ValueError("서명 또는 매크로가 있는 Office 문서는 처리하지 않습니다.")
                pattern = r"word/document\.xml" if self.ext == ".docx" else r"ppt/slides/slide[0-9]+\.xml"
                for name in z.namelist():
                    if re.fullmatch(pattern, name):
                        self.parts[name] = z.read(name)
                        office_spans(self.parts[name], name, self.add)
        elif self.html or self.ext in {".md", ".txt"}:
            source = data.decode("utf-8")
            self.parts[part] = source
            if self.html:
                Markup(source, part, self.add)
            else:
                off = 0
                for i, line in enumerate(source.splitlines(True), 1):
                    text = line.rstrip("\r\n")
                    self.add(Span(part, off, off + len(text), text, i, 0))
                    off += len(line)
        else:
            raise ValueError("지원 형식은 UTF-8 .txt .md .html 또는 일반 .docx .pptx입니다.")
        self.spans = [s for s in self.spans if s.text.strip()]
        if not self.spans:
            raise ValueError("지원하는 본문 텍스트가 없습니다. 이미지나 보호 문서는 별도 검토하세요.")

    def add(self, span):
        if len(self.spans) >= 100000:
            raise ValueError("텍스트 조각 10만 개를 초과합니다. 검토 범위를 나누세요.")
        self.spans.append(span)
