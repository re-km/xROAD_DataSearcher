"""survey_excel.py（踏査記録表のExcel出力）のテスト。

実行: python -m pytest tests/test_survey_excel.py -q
"""
import io
import re
from pathlib import Path

import openpyxl
import pytest

import survey_excel as se

ROOT = Path(__file__).resolve().parent.parent
RED = 'FFFF0000'


# ---------------------------------------------------------------------------
# ヘルパー
# ---------------------------------------------------------------------------
def make_record(form, imported=None, values=None, status='入力中', **extra):
    record = {
        'projectKey': '2026年度::テスト', 'facilityRef': 'id:1', 'formType': form, 'displayName': '',
        'imported': imported or {}, 'values': values or {}, 'status': status,
        'updatedAt': '2026-05-12T05:30:00.000Z',
    }
    record.update(extra)
    return record


def build(records, **kwargs):
    return openpyxl.load_workbook(io.BytesIO(se.build_survey_workbook(records, **kwargs)))


def facility_sheet(wb, index=0):
    return wb[wb.sheetnames[2 + index]]


def font_rgb(cell):
    color = cell.font.color
    return color.rgb if color is not None and color.type == 'rgb' else None


def full_record(form):
    """全項目に値が入った記録（showIf を満たす値を選ぶ）。"""
    values = {}
    for field in se.FORM_FIELDS[form]:
        kind = field['type']
        if kind in ('text', 'textarea'):
            values[field['key']] = '1'
        elif kind == 'number':
            values[field['key']] = 1.5
        elif kind == 'date':
            values[field['key']] = '2026-01-02'
        elif kind == 'choice':
            values[field['key']] = field['options'][-1]  # 「その他」「有」など、連動項目が開く側
        elif kind == 'multi':
            values[field['key']] = list(field['options'])
        elif kind == 'check':
            values[field['key']] = True
        elif kind == 'latlng':
            values[field['key']] = {'lat': 36.1, 'lng': 136.2}
        elif kind == 'table':
            columns = [c for c, _ in se.TABLE_COLUMNS[form][field['key']]]
            values[field['key']] = [{c: '1' for c in columns}]
    return make_record(form, values=values, displayName='全項目')


# ---------------------------------------------------------------------------
# 値の扱い
# ---------------------------------------------------------------------------
def test_effective_value_prefers_values_over_imported():
    record = make_record('bridge', imported={'kyouchou': 307.1, 'name': '天池橋'}, values={'kyouchou': 308})
    assert se.effective_value(record, 'kyouchou') == 308
    assert se.effective_value(record, 'name') == '天池橋'
    assert se.effective_value(record, 'zenfukuin') is None
    # values に空文字があれば、取込値を打ち消した扱い（取込値には戻らない）
    cleared = make_record('bridge', imported={'name': '天池橋'}, values={'name': ''})
    assert se.effective_value(cleared, 'name') == ''


def test_changed_keys_follow_js_semantics():
    record = make_record(
        'bridge',
        imported={'kyouchou': 307.1, 'zenfukuin': 9.5, 'name': 'A橋', 'furigana': 'えー'},
        values={'kyouchou': '307.10', 'zenfukuin': 10, 'name': 'B橋', 'keikan': 3},
    )
    # 数値は数値として比べる（307.1 == "307.10"）。取込なしで入力しただけの項目（keikan）は変更ではない。
    assert se.changed_keys(record) == ['name', 'zenfukuin']
    assert se.value_source(record, 'kyouchou') == 'import'
    assert se.value_source(record, 'keikan') == 'input'
    assert se.value_source(record, 'furigana') == 'import'
    assert [c['label'] for c in se.list_changes(record)] == ['橋梁名', '全幅員']


def test_same_value_edge_cases():
    assert se.same_value('', None)
    assert se.same_value(['a', 'b'], ['a', 'b'])
    assert not se.same_value(['a'], ['a', 'b'])
    assert not se.same_value(0, '')
    assert se.same_value(True, True)
    assert not se.same_value(True, False)


