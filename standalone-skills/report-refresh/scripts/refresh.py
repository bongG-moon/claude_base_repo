"""Replace precisely identified report text and verify the new copy."""
import argparse
from collections import defaultdict
import html
import io
from pathlib import Path
import re
import zipfile

from report_text import Document, LIMIT, cli, output_path, read, records, save, save_json


def apply(doc, changes, values):
    ids = defaultdict(list)
    for i, s in enumerate(doc.spans, 1):
        ids[s.part].append(i)
    replacements = defaultdict(list)
    inserted = 0
    for index, change in enumerate(changes, 1):
        old = change["before"]
        key = change.get("metric", "")
        if key:
            if key not in values or change.get("after"):
                raise ValueError(f"변경 {index}의 최신 지표가 없거나 직접 변경값과 중복됩니다.")
            new = values[key]
        elif "after" in change:
            new = change["after"]
        else:
            raise ValueError(f"변경 {index}의 after 또는 metric이 필요합니다.")
        if (not old.strip() or not new.strip() or re.search(r"[\x00-\x1f]", new)
                or old == new):
            raise ValueError(f"변경 {index}의 원문과 새 문구는 서로 다른 한 줄이어야 합니다.")
        subset = ids.get(change["part"], []) if change.get("part") else range(1, len(doc.spans)+1)
        if change.get("id"):
            idx = int(change["id"])
            subset = [idx] if idx in subset else []
        count = int(change.get("count") or 1)
        if not 1 <= count <= 10000:
            raise ValueError("변경 위치 수는 1~10,000개입니다.")
        left = r"(?<![\d+\-−])" if old[0].isdigit() else ""
        right = r"(?!\d)" if old[-1].isdigit() else ""
        pattern = re.compile(left + re.escape(old) + right)
        matched = 0
        for idx in subset:
            s = doc.spans[idx-1]
            if old not in s.text:
                continue
            for match in pattern.finditer(s.text):
                lo, hi = match.span()
                if old[0].isdigit() and re.search(r"\d[,.]$", s.text[:lo]):
                    continue
                if old[-1].isdigit() and re.match(r"[,.]\d", s.text[hi:]):
                    continue
                matched += 1
                if matched > count:
                    raise ValueError(f"변경 {index}의 일치 위치가 {count}개보다 많습니다. id 또는 긴 원문을 지정하세요.")
                inserted += len(new)
                if inserted > LIMIT:
                    raise ValueError("변경량 한도를 초과했습니다. 변경 문구와 위치를 확인하세요.")
                replacements[idx].append((lo, hi, new))
        if matched != count:
            raise ValueError(f"변경 {index}의 일치 위치 {matched}개, 예상 {count}개. 원문과 위치를 확인하세요.")

    expected, offsets = [], defaultdict(list)
    for idx, span in enumerate(doc.spans, 1):
        text = span.text
        if idx in replacements:
            limit = len(text)
            for lo, hi, new in sorted(replacements[idx], reverse=True):
                if hi > limit:
                    raise ValueError(f"{idx}번 위치의 변경 범위가 겹칩니다.")
                text = text[:lo] + new + text[hi:]
                limit = lo
            encoded = html.escape(text, quote=False) if doc.html or doc.office else text
            if doc.office:
                encoded = encoded.encode("utf8")
            offsets[span.part].append((span.start, span.end, encoded))
        expected.append((span.part, text))
    parts = {}
    for part, spans in offsets.items():
        source = doc.parts[part]
        pieces = []
        start = 0
        for a, b, chunk in spans:
            pieces.extend([source[start:a], chunk])
            start = b
        pieces.append(source[start:])
        parts[part] = source[:0].join(pieces)
    if not doc.office:
        output = parts["body"].encode("utf8")
    else:
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(doc.data)) as z, zipfile.ZipFile(buf, "w") as new_zip:
            for info in z.infolist():
                name = info.filename
                new_zip.writestr(info, parts[name] if name in parts else z.read(name))
        output = buf.getvalue()
        with zipfile.ZipFile(io.BytesIO(doc.data)) as before, zipfile.ZipFile(io.BytesIO(output)) as after:
            if before.namelist() != after.namelist() or any(
                    before.read(p) != after.read(p) for p in before.namelist() if p not in parts):
                raise ValueError("대상 밖 Office 구성요소가 변경되었습니다.")
    if len(output) > LIMIT:
        raise ValueError("생성 파일이 32 MiB를 초과합니다.")
    check = Document(doc.path, output)
    if expected != [(s.part, s.text) for s in check.spans]:
        raise ValueError("새 문서 본문 재검증 실패. 변경값과 문구 경계를 확인하세요.")
    return output, sum(len(items) for items in replacements.values())


def run():
    p = argparse.ArgumentParser()
    p.add_argument("report", type=Path)
    p.add_argument("--changes", type=Path)
    p.add_argument("--values", type=Path)
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    doc = Document(args.report, read(args.report))
    if not args.changes:
        if args.values or args.output:
            raise ValueError("변경 파일 --changes를 지정하세요.")
        path = output_path("report-refresh", "locations", ".json")
        items = [dict(id=i, part=s.part, text=s.text) for i, s in enumerate(doc.spans, 1)]
        save_json(path, items)
        sample = [dict(item, text=item["text"][:100]) for item in items[:6]]
        return dict(status="inspected", complete=True, locations=len(items), preview=sample, mapPath=str(path))
    values = {}
    if args.values:
        for row in records(args.values, {"metric", "value", "unit"}, {"metric", "value"}):
            if row["metric"] in values:
                raise ValueError("최신 값의 지표 이름이 중복됩니다.")
            values[row["metric"]] = row["value"]
    changes = records(args.changes, {"before", "after", "count", "id", "part", "metric"}, {"before"})
    dest = output_path("report-refresh", args.report.stem, args.report.suffix, args.output)
    if dest.suffix.lower() != doc.ext:
        raise ValueError("출력 확장자를 원본과 동일하게 지정하세요.")
    revised, count = apply(doc, changes, values)
    if doc.data != read(args.report):
        raise ValueError("처리 중 원본이 바뀌었습니다.")
    save(dest, revised)
    if read(dest) != revised:
        raise ValueError("저장 파일 재확인 실패. 전달하지 마세요.")
    return dict(status="success", complete=True, outputPath=str(dest), replacements=count,
                textVerified=True, unverified=["화면 배치와 숫자 의미", "이미지, 차트 데이터와 자동 필드"])


if __name__ == "__main__":
    raise SystemExit(cli(run))
