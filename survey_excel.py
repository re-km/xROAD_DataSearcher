"""踏査記録表（橋梁・トンネル・シェッド）の記録をExcelに出力する。

iPhoneで入力した踏査記録（JSON）を、現場用の踏査記録表（templates/surveys/*.xlsx）の欄に書き込む。
標準ライブラリ + openpyxl のみ。入口は build_survey_workbook()。

項目キー・ラベルは static/survey_forms.js が正本。ここの FORM_FIELDS はその複製で、
tests/test_survey_excel.py が正規表現でJS側と突き合わせて、ずれたら失敗するようにしてある。
"""
from __future__ import annotations

import io
import json
import math
import re
import unicodedata
from copy import copy
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import openpyxl
from openpyxl.cell.cell import MergedCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter, range_boundaries
from openpyxl.worksheet.hyperlink import Hyperlink
from openpyxl.worksheet.properties import PageSetupProperties

TEMPLATE_DIR = Path(__file__).resolve().parent / 'templates' / 'surveys'

FORM_ORDER = ['bridge', 'tunnel', 'shed']
FORM_LABELS = {'bridge': '橋梁', 'tunnel': 'トンネル', 'shed': 'シェッド'}

SUMMARY_SHEET = '一覧'
CHANGES_SHEET = '変更点'
EXTRA_SHEET = '追記'
RESERVED_SHEETS = {SUMMARY_SHEET, CHANGES_SHEET, EXTRA_SHEET, 'History'}
EXTRA_NOTE = '（追記シート参照）'

RED = 'FFFF0000'
JST = timezone(timedelta(hours=9))

# ---------------------------------------------------------------------------
# 項目定義（static/survey_forms.js の複製）
# ---------------------------------------------------------------------------
NASHI_ARI = ['無', '有']
PHOTO_CHECK = ['撮影済', '無']
KISEI_OPTIONS = ['片交', '車線規制', '通行止', '歩道規制', 'その他']


def _f(key, label, type_='text', options=None, show=None):
    """show: ('equals', key, value) / ('includes', key, value) / ('truthy', key)"""
    return {'key': key, 'label': label, 'type': type_, 'options': options or [], 'show': show}


def _photo(key, label):
    return _f(key, label)


def _photo_check(key, label):
    return _f(key, label, 'choice', PHOTO_CHECK)


def _method_block(prefix, label, extra=()):
    return [
        _f(prefix, label, 'check'),
        *extra,
        _f(f'{prefix}_kisei', f'{label}の規制', 'multi', KISEI_OPTIONS, ('truthy', prefix)),
        _f(f'{prefix}_kisei_other', '規制（その他）', 'text', None, ('includes', f'{prefix}_kisei', 'その他')),
    ]


_SHUDAN = ['地上・梯子', '点検車', '高所作業車']