# ---------------------------------------------------------------------------
# 選択肢・チェックの書き方
# ---------------------------------------------------------------------------
def test_mark_options_keeps_all_options_and_wraps_selected():
    assert se.mark_options('無　・　有', ['無', '有'], ['有']) == '無　・　【有】'
    assert se.mark_options('使用 ・ 不使用', ['使用', '不使用'], ['不使用']) == '使用 ・ 【不使用】'
    assert se.mark_options('使用 ・ 不使用', ['使用', '不使用'], ['使用']) == '【使用】 ・ 不使用'
    assert se.mark_options('該当なし・特定の溝橋・特定の溝橋等', ['該当なし', '特定の溝橋', '特定の溝橋等'], ['特定の溝橋等']) \
        == '該当なし・特定の溝橋・【特定の溝橋等】'
    assert se.mark_options('河川・一般道・歩道', ['河川', '一般道', '歩道', '駐車場'], ['河川', '歩道', '駐車場']) \
        == '【河川】・一般道・【歩道】'  # 見つからない選択肢は読み飛ばす
    assert se.mark_options('abc', ['a'], []) == 'abc'


def test_fill_paren_and_check_box():
    assert se.fill_paren('その他（　　　）', '夜間') == 'その他（夜間）'
    assert se.fill_paren('その他 （　　　　)', '夜間') == 'その他 （夜間）'  # 閉じが半角でも
    assert se.fill_paren('その他', '夜間') == 'その他（夜間）'
    assert se.check_box('　□　地上・梯子') == '　■　地上・梯子'
    assert se.check_box('地上') == '■ 地上'


def test_bridge_options_and_checks_in_sheet():
    record = make_record('bridge', values={
        'roka': ['河川', 'その他'], 'roka_detail': '九頭竜川', 'shoumei': '有', 'shoumei_shudan': ['点検車'],
        'jobu_henkou': '無', 'taikou': '不使用', 'tokutei': '特定の溝橋', 'tenkabutsu': ['NTT', '農水'],
        'houhou_tenkensha': True, 'houhou_tenkensha_kisei': ['片交', 'その他'], 'houhou_tenkensha_kisei_other': '夜間',
        'houhou_sonota': True, 'houhou_sonota_text': 'ドローン', 'chk_pc': '撮影済', 'chk_rakkyou': '無',
        'hosou_shubetsu': 'Co', 'bangouzu_henkou': '有', 'bangouzu_kinyu': ['図に記入'], 'masu_dosha': '要',
        'ido_henkou': '有', 'ido_new': {'lat': 36.123456, 'lng': 136.5}, 'ido_kinyu': True,
    })
    ws = facility_sheet(build([record]))
    assert ws['K2'].value == '【河川】・一般道・歩道・駐車場・鉄道・【その他】'
    assert '九頭竜川' in ws['K3'].value
    assert ws['B8'].value == '無　・　【有】'
    assert ws['H8'].value == '□地上・梯子　■点検車　□高所作業車'
    assert ws['A11'].value == '変更→【無】・有(右欄に記載)'
    assert ws['N9'].value == '使用 ・ 【不使用】'
    assert ws['N10'].value == '該当なし・【特定の溝橋】・特定の溝橋等'
    assert '【NTT】' in ws['N13'].value and '【農水】' in ws['O13'].value and '【水道】' not in ws['N13'].value
    assert ws['B17'].value.startswith('　■') and ws['B16'].value.startswith('　□')
    assert '【片交】' in ws['G17'].value and '【その他】' in ws['G17'].value and '（夜間）' in ws['G17'].value
    assert ws['B20'].value == '（ドローン）'
    assert ws['N29'].value == '■ ・ 無' and ws['N31'].value == '□ ・ 【無】' and ws['N30'].value == '□ ・ 無'
    assert ws['M34'].value == 'As ・ 【Co】'
    assert ws['O33'].value == '無　・　【有】'
    assert ws['O35'].value == '■　図に記入' and ws['O34'].value == '□　前回調書に記入'
    assert ws['O20'].value == 'ﾏｽの土砂撤去：不・【要】'
    assert ws['O40'].value == '■　前回調書に記入'
    assert ws['O41'].value.startswith('■') and '36.123456' in ws['O41'].value


