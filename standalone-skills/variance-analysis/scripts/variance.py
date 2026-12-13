"""Compare two local tables by group. Only the aggregated result leaves this process."""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from datetime import datetime
from decimal import Decimal, DecimalException, localcontext
from pathlib import Path


class Invalid(Exception):
    """Input diagnostics contain positions, never the original cell contents."""


def local_path(path):
    if str(path).startswith(("\\\\", "//")) or "://" in str(path):
        raise Invalid("입력과 출력은 로컬 경로로 지정하세요.")
    path = Path(os.path.abspath(path))
    for part in (*reversed(path.parents), path):
        if os.path.lexists(part) and (part.is_symlink() or getattr(part.lstat(), "st_file_attributes", 0) & 0x400):
            raise Invalid("연결된 경로 대신 실제 파일과 결과 폴더 경로를 지정하세요.")
    return path


NUMERIC = re.compile(r"[+-]?(?:(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]{1,3})?")


def number(value, where):
    raw = str(value).strip()
    if len(raw) > 80 or not NUMERIC.fullmatch(raw):
        raise Invalid(f"{where}의 값이 숫자가 아닙니다. 빈칸, 오류, % 기호, 천 단위 구분을 확인하세요.")
    result = Decimal(raw.replace(",", ""))
    if result.adjusted() >= 30 or result.as_tuple().exponent < -18:
        raise Invalid(f"{where}에서 정수 30자리 또는 소수 18자리를 초과했습니다.")
    return result


def aggregate(rows, dimensions, metrics, side):
    header = next(rows, None)
    if not header:
        raise Invalid(f"{side}의 첫 행에 열 제목이 필요합니다.")
    names = [str(v).strip() if v is not None else "" for v in header]
    requested = dimensions + metrics
    if any(names.count(key) != 1 for key in requested):
        choices = [label[:32] for label in names[:12]]
        raise Invalid(f"{side}에서 필요한 열이 없거나 중복됩니다. 앞쪽 열 제목 {choices}")
    indexes = [names.index(name) for name in requested]
    groups = {}
    count = 0
    for line, row in enumerate(rows, 2):
        if not row or all(v is None or v == "" for v in row):
            continue
        where = f"{side} {line}행"
        if len(row) != len(header):
            raise Invalid(f"{where}의 열 수가 첫 행과 다릅니다.")
        key = tuple(str(row[col]).strip() if row[col] is not None else "" for col in indexes[:len(dimensions)])
        if not all(key):
            raise Invalid(f"{where}의 그룹명이 비어 있습니다.")
        values = [number(row[col], f"{where} {col + 1}열") for col in indexes[len(dimensions):]]
        if len(values) == 2 and (values[1] <= 0 or not 0 <= values[0] <= values[1]):
            raise Invalid(f"{where}의 분모는 양수여야 하고 분자는 0 이상 분모 이하여야 합니다.")
        old = groups.get(key, (0, 0))
        groups[key] = old[0] + values[0], old[1] + (values[1] if len(values) == 2 else 0)
        count += 1
    if not count:
        raise Invalid(f"{side}에 데이터가 없습니다. 빈 파일을 실적 0으로 처리하지 않습니다.")
    return groups, count


def load(path, sheet, dimensions, metrics, side):
    path = local_path(path)
    if not path.is_file():
        raise Invalid(f"{side} 파일을 찾지 못했습니다. 경로를 확인하세요.")
    if path.suffix.lower() == ".csv":
        for codec in ("utf-8-sig", "cp949"):
            try:
                with path.open(encoding=codec, newline="") as stream:
                    return aggregate(csv.reader(stream, strict=True), dimensions, metrics, side)
            except UnicodeDecodeError:
                continue
        raise Invalid(f"{side} CSV를 UTF-8 또는 CP949로 저장하세요.")
    if path.suffix.lower() != ".xlsx":
        raise Invalid(f"{side} 파일을 CSV 또는 XLSX로 지정하세요.")
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise Invalid("XLSX는 준비된 openpyxl이 필요합니다. CSV는 추가 설치 없이 처리됩니다.") from None
    try:
        book = load_workbook(path, read_only=True, data_only=False, keep_links=False)
        try:
            sheets = [ws.title for ws in book.worksheets]
            if not sheet and len(sheets) != 1 or sheet and sheet not in sheets:
                raise Invalid(f"{side}의 대상 시트를 --sheet로 지정하세요. 시트 목록 {sheets[:8]}")
            ws = book[sheet or sheets[0]]
            # Do not trust a stale dimension in an exported workbook.
            ws.reset_dimensions()
            def values():
                selected = set()
                for n, row in enumerate(ws.iter_rows(), 1):
                    if n == 1:
                        selected = {i for i, c in enumerate(row) if str(c.value).strip() in dimensions + metrics}
                        width = len(row)
                    for i, c in enumerate(row):
                        if (n == 1 or i in selected) and c.data_type in ("f", "e"):
                            raise Invalid(f"{side} {n}행 {i+1}열에 수식 또는 오류가 있습니다. 검증된 값으로 내보낸 표를 사용하세요.")
                    yield [c.value for c in row] + [None] * (width - len(row))
            return aggregate(values(), dimensions, metrics, side)
        finally:
            book.close()
    except Invalid:
        raise
    except Exception:
        raise Invalid(f"{side} XLSX를 읽지 못했습니다. 보호 여부와 파일 형식을 확인하세요.") from None


