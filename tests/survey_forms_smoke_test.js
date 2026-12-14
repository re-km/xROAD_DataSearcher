// 踏査記録表の様式定義と取込値・踏査値の扱いを確認する。
const assert = require('assert');
const path = require('path');
const forms = require(path.join(__dirname, '..', 'static', 'survey_forms.js'));

// xROAD APIで実際に返る形（flatten済み）に合わせたサンプル
const bridgeProps = {
    shisetsu_id: '36.07278,136.02639', shisetsu_kubun: 1,
    syogen_kasetsu_nendo: '2003', syogen_kyouchou: 17.9, syogen_fukuin: 18.8,
    syogen_shisetsu_meisyou: '大丹生橋', syogen_shisetsu_furigana: 'おにゅうばし',
    tenken_nendo: 2025, tenken_kiroku_hantei_kubun: '2',
    XRDS_equipment: '中型橋梁点検車',
};
const tunnelProps = {
    shisetsu_kubun: 2, syogen_kensetsu_nendo: '2003', syogen_enchou: 318.0, syogen_fukuin: 0.0,
    syogen_shisetsu_meisyou: '飯盛山トンネル', syogen_shisetsu_furigana: '(ｲｲﾓﾘﾔﾏﾄﾝﾈﾙ)',
};
const shedProps = { shisetsu_kubun: 3, syogen_kansei_nendo: '1991', syogen_enchou: 135.0, syogen_shisetsu_meisyou: '東市布洞門' };

// 様式の判定
assert.strictEqual(forms.resolveFormType(bridgeProps), 'bridge');
assert.strictEqual(forms.resolveFormType(tunnelProps), 'tunnel');
assert.strictEqual(forms.resolveFormType(shedProps), 'shed');
assert.strictEqual(forms.resolveFormType({ syogen_kyouchou: 5 }), 'bridge');
assert.strictEqual(forms.resolveFormType({ DPF_title: '空の地点' }), null);

// 項目キーは様式内で重複しない
for (const item of forms.listForms()) {
    const keys = forms.allFields(forms.getForm(item.type)).map(field => field.key);
    assert.strictEqual(new Set(keys).size, keys.length, `${item.type} に重複キーがあります`);
    forms.allFields(forms.getForm(item.type)).filter(field => field.showIf).forEach(field => {
        assert.ok(keys.includes(field.showIf.key), `${item.type}.${field.key} の表示条件 ${field.showIf.key} が存在しません`);
    });
}

// 橋梁の取込値
const now = new Date('2026-12-14T09:00:00+09:00');
const bridge = forms.createRecord({ projectKey: '2026年度::テスト業務', facilityRef: 'id:36.07278,136.02639', formType: 'bridge', props: bridgeProps, ctx: { index: 4 }, now });
assert.deepStrictEqual(bridge.imported, {
    kanri_no: '5', furigana: 'おにゅうばし', name: '大丹生橋', kyouchou: 17.9, zenfukuin: 18.8,
    houhou_tenkensha: true,
});
assert.strictEqual(bridge.values.survey_date, '2026-12-14');
assert.strictEqual(bridge.status, '未着手');
assert.strictEqual(bridge.dirty, false);
assert.strictEqual(forms.valueSource(bridge, 'kyouchou'), 'import');
assert.strictEqual(forms.valueSource(bridge, 'shikanchou'), 'empty');