FORM_FIELDS = {
    'bridge': [
        _f('kanri_no', '業務管理No.'), _f('survey_date', '現地踏査日', 'date'), _f('furigana', 'ふりがな'),
        _f('name', '橋梁名'), _f('roka', '路下条件', 'multi', ['河川', '一般道', '歩道', '駐車場', '鉄道', 'その他']),
        _f('roka_other', '路下条件（その他）', 'text', None, ('includes', 'roka', 'その他')),
        _f('roka_detail', '交差物の名称など'),
        _f('kyouchou', '橋長', 'number'), _f('shikanchou', '支間長'), _f('zenfukuin', '全幅員', 'number'),
        _f('keikan', '径間数', 'number'),
        _f('yukou_hodou_l', '歩道(縁石含)', 'number'), _f('yukou_rokata_l', '路肩', 'number'),
        _f('yukou_shadou_l', '車道', 'number'), _f('yukou_chuoutai', '中央帯', 'number'),
        _f('yukou_shadou_r', '車道', 'number'), _f('yukou_rokata_r', '路肩', 'number'),
        _f('yukou_hodou_r', '歩道(縁石含)', 'number'), _f('yukou_fukuin', '有効幅員', 'number'),
        _f('shachou', '斜長(伸縮長)', 'number'), _f('bougosaku', '防護柵高さ', 'number'),
        _f('ketashita', '桁下高', 'number'), _f('shugeta', '床版下面からの主桁高', 'number'),
        _f('suishin', '水深', 'number'), _f('kakufuku', '拡幅', 'choice', NASHI_ARI),
        _f('taikou', '耐候性鋼材', 'choice', ['使用', '不使用']),
        _f('shoumei', '照明', 'choice', NASHI_ARI),
        _f('shoumei_kisuu', '照明 基数', 'number', None, ('equals', 'shoumei', '有')),
        _f('shoumei_takasa', '路面からの高さ', 'number', None, ('equals', 'shoumei', '有')),
        _f('shoumei_shudan', '照明の点検手段', 'multi', _SHUDAN, ('equals', 'shoumei', '有')),
        _f('hyoushiki', '標識', 'choice', NASHI_ARI),
        _f('hyoushiki_kisuu', '標識 基数', 'number', None, ('equals', 'hyoushiki', '有')),
        _f('hyoushiki_takasa', '路面からの高さ', 'number', None, ('equals', 'hyoushiki', '有')),
        _f('hyoushiki_shudan', '標識の点検手段', 'multi', _SHUDAN, ('equals', 'hyoushiki', '有')),
        _f('jobu', '上部構造（福井県様式）'), _f('jobu_henkou', '上部構造の変更', 'choice', NASHI_ARI),
        _f('jobu_kuni', '上部構造（国様式）本橋の構造形式'),
        _f('kyoudai', '下部工 橋台型式（福井県様式）'), _f('kyoudai_henkou', '橋台型式の変更', 'choice', NASHI_ARI),
        _f('kyoukyaku', '下部工 橋脚型式（福井県様式）'), _f('kyoukyaku_henkou', '橋脚型式の変更', 'choice', NASHI_ARI),
        _f('tokutei', '特定橋梁', 'choice', ['該当なし', '特定の溝橋', '特定の溝橋等']),
        _f('tenkabutsu', '添架物', 'multi', ['無し', '水道', 'NTT', '北陸電力', '農水', '消雪', '不明管']),
        _f('tenkabutsu_detail', '添架物の詳細'),
        *_method_block('houhou_jijou', '地上・梯子'),
        *_method_block('houhou_tenkensha', '点検車'),
        *_method_block('houhou_kousho', '高所作業車'),
        *_method_block('houhou_sonota', 'その他', [
            _f('houhou_sonota_text', '点検方法（その他）', 'text', None, ('truthy', 'houhou_sonota')),
        ]),
        _f('shishou', '支障物件', 'multi', ['無し', '蜂の巣', '樹木', '占用車両', '占用物']),
        _f('shishou_joukyou', '状況等', 'textarea'), _f('masu_dosha', 'マスの土砂撤去', 'choice', ['不', '要']),
        _f('damages', '損傷', 'table'), _f('rekka', '劣化要因', 'multi', ['ASR', '塩害', '凍害']),
        _photo('photo_kyoumen', '橋面（起点→終点）'), _photo('photo_sokumen_l', '側面（起点：左側）'),
        _photo('photo_sokumen_r', '側面（起点：右側）'), _photo('photo_kamen', '下面'),
        _photo('photo_a1', 'A1橋台'), _photo('photo_a2', 'A2橋台'), _photo('photo_p1', 'P1'),
        _photo('photo_p2', 'P2'), _photo('photo_p3', 'P3'), _photo('photo_p4', 'P4'), _photo('photo_p5', 'P5'),
        _photo('photo_kyoumeiban', '橋銘板'), _photo('photo_kasenmeiban', '河川銘板'),
        _photo('photo_kyourekiban', '橋歴板'), _photo('photo_tosou', '塗装記録表'),
        _photo('photo_ketashita', '桁下高（スタッフを当てた写真）'), _photo('photo_shoumei', '照明・標識'),
        _photo('photo_shishou', '支障物件'), _photo('photo_sonota_label', 'その他（名称）'),
        _photo('photo_sonota', 'その他（写真番号）'),
        _photo_check('chk_pc', 'PC定着部・連結部'), _photo_check('chk_shishou', '支承本体(沓座)'),
        _photo_check('chk_rakkyou', '落橋防止システム'), _photo_check('chk_bougosaku', '防護柵、地覆'),
        _photo_check('chk_shinshuku', '伸縮装置'), _photo_check('chk_hosou', '舗装'),
        _f('hosou_shubetsu', '舗装の種別', 'choice', ['As', 'Co']),
        _photo_check('chk_haisuimasu', '排水ます'), _photo_check('chk_haisuikan', '排水管'),
        _photo_check('chk_tenkabutsu', '添架物'), _photo_check('chk_sodeyouheki', '袖擁壁'),
        _f('ryuka_houkou', '流下方向を記入した', 'check'),
        _f('bangouzu_henkou', '番号図変更', 'choice', NASHI_ARI),
        _f('bangouzu_kinyu', '番号図の記入先', 'multi', ['前回調書に記入', '図に記入', '裏面に記入', '別紙に記入'],
           ('equals', 'bangouzu_henkou', '有')),
        _f('ido_henkou', '緯度経度変更', 'choice', NASHI_ARI),
        _f('ido_new', '新しい緯度経度', 'latlng', None, ('equals', 'ido_henkou', '有')),
        _f('ido_kinyu', '前回調書に記入した', 'check', None, ('equals', 'ido_henkou', '有')),
        _f('biko', '備考', 'textarea'),
    ],
    'tunnel': [
        _f('kanri_no', '業務管理No.'), _f('survey_date', '現地踏査日', 'date'), _f('furigana', 'ふりがな'),
        _f('name', 'トンネル名'), _f('enchou', 'トンネル延長', 'number'), _f('span', 'スパン数', 'number'),
        _f('douro_haba', '道路幅', 'number'), _f('shadou_haba1', '車道幅', 'number'),
        _f('shadou_haba2', '車道幅', 'number'), _f('hodou_haba', '歩道幅等', 'number'),
        _f('shousai_hodou_l', '歩道(縁石含)', 'number'), _f('shousai_rokata_l', '路肩', 'number'),
        _f('shousai_shadou_l', '車道', 'number'), _f('shousai_chuoutai', '中央帯', 'number'),
        _f('shousai_shadou_r', '車道', 'number'), _f('shousai_rokata_r', '路肩', 'number'),
        _f('shousai_hodou_r', '歩道(縁石含)', 'number'),
        _f('kenchiku_genkai', '建築限界高', 'number'), _f('chuou_daka', '中央高', 'number'),
        _f('yukou_daka', '有効高', 'number'),
        _f('hosou', '舗装種別', 'choice', ['AS', 'CO', 'その他']),
        _f('hosou_other', '舗装種別（その他）', 'text', None, ('equals', 'hosou', 'その他')),
        _f('koumon_kiten', '坑門形式（起点側）', 'choice', ['面壁型', '突出型']),
        _f('koumon_kiten_enchou', '坑門延長（起点側）', 'number'),
        _f('koumon_shuten', '坑門形式（終点側）', 'choice', ['面壁型', '突出型']),
        _f('koumon_shuten_enchou', '坑門延長（終点側）', 'number'),
        _f('kouhou', 'トンネル工法', 'choice', ['NATM工法', '矢板工法', '手堀り工法', 'その他']),
        _f('kouhou_other', '工法（その他）', 'text', None, ('equals', 'kouhou', 'その他')),
        _photo('photo_koumon_kiten', '坑門（起点側）'), _photo('photo_koumon_shuten', '坑門（終点側）'),
        _photo('photo_zenkei_kiten', '全景（起点側）'), _photo('photo_zenkei_naibu', '全景（内部）'),
        _photo('photo_romen', '路面'), _photo('photo_meiban', '名板'), _photo('photo_rekiban', 'トンネル歴版'),
        _f('houhou_kousho', '高所作業車', 'check'),
        _f('houhou_kousho_kizai', '使用機材', 'choice', ['ローラージャッキ', 'YX60M', 'その他'], ('truthy', 'houhou_kousho')),
        _f('houhou_kousho_kizai_other', '使用機材（その他）', 'text', None, ('equals', 'houhou_kousho_kizai', 'その他')),
        _f('houhou_kousho_kisei', '規制', 'multi', ['片交', '歩道規制', '通行止', 'その他'], ('truthy', 'houhou_kousho')),
        _f('houhou_kousho_kisei_other', '規制（その他）', 'text', None, ('includes', 'houhou_kousho_kisei', 'その他')),
        _f('houhou_sonota', 'その他', 'check'),
        _f('houhou_sonota_text', '点検方法（その他）', 'text', None, ('truthy', 'houhou_sonota')),
        _f('shishou', '支障物件', 'multi', ['無し', 'ツタ', '蜂の巣', '樹木', '占用物', 'その他']),
        _f('shishou_joukyou', '状況等', 'textarea'), _f('biko', '備考', 'textarea'),
        _f('damages', '損傷', 'table'), _f('repairs', '補修', 'table'),
    ],
    'shed': [
        _f('kanri_no', 'No.'), _f('survey_date', '現地踏査日', 'date'), _f('name', '施設名'),
        _photo('photo_zenkei_kiten', '全景（起点から）'), _photo('photo_zenkei_shuten', '全景（終点から）'),
        _photo('photo_zenkei_naikuu', '全景（内空）'), _photo('photo_chouban_kamen', '頂版下面'),
        _photo('photo_yama_kabu', '山側下部構造'), _photo('photo_tani_kabu', '谷側下部構造'),
        _photo('photo_romen', '路面全体'), _photo('photo_sokumen', '側面'), _photo('photo_chouban_ue', '頂版上'),
        _photo('photo_chouban_access', '頂版へのアクセス'), _photo('photo_yama_shishou', '山側支承部'),
        _photo('photo_tani_shishou', '谷側支承部'), _photo('photo_anchor', '水平アンカー等'),
        _photo('photo_haisui', '排水工'), _photo('photo_shoumei', '照明施設'), _photo('photo_meiban', '施設名板'),
        _photo('photo_rekiban', '施設歴板'), _photo('photo_tosou', '塗装記録表'), _photo('photo_harishita', '梁下高'),
        _photo('photo_staff', 'スタッフを立てた写真（山側）'),
        _f('damages', '損傷', 'table'),
        _f('doc_syogen', '諸元 様式A-1', 'check'), _f('doc_heimen', '平面図・番号図', 'check'),
        _f('doc_danmen', '断面図', 'check'),
        _f('shishou_joukyou', '支障物件', 'textarea'), _f('biko', '備考', 'textarea'),
    ],
}

