"""踏査記録表の空テンプレート（templates/surveys/*.xlsx）を、現場用Excelの原本から作り直す。

使い方:  python tools/build_survey_templates.py [原本フォルダ]
原本フォルダの既定値は ./踏査表。原本は変更しない。

- 各原本から様式のシート1枚だけを残し、他のシート・画像・外部参照を落とす。
- 書式・結合セル・列幅・行高・印刷設定は openpyxl がそのまま引き継ぐ。
- 橋梁の O2（=TODAY()）は消す。踏査日は記録から入れる。
- 入力欄として使いたい箇所の結合セル追加など、最小限の整形をする（CLEANUP 参照）。
"""
from __future__ import annotations

import sys
import warnings
from pathlib import Path

import openpyxl
from copy import copy
from openpyxl.styles import Alignment, Border

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / 'templates' / 'surveys'

# formType -> (原本ファイル名の先頭, 残すシート名)
SOURCES = {
    'bridge': ('260203_踏査記録表_橋梁', 'データなし'),
    'tunnel': ('200708_踏査記録表_トンネル', '記録表'),
    'shed': ('250704_踏査記録表_シェッド', 'Sheet1'),
}


def find_source(src_dir: Path, prefix: str) -> Path:
    for path in sorted(src_dir.glob('*.xlsx')):
        if path.name.startswith(prefix):
            return path
    raise FileNotFoundError(f'{src_dir} に {prefix}*.xlsx がありません')


def merge_keep_borders(ws, ref: str, *, wrap_top_left: bool = True) -> None:
    """範囲を結合する。結合前の外周の罫線は、結合後も残るよう左上セルへ集約する。
    openpyxl は結合範囲の外周罫線を左上セルの罫線から作り直すため、あらかじめ集約しておく必要がある。"""
    from openpyxl.utils import range_boundaries

    min_col, min_row, max_col, max_row = range_boundaries(ref)
    top_left = ws.cell(min_row, min_col)
    border = Border(
        top=copy(top_left.border.top),
        left=copy(top_left.border.left),
        right=copy(ws.cell(min_row, max_col).border.right),
        bottom=copy(ws.cell(max_row, min_col).border.bottom),
    )
    top_left.border = border
    ws.merge_cells(ref)
    if wrap_top_left:
        alignment = copy(top_left.alignment)
        top_left.alignment = Alignment(
            horizontal='left', vertical='top', wrap_text=True,
            shrink_to_fit=False, indent=alignment.indent,
        )


def cleanup_bridge(ws) -> None:
    ws['O2'].value = None  # =TODAY() は消す。踏査日は記録から入れる
    # 原本は K2 の文字色が薄いグレー（条件付き書式で入力時だけ黒になる）。条件付き書式は引き継がないので黒に固定する
    font = copy(ws['K2'].font)
    font.color = 'FF000000'
    ws['K2'].font = font
    ws['I34'].value = None  # 照明・標識の欄に紛れ込んだ「スタッフを当てた写真」のヒント文字
    # 点検方法「地上・梯子」の行にも規制の欄を作る（点検車の行と同じ体裁）
    for col in 'GHIJKL':
        ws[f'{col}16']._style = copy(ws[f'{col}17']._style)
    ws['G16'].value = ws['G17'].value
    ws.merge_cells('G16:L16')
    merge_keep_borders(ws, 'O16:P19')   # 支障物件の状況等
    merge_keep_borders(ws, 'N23:P27')   # 備考
    merge_keep_borders(ws, 'O30:P31', wrap_top_left=False)  # 流下方向記入


def cleanup_tunnel(ws) -> None:
    # 支障物件の欄に例として入っていた「ツタ」を、選択肢の一覧に戻す
    ws['D22'].value = '無し・ツタ・蜂の巣・樹木・占用物・その他'
    for ref in ('A23:H25', 'A26:H28',                       # 状況等 / 備考
                'A31:H34', 'A36:H40', 'A42:H45',            # 損傷状況 側壁部 / アーチ部 / その他
                'A48:H50', 'A52:H54', 'A56:H58'):           # 補修状況 側壁部 / アーチ部 / その他
        merge_keep_borders(ws, ref)


def cleanup_shed(ws) -> None:
    for ref in ('H9', 'H13'):
        ws[ref].value = None  # 損傷表の途中に残っていた空白文字


CLEANUP = {'bridge': cleanup_bridge, 'tunnel': cleanup_tunnel, 'shed': cleanup_shed}


def build_one(form_type: str, src_dir: Path, out_dir: Path) -> Path:
    prefix, sheet_name = SOURCES[form_type]
    src = find_source(src_dir, prefix)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')  # WMF画像は openpyxl が読めず捨てられる（許容）
        wb = openpyxl.load_workbook(src)
    for name in list(wb.sheetnames):
        if name != sheet_name:
            del wb[name]
    ws = wb[sheet_name]
    ws.title = form_type
    # 他シートを指していた定義名があれば消す
    for name in list(wb.defined_names.keys()):
        del wb.defined_names[name]
    CLEANUP[form_type](ws)
    # 外部リンクが残っていれば切る
    wb._external_links = []
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f'{form_type}.xlsx'
    wb.save(out)
    return out


def main(argv: list[str]) -> int:
    src_dir = Path(argv[1]) if len(argv) > 1 else ROOT / '踏査表'
    for form_type in SOURCES:
        out = build_one(form_type, src_dir, OUT_DIR)
        print('wrote', out)
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
