// 踏査記録表（橋梁・トンネル・シェッド）の様式定義と、取込値（xROAD属性・社内項目）の割り当て。
// 画面（survey_ui.js）とPC側のExcel出力（survey_excel.py）は、ここで決めた項目キーを共有する。
// ブラウザでは window.xrdsSurveyForms、Node（テスト）では module.exports として公開する。
(function (root) {
    const FORM_VERSION = 1;
    const STATUS_OPTIONS = ['未着手', '入力中', '完了'];
    const NASHI_ARI = ['無', '有'];
    const PHOTO_CHECK = ['撮影済', '無'];

    // 番号図（記録表（番号図））の部材略号。損傷表の「部材」入力候補に使う。
    const BRIDGE_MEMBERS = [
        '主桁 Mg', '横桁 Cr', '縦桁 St', '床版 Ds', '対傾構 Cf', '上横構 Lu', '下横構 Ll', 'PC定着部 Pa2',
        '柱部・壁部 Pw', '梁部 Pb', '胸壁 Ap', '竪壁 Ac', '翼壁 Aw', '支承本体 Bh', 'アンカーボルト Ba',
        '沓座モルタル Bm', '台座コンクリート Bc', '落橋防止システム Sf', '高欄 Ra', '防護柵 Gf', '地覆 Fg',
        '伸縮装置 Ej', '縁石 Cu', '舗装 Pm', '排水ます Dr', '排水管 Dp', '添架物 Ut', '袖擁壁 Ww',
        '頂版・底版 Ct/Cb', '側壁 Sw', '縦断方向連結部 Jo', '横断方向連結部 Lj', '目地部 Eg', '翼壁 Ww2',
    ];
    const DAMAGE_NUMBERS = ['①', '②', '③', '④', '⑤', '⑥', '⑦', '⑧', '⑨', '⑩', '⑪', '⑫', '⑬', '⑭', '⑮', '⑯', '⑰', '⑱', '⑲', '⑳'];
    const KISEI_OPTIONS = ['片交', '車線規制', '通行止', '歩道規制', 'その他'];

    // ---- 取込値の取り出し ----
    function text(value) {
        if (value === null || value === undefined) return '';
        return String(value).trim();
    }
    function positiveNumber(value) {
        const number = Number(value);
        return Number.isFinite(number) && number > 0 ? number : '';
    }
    function facilityName(props) {
        return text(props.syogen_shisetsu_meisyou || props.DPF_title);
    }
    function furigana(props) {
        // xROADのトンネルは「(ｲｲﾓﾘﾔﾏﾄﾝﾈﾙ)」のように括弧付きのことがあるため外す
        return text(props.syogen_shisetsu_furigana).replace(/^[（(]\s*/, '').replace(/\s*[)）]$/, '');
    }
    function kanriNo(props, ctx) {
        return Number.isInteger(ctx?.index) ? String(ctx.index + 1) : '';
    }
    // 使用機材（工程表から取り込んだ社内項目）→ 踏査表の点検方法
    function equipmentMethod(props) {
        const equipment = text(props.XRDS_equipment);
        if (!equipment) return '';
        if (equipment.includes('高所作業車')) return '高所作業車';
        if (equipment.includes('点検車')) return '点検車';
        return 'その他';
    }
    function equipmentOther(props) {
        return equipmentMethod(props) === 'その他' ? text(props.XRDS_equipment) : '';
    }

    // ---- 様式定義 ----
    // field: { key, label, type, options?, unit?, width?, import?, showIf?, columns?, rows?, help? }
    //   type: text | number | textarea | date | choice | multi | check | table | latlng
    //   import(props, ctx): 取込値。空文字なら取込なし。
    //   showIf: { key, equals } / { key, includes } / { key, truthy: true }
    const photoField = (key, label) => ({ key, label, type: 'text', width: 'half', inputmode: 'numeric', placeholder: '写真番号' });
    const photoCheck = (key, label) => ({ key, label, type: 'choice', options: PHOTO_CHECK, width: 'half' });
    const methodBlock = (prefix, label, extra = []) => [
        { key: `${prefix}`, label, type: 'check' },
        ...extra,
        { key: `${prefix}_kisei`, label: `${label}の規制`, type: 'multi', options: KISEI_OPTIONS, showIf: { key: prefix, truthy: true } },
        { key: `${prefix}_kisei_other`, label: '規制（その他）', type: 'text', showIf: { key: `${prefix}_kisei`, includes: 'その他' } },
    ];

    const BRIDGE = {
        type: 'bridge',
        label: '橋梁',
        title: '橋梁踏査記録表',
        sections: [
            {
                id: 'basic', title: '基本情報', fields: [
                    { key: 'kanri_no', label: '業務管理No.', type: 'text', width: 'third', import: kanriNo },
                    { key: 'survey_date', label: '現地踏査日', type: 'date', width: 'two-thirds', defaultToday: true },
                    { key: 'furigana', label: 'ふりがな', type: 'text', import: furigana },
                    { key: 'name', label: '橋梁名', type: 'text', import: facilityName },
                    { key: 'roka', label: '路下条件', type: 'multi', options: ['河川', '一般道', '歩道', '駐車場', '鉄道', 'その他'] },
                    { key: 'roka_other', label: '路下条件（その他）', type: 'text', placeholder: '例: 公園、水路', showIf: { key: 'roka', includes: 'その他' } },
                    { key: 'roka_detail', label: '交差物の名称など', type: 'text', placeholder: '例: 九頭竜川、一般県道〇〇線' },
                ],
            },
            {
                id: 'spec', title: '諸元', fields: [
                    { key: 'kyouchou', label: '橋長', unit: 'm', type: 'number', width: 'half', import: props => positiveNumber(props.syogen_kyouchou) },
                    { key: 'shikanchou', label: '支間長', unit: 'm', type: 'text', width: 'half', placeholder: '例: 43.00*7' },
                    { key: 'zenfukuin', label: '全幅員', unit: 'm', type: 'number', width: 'half', import: props => positiveNumber(props.syogen_fukuin) },
                    { key: 'keikan', label: '径間数', type: 'number', width: 'half', inputmode: 'numeric' },
                    { key: 'yukou_hodou_l', label: '歩道(縁石含)', unit: 'm', type: 'number', width: 'third', group: '有効幅員構成（起点→終点の左から）' },
                    { key: 'yukou_rokata_l', label: '路肩', unit: 'm', type: 'number', width: 'third' },
                    { key: 'yukou_shadou_l', label: '車道', unit: 'm', type: 'number', width: 'third' },
                    { key: 'yukou_chuoutai', label: '中央帯', unit: 'm', type: 'number', width: 'third' },
                    { key: 'yukou_shadou_r', label: '車道', unit: 'm', type: 'number', width: 'third' },
                    { key: 'yukou_rokata_r', label: '路肩', unit: 'm', type: 'number', width: 'third' },
                    { key: 'yukou_hodou_r', label: '歩道(縁石含)', unit: 'm', type: 'number', width: 'third' },
                    { key: 'yukou_fukuin', label: '有効幅員', unit: 'm', type: 'number', width: 'third' },
                    { key: 'shachou', label: '斜長(伸縮長)', unit: 'm', type: 'number', width: 'half' },
                    { key: 'bougosaku', label: '防護柵高さ', unit: 'm', type: 'number', width: 'half' },
                    { key: 'ketashita', label: '桁下高', unit: 'm', type: 'number', width: 'half' },
                    { key: 'shugeta', label: '床版下面からの主桁高', unit: 'm', type: 'number', width: 'half' },
                    { key: 'suishin', label: '水深', unit: 'm', type: 'number', width: 'half' },
                    { key: 'kakufuku', label: '拡幅', type: 'choice', options: NASHI_ARI, width: 'half' },
                    { key: 'taikou', label: '耐候性鋼材', type: 'choice', options: ['使用', '不使用'] },
                ],
            },
            {
                id: 'fuzoku', title: '照明・標識', fields: [
                    { key: 'shoumei', label: '照明', type: 'choice', options: NASHI_ARI },
                    { key: 'shoumei_kisuu', label: '照明 基数', unit: '基', type: 'number', width: 'half', inputmode: 'numeric', showIf: { key: 'shoumei', equals: '有' } },
                    { key: 'shoumei_takasa', label: '路面からの高さ', unit: 'm', type: 'number', width: 'half', showIf: { key: 'shoumei', equals: '有' } },
                    { key: 'shoumei_shudan', label: '照明の点検手段', type: 'multi', options: ['地上・梯子', '点検車', '高所作業車'], showIf: { key: 'shoumei', equals: '有' } },
                    { key: 'hyoushiki', label: '標識', type: 'choice', options: NASHI_ARI },
                    { key: 'hyoushiki_kisuu', label: '標識 基数', unit: '基', type: 'number', width: 'half', inputmode: 'numeric', showIf: { key: 'hyoushiki', equals: '有' } },
                    { key: 'hyoushiki_takasa', label: '路面からの高さ', unit: 'm', type: 'number', width: 'half', showIf: { key: 'hyoushiki', equals: '有' } },
                    { key: 'hyoushiki_shudan', label: '標識の点検手段', type: 'multi', options: ['地上・梯子', '点検車', '高所作業車'], showIf: { key: 'hyoushiki', equals: '有' } },
                ],
            },
            {
                id: 'structure', title: '構造形式・添架物', fields: [
                    { key: 'jobu', label: '上部構造（福井県様式）', type: 'text' },
                    { key: 'jobu_henkou', label: '上部構造の変更', type: 'choice', options: NASHI_ARI, width: 'half' },
                    { key: 'jobu_kuni', label: '上部構造（国様式）本橋の構造形式', type: 'text' },
                    { key: 'kyoudai', label: '下部工 橋台型式（福井県様式）', type: 'text' },
                    { key: 'kyoudai_henkou', label: '橋台型式の変更', type: 'choice', options: NASHI_ARI, width: 'half' },
                    { key: 'kyoukyaku', label: '下部工 橋脚型式（福井県様式）', type: 'text' },
                    { key: 'kyoukyaku_henkou', label: '橋脚型式の変更', type: 'choice', options: NASHI_ARI, width: 'half' },
                    { key: 'tokutei', label: '特定橋梁', type: 'choice', options: ['該当なし', '特定の溝橋', '特定の溝橋等'] },
                    { key: 'tenkabutsu', label: '添架物', type: 'multi', options: ['無し', '水道', 'NTT', '北陸電力', '農水', '消雪', '不明管'] },
                    { key: 'tenkabutsu_detail', label: '添架物の詳細', type: 'text', placeholder: '例: NTT管 G8、G9桁間' },
                ],
            },
            {
                id: 'method', title: '点検方法・規制', fields: [
                    ...methodBlock('houhou_jijou', '地上・梯子'),
                    ...methodBlock('houhou_tenkensha', '点検車'),
                    ...methodBlock('houhou_kousho', '高所作業車'),
                    ...methodBlock('houhou_sonota', 'その他', [
                        { key: 'houhou_sonota_text', label: '点検方法（その他）', type: 'text', showIf: { key: 'houhou_sonota', truthy: true } },
                    ]),
                ],
            },
            {
                id: 'obstacle', title: '支障物件', fields: [
                    { key: 'shishou', label: '支障物件', type: 'multi', options: ['無し', '蜂の巣', '樹木', '占用車両', '占用物'] },
                    { key: 'shishou_joukyou', label: '状況等', type: 'textarea' },
                    { key: 'masu_dosha', label: 'マスの土砂撤去', type: 'choice', options: ['不', '要'] },
                ],
            },
            {
                id: 'damage', title: '損傷状況', fields: [
                    {
                        key: 'damages', label: '損傷', type: 'table', addLabel: '損傷を追加', columns: [
                            { key: 'buzai', label: '部材', type: 'text', datalist: BRIDGE_MEMBERS },
                            { key: 'sonshou', label: '損傷', type: 'text', datalist: DAMAGE_NUMBERS, placeholder: '例: ⑥⑧' },
                            { key: 'photo', label: '写真番号', type: 'text', inputmode: 'numeric' },
                            { key: 'biko', label: '備考', type: 'text' },
                        ],
                    },
                    { key: 'rekka', label: '劣化要因', type: 'multi', options: ['ASR', '塩害', '凍害'] },
                ],
            },
            {
                id: 'photo', title: '写真番号', fields: [
                    photoField('photo_kyoumen', '橋面（起点→終点）'),
                    photoField('photo_sokumen_l', '側面（起点：左側）'),
                    photoField('photo_sokumen_r', '側面（起点：右側）'),
                    photoField('photo_kamen', '下面'),
                    photoField('photo_a1', 'A1橋台'),
                    photoField('photo_a2', 'A2橋台'),
                    photoField('photo_p1', 'P1'),
                    photoField('photo_p2', 'P2'),
                    photoField('photo_p3', 'P3'),
                    photoField('photo_p4', 'P4'),
                    photoField('photo_p5', 'P5'),
                    photoField('photo_kyoumeiban', '橋銘板'),
                    photoField('photo_kasenmeiban', '河川銘板'),
                    photoField('photo_kyourekiban', '橋歴板'),
                    photoField('photo_tosou', '塗装記録表'),
                    photoField('photo_ketashita', '桁下高（スタッフを当てた写真）'),
                    photoField('photo_shoumei', '照明・標識'),
                    photoField('photo_shishou', '支障物件'),
                    photoField('photo_sonota_label', 'その他（名称）'),
                    photoField('photo_sonota', 'その他（写真番号）'),
                ],
            },
            {
                id: 'photocheck', title: '写真撮影チェック', fields: [
                    photoCheck('chk_pc', 'PC定着部・連結部'),
                    photoCheck('chk_shishou', '支承本体(沓座)'),
                    photoCheck('chk_rakkyou', '落橋防止システム'),
                    photoCheck('chk_bougosaku', '防護柵、地覆'),
                    photoCheck('chk_shinshuku', '伸縮装置'),
                    photoCheck('chk_hosou', '舗装'),
                    { key: 'hosou_shubetsu', label: '舗装の種別', type: 'choice', options: ['As', 'Co'], width: 'half' },
                    photoCheck('chk_haisuimasu', '排水ます'),
                    photoCheck('chk_haisuikan', '排水管'),
                    photoCheck('chk_tenkabutsu', '添架物'),
                    photoCheck('chk_sodeyouheki', '袖擁壁'),
                ],
            },
            {
                id: 'change', title: '番号図・緯度経度', fields: [
                    { key: 'ryuka_houkou', label: '流下方向を記入した', type: 'check' },
                    { key: 'bangouzu_henkou', label: '番号図変更', type: 'choice', options: NASHI_ARI },
                    { key: 'bangouzu_kinyu', label: '番号図の記入先', type: 'multi', options: ['前回調書に記入', '図に記入', '裏面に記入', '別紙に記入'], showIf: { key: 'bangouzu_henkou', equals: '有' } },
                    { key: 'ido_henkou', label: '緯度経度変更', type: 'choice', options: NASHI_ARI },
                    { key: 'ido_new', label: '新しい緯度経度', type: 'latlng', showIf: { key: 'ido_henkou', equals: '有' } },
                    { key: 'ido_kinyu', label: '前回調書に記入した', type: 'check', showIf: { key: 'ido_henkou', equals: '有' } },
                ],
            },
            {
                id: 'note', title: '備考', fields: [
                    { key: 'biko', label: '備考', type: 'textarea' },
                ],
            },
        ],
    };

    const TUNNEL = {
        type: 'tunnel',
        label: 'トンネル',
        title: 'トンネル踏査記録表',
        sections: [
            {
                id: 'basic', title: '基本情報', fields: [
                    { key: 'kanri_no', label: '業務管理No.', type: 'text', width: 'third', import: kanriNo },
                    { key: 'survey_date', label: '現地踏査日', type: 'date', width: 'two-thirds', defaultToday: true },
                    { key: 'furigana', label: 'ふりがな', type: 'text', import: furigana },
                    { key: 'name', label: 'トンネル名', type: 'text', import: facilityName },
                    { key: 'enchou', label: 'トンネル延長', unit: 'm', type: 'number', width: 'half', import: props => positiveNumber(props.syogen_enchou) },
                    { key: 'span', label: 'スパン数', unit: 'スパン', type: 'number', width: 'half', inputmode: 'numeric' },
                ],
            },
            {
                id: 'width', title: '幅員・高さ', fields: [
                    { key: 'douro_haba', label: '道路幅', unit: 'm', type: 'number', width: 'half', import: props => positiveNumber(props.syogen_fukuin) },
                    { key: 'shadou_haba1', label: '車道幅', unit: 'm', type: 'number', width: 'half' },
                    { key: 'shadou_haba2', label: '車道幅', unit: 'm', type: 'number', width: 'half' },
                    { key: 'hodou_haba', label: '歩道幅等', unit: 'm', type: 'number', width: 'half' },
                    { key: 'shousai_hodou_l', label: '歩道(縁石含)', unit: 'm', type: 'number', width: 'third', group: '幅員詳細（起点→終点の左から）' },
                    { key: 'shousai_rokata_l', label: '路肩', unit: 'm', type: 'number', width: 'third' },
                    { key: 'shousai_shadou_l', label: '車道', unit: 'm', type: 'number', width: 'third' },
                    { key: 'shousai_chuoutai', label: '中央帯', unit: 'm', type: 'number', width: 'third' },
                    { key: 'shousai_shadou_r', label: '車道', unit: 'm', type: 'number', width: 'third' },
                    { key: 'shousai_rokata_r', label: '路肩', unit: 'm', type: 'number', width: 'third' },
                    { key: 'shousai_hodou_r', label: '歩道(縁石含)', unit: 'm', type: 'number', width: 'third' },
                    { key: 'kenchiku_genkai', label: '建築限界高', unit: 'm', type: 'number', width: 'third', help: '普通自動車等を想定し 4.5m が標準' },
                    { key: 'chuou_daka', label: '中央高', unit: 'm', type: 'number', width: 'third' },
                    { key: 'yukou_daka', label: '有効高', unit: 'm', type: 'number', width: 'third', help: '路肩端から覆工(垂直)までの高さ。4.1m以上が標準' },
                    { key: 'hosou', label: '舗装種別', type: 'choice', options: ['AS', 'CO', 'その他'] },
                    { key: 'hosou_other', label: '舗装種別（その他）', type: 'text', showIf: { key: 'hosou', equals: 'その他' } },
                ],
            },
            {
                id: 'portal', title: '坑門・工法', fields: [
                    { key: 'koumon_kiten', label: '坑門形式（起点側）', type: 'choice', options: ['面壁型', '突出型'], help: '面壁型: 山止め機能を持つ／突出型: 山止め機能を持たない' },
                    { key: 'koumon_kiten_enchou', label: '坑門延長（起点側）', unit: 'm', type: 'number', width: 'half' },
                    { key: 'koumon_shuten', label: '坑門形式（終点側）', type: 'choice', options: ['面壁型', '突出型'] },
                    { key: 'koumon_shuten_enchou', label: '坑門延長（終点側）', unit: 'm', type: 'number', width: 'half' },
                    { key: 'kouhou', label: 'トンネル工法', type: 'choice', options: ['NATM工法', '矢板工法', '手堀り工法', 'その他'] },
                    { key: 'kouhou_other', label: '工法（その他）', type: 'text', showIf: { key: 'kouhou', equals: 'その他' } },
                ],
            },
            {
                id: 'photo', title: '現状写真（写真番号）', fields: [
                    photoField('photo_koumon_kiten', '坑門（起点側）'),
                    photoField('photo_koumon_shuten', '坑門（終点側）'),
                    photoField('photo_zenkei_kiten', '全景（起点側）'),
                    photoField('photo_zenkei_naibu', '全景（内部）'),
                    photoField('photo_romen', '路面'),
                    photoField('photo_meiban', '名板'),
                    photoField('photo_rekiban', 'トンネル歴版'),
                ],
            },
            {
                id: 'method', title: '点検方法・規制', fields: [
                    // トンネル様式の点検方法は「高所作業車」と「その他」だけ。高所作業車以外の使用機材は「その他」へ機材名ごと取り込む。
                    { key: 'houhou_kousho', label: '高所作業車', type: 'check', import: props => equipmentMethod(props) === '高所作業車' ? true : '' },
                    { key: 'houhou_kousho_kizai', label: '使用機材', type: 'choice', options: ['ローラージャッキ', 'YX60M', 'その他'], showIf: { key: 'houhou_kousho', truthy: true } },
                    { key: 'houhou_kousho_kizai_other', label: '使用機材（その他）', type: 'text', showIf: { key: 'houhou_kousho_kizai', equals: 'その他' } },
                    { key: 'houhou_kousho_kisei', label: '規制', type: 'multi', options: ['片交', '歩道規制', '通行止', 'その他'], showIf: { key: 'houhou_kousho', truthy: true } },
                    { key: 'houhou_kousho_kisei_other', label: '規制（その他）', type: 'text', showIf: { key: 'houhou_kousho_kisei', includes: 'その他' } },
                    { key: 'houhou_sonota', label: 'その他', type: 'check', import: props => ['点検車', 'その他'].includes(equipmentMethod(props)) ? true : '' },
                    { key: 'houhou_sonota_text', label: '点検方法（その他）', type: 'text', showIf: { key: 'houhou_sonota', truthy: true }, import: props => ['点検車', 'その他'].includes(equipmentMethod(props)) ? text(props.XRDS_equipment) : '' },
                ],
            },
            {
                id: 'obstacle', title: '支障物件', fields: [
                    { key: 'shishou', label: '支障物件', type: 'multi', options: ['無し', 'ツタ', '蜂の巣', '樹木', '占用物', 'その他'] },
                    { key: 'shishou_joukyou', label: '状況等', type: 'textarea' },
                    { key: 'biko', label: '備考', type: 'textarea' },
                ],
            },
            {
                id: 'damage', title: '損傷状況', fields: [
                    {
                        key: 'damages', label: '損傷', type: 'table', addLabel: '損傷を追加', columns: [
                            { key: 'bui', label: '部位', type: 'text', datalist: ['側壁部', 'アーチ部', 'その他'] },
                            { key: 'sonshou', label: '損傷', type: 'text' },
                            { key: 'photo', label: '写真番号', type: 'text', inputmode: 'numeric' },
                            { key: 'biko', label: '備考', type: 'text' },
                        ],
                    },
                ],
            },
            {
                id: 'repair', title: '補修状況', fields: [
                    {
                        key: 'repairs', label: '補修', type: 'table', addLabel: '補修を追加', columns: [
                            { key: 'bui', label: '部位', type: 'text', datalist: ['側壁部', 'アーチ部', 'その他'] },
                            { key: 'naiyou', label: '補修内容', type: 'text' },
                            { key: 'photo', label: '写真番号', type: 'text', inputmode: 'numeric' },
                            { key: 'biko', label: '備考', type: 'text' },
                        ],
                    },
                ],
            },
        ],
    };

    const SHED = {
        type: 'shed',
        label: 'シェッド',
        title: 'シェッド踏査記録表',
        sections: [
            {
                id: 'basic', title: '基本情報', fields: [
                    { key: 'kanri_no', label: 'No.', type: 'text', width: 'third', import: kanriNo },
                    { key: 'survey_date', label: '現地踏査日', type: 'date', width: 'two-thirds', defaultToday: true },
                    { key: 'name', label: '施設名', type: 'text', import: facilityName },
                ],
            },
            {
                id: 'photo', title: '写真番号', fields: [
                    photoField('photo_zenkei_kiten', '全景（起点から）'),
                    photoField('photo_zenkei_shuten', '全景（終点から）'),
                    photoField('photo_zenkei_naikuu', '全景（内空）'),
                    photoField('photo_chouban_kamen', '頂版下面'),
                    photoField('photo_yama_kabu', '山側下部構造'),
                    photoField('photo_tani_kabu', '谷側下部構造'),
                    photoField('photo_romen', '路面全体'),
                    photoField('photo_sokumen', '側面'),
                    photoField('photo_chouban_ue', '頂版上'),
                    photoField('photo_chouban_access', '頂版へのアクセス'),
                    photoField('photo_yama_shishou', '山側支承部'),
                    photoField('photo_tani_shishou', '谷側支承部'),
                    photoField('photo_anchor', '水平アンカー等'),
                    photoField('photo_haisui', '排水工'),
                    photoField('photo_shoumei', '照明施設'),
                    photoField('photo_meiban', '施設名板'),
                    photoField('photo_rekiban', '施設歴板'),
                    photoField('photo_tosou', '塗装記録表'),
                    photoField('photo_harishita', '梁下高'),
                    photoField('photo_staff', 'スタッフを立てた写真（山側）'),
                ],
            },
            {
                id: 'damage', title: '損傷状況', fields: [
                    {
                        key: 'damages', label: '損傷', type: 'table', addLabel: '損傷を追加', columns: [
                            { key: 'buzai', label: '部材', type: 'text' },
                            { key: 'sonshou', label: '損傷', type: 'text', datalist: DAMAGE_NUMBERS },
                            { key: 'photo', label: '写真番号', type: 'text', inputmode: 'numeric' },
                        ],
                    },
                ],
            },
            {
                id: 'docs', title: '資料チェック', fields: [
                    { key: 'doc_syogen', label: '諸元 様式A-1', type: 'check' },
                    { key: 'doc_heimen', label: '平面図・番号図', type: 'check' },
                    { key: 'doc_danmen', label: '断面図', type: 'check' },
                ],
            },
            {
                id: 'obstacle', title: '支障物件・備考', fields: [
                    { key: 'shishou_joukyou', label: '支障物件', type: 'textarea' },
                    { key: 'biko', label: '備考', type: 'textarea' },
                ],
            },
        ],
    };

    // 橋梁の点検方法は使用機材から取込（点検車／高所作業車／その他）
    BRIDGE.sections.find(section => section.id === 'method').fields.forEach(field => {
        if (field.key === 'houhou_tenkensha') field.import = props => equipmentMethod(props) === '点検車' ? true : '';
        if (field.key === 'houhou_kousho') field.import = props => equipmentMethod(props) === '高所作業車' ? true : '';
        if (field.key === 'houhou_sonota') field.import = props => equipmentMethod(props) === 'その他' ? true : '';
        if (field.key === 'houhou_sonota_text') field.import = equipmentOther;
    });

    const FORMS = { bridge: BRIDGE, tunnel: TUNNEL, shed: SHED };
    const KUBUN_TO_FORM = { 1: 'bridge', 2: 'tunnel', 3: 'shed' };

    function getForm(type) {
        return FORMS[type] || null;
    }
    function listForms() {
        return Object.values(FORMS).map(form => ({ type: form.type, label: form.label, title: form.title }));
    }
    function allFields(form) {
        return (form?.sections || []).flatMap(section => section.fields);
    }

    // xROADの施設区分（bridges=1 / tunnels=2 / sheds=3）から様式を決める。区分が無ければ諸元のキーで推定。
    function resolveFormType(props) {
        const p = props || {};
        const kubun = Number(p.shisetsu_kubun);
        if (KUBUN_TO_FORM[kubun]) return KUBUN_TO_FORM[kubun];
        if (p.syogen_kyouchou !== undefined || p.syogen_kasetsu_nendo !== undefined) return 'bridge';
        if (p.syogen_kensetsu_nendo !== undefined) return 'tunnel';
        if (p.syogen_kansei_nendo !== undefined) return 'shed';
        return null;
    }

    function isEmpty(value) {
        if (value === null || value === undefined) return true;
        if (typeof value === 'string') return !value.trim();
        if (Array.isArray(value)) return value.length === 0;
        if (typeof value === 'object') return Object.keys(value).length === 0;
        return false;
    }

    // 取込値（原本）を計算する。空の値は入れない。
    function computeImported(form, props, ctx) {
        const imported = {};
        allFields(form).forEach(field => {
            if (typeof field.import !== 'function') return;
            let value;
            try { value = field.import(props || {}, ctx || {}); } catch (error) { value = ''; }
            if (!isEmpty(value)) imported[field.key] = value;
        });
        return imported;
    }

    function todayString(now = new Date()) {
        const pad = number => String(number).padStart(2, '0');
        return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
    }

    // 施設ごとの踏査記録を新しく作る。values は踏査で入力・変更した値だけを持つ。
    function createRecord({ projectKey, facilityRef, formType, props, ctx, displayName, now }) {
        const form = getForm(formType);
        if (!form) throw new Error('踏査表の様式を特定できません。');
        const values = {};
        allFields(form).forEach(field => {
            if (field.defaultToday) values[field.key] = todayString(now);
        });
        const timestamp = (now || new Date()).toISOString();
        return {
            projectKey,
            facilityRef,
            formType,
            formVersion: FORM_VERSION,
            displayName: displayName || '',
            imported: computeImported(form, props, ctx),
            values,
            status: '未着手',
            createdAt: timestamp,
            updatedAt: timestamp,
            syncedAt: null,
            serverRevision: null,
            dirty: false,
        };
    }

    // 取込元（業務データ）が更新されたとき、取込値だけを入れ替える。踏査で入力した値は残す。
    function refreshImported(record, props, ctx) {
        const form = getForm(record?.formType);
        if (!form) return record;
        return { ...record, imported: computeImported(form, props, ctx) };
    }

    function sameValue(a, b) {
        if (Array.isArray(a) || Array.isArray(b) || (a && typeof a === 'object') || (b && typeof b === 'object')) {
            return JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
        }
        if (isEmpty(a) && isEmpty(b)) return true;
        if (typeof a === 'number' || typeof b === 'number') return Number(a) === Number(b) && !isEmpty(a) && !isEmpty(b);
        return String(a ?? '') === String(b ?? '');
    }

    function hasOwn(object, key) {
        return Object.prototype.hasOwnProperty.call(object || {}, key);
    }

    // 画面に出す実際の値: 踏査で入力した値があればそれ、なければ取込値。
    function effectiveValue(record, key) {
        if (hasOwn(record?.values, key)) return record.values[key];
        return record?.imported?.[key];
    }

    // 値の出どころ: 'survey'（踏査で変更）/ 'import'（取込値のまま）/ 'input'（取込なしで入力）/ 'empty'
    function valueSource(record, key) {
        const hasImport = hasOwn(record?.imported, key);
        if (hasOwn(record?.values, key)) {
            if (hasImport) return sameValue(record.values[key], record.imported[key]) ? 'import' : 'survey';
            return isEmpty(record.values[key]) ? 'empty' : 'input';
        }
        return hasImport ? 'import' : 'empty';
    }

    // 値を更新した新しい記録を返す。取込値と同じ値に戻したら values から外す（取込値のまま扱う）。
    function setValue(record, key, value) {
        const values = { ...(record.values || {}) };
        const hasImport = hasOwn(record.imported, key);
        if (hasImport && sameValue(value, record.imported[key])) delete values[key];
        else if (!hasImport && isEmpty(value)) delete values[key];
        else values[key] = value;
        const status = record.status === '未着手' ? '入力中' : record.status;
        return { ...record, values, status, updatedAt: new Date().toISOString(), dirty: true };
    }

    function resetToImported(record, key) {
        const values = { ...(record.values || {}) };
        delete values[key];
        return { ...record, values, updatedAt: new Date().toISOString(), dirty: true };
    }

    function isFieldVisible(record, field) {
        const rule = field.showIf;
        if (!rule) return true;
        const value = effectiveValue(record, rule.key);
        if (rule.truthy) return Boolean(value) && !isEmpty(value);
        if (rule.equals !== undefined) return value === rule.equals;
        if (rule.includes !== undefined) return Array.isArray(value) && value.includes(rule.includes);
        return true;
    }

    // 変更された取込値の一覧（PC確認・Excel出力用）。
    function listChanges(record) {
        const form = getForm(record?.formType);
        if (!form) return [];
        return allFields(form)
            .filter(field => valueSource(record, field.key) === 'survey')
            .map(field => ({ key: field.key, label: field.label, imported: record.imported[field.key], value: record.values[field.key] }));
    }

    // 入力済み項目数（進み具合の表示用）。表は1行でもあれば入力済みとみなす。
    function countFilled(record) {
        const form = getForm(record?.formType);
        if (!form) return { filled: 0, total: 0 };
        const fields = allFields(form).filter(field => isFieldVisible(record, field));
        const filled = fields.filter(field => !isEmpty(effectiveValue(record, field.key))).length;
        return { filled, total: fields.length };
    }

    const api = {
        FORM_VERSION, STATUS_OPTIONS, getForm, listForms, allFields, resolveFormType, computeImported,
        createRecord, refreshImported, effectiveValue, valueSource, setValue, resetToImported, isFieldVisible,
        listChanges, countFilled, isEmpty, todayString, sameValue,
    };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    if (root) root.xrdsSurveyForms = api;
})(typeof window !== 'undefined' ? window : null);
