"""Compare labelled values to an independent source and recompute totals and deltas."""
import argparse
from collections import Counter
from decimal import Decimal, localcontext
from pathlib import Path
import re

from report_text import Document, cli, output_path, read, records, save_json

NUMBER = r"[+\-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
FIELDS = {"metric", "value", "unit", "previous", "change", "mode", "components", "change_metric", "tolerance"}
KEY = {"metric", "value"}


def decimal(text, name):
    if len(text) > 34 or not re.fullmatch(NUMBER, text):
        raise ValueError(f"{name}의 숫자를 확인하세요. 단위는 unit 열에 따로 기록하세요.")
    return Decimal(text.replace(",", "").replace("−", "-"))


def contexts(doc):
    groups = {}
    for pos, span in enumerate(doc.spans, 1):
        key = (span.part, span.group)
        chunks = groups.setdefault(key, [])
        chunks.append((span.cell, span.text, pos))
    for (part, _), chunks in groups.items():
        pieces, prev = [], None
        for cell, text, _ in chunks:
            if cell != prev:
                pieces.append(" ")
            pieces.append(text)
            prev = cell
        yield f"{part}#{chunks[0][2]}", " ".join("".join(pieces).strip().strip("|").split())


def canonical(unit):
    return re.sub(r"(입니다|이다|이었다|였다|으로|이며|로|를|을|가|이)$", "", unit) if unit else ""


def lookup(lines, metric):
    anchor = re.escape(metric)
    pattern = re.compile(r"(?<!\w)" + anchor +
                         r"(?:은|는|이|가)?(?:\s*[:：=|]\s*|\s+|\s*(?=[+\-−\d]))"
                         r"(?P<number>" + NUMBER + r")(?![\d]|[,.]\d)"
                         r"\s*(?P<unit>%[pP]?(?:입니다|이다|이었다|였다|으로|이며|로|를|을|가|이)?|"
                         r"[A-Za-z가-힣₩$]+(?:/[A-Za-z가-힣]+)?)?(?![\w/%])")
    for location, line in lines:
        if metric not in line:
            continue
        for match in pattern.finditer(line):
            number, unit = match.group("number"), canonical(match.group("unit") or "")
            if len(number) <= 34 and not re.match(r"^[+\-−]?\d+\.\d+\.", number):
                yield location, decimal(number, metric), unit


def examine(doc, rows):
    source = {}
    checks = []
    for row in rows:
        name = row["metric"].strip()
        if not name or name in source or len(name) > 120 or len(row.get("unit", "")) > 24:
            raise ValueError("지표 이름이 비었거나 중복되었습니다. 지표는 120자, 단위는 24자 이내입니다.")
        source[name] = dict(row, metric=name, value=decimal(row["value"], name))
    lines = list(contexts(doc))

    def emit(name, kind, status, expected="", actual="", location=""):
        checks.append(dict(metric=name, check=kind, status=status, expected=str(expected),
                           actual=str(actual), location=location))

    def check_field(name, value, unit, tolerance, kind="보고 수치"):
        found = False
        for i, (loc, candidate, observed) in enumerate(lookup(lines, name)):
            found = True
            if i >= 50:
                emit(name, kind, "unverified", "위치 50개 초과")
                break
            status = "pass" if abs(value - candidate) <= tolerance else "mismatch"
            if observed != unit:
                if not unit or not observed:
                    status = "unverified"
                else:
                    status = "mismatch"
            emit(name, kind, status, f"{value}{unit}", f"{candidate}{observed}", loc)
        if not found:
            emit(name, kind, "unverified", f"{value}{unit}", "대응 문구 없음")

    for name, row in source.items():
        unit = row.get("unit", "").strip()
        tolerance = decimal(row.get("tolerance") or "0", name)
        if tolerance < 0:
            raise ValueError("허용 오차는 음수일 수 없습니다.")
        value = row["value"]
        check_field(name, value, unit, tolerance)
        if row.get("components"):
            names = [v.strip() for v in row["components"].split("|")]
            if (len(names) < 2 or len(set(names)) != len(names) or name in names or
                    any(other not in source or source[other].get("unit", "").strip() != unit for other in names)):
                emit(name, "원본 합계", "unverified", "구성 지표와 단위 확인")
            elif "%" in unit:
                emit(name, "원본 합계", "unverified", "비율 합산 제외")
            else:
                total = sum(source[n]["value"] for n in names)
                emit(name, "원본 합계", "pass" if abs(value-total) <= tolerance else "mismatch", total, value)
        if not any(row.get(key) for key in ("previous", "change", "mode", "change_metric")):
            continue
        mode = row.get("mode") or "delta"
        if mode not in ("delta", "pct", "pp"):
            raise ValueError("증감 방식은 delta, pct 또는 pp입니다.")
        if not row.get("previous") or not (row.get("change") or row.get("change_metric")):
            emit(name, "증감", "unverified", "이전 값과 증감 대상 필요")
            continue
        previous = decimal(row["previous"], name)
        if (mode == "pct" and previous == 0) or (mode == "pp" and unit != "%") or (mode == "delta" and unit == "%"):
            emit(name, "증감", "unverified", "기준값 또는 %와 %p 계산 방식 확인")
            continue
        delta = value - previous
        diff_unit = unit
        if mode == "pct":
            delta = delta * 100 / previous
            diff_unit = "%"
        elif mode == "pp":
            diff_unit = "%p"
        if row.get("change"):
            reported = decimal(row["change"], name)
            emit(name, "원본 증감", "pass" if abs(delta-reported) <= tolerance else "mismatch", delta, reported)
        if row.get("change_metric"):
            check_field(row["change_metric"], delta, diff_unit, tolerance, "보고 증감")
    return checks


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    document = Document(args.report, read(args.report))
    rows = records(args.source, FIELDS, KEY)
    with localcontext() as ctx:
        ctx.prec = 80
        checks = examine(document, rows)
    counts = Counter(c["status"] for c in checks)
    status = "mismatch" if counts["mismatch"] else "review_required" if counts["unverified"] else "success"
    path = output_path("report-audit", "audit", ".json", args.output)
    if path.suffix.lower() != ".json":
        raise ValueError("검증 결과는 새 JSON 파일로 지정하세요.")
    report = dict(status=status, complete=not counts["unverified"], counts=counts, metrics=len(rows),
                  scope="지정 지표의 본문과 표 문구만 대조. 원인, 차트, 이미지, 수식 자체는 별도 확인",
                  checks=checks)
    save_json(path, report)
    issues = [c for c in checks if c["status"] != "pass"]
    preview = sorted(issues, key=lambda c:c["status"] != "mismatch")[:5]
    return dict(status=status, complete=report["complete"], counts=counts, metrics=len(rows),
                scope=report["scope"], issues=preview, otherIssues=len(issues)-len(preview), outputPath=str(path))


if __name__ == "__main__":
    raise SystemExit(cli(run))