def test_hidden_fields_are_not_written():
    # 照明が「無」なら、残っている基数・高さは出力しない（画面と同じ表示条件）
    record = make_record('bridge', values={'shoumei': '無', 'shoumei_kisuu': 3, 'shoumei_takasa': 9.5})
    ws = facility_sheet(build([record]))
    assert ws['D8'].value == '基' and ws['G8'].value == 'ｍ'
    assert ws['B8'].value == '【無】　・　有'


def test_numbers_keep_unit_via_number_format():
    record = make_record('bridge', values={'shachou': 12.5, 'shoumei': '有', 'shoumei_kisuu': 3, 'kyouchou': 307})
    ws = facility_sheet(build([record]))
    assert ws['E7'].value == 12.5 and 'ｍ' in ws['E7'].number_format
    assert ws['D8'].value == 3 and '基' in ws['D8'].number_format
    assert ws['A6'].value == 307 and ws['A6'].number_format == 'General'


def test_survey_date_per_form():
    ws = facility_sheet(build([make_record('bridge', values={'survey_date': '2026-05-12'})]))
    assert ws['O2'].value.year == 2026 and not str(ws['O2'].value).startswith('=')
    assert ws['P2'].value == '5月　12日'
    ws = facility_sheet(build([make_record('tunnel', values={'survey_date': '2026-11-02'})]))
    assert ws['N2'].value == '2026年11月' and ws['O2'].value == '2日'
    ws = facility_sheet(build([make_record('shed', values={'survey_date': '2026-10-20'})]))
    assert '2026/10/20' in ws['N1'].value and ws['N2'].value is None   # 日付見出しの下に□を残さない


# ---------------------------------------------------------------------------
# 変更点の赤字・変更点シート
# ---------------------------------------------------------------------------
def test_changed_cells_are_red_and_listed():
    record = make_record(
        'bridge', imported={'kanri_no': '1', 'name': '天池橋', 'kyouchou': 307.1, 'zenfukuin': 9.5},
        values={'kyouchou': 308.5, 'zenfukuin': 9.5, 'name': '天池橋', 'keikan': 7}, displayName='天池橋',
    )
    wb = build([record])
    ws = facility_sheet(wb)
    assert ws['A6'].value == 308.5 and font_rgb(ws['A6']) == RED          # 変更した橋長は赤
    assert ws['F6'].value == 9.5 and font_rgb(ws['F6']) != RED            # 同じ値に戻したものは赤にしない
    assert ws['B7'].value == 7 and font_rgb(ws['B7']) != RED              # 取込なしで入力しただけも赤にしない
    template = openpyxl.load_workbook(ROOT / 'templates' / 'surveys' / 'bridge.xlsx').active
    assert ws['A6'].font.sz == template['A6'].font.sz and ws['A6'].font.name == template['A6'].font.name  # 他の書式は保つ
    changes = wb['変更点']
    rows = [[c.value for c in row] for row in changes.iter_rows(min_row=2)]
    assert rows == [['天池橋', '橋長', '307.1', '308.5']]
    assert changes['A1'].value == '施設名' and changes['B1'].value == '項目'
    assert changes['C1'].value == '取込値' and changes['D1'].value == '踏査値'
    summary = wb['一覧']
    assert [c.value for c in summary[3]][:6] == ['No.', '施設名', '様式', '状態', '最終更新', '取込値からの変更件数']
    assert [c.value for c in summary[4]][:6] == ['1', '天池橋', '橋梁', '入力中', '2026-05-12 14:30', 1]