// 取込値を現場で変更 → 変更あり。取込値と同じ値に戻すと取込値扱いに戻る
let edited = forms.setValue(bridge, 'kyouchou', 18.1);
assert.strictEqual(forms.valueSource(edited, 'kyouchou'), 'survey');
assert.strictEqual(forms.effectiveValue(edited, 'kyouchou'), 18.1);
assert.strictEqual(edited.status, '入力中');
assert.strictEqual(edited.dirty, true);
assert.deepStrictEqual(forms.listChanges(edited).map(change => [change.key, change.imported, change.value]), [['kyouchou', 17.9, 18.1]]);
edited = forms.setValue(edited, 'kyouchou', '17.9');
assert.strictEqual(forms.valueSource(edited, 'kyouchou'), 'import');
assert.ok(!Object.prototype.hasOwnProperty.call(edited.values, 'kyouchou'));
// 取込値を空にするのは「変更」として残す（現場で該当なしと判断した場合）
edited = forms.setValue(edited, 'houhou_tenkensha', '');
assert.strictEqual(forms.valueSource(edited, 'houhou_tenkensha'), 'survey');
edited = forms.resetToImported(edited, 'houhou_tenkensha');
assert.strictEqual(forms.effectiveValue(edited, 'houhou_tenkensha'), true);
// 取込の無い項目への入力と、空に戻したときの削除
edited = forms.setValue(edited, 'shikanchou', '15.70～18.15');
assert.strictEqual(forms.valueSource(edited, 'shikanchou'), 'input');
edited = forms.setValue(edited, 'shikanchou', '');
assert.ok(!Object.prototype.hasOwnProperty.call(edited.values, 'shikanchou'));

// 表示条件
const methodKisei = forms.allFields(forms.getForm('bridge')).find(field => field.key === 'houhou_tenkensha_kisei');
assert.strictEqual(forms.isFieldVisible(bridge, methodKisei), true, '取込で点検車が入っていれば規制欄を出す');
const lightCount = forms.allFields(forms.getForm('bridge')).find(field => field.key === 'shoumei_kisuu');
assert.strictEqual(forms.isFieldVisible(bridge, lightCount), false);
assert.strictEqual(forms.isFieldVisible(forms.setValue(bridge, 'shoumei', '有'), lightCount), true);

// 取込元の更新: 取込値だけ入れ替わり、踏査値は残る
const refreshed = forms.refreshImported(forms.setValue(bridge, 'keikan', 1), { ...bridgeProps, syogen_kyouchou: 18.0 }, { index: 4 });
assert.strictEqual(refreshed.imported.kyouchou, 18.0);
assert.strictEqual(refreshed.values.keikan, 1);

// トンネル: 括弧付きふりがな、幅員0は取り込まない、点検車は「その他」として機材名ごと
const tunnel = forms.createRecord({ projectKey: 'p', facilityRef: 'f', formType: 'tunnel', props: { ...tunnelProps, XRDS_equipment: '橋梁点検車' }, ctx: { index: 0 }, now });
assert.strictEqual(tunnel.imported.furigana, 'ｲｲﾓﾘﾔﾏﾄﾝﾈﾙ');
assert.strictEqual(tunnel.imported.enchou, 318);
assert.ok(!('douro_haba' in tunnel.imported));
assert.strictEqual(tunnel.imported.houhou_sonota, true);
assert.strictEqual(tunnel.imported.houhou_sonota_text, '橋梁点検車');
assert.ok(!('houhou_kousho' in tunnel.imported));
const tunnelKousho = forms.createRecord({ projectKey: 'p', facilityRef: 'f', formType: 'tunnel', props: { ...tunnelProps, XRDS_equipment: '高所作業車' }, ctx: { index: 0 }, now });
assert.strictEqual(tunnelKousho.imported.houhou_kousho, true);
assert.ok(!('houhou_sonota' in tunnelKousho.imported));

// シェッド
const shed = forms.createRecord({ projectKey: 'p', facilityRef: 'f', formType: 'shed', props: shedProps, ctx: { index: 2 }, now });
assert.deepStrictEqual(shed.imported, { kanri_no: '3', name: '東市布洞門' });

// 表（損傷）
let withDamage = forms.setValue(bridge, 'damages', [{ buzai: '主桁 Mg', sonshou: '⑥⑧', photo: '2822', biko: 'ASR' }]);
assert.strictEqual(forms.valueSource(withDamage, 'damages'), 'input');
withDamage = forms.setValue(withDamage, 'damages', []);
assert.ok(!('damages' in withDamage.values));

// 入力件数
const progress = forms.countFilled(bridge);
assert.ok(progress.total > 30 && progress.filled === 7, JSON.stringify(progress));

assert.throws(() => forms.createRecord({ projectKey: 'p', facilityRef: 'f', formType: 'unknown', props: {} }));
console.log('survey forms smoke test: OK');
