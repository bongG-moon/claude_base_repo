"""Self-contained OOXML decision tests without Excel or spreadsheet libraries."""
import ast
from io import BytesIO
from pathlib import Path
import sys
import unittest
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from work_rule_excel import discover_sheets, read_formulas, read_values


def workbook(formulas, *, absolute=False, special='', rel_mode='Internal', prefix='', sheet='품질'):
    ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    pkg = 'http://schemas.openxmlformats.org/package/2006/relationships'
    target = ('/xl/' if absolute else '') + 'worksheets/sheet1.xml'
    book = (f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets>'
            f'<sheet name="{sheet}" sheetId="1" r:id="rId1"/><sheet name="입력 자료" sheetId="2" r:id="rId2"/>'
            '</sheets></workbook>')
    links = (f'<Relationships xmlns="{pkg}">'
             f'<Relationship Type="{rel}/worksheet" Id="rId1" Target="{target}" TargetMode="{rel_mode}"/>'
             f'<Relationship Type="{rel}/worksheet" Id="rId2" Target="worksheets/sheet2.xml"/>'
             '</Relationships>')
    rows = [f'<row r="{n}"><c r="G{n}"><f>{escape(f)}</f><v>12345678</v></c></row>'
            for n, f in enumerate(formulas, 2)]
    xml = (f'{prefix}<worksheet xmlns="{ns}"><sheetData>'
           + ''.join(rows) + special + '</sheetData></worksheet>')
    buffer = BytesIO()
    with ZipFile(buffer, 'w', ZIP_DEFLATED) as zf:
        zf.writestr('xl/workbook.xml', book)
        zf.writestr('xl/_rels/workbook.xml.rels', links)
        zf.writestr('xl/worksheets/sheet1.xml', xml)
        zf.writestr('xl/worksheets/sheet2.xml', f'<worksheet xmlns="{ns}"><sheetData/></worksheet>')
        zf.writestr('xl/sharedStrings.xml',
                    f'<sst xmlns="{ns}"><si><t>unused</t></si><si><t>H</t></si><si><t>012</t></si></sst>')
    return buffer.getvalue()


FIELDS = {'B': 'value', 'C': 'limit', 'D': 'bad', 'E': 'critical', 'F': 'rounds'}