def test_changed_option_cell_is_red():
    record = make_record('bridge', imported={'houhou_jijou': True}, values={'houhou_jijou': True, 'kakufuku': '有'})
    ws = facility_sheet(build([record]))
    assert font_rgb(ws['P8']) != RED
    record = make_record('bridge', imported={'taikou': '使用'}, values={'taikou': '不使用'})
    ws = facility_sheet(build([record]))
    assert ws['N9'].value == '使用 ・ 【不使用】' and font_rgb(ws['N9']) == RED


# ---------------------------------------------------------------------------
# 表・あふれ
# ---------------------------------------------------------------------------
def damages(n, prefix='部材'):
    return [{'buzai': f'{prefix}{i}', 'sonshou': '⑥', 'photo': str(100 + i), 'biko': f'備考{i}'} for i in range(1, n + 1)]


def test_bridge_damage_rows_fill_left_then_right():
    ws = facility_sheet(build([make_record('bridge', values={'damages': damages(8)})]))
    assert [ws[f'B{r}'].value for r in range(22, 28)] == [f'部材{i}' for i in range(1, 7)]
    assert ws['D22'].value == '⑥' and ws['E22'].value == 101 and ws['G22'].value == '備考1'
    assert [ws[f'I{r}'].value for r in (22, 23)] == ['部材7', '部材8']
    assert ws['K22'].value == 107 and ws['L23'].value == '備考8'
    assert ws['I24'].value is None


def test_bridge_damage_overflow_goes_to_extra_sheet():
    wb = build([make_record('bridge', values={'damages': damages(15), 'kanri_no': '5', 'name': '大橋'})])
    ws = facility_sheet(wb)
    assert ws['I27'].value == '追記シート参照'          # 最後の枠は注記
    assert ws['I26'].value == '部材11'
    extra = wb['追記']
    rows = [[c.value for c in row] for row in extra.iter_rows(min_row=2)]
    assert [r[2] for r in rows] == ['部材12', '部材13', '部材14', '部材15']   # 12枠目から先は全部こちら
    assert rows[0][0] == '大橋' and rows[0][1] == '損傷'
    assert wb.sheetnames[-1] == '追記'


def test_no_extra_sheet_when_everything_fits():
    wb = build([make_record('bridge', values={'damages': damages(12)})])
    assert '追記' not in wb.sheetnames
    assert facility_sheet(wb)['L27'].value == '備考12'


def test_long_text_area_overflows_to_extra_sheet():
    long_text = '\n'.join(f'状況の記述 {i} ' + 'あ' * 20 for i in range(40))
    wb = build([make_record('bridge', values={'biko': long_text, 'shishou_joukyou': '短い'})])
    ws = facility_sheet(wb)
    assert ws['N23'].value.endswith('（追記シート参照）')
    assert ws['O16'].value == '【状況等】\n短い'
    extra = wb['追記']
    assert extra['B2'].value == '備考' and extra['D2'].value == long_text


def test_tunnel_damages_grouped_by_part_and_overflow():
    rows = [
        {'bui': '側壁部', 'sonshou': 'ひび割れ', 'photo': '10', 'biko': '起点側'},
        {'bui': 'アーチ部', 'sonshou': '漏水', 'photo': '11', 'biko': ''},
        {'bui': '坑口', 'sonshou': 'うき', 'photo': '12', 'biko': ''},
    ] + [{'bui': '側壁部', 'sonshou': f'剥離{i}', 'photo': str(20 + i), 'biko': ''} for i in range(30)]
    wb = build([make_record('tunnel', values={'damages': rows, 'repairs': [
        {'bui': 'アーチ部', 'naiyou': '注入', 'photo': '30', 'biko': ''}]})])
    ws = facility_sheet(wb)
    assert ws['A36'].value == '漏水　写真No.11'
    assert ws['A42'].value == '坑口　うき　写真No.12'        # 標準の部位以外は先頭に部位名
    assert ws['A52'].value == '注入　写真No.30'
    assert ws['A31'].value.splitlines()[0] == 'ひび割れ　写真No.10　起点側'
    assert ws['A31'].value.endswith('（追記シート参照）')              # 側壁部は入りきらない
    extra = wb['追記']
    kept = len(ws['A31'].value.splitlines()) - 1
    extra_rows = [r for r in extra.iter_rows(min_row=2, values_only=True)]
    assert len(extra_rows) == 31 - kept and all(r[1] == '損傷状況' for r in extra_rows)