def display(value):
    if value is None:
        return None
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def percent(value):
    return display(round(value, 10)) if value is not None else None


def breakdown(before, after, ratio):
    def totals(data):
        amount = sum(v[0] for v in data.values())
        denominator = sum(v[1] for v in data.values()) if ratio else None
        return amount * 100 / denominator if ratio else amount, denominator

    a, da = totals(before)
    b, db = totals(after)
    fmt = percent if ratio else display
    changes = []
    tally = {"common": 0, "new": 0, "removed": 0}
    for key in before.keys() | after.keys():
        state = "new" if key not in before else "removed" if key not in after else "common"
        tally[state] += 1
        x, n = before.get(key, (None, 0))
        y, m = after.get(key, (None, 0))
        details = {}
        if ratio:
            p = x * 100 / n if n else None
            q = y * 100 / m if m else None
            w0, w1 = n / da, m / db
            # Center each group's shift around the midpoint of the two overall rates.
            # Entry/exit has no observable within-group change.
            midpoint = (p + q) / 2 if state == "common" else (p if n else q)
            mix = (w1 - w0) * (midpoint - (a + b) / 2)
            within = (q - p) * (w0 + w1) / 2 if state == "common" else Decimal(0)
            impact = within + mix
            details = {"base_numerator": display(x), "current_numerator": display(y),
                       "base_denominator": display(n) if n else None, "current_denominator": display(m) if m else None,
                       "within_pp": percent(within) if state == "common" else None, "mix_pp": percent(mix)}
            x, y = p, q
        else:
            impact = (y or 0) - (x or 0)
        changes.append((impact, key, {"status": state, "base": fmt(x), "current": fmt(y),
                                      "contribution": fmt(impact), **details}))
    total = sum(item[0] for item in changes)
    delta = b - a
    if abs(total - delta) > (Decimal("1e-12") if ratio else 0):
        raise Invalid("그룹 기여도 합계가 전체 증감과 일치하지 않아 결과를 저장하지 않았습니다.")
    summary = {"group_counts": tally, "base": fmt(a), "current": fmt(b), "delta": fmt(delta),
               "contribution_total": fmt(total), "verified": True}
    if ratio:
        summary.update(base_denominator=display(da), current_denominator=display(db))
    return summary, sorted(changes, key=lambda t: (-abs(t[0]), t[1]))


def safe_label(text):
    return "'" + text if text.startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")) else text


def execute(args):
    if bool(args.numerator) != bool(args.denominator) or bool(args.value) == bool(args.numerator):
        raise Invalid("--value 하나 또는 --numerator와 --denominator를 함께 지정하세요.")
    ratio = bool(args.numerator)
    metrics = [args.numerator, args.denominator] if ratio else [args.value]
    columns = args.group + metrics
    if len(columns) != len(set(columns)) or any(not k.strip() or len(k) > 128 for k in columns):
        raise Invalid("그룹 열과 수치 열은 서로 다른 1~128자 열 이름이어야 합니다.")
    output = local_path(args.output or Path("variance-analysis/outputs") / datetime.now().strftime("run-%Y%m%d-%H%M%S-%f"))
    if os.path.lexists(output):
        raise Invalid("출력 폴더가 이미 있습니다. 새 경로를 지정하거나 --output을 생략하세요.")
    left, n = load(args.before, args.sheet, args.group, metrics, "기준")
    right, m = load(args.after, args.sheet, args.group, metrics, "비교")
    summary, rows = breakdown(left, right, ratio)
    preview = [{"key": [v[:40] + ("…" if len(v) > 40 else "") for v in key[:4]], **data}
               for _, key, data in rows[:5]]
    report = {"status": "success", "complete": True, "mode": "weighted_percent" if ratio else "sum",
              "delta_unit": "%p" if ratio else "입력 단위", "base_rows": n, "current_rows": m, **summary,
              "top": preview, "omitted_groups": max(0, len(rows) - 5),
              "groups_csv": str(output / "groups.csv"), "summary_json": str(output / "summary.json")}
    output.mkdir(parents=True)
    with (output / "groups.csv").open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow([f"group_{name}" for name in args.group] + list(rows[0][2]))
        for _, key, data in rows:
            writer.writerow([safe_label(k) for k in key] + list(data.values()))
    detail = dict(report, grouping=args.group, metrics=metrics, base_file=str(args.before), current_file=str(args.after),
                  sheet=args.sheet)
    with (output / "summary.json").open("x", encoding="utf-8") as stream:
        json.dump(detail, stream, ensure_ascii=False, indent=2)
    return report


def main():
    parser = argparse.ArgumentParser(description="두 기간 또는 계획과 실적의 그룹별 변동 분석")
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--group", action="append", required=True)
    parser.add_argument("--value")
    parser.add_argument("--numerator")
    parser.add_argument("--denominator")
    parser.add_argument("--sheet")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        with localcontext() as ctx:
            ctx.prec = 80
            report = execute(args)
    except (Invalid, OSError, UnicodeError, csv.Error, DecimalException) as exc:
        msg = str(exc) if isinstance(exc, Invalid) else "입력 형식, 파일 접근 권한과 결과 경로를 확인하세요."
        print(json.dumps({"status": "failed", "complete": False, "error": msg}, ensure_ascii=False))
        return 2
    print(json.dumps(report, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