class ExcelRulesTests(unittest.TestCase):
    def test_discovery_labels_grouped_by_sheet_without_cell_payloads(self):
        rows = ('<row r="1"><c r="A1" t="inlineStr"><is><t>이름 없는 제목</t></is></c></row>'
                '<row r="3"><c r="B3" t="s"><v>1</v></c>'
                '<c r="G3" t="inlineStr"><is><t>판정  기준</t></is></c></row>'
                '<row r="4"><c r="B4" t="s"><v>0</v></c>'
                '<c r="G4"><f>IF(B4&gt;=2,1,0)</f><v>12345678</v></c></row>'
                '<row r="5"><c r="B5"><v>45678</v></c><c r="G5"><f>B5&gt;=4</f></c></row>'
                '<row r="6"><c r="B6"><v>92</v></c></row><row r="100"><c r="B100" s="1"/></row>')
        data = workbook([], special=rows, sheet='Raw Sheet')
        self.assertEqual(discover_sheets(data), [
            dict(sheet='Raw Sheet', first=4, last=6, headers={'B':'H', 'G':'판정 기준'},
                 formulas={'G':'col_B >= 2'})])
        # A sample is never a substitute for checking all rows, including the missing formula.
        out = read_formulas(data, 'Raw Sheet', 'G', 4, 6, {'B':'n'})
        self.assertEqual([row[1] for row in out], ['(n >= 2)', '(n >= 4)', None])

    def test_discovery_unsafe_or_ambiguous_layout_is_not_a_match(self):
        duplicate = '<row r="1"><c r="G1" t="s"><v>1</v></c><c r="F1" t="s"><v>1</v></c></row>'
        for data in [b'bad', workbook(['B2>1'], rel_mode='External'),
                     workbook(['B2>1'], special='<row r="2"/>'),
                     workbook([], special=duplicate+'<row r="2"><c r="G2"><f>B2&gt;0</f></c></row>'),
                     workbook([], special='<row r="2"><c r="G3"><f>B3&gt;0</f></c></row>'),
                     workbook([], special='<row r="2"><c r="G2"><f>B2&gt;0</f></c><c r="G2"/></row>'),
                     workbook(['B2>1'], special='<row r="50002"><c r="G50002"><f>B50002&gt;1</f></c></row>')]:
            with self.assertRaises(ValueError):
                discover_sheets(data)
        self.assertEqual(discover_sheets(workbook([])), [])
        for formula in ['B1=2', 'INDIRECT("PRIVATE")>1', 'G2>1', 'None!B2=0', '3+4']:
            self.assertEqual(discover_sheets(workbook([formula])), [
                dict(sheet='품질', first=2, last=2, headers={}, formulas={'G': None})])

    def test_only_direct_integer_and_short_literal_values(self):
        extra = ('<row r="2"><c r="A2"><v>42</v></c><c r="B2"><v>-25</v></c>'
                 '<c r="C2" t="s"><v>1</v></c><c r="D2" t="inlineStr"><is><t>긴급</t></is></c>'
                 '<c r="E2"><f>3+4</f><v>7</v></c><c r="F2" t="e"><v>#REF!</v></c></row>'
                 '<row r="3"><c r="B3"><v>0.5</v></c><c r="C3" t="s"><v>2</v></c>'
                 '<c r="D3" t="b"><v>1</v></c><c r="E3"><v>0</v></c><c r="F3"/></row>')
        data = workbook([], special=extra)
        actual = read_values(data, '품질', 2, 3, {**FIELDS, '입력 자료!A': 'x'})
        self.assertEqual(actual, {2: {'value': -25, 'limit': 'H', 'bad': '긴급'}, 3: {'critical': 0}})
        self.assertEqual(read_values(data, '품질', 2, 3, {'입력 자료!A': 'x'}), {})
        self.assertEqual(read_values(data, '품질', 3, 4, {'B': 'value'}), {})
        with self.assertRaises(ValueError):
            read_values(data, '품질', 2, 3, {'B': 'value', 'C': 'value'})

    def test_boolean_structure_and_order(self):
        formulas = ['IF(OR(AND($B2>=C2,D2>=5),E2=1),1,0)', '=AND(B3>0,OR(C3<=2,D3="H"))',
                    'IF(OR(B4>=5000,AND(B4>=500,B4*100>=C4)),1,0)', 'F5>=2',
                    'IF(NOT(F6<>2),0,1)', 'if( B7 >= C7, TRUE(), FALSE() )']
        expected = ['(value >= limit and bad >= 5) or critical == 1', 'value > 0 and (limit <= 2 or bad == "H")',
                    'value >= 5000 or (value >= 500 and value * 100 >= limit)', 'rounds >= 2',
                    'not not (rounds != 2)', 'value >= limit']
        for absolute in (True, False):
            data = workbook(formulas, absolute=absolute)
            results = read_formulas(data, '품질', 'G', 2, 7, FIELDS)
            self.assertEqual(len(results), len(expected))
            for num, (item, rule) in enumerate(zip(results, expected), 2):
                row, expression, error = item
                self.assertEqual((row, error), (num, ''))
                self.assertEqual(ast.dump(ast.parse(expression, mode='eval')), ast.dump(ast.parse(rule, mode='eval')))

    def test_single_row_change_is_visible(self):
        data = workbook([f'IF(AND(C{n}>1,D{n}>={8 if n == 17 else 5}),1,0)' for n in range(2, 122)])
        result = read_formulas(data, '품질', 'G', 2, 121, FIELDS)
        self.assertEqual([n for n, expr, _ in result if expr != result[0][1]], [17])

    def test_bounded_representatives_have_no_cached_data_or_external_formula(self):
        formulas = ['IF( B2 > 0,1,0)', '=IF(B3>0,1,0)', 'INDIRECT("PRIVATE")', 'B5'+' '*600+'>1']
        formulas.extend(f'B{n}>{n}' for n in range(6,100))
        examples = {}
        results = read_formulas(workbook(formulas), '품질', 'G', 2, 99, FIELDS, representatives=examples)
        self.assertEqual(examples[results[0][1]], (2, '=IF( B2 > 0,1,0)'))
        self.assertEqual(len(examples), 32)
        self.assertNotIn('PRIVATE', str(examples))
        self.assertNotIn('12345678', str(examples))
        self.assertNotIn(results[3][1], examples)

    def test_cross_sheet_only_with_explicit_mapping(self):
        data = workbook(["'입력 자료'!$C2=B2", "'입력 자료'!$C$3=B3", "'입력 자료'!C3=B4", "품질!B5>2"])
        results = read_formulas(data, '품질', 'G', 2, 5, {'입력 자료!C': 'limit', 'B': 'value'})
        self.assertEqual(results[0], (2, '(limit == value)', ''))
        self.assertEqual(results[-1], (5, '(value > 2)', ''))
        self.assertTrue(all(e is None and why for _, e, why in results[1:3]))
        self.assertIsNone(read_formulas(data, '품질', 'G', 2, 2, FIELDS)[0][1])

    def test_no_cached_value_fallback_and_no_raw_formula_in_errors(self):
        formulas = ['B$2>0', 'INDIRECT("PRIVATE")=1', 'IF(B4>1,"PRIVATE","PRIVATE")',
                    'B5>12<10', 'AND(B6>=3,)', 'B7^(3)', 'G8>=1', 'B9 >= 0) or 1',
                    '([1]Sheet1!C10>1)', '('*40+'B11'+')'*40, 'B12:B13', 'A13>5']
        more = ('<row r="14"><c r="G14"><f t="shared" si="1">B14&gt;0</f></c></row>'
                '<row r="15"><c r="G15"><v>12345678</v></c></row>'
                '<row r="16"><c r="G16"><f>B16</f></c><c r="G16"><f>C16</f></c></row>')
        results = read_formulas(workbook(formulas, special=more), '품질', 'G', 2, 17, FIELDS)
        self.assertEqual(len(results), 16)
        self.assertTrue(all(e is None and why for _, e, why in results))
        self.assertNotIn('PRIVATE', str(results))
        self.assertNotIn('12345678', str(results))

    def test_unsafe_input_and_limits(self):
        for payload in [b'not a zip', workbook(['A2'], rel_mode='External'),
                        workbook(['A2'], prefix='<!DOCTYPE worksheet [<!ENTITY private "PRIVATE">]>')]:
            with self.assertRaisesRegex(ValueError, '통합 문서') as err:
                read_formulas(payload, '품질', 'G', 2, 2, FIELDS)
            self.assertNotIn('PRIVATE', str(err.exception))
        for col, last, fields in [('G', 50002, FIELDS), ('XFE', 2, FIELDS), ('G', 2, {'A': 'call()'}),
                                  ('G', 2, {'missing!B': 'bad'}), ('G', 2, {'A': 'True'})]:
            with self.assertRaises(ValueError):
                read_formulas(workbook(['A2=1']), '품질', col, 2, last, fields)


if __name__ == '__main__':
    unittest.main()