# 表（damages / repairs）の列: (キー, ラベル)
TABLE_COLUMNS = {
    'bridge': {'damages': [('buzai', '部材'), ('sonshou', '損傷'), ('photo', '写真番号'), ('biko', '備考')]},
    'tunnel': {
        'damages': [('bui', '部位'), ('sonshou', '損傷'), ('photo', '写真番号'), ('biko', '備考')],
        'repairs': [('bui', '部位'), ('naiyou', '補修内容'), ('photo', '写真番号'), ('biko', '備考')],
    },
    'shed': {'damages': [('buzai', '部材'), ('sonshou', '損傷'), ('photo', '写真番号')]},
}

FIELD_INDEX = {form: {f['key']: f for f in fields} for form, fields in FORM_FIELDS.items()}

# ---------------------------------------------------------------------------
# 値の扱い（survey_forms.js の isEmpty / sameValue / effectiveValue / valueSource の移植）
# ---------------------------------------------------------------------------


def is_empty(value) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, dict)):
        return len(value) == 0
    return False


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _to_number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return math.nan


def same_value(a, b) -> bool:
    if isinstance(a, (list, tuple, dict)) or isinstance(b, (list, tuple, dict)):
        return json.dumps(a, sort_keys=True, ensure_ascii=False) == json.dumps(b, sort_keys=True, ensure_ascii=False)
    if is_empty(a) and is_empty(b):
        return True
    if _is_number(a) or _is_number(b):
        if is_empty(a) or is_empty(b):
            return False
        return _to_number(a) == _to_number(b)

    def as_text(v):
        if v is None:
            return ''
        if isinstance(v, bool):
            return 'true' if v else 'false'
        return str(v)

    return as_text(a) == as_text(b)


def effective_value(record: dict, key: str):
    """踏査で入力した値があればそれ、なければ取込値。"""
    values = record.get('values') or {}
    if key in values:
        return values[key]
    return (record.get('imported') or {}).get(key)


def value_source(record: dict, key: str) -> str:
    """'survey'（取込値から変更）/ 'import' / 'input' / 'empty'"""
    values = record.get('values') or {}
    imported = record.get('imported') or {}
    has_import = key in imported
    if key in values:
        if has_import:
            return 'import' if same_value(values[key], imported[key]) else 'survey'
        return 'empty' if is_empty(values[key]) else 'input'
    return 'import' if has_import else 'empty'


def changed_keys(record: dict) -> list[str]:
    """様式の項目のうち、取込値から変更されたキー（様式の並び順）。"""
    fields = FORM_FIELDS.get(record.get('formType'))
    if not fields:
        return []
    return [f['key'] for f in fields if value_source(record, f['key']) == 'survey']


def list_changes(record: dict) -> list[dict]:
    fields = FIELD_INDEX.get(record.get('formType'), {})
    return [
        {'key': key, 'label': fields[key]['label'], 'imported': record['imported'][key], 'value': record['values'][key]}
        for key in changed_keys(record)
    ]


def format_value(value) -> str:
    """変更点シートなどに載せる表示文字列。"""
    if value is None or (isinstance(value, str) and not value.strip()):
        return '（空）'
    if value is True:
        return '✔'
    if value is False:
        return '（なし）'
    if _is_number(value):
        return _number_text(value)
    if isinstance(value, (list, tuple)):
        if value and all(isinstance(item, dict) for item in value):
            rows = [' / '.join(str(v) for v in item.values() if not is_empty(v)) for item in value]
            return '\n'.join(row for row in rows if row) or '（空）'
        return '、'.join(str(item) for item in value) or '（空）'
    if isinstance(value, dict):
        if 'lat' in value and 'lng' in value:
            return f"{_coord(value['lat'])}, {_coord(value['lng'])}"
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _number_text(value) -> str:
    number = float(value)
    return str(int(number)) if number == int(number) else repr(number)


def _coord(value) -> str:
    try:
        return f'{float(value):.6f}'
    except (TypeError, ValueError):
        return str(value)


# ---------------------------------------------------------------------------
# 表記ユーティリティ
# ---------------------------------------------------------------------------
PAREN_BLANK = re.compile(r'[（(][\s　]*[）)]')


def mark_options(text: str, options: list[str], selected: list[str]) -> str:
    """選択肢を並べた文字列の、選ばれたものを【】で囲む。見つからない選択肢は読み飛ばす。"""
    pieces, start, pos = [], 0, 0
    for option in options:
        index = text.find(option, pos)
        if index < 0:
            continue
        end = index + len(option)
        if option in selected:
            pieces.append(text[start:index])
            pieces.append(f'【{option}】')
            start = end
        pos = end
    pieces.append(text[start:])
    return ''.join(pieces)


def fill_paren(text: str, inner: str) -> str:
    """「その他（　　　）」の（　）の中へ文字を入れる。"""
    if not PAREN_BLANK.search(text):
        return f'{text}（{inner}）'
    return PAREN_BLANK.sub(lambda _m: f'（{inner}）', text, count=1)