def test_shed_layout():
    record = make_record('shed', values={
        'kanri_no': '3', 'name': '第一シェッド', 'photo_zenkei_kiten': '201', 'photo_sokumen': '208',
        'photo_shoumei': '216', 'photo_harishita': '220', 'photo_staff': '221', 'doc_syogen': True,
        'damages': [{'buzai': '頂版', 'sonshou': '⑥', 'photo': '230'}], 'biko': '備考です',
    })
    ws = facility_sheet(build([record]))
    assert ws['B1'].value == 3 and ws['D1'].value == '第一シェッド'
    assert ws['A4'].value == 201 and ws['A8'].value == 208 and ws['A12'].value == 216    # 見出しの1つ下の結合セル
    assert '220' in ws['I1'].value and '221' in ws['I1'].value
    assert ws['H4'].value == '頂版' and ws['I4'].value == '⑥' and ws['J4'].value == 230
    assert ws['K2'].value == '■' and ws['L2'].value == '□'
    assert ws['L10'].value == '備考です'


# ---------------------------------------------------------------------------
# シート名・並び・様式不明
# ---------------------------------------------------------------------------
def test_sanitize_sheet_name():
    assert se.sanitize_sheet_name('1_A/B:C?[D]*E\\F') == '1_A_B_C__D__E_F'
    long = se.sanitize_sheet_name('あ' * 50)
    assert len(long) == 31
    assert se.sanitize_sheet_name("'abc'") == 'abc'
    assert se.sanitize_sheet_name('') == '無題'
    taken = {'1_橋', '1_橋(2)'}
    assert se.sanitize_sheet_name('1_橋', taken) == '1_橋(3)'
    assert se.sanitize_sheet_name('1_橋'.upper(), {'1_橋'}) == '1_橋(2)'
    assert se.sanitize_sheet_name('あ' * 31, {'あ' * 31}).endswith('(2)')
    assert len(se.sanitize_sheet_name('あ' * 31, {'あ' * 31})) == 31
    assert se.sanitize_sheet_name('一覧') != '一覧'   # 予約名とぶつからない


def test_sheet_names_are_unique_and_valid_in_workbook():
    records = [make_record('bridge', values={'kanri_no': '1', 'name': '同名橋'}) for _ in range(3)]
    records.append(make_record('bridge', values={'kanri_no': '2', 'name': 'a/b:c' + 'あ' * 40}))
    wb = build(records)
    names = wb.sheetnames
    assert names[:2] == ['一覧', '変更点']
    assert len({n.lower() for n in names}) == len(names)
    assert all(len(n) <= 31 and not re.search(r'[\[\]:*?/\\]', n) for n in names)
    assert names[2:5] == ['1_同名橋', '1_同名橋(2)', '1_同名橋(3)']


def test_sheets_ordered_by_form_then_kanri_no():
    records = [
        make_record('shed', values={'kanri_no': '1', 'name': 'シ'}),
        make_record('tunnel', values={'kanri_no': '3', 'name': 'ト3'}),
        make_record('bridge', values={'kanri_no': '10', 'name': '橋10'}),
        make_record('bridge', values={'kanri_no': '9', 'name': '橋9'}),
        make_record('tunnel', values={'kanri_no': '2', 'name': 'ト2'}),
    ]
    assert build(records).sheetnames[2:] == ['9_橋9', '10_橋10', '2_ト2', '3_ト3', '1_シ']