def check_box(text: str) -> str:
    """最初の □ を ■ にする。□ が無ければ先頭に ■ を付ける。"""
    if '□' in text:
        return text.replace('□', '■', 1)
    return f'■ {text}'.strip()


def _display_width(ch: str) -> int:
    return 2 if unicodedata.east_asian_width(ch) in ('W', 'F', 'A') else 1


def wrap_lines(text: str, units_per_line: float) -> list[str]:
    """折り返しを手で再現して、見た目の行に分ける（全角=2、半角=1）。"""
    out = []
    for raw in str(text).split('\n'):
        current, width = '', 0
        for ch in raw:
            w = _display_width(ch)
            if current and width + w > units_per_line:
                out.append(current)
                current, width = '', 0
            current += ch
            width += w
        out.append(current)
    return out


def normalize_photo(value):
    """写真番号は数字だけなら数値にする（先頭ゼロは文字列のまま）。"""
    text = str(value).strip()
    if text.isdigit() and not (len(text) > 1 and text.startswith('0')):
        return int(text)
    return text


def parse_date(value):
    try:
        return datetime.strptime(str(value)[:10], '%Y-%m-%d').date()
    except ValueError:
        return None


def format_timestamp(value) -> str:
    if is_empty(value):
        return ''
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text.replace('Z', '+00:00'))
    except ValueError:
        return text
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(JST)
    return parsed.strftime('%Y-%m-%d %H:%M')


# ---------------------------------------------------------------------------
# シートのコピー・書式
# ---------------------------------------------------------------------------


def _copy_style(src, dst):
    dst.font = copy(src.font)
    dst.fill = copy(src.fill)
    dst.border = copy(src.border)
    dst.alignment = copy(src.alignment)
    dst.number_format = src.number_format
    dst.protection = copy(src.protection)


def copy_sheet(src, dst) -> None:
    """別ブックのシートを丸ごと複製する（値・書式・結合・列幅・行高・印刷設定）。"""
    for row in src.iter_rows():
        for cell in row:
            target = dst.cell(row=cell.row, column=cell.column)
            if not isinstance(cell, MergedCell):
                target.value = cell.value
            if cell.has_style:
                _copy_style(cell, target)
    for rng in src.merged_cells.ranges:
        dst.merge_cells(str(rng))
    for key, dim in src.column_dimensions.items():
        new = dst.column_dimensions[key]
        new.min, new.max, new.width, new.hidden = dim.min, dim.max, dim.width, dim.hidden
    for key, dim in src.row_dimensions.items():
        new = dst.row_dimensions[key]
        new.height, new.hidden = dim.height, dim.hidden
    dst.sheet_format = copy(src.sheet_format)
    dst.sheet_properties = copy(src.sheet_properties)
    dst.page_setup = copy(src.page_setup)
    dst.page_margins = copy(src.page_margins)
    dst.print_options = copy(src.print_options)
    dst.HeaderFooter = copy(src.HeaderFooter)
    dst.sheet_view.showGridLines = src.sheet_view.showGridLines
    dst.sheet_view.zoomScale = src.sheet_view.zoomScale
    area = src.print_area
    if area:
        dst.print_area = area.split('!')[-1].replace('$', '')


def _col_width(ws, index: int) -> float:
    for dim in ws.column_dimensions.values():
        if dim.min and dim.max and dim.min <= index <= dim.max and dim.width:
            return dim.width
    return ws.sheet_format.defaultColWidth or 8.43


def _row_height(ws, index: int) -> float:
    dim = ws.row_dimensions.get(index)
    if dim is not None and dim.height:
        return dim.height
    return ws.sheet_format.defaultRowHeight or 15


def area_capacity(ws, ref: str, size: float | None = None) -> tuple[int, float]:
    """セル（結合範囲の左上）の収容力: (行数, 1行あたりの半角換算文字数)。"""
    rng = next((r for r in ws.merged_cells.ranges if r.coord.split(':')[0] == ref), None)
    if rng is None:
        min_col, min_row, max_col, max_row = range_boundaries(f'{ref}:{ref}')
    else:
        min_col, min_row, max_col, max_row = rng.min_col, rng.min_row, rng.max_col, rng.max_row
    height = sum(_row_height(ws, r) for r in range(min_row, max_row + 1))
    width = sum(_col_width(ws, c) for c in range(min_col, max_col + 1))
    size = size or ws[ref].font.sz or 8
    lines = max(1, int(height // (size * 1.4)))
    units = max(4.0, width * 10.5 / size * 0.9)
    return lines, units


# ---------------------------------------------------------------------------
# 各様式への書き込み
# ---------------------------------------------------------------------------
UNITS = ('m', 'ｍ', '基', 'スパン')


class SheetFiller:
    """1件の記録を、複製済みのテンプレートシートに書き込む。"""

    def __init__(self, ws, record: dict, name: str, overflow: list[dict]):
        self.ws = ws
        self.record = record
        self.form = record['formType']
        self.fields = FIELD_INDEX[self.form]
        self.name = name
        self.overflow = overflow
        self.changed = set(changed_keys(record))
        self.placed: dict[str, list[str]] = {}  # 項目キー -> 書き込んだセル（テスト・割り当て表の確認用）

    # -- 値 --
    def visible(self, key: str, _depth: int = 0) -> bool:
        field = self.fields.get(key)
        rule = field.get('show') if field else None
        if not rule or _depth > 5:
            return True
        parent = effective_value(self.record, rule[1])
        if not self.visible(rule[1], _depth + 1):
            return False
        if rule[0] == 'truthy':
            return bool(parent) and not is_empty(parent)
        if rule[0] == 'equals':
            return parent == rule[2]
        return isinstance(parent, list) and rule[2] in parent

    def val(self, key):
        if not key:
            return None
        if not self.visible(key):
            return None
        value = effective_value(self.record, key)
        return None if is_empty(value) else value

    def selected(self, key) -> list[str]:
        value = self.val(key)
        if value is None:
            return []
        return list(value) if isinstance(value, (list, tuple)) else [value]

    def is_changed(self, *keys) -> bool:
        return any(k in self.changed for k in keys if k)

    # -- セル --
    def _style(self, cell, keys, *, shrink=False, wrap=None, align=None, scale_wrapped=False, size=None):
        """書き込んだセルの体裁。取込値から変更された値は赤字、それ以外は黒字（見出し用の薄い色を引き継がない）。"""
        for k in keys:
            if k and cell.coordinate not in self.placed.setdefault(k, []):
                self.placed[k].append(cell.coordinate)
        font = copy(cell.font)
        font.color = RED if self.is_changed(*keys) else 'FF000000'
        if size:
            font.sz = size
        elif scale_wrapped and cell.alignment.wrap_text and font.sz:
            font.sz = max(5, font.sz - 1)  # 【】が増えた分、折り返し欄は少し小さくして収める
        cell.font = font
        if shrink or wrap is not None or align:
            alignment = copy(cell.alignment)
            if shrink:
                alignment.shrink_to_fit = True
            if wrap is not None:
                alignment.wrap_text = wrap
            if align:
                alignment.horizontal, alignment.vertical = align
            cell.alignment = alignment

    def put(self, ref, key, *, shrink=False, size=None, align=None):
        """項目の値をそのまま入れる。セルに単位（ｍ・基・スパン）の文字があれば、数値のまま単位付きで表示する。"""
        value = self.val(key)
        if value is None:
            return
        cell = self.ws[ref]
        template = cell.value if isinstance(cell.value, str) else ''
        unit = template.strip() if template.strip() in UNITS else None
        field = self.fields[key]
        if field['type'] == 'number':
            number = _to_number(value)
            if math.isnan(number):
                cell.value = f'{value}{unit or ""}'
            else:
                cell.value = int(number) if number == int(number) else number
                if unit:
                    cell.number_format = f'General"{unit}"'
        elif field['type'] == 'text' and (key == 'kanri_no' or (key.startswith('photo_') and key != 'photo_sonota_label')):
            cell.value = normalize_photo(value)
        else:
            cell.value = f'{value}{unit or ""}' if unit else str(value)
        self._style(cell, [key], shrink=shrink, size=size, align=align)

    def text_cell(self, ref, text, keys, **kw):
        cell = self.ws[ref]
        cell.value = text
        self._style(cell, keys, **kw)

    def options(self, ref, key, other_key=None, base=None):
        """選択肢が並んだセルの、選ばれたものを【】で囲み、「その他（　）」の（　）にその他の内容を入れる。"""
        selected = self.selected(key)
        other = self.val(other_key)
        if not selected and other is None:
            return
        cell = self.ws[ref]
        text = base if base is not None else str(cell.value or '')
        text = mark_options(text, self.fields[key]['options'], selected)
        if other is not None:
            text = fill_paren(text, str(other))
        cell.value = text
        wrapped = bool(cell.alignment.wrap_text)
        self._style(cell, [key, other_key], shrink=not wrapped, scale_wrapped=True)

    def paren(self, ref, key):
        value = self.val(key)
        if value is None:
            return
        cell = self.ws[ref]
        cell.value = fill_paren(str(cell.value or ''), str(value))
        self._style(cell, [key], shrink=True)

    def check(self, ref, key):
        if self.val(key) is True:
            cell = self.ws[ref]
            cell.value = check_box(str(cell.value or ''))
            self._style(cell, [key])

    def boxes(self, ref, key):
        """「□地上・梯子　□点検車」のように □ が並んだセルで、選ばれた項目の □ を ■ にする。"""
        selected = self.selected(key)
        if not selected:
            return
        cell = self.ws[ref]
        text = str(cell.value or '')
        done = text
        for option in selected:
            done = re.sub(r'□(\s*)' + re.escape(option), lambda m: '■' + m.group(1) + option, done, count=1)
        if done != text:
            cell.value = done
            self._style(cell, [key], shrink=True)

    def photo_check(self, ref, key):
        value = self.val(key)
        if value is None:
            return
        cell = self.ws[ref]
        text = str(cell.value or '□ ・ 無')
        if value == '撮影済':
            text = text.replace('□', '■', 1)
        elif value == '無':
            text = text.replace('無', '【無】', 1)
        cell.value = text
        self._style(cell, [key])

    def date(self, spec):
        value = self.val('survey_date')
        if value is None:
            return
        day = parse_date(value)
        if spec == 'bridge':   # O2 = 年（書式 yyyy"年"）、P2 = 月・日
            if day is None:
                self.text_cell('O2', str(value), ['survey_date'])
                return
            self.text_cell('O2', day, ['survey_date'])
            self.text_cell('P2', f'{day.month}月　{day.day}日', ['survey_date'])
        elif spec == 'tunnel':  # N2 = 年・月、O2 = 日
            if day is None:
                self.text_cell('N2', str(value), ['survey_date'])
                return
            self.text_cell('N2', f'{day.year}年{day.month}月', ['survey_date'])
            self.text_cell('O2', f'{day.day}日', ['survey_date'])
        else:                   # shed: 様式に日付欄が無いので、見出しの空き欄（N1）に入れる
            text = f'踏査日\n{day.year}/{day.month}/{day.day}' if day else f'踏査日\n{value}'
            self.text_cell('N1', text, ['survey_date'], wrap=True, align=('center', 'center'))
            self.ws['N2'].value = None  # 見出しが日付になるので、その下の無名のチェック枠（□）は消す

    def latlng(self, ref, key):
        value = self.val(key)
        if not isinstance(value, dict) or 'lat' not in value or 'lng' not in value:
            return
        cell = self.ws[ref]
        cell.value = f"■ {_coord(value['lat'])}, {_coord(value['lng'])}"
        self._style(cell, [key], shrink=True)

    # -- 長い文章の欄 --
    def text_area(self, ref, key, header='', size=None):
        value = self.val(key)
        if value is None:
            return
        cell = self.ws[ref]
        lines, units = area_capacity(self.ws, ref, size)
        body = str(value)
        full = f'{header}\n{body}' if header else body
        visual = wrap_lines(full, units)
        if len(visual) > lines:
            keep = '\n'.join(visual[: max(1, lines - 1)])
            cell.value = f'{keep}\n{EXTRA_NOTE}'
            self.overflow.append({'name': self.name, 'kind': self.fields[key]['label'], 'part': '', 'content': body,
                                  'photo': '', 'biko': ''})
        else:
            cell.value = full
        self._style(cell, [key], wrap=True, align=('left', 'top'), size=size)

    # -- 表 --
    def rows(self, key) -> list[dict]:
        value = self.val(key)
        if not isinstance(value, list):
            return []
        columns = [c for c, _ in TABLE_COLUMNS[self.form][key]]
        out = []
        for row in value:
            if isinstance(row, dict) and any(not is_empty(row.get(c)) for c in columns):
                out.append({c: ('' if row.get(c) is None else str(row.get(c)).strip()) for c in columns})
        return out

    def _overflow_rows(self, kind, rows, part_key, content_key):
        for row in rows:
            self.overflow.append({'name': self.name, 'kind': kind, 'part': row.get(part_key, ''),
                                  'content': row.get(content_key, ''), 'photo': row.get('photo', ''),
                                  'biko': row.get('biko', '')})

    def slot_table(self, key, slots, part_key, content_key, size=None, align=None):
        """スロット（行ごとのセル組）に1行ずつ入れる。入りきらなければ最後のスロットに「追記シート参照」。"""
        rows = self.rows(key)
        if not rows:
            return
        kind = self.fields[key]['label']
        if len(rows) > len(slots):
            rest = rows[len(slots) - 1:]
            rows = rows[: len(slots) - 1]
            self._overflow_rows(kind, rest, part_key, content_key)
        else:
            rest = []
        for slot, row in zip(slots, rows):
            for column, ref in slot.items():
                if row.get(column):
                    self.text_cell(ref, normalize_photo(row[column]) if column == 'photo' else row[column],
                                   [key], shrink=True, size=size, align=align)
        if rest:
            self.text_cell(slots[len(rows)][part_key], EXTRA_NOTE.strip('（）'), [key], shrink=True, size=size, align=align)

    def area_table(self, key, areas, part_key, content_key, kind_label):
        """トンネルの損傷・補修: 部位ごとの記入欄へ、1行1件の文章にして入れる。"""
        rows = self.rows(key)
        if not rows:
            return
        standard = set(areas)
        grouped = {name: [] for name in areas}
        for row in rows:
            part = row.get('bui', '')
            area = '側壁部' if '側壁' in part else 'アーチ部' if 'アーチ' in part else 'その他'
            grouped[area].append(row)
        for area, ref in areas.items():
            items = grouped[area]
            if not items:
                continue
            capacity, units = area_capacity(self.ws, ref)
            lines, used, rest = [], 0, []
            for index, row in enumerate(items):
                part = row.get('bui', '')
                pieces = [part if part and part not in standard else '', row.get(content_key, ''),
                          f"写真No.{row['photo']}" if row.get('photo') else '', row.get('biko', '')]
                line = '　'.join(p for p in pieces if p)
                height = len(wrap_lines(line, units))
                if used + height > capacity - 1 and index < len(items) - 1 or used + height > capacity:
                    rest = items[index:]
                    break
                lines.append(line)
                used += height
            if rest:
                lines.append(EXTRA_NOTE)
                self._overflow_rows(kind_label, rest, 'bui', content_key)
            self.text_cell(ref, '\n'.join(lines), [key], wrap=True, align=('left', 'top'))


# --- 橋梁 ---
def fill_bridge(filler: SheetFiller) -> None:
    s = filler
    s.put('B1', 'kanri_no'); s.date('bridge'); s.put('E1', 'furigana'); s.put('E2', 'name')
    s.options('K2', 'roka'); s.paren('K3', 'roka_detail')
    # 路下条件が複数、または選択肢以外（その他）のときは、手書き欄 J2:J3 にも書く（本人の運用、2026-12-14）
    roka = s.selected('roka')
    if len(roka) >= 2 or 'その他' in roka:
        parts = [item for item in roka if item != 'その他']
        if 'その他' in roka:
            parts.append(str(s.val('roka_other') or 'その他'))
        s.text_cell('J2', '・'.join(parts), ['roka', 'roka_other'], wrap=True, align=('center', 'center'))
    for ref, key in [('A6', 'kyouchou'), ('C6', 'shikanchou'), ('F6', 'zenfukuin'), ('B7', 'keikan'),
                     ('I6', 'yukou_hodou_l'), ('J6', 'yukou_rokata_l'), ('K6', 'yukou_shadou_l'),
                     ('L6', 'yukou_chuoutai'), ('M6', 'yukou_shadou_r'), ('N6', 'yukou_rokata_r'),
                     ('O6', 'yukou_hodou_r'), ('P6', 'yukou_fukuin'), ('E7', 'shachou'), ('I7', 'bougosaku'),
                     ('L8', 'ketashita'), ('N8', 'shugeta'), ('L9', 'suishin'),
                     ('D8', 'shoumei_kisuu'), ('G8', 'shoumei_takasa'),
                     ('D9', 'hyoushiki_kisuu'), ('G9', 'hyoushiki_takasa')]:
        s.put(ref, key)
    s.options('P8', 'kakufuku'); s.options('N9', 'taikou')
    s.options('B8', 'shoumei'); s.boxes('H8', 'shoumei_shudan')
    s.options('B9', 'hyoushiki'); s.boxes('H9', 'hyoushiki_shudan')
    s.put('D10', 'jobu'); s.options('A11', 'jobu_henkou'); s.put('K11', 'jobu_kuni')
    s.put('D12', 'kyoudai'); s.options('A13', 'kyoudai_henkou')
    s.put('D14', 'kyoukyaku'); s.options('A15', 'kyoukyaku_henkou')
    s.options('N10', 'tokutei')
    s.options('N13', 'tenkabutsu'); s.options('O13', 'tenkabutsu'); s.put('N11', 'tenkabutsu_detail')
    for row, prefix in [(16, 'houhou_jijou'), (17, 'houhou_tenkensha'), (18, 'houhou_kousho'), (19, 'houhou_sonota')]:
        s.check(f'B{row}', prefix)
        s.options(f'G{row}', f'{prefix}_kisei', f'{prefix}_kisei_other')
    s.paren('B20', 'houhou_sonota_text')
    s.options('N16', 'shishou'); s.text_area('O16', 'shishou_joukyou', '【状況等】'); s.options('O20', 'masu_dosha')
    left = [{'buzai': f'B{r}', 'sonshou': f'D{r}', 'photo': f'E{r}', 'biko': f'G{r}'} for r in range(22, 28)]
    right = [{'buzai': f'I{r}', 'sonshou': f'J{r}', 'photo': f'K{r}', 'biko': f'L{r}'} for r in range(22, 28)]
    s.slot_table('damages', left + right, 'buzai', 'sonshou')
    s.options('N21', 'rekka'); s.text_area('N23', 'biko')
    for ref, key in [('C29', 'photo_kyoumen'), ('C30', 'photo_sokumen_l'), ('C31', 'photo_sokumen_r'),
                     ('C32', 'photo_kamen'), ('C33', 'photo_a1'), ('C34', 'photo_a2'), ('C35', 'photo_p1'),
                     ('C36', 'photo_p2'), ('C37', 'photo_p3'), ('C38', 'photo_p4'), ('C39', 'photo_p5'),
                     ('I29', 'photo_kyoumeiban'), ('I30', 'photo_kasenmeiban'), ('I31', 'photo_kyourekiban'),
                     ('I32', 'photo_tosou'), ('I35', 'photo_shishou'), ('I36', 'photo_sonota')]:
        s.put(ref, key, shrink=True, align=('center', 'center'))
    s.put('I33', 'photo_ketashita', shrink=True, align=('center', 'center'))
    s.put('I34', 'photo_shoumei', shrink=True, align=('center', 'center'))
    s.put('G36', 'photo_sonota_label', shrink=True)
    for ref, key in [('N29', 'chk_pc'), ('N30', 'chk_shishou'), ('N31', 'chk_rakkyou'), ('N32', 'chk_bougosaku'),
                     ('N33', 'chk_shinshuku'), ('N34', 'chk_hosou'), ('N35', 'chk_haisuimasu'),
                     ('N36', 'chk_haisuikan'), ('N37', 'chk_tenkabutsu'), ('N38', 'chk_sodeyouheki')]:
        s.photo_check(ref, key)
    s.options('M34', 'hosou_shubetsu')
    if s.val('ryuka_houkou') is True:
        s.text_cell('O30', '■ 記入した', ['ryuka_houkou'], align=('left', 'center'))
    s.options('O33', 'bangouzu_henkou')
    for ref in ('O34', 'O35', 'O36', 'O37'):
        s.boxes(ref, 'bangouzu_kinyu')
    s.options('O39', 'ido_henkou'); s.check('O40', 'ido_kinyu'); s.latlng('O41', 'ido_new')


# --- トンネル ---
def fill_tunnel(filler: SheetFiller) -> None:
    s = filler
    s.put('C2', 'kanri_no'); s.date('tunnel'); s.put('H1', 'furigana'); s.put('H2', 'name')
    for ref, key in [('L2', 'enchou'), ('C7', 'span'), ('A6', 'douro_haba'), ('C6', 'shadou_haba1'),
                     ('E6', 'shadou_haba2'), ('G6', 'hodou_haba'), ('I6', 'shousai_hodou_l'),
                     ('J6', 'shousai_rokata_l'), ('K6', 'shousai_shadou_l'), ('L6', 'shousai_chuoutai'),
                     ('M6', 'shousai_shadou_r'), ('N6', 'shousai_rokata_r'), ('O6', 'shousai_hodou_r'),
                     ('J8', 'kenchiku_genkai'), ('L8', 'chuou_daka'), ('N8', 'yukou_daka'),
                     ('C11', 'koumon_kiten_enchou'), ('F11', 'koumon_shuten_enchou')]:
        s.put(ref, key)
    for ref, key in [('I11', 'photo_koumon_kiten'), ('J11', 'photo_koumon_shuten'), ('K11', 'photo_zenkei_kiten'),
                     ('L11', 'photo_zenkei_naibu'), ('M11', 'photo_romen'), ('N11', 'photo_meiban'),
                     ('O11', 'photo_rekiban')]:
        s.put(ref, key, shrink=True)
    s.options('C8', 'hosou', 'hosou_other')
    s.options('C10', 'koumon_kiten'); s.options('F10', 'koumon_shuten')
    s.options('C12', 'kouhou', 'kouhou_other')
    s.check('A14', 'houhou_kousho')
    s.options('A15', 'houhou_kousho_kizai', 'houhou_kousho_kizai_other')
    s.options('A16', 'houhou_kousho_kisei', 'houhou_kousho_kisei_other')
    s.check('A18', 'houhou_sonota'); s.paren('A19', 'houhou_sonota_text')
    s.options('D22', 'shishou')
    s.text_area('A23', 'shishou_joukyou', '【状況等】'); s.text_area('A26', 'biko', '【備考】')
    s.area_table('damages', {'側壁部': 'A31', 'アーチ部': 'A36', 'その他': 'A42'}, 'bui', 'sonshou', '損傷状況')
    s.area_table('repairs', {'側壁部': 'A48', 'アーチ部': 'A52', 'その他': 'A56'}, 'bui', 'naiyou', '補修状況')


# --- シェッド ---
def fill_shed(filler: SheetFiller) -> None:
    s = filler
    s.put('B1', 'kanri_no', size=9); s.put('D1', 'name', size=9); s.date('shed')
    # 写真番号: 見出し行（2・6・10行）の1つ下の結合セル（4・8・12行）が記入欄
    for row, keys in [(4, ['photo_zenkei_kiten', 'photo_zenkei_shuten', 'photo_zenkei_naikuu', 'photo_chouban_kamen',
                           'photo_yama_kabu', 'photo_tani_kabu', 'photo_romen']),
                      (8, ['photo_sokumen', 'photo_chouban_ue', 'photo_chouban_access', 'photo_yama_shishou',
                           'photo_tani_shishou', 'photo_anchor', 'photo_haisui']),
                      (12, ['photo_shoumei', 'photo_meiban', 'photo_rekiban', 'photo_tosou'])]:
        for col, key in zip('ABCDEFG', keys):
            s.put(f'{col}{row}', key, shrink=True, size=9, align=('center', 'center'))
    # 梁下高写真の欄（I1:J1）に梁下高とスタッフ（山側）の写真番号をまとめる
    harishita, staff = s.val('photo_harishita'), s.val('photo_staff')
    if harishita is not None or staff is not None:
        parts = []
        if harishita is not None:
            parts.append(str(harishita))
        if staff is not None:
            parts.append(f'スタッフ(山側) {staff}')
        s.text_cell('I1', '　／　'.join(parts), ['photo_harishita', 'photo_staff'], shrink=True, size=8)
    slots = [{'buzai': f'H{r}', 'sonshou': f'I{r}', 'photo': f'J{r}'} for r in range(4, 14)]
    s.slot_table('damages', slots, 'buzai', 'sonshou', size=7, align=('center', 'center'))
    for ref, key in [('K2', 'doc_syogen'), ('L2', 'doc_heimen'), ('M2', 'doc_danmen')]:
        s.check(ref, key)
    s.text_area('L4', 'shishou_joukyou', size=8); s.text_area('L10', 'biko', size=8)


FILLERS = {'bridge': fill_bridge, 'tunnel': fill_tunnel, 'shed': fill_shed}


def fill_record(ws, record: dict, name: str, overflow: list[dict]) -> SheetFiller:
    """複製済みのテンプレートシート ws に、record を書き込む。"""
    filler = SheetFiller(ws, record, name, overflow)
    FILLERS[record['formType']](filler)
    return filler


# ---------------------------------------------------------------------------
# ブック全体の組み立て
# ---------------------------------------------------------------------------
_SHEET_BAD = re.compile(r'[\[\]:*?/\\\x00-\x1f]')


def sanitize_sheet_name(name: str, taken: set[str] | None = None) -> str:
    """Excelのシート名に使える形にして、重複しない名前を返す（31文字以内・大文字小文字は区別しない）。"""
    taken_lower = {t.lower() for t in (taken or set())}
    base = _SHEET_BAD.sub('_', str(name or '')).strip().strip("'").strip()
    base = base or '無題'
    base = base[:31].rstrip().rstrip("'") or '無題'
    candidate, n = base, 1
    while candidate.lower() in taken_lower or candidate in RESERVED_SHEETS:
        n += 1
        suffix = f'({n})'
        candidate = base[: 31 - len(suffix)] + suffix
    return candidate


def _sort_key(record: dict):
    order = FORM_ORDER.index(record['formType']) if record.get('formType') in FORM_ORDER else len(FORM_ORDER)
    no = str(effective_value(record, 'kanri_no') or '').strip()
    num = (0, int(no), '') if no.isdigit() else (1, 0, no)
    return (order, num, str(effective_value(record, 'name') or record.get('displayName') or ''))


def facility_name(record: dict) -> str:
    return str(effective_value(record, 'name') or record.get('displayName') or '').strip()


def _sheet_base_name(record: dict, index: int) -> str:
    no = str(effective_value(record, 'kanri_no') or '').strip()
    name = facility_name(record)
    if no and name:
        return f'{no}_{name}'
    return no or name or f'{FORM_LABELS.get(record.get("formType"), "施設")}{index}'


def _load_templates(template_dir: Path) -> dict:
    templates = {}
    for form in FORM_ORDER:
        path = Path(template_dir) / f'{form}.xlsx'
        wb = openpyxl.load_workbook(path)
        templates[form] = wb[wb.sheetnames[0]]
    return templates


_HEADER_FILL = PatternFill('solid', fgColor='FFD9E1F2')


def _write_table(ws, header_row: int, headers: list[str], rows: list[list], widths: list[int]):
    for col, (head, width) in enumerate(zip(headers, widths), start=1):
        cell = ws.cell(header_row, col, head)
        cell.font = Font(bold=True)
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(horizontal='center', vertical='center')
        ws.column_dimensions[get_column_letter(col)].width = width
    for r, row in enumerate(rows, start=header_row + 1):
        for col, value in enumerate(row, start=1):
            cell = ws.cell(r, col, value)
            cell.alignment = Alignment(vertical='top', wrap_text=True)
    ws.freeze_panes = ws.cell(header_row + 1, 1)
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)


def build_survey_workbook(records: list[dict], title: str = '', template_dir: Path | None = None) -> bytes:
    """踏査記録（複数）から .xlsx を作って bytes で返す。

    1枚目「一覧」、2枚目「変更点」、続けて施設ごとの記録表（様式→業務管理No.順）、必要なら末尾に「追記」。
    様式が不明な記録は記録表を作らず、一覧にだけ載せる。
    """
    templates = _load_templates(template_dir or TEMPLATE_DIR)
    records = sorted(records or [], key=_sort_key)

    # 出力ブックは橋梁テンプレートを読み込んだものを土台にする（書式の表（スタイル）や既定の書式をそのまま使える。
    # 新規 Workbook() だと一部の塗りつぶしが環境によって落ちるため）。土台のシートは最後に消す。
    wb = openpyxl.load_workbook(Path(template_dir or TEMPLATE_DIR) / 'bridge.xlsx')
    base_sheet = wb.active
    base_sheet.title = '__base__'
    wb.views = wb.views[:1]
    wb.views[0].activeTab = 0
    summary = wb.create_sheet(SUMMARY_SHEET, 0)
    changes = wb.create_sheet(CHANGES_SHEET, 1)
    wb.properties.title = title or '踏査記録表'

    taken = {SUMMARY_SHEET, CHANGES_SHEET, EXTRA_SHEET}
    overflow: list[dict] = []
    summary_rows, change_rows = [], []

    for index, record in enumerate(records, start=1):
        form = record.get('formType')
        name = facility_name(record)
        no = str(effective_value(record, 'kanri_no') or '').strip()
        count = len(changed_keys(record))
        sheet_name = ''
        note = ''
        if form in FILLERS:
            sheet_name = sanitize_sheet_name(_sheet_base_name(record, index), taken)
            taken.add(sheet_name)
            ws = wb.create_sheet(sheet_name)
            copy_sheet(templates[form], ws)
            fill_record(ws, record, name or sheet_name, overflow)
            for change in list_changes(record):
                change_rows.append([name, change['label'], format_value(change['imported']),
                                    format_value(change['value'])])
        else:
            note = f'様式「{form}」は未対応のため記録表を出力していません'
        summary_rows.append([no or str(index), name, FORM_LABELS.get(form, f'不明（{form}）'), record.get('status', ''),
                             format_timestamp(record.get('updatedAt')), count, sheet_name, note])

    summary['A1'] = title or '踏査記録表 一覧'
    summary['A1'].font = Font(bold=True, size=14)
    _write_table(summary, 3, ['No.', '施設名', '様式', '状態', '最終更新', '取込値からの変更件数', 'シート', '備考'],
                 summary_rows, [8, 34, 12, 10, 18, 20, 30, 44])
    for row in range(4, 4 + len(summary_rows)):
        link = summary.cell(row, 7)
        if link.value:
            link.hyperlink = Hyperlink(ref=link.coordinate, location="'" + link.value.replace("'", "''") + "'!A1")
            link.font = Font(color='FF0563C1', underline='single')
    _write_table(changes, 1, ['施設名', '項目', '取込値', '踏査値'], change_rows, [34, 30, 36, 36])
    for row in changes.iter_rows(min_row=2, min_col=4, max_col=4):
        for cell in row:
            font = copy(cell.font)
            font.color = RED
            cell.font = font

    if overflow:
        extra = wb.create_sheet(EXTRA_SHEET)
        _write_table(extra, 1, ['施設名', '区分', '部位・部材', '内容', '写真番号', '備考'],
                     [[o['name'], o['kind'], o['part'], o['content'], o['photo'], o['biko']] for o in overflow],
                     [34, 18, 16, 60, 12, 30])

    wb.remove(base_sheet)
    wb.active = 0
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