def test_unknown_form_type_is_skipped_but_listed():
    records = [make_record('bridge', values={'kanri_no': '1', 'name': '橋'}),
               make_record('culvert', displayName='謎の施設'), make_record(None, displayName='様式なし')]
    wb = build(records)
    assert len(wb.sheetnames) == 3                       # 一覧・変更点・橋のみ
    summary = wb['一覧']
    rows = [[c.value for c in row] for row in summary.iter_rows(min_row=4)]
    assert rows[0][1] == '橋' and rows[0][2] == '橋梁'
    unknown = rows[1:]
    assert {r[1] for r in unknown} == {'謎の施設', '様式なし'}
    assert all(r[6] in (None, '') and '未対応' in r[7] for r in unknown)


def test_empty_input_still_makes_a_workbook():
    wb = build([])
    assert wb.sheetnames == ['一覧', '変更点']


def test_output_sheet_is_a_faithful_copy_of_the_template():
    wb = build([make_record('bridge'), make_record('tunnel'), make_record('shed')])
    for form, index in (('bridge', 0), ('tunnel', 1), ('shed', 2)):
        template = openpyxl.load_workbook(ROOT / 'templates' / 'surveys' / f'{form}.xlsx').active
        out = facility_sheet(wb, index)
        assert sorted(str(r) for r in out.merged_cells.ranges) == sorted(str(r) for r in template.merged_cells.ranges)
        assert out.print_area.split('!')[-1] == template.print_area.split('!')[-1]
        for ref in ('A1', 'B2', 'D5'):
            assert out[ref].fill.fgColor.theme == template[ref].fill.fgColor.theme
        assert {k: v.height for k, v in out.row_dimensions.items() if v.height} == \
               {k: v.height for k, v in template.row_dimensions.items() if v.height}


# ---------------------------------------------------------------------------
# テンプレート
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('form', se.FORM_ORDER)
def test_templates_are_single_clean_sheets(form):
    wb = openpyxl.load_workbook(ROOT / 'templates' / 'surveys' / f'{form}.xlsx')
    assert len(wb.sheetnames) == 1
    for row in wb.active.iter_rows():
        for cell in row:
            assert not (isinstance(cell.value, str) and cell.value.startswith('=')), cell.coordinate


# ---------------------------------------------------------------------------
# セル割り当ての網羅・JSとの突き合わせ
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('form', se.FORM_ORDER)
def test_every_field_is_placed_somewhere(form):
    """全項目に値が入った記録を書き込むと、すべての項目がどこかのセルに出力される。"""
    record = full_record(form)
    wb = openpyxl.Workbook()
    ws = wb.active
    template = openpyxl.load_workbook(ROOT / 'templates' / 'surveys' / f'{form}.xlsx').active
    se.copy_sheet(template, ws)
    filler = se.fill_record(ws, record, 'x', [])
    missing = {f['key'] for f in se.FORM_FIELDS[form]} - set(filler.placed)
    assert not missing, f'セルに割り当てられていない項目: {sorted(missing)}'


def _js_source():
    return (ROOT / 'static' / 'survey_forms.js').read_text(encoding='utf-8')


def _js_blocks(source):
    def between(start, end):
        i = source.index(start)
        return source[i:source.index(end, i)]
    return {
        'bridge': between('const BRIDGE = {', 'const TUNNEL = {'),
        'tunnel': between('const TUNNEL = {', 'const SHED = {'),
        'shed': between('const SHED = {', '// 橋梁の点検方法は'),
    }


def _js_constants(source):
    consts = {}
    for name, body in re.findall(r"const ([A-Z_]+) = \[([^\]]*)\];", source):
        consts[name] = re.findall(r"'([^']*)'", body)
    return consts


def _parse_js_form(block, consts):
    """様式ブロックから (キー, ラベル, 型, 選択肢) の一覧を取り出す（表の列も含む）。
    型・選択肢は項目が1行に書かれている前提。"""
    found = []
    for line in block.splitlines():
        m = re.search(r"\bkey:\s*'(\w+)',\s*label:\s*'([^']*)'", line)
        if m:
            key, label = m.groups()
            t = re.search(r"type:\s*'(\w+)'", line)
            o = re.search(r"options:\s*(\[[^\]]*\]|[A-Z_]+)", line)
            options = ()
            if o:
                options = tuple(re.findall(r"'([^']*)'", o.group(1))) if o.group(1).startswith('[') \
                    else tuple(consts[o.group(1)])
            found.append((key, label, t.group(1) if t else None, options))
        for key, label in re.findall(r"photoField\('(\w+)',\s*'([^']*)'\)", line):
            found.append((key, label, 'text', ()))
        for key, label in re.findall(r"photoCheck\('(\w+)',\s*'([^']*)'\)", line):
            found.append((key, label, 'choice', tuple(consts['PHOTO_CHECK'])))
        for prefix, label in re.findall(r"methodBlock\('(\w+)',\s*'([^']*)'", line):
            found.append((prefix, label, 'check', ()))
            found.append((f'{prefix}_kisei', f'{label}の規制', 'multi', tuple(consts['KISEI_OPTIONS'])))
            found.append((f'{prefix}_kisei_other', '規制（その他）', 'text', ()))
    return found


@pytest.mark.parametrize('form', se.FORM_ORDER)
def test_python_field_tables_match_survey_forms_js(form):
    source = _js_source()
    consts = _js_constants(source)
    js = _parse_js_form(_js_blocks(source)[form], consts)
    assert js, 'survey_forms.js から項目を読み取れませんでした（書き方が変わった？ このテストの正規表現を直してください）'
    assert all(entry[2] for entry in js), '型が読み取れない項目があります（項目を1行に書く前提）'

    python = [(f['key'], f['label'], f['type'], tuple(f['options'])) for f in se.FORM_FIELDS[form]]
    for columns in se.TABLE_COLUMNS[form].values():
        python += [(key, label, 'text', ()) for key, label in columns]

    js_keys, py_keys = {e[0] for e in js}, {e[0] for e in python}
    assert py_keys == js_keys, (
        f'JSにだけある: {sorted(js_keys - py_keys)} / Pythonにだけある: {sorted(py_keys - js_keys)}')
    # キー・ラベル・型・選択肢まで一致（表の列と項目で同名キーがあるので、一覧同士で比べる）
    assert sorted(python) == sorted(js), (
        f'{form}: 項目の定義がJSとずれています\n'
        f'JSにだけ: {sorted(set(js) - set(python))}\nPythonにだけ: {sorted(set(python) - set(js))}')


def test_status_values_are_known_to_js():
    assert re.search(r"STATUS_OPTIONS = \['未着手', '入力中', '完了'\]", _js_source())


def test_form_type_labels_match_js():
    source = _js_source()
    for form, label in se.FORM_LABELS.items():
        assert re.search(rf"type: '{form}',\s*label: '{label}'", source)


def test_bridge_roka_free_text_only_when_needed():
    """路下条件は1つなら選択肢の【】だけ。複数または「その他」のときは手書き欄 J2 にも書く。"""
    import io
    import openpyxl
    from survey_excel import build_survey_workbook

    def j2(values):
        record = {'projectKey': 'p::g', 'facilityRef': 'id:1', 'formType': 'bridge', 'imported': {'name': '橋'},
                  'values': values, 'status': '入力中'}
        wb = openpyxl.load_workbook(io.BytesIO(build_survey_workbook([record])))
        ws = wb[[n for n in wb.sheetnames if n not in ('一覧', '変更点')][0]]
        return ws['J2'].value, ws['K2'].value

    assert j2({'roka': ['河川']})[0] is None
    assert '【河川】' in j2({'roka': ['河川']})[1]
    assert j2({'roka': ['河川', '一般道']})[0] == '河川・一般道'
    assert j2({'roka': ['河川', 'その他'], 'roka_other': '公園'})[0] == '河川・公園'
    assert j2({'roka': ['その他']})[0] == 'その他'
