// Node-only Alpine factory test: no browser, network, or DOM writes.
// 시세 비용(스타포스 기대 비용·노작 시세 기본값·연마석 비용)은 화면이 계산합니다. 설정은 서버(app/spec_up.py pricing_config)에서 받습니다.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');

const python = ['.venv/Scripts/python.exe', '.venv/bin/python'].find(p => fs.existsSync(p)) || 'python';
const pricing = JSON.parse(execFileSync(python, ['-c',
    'import json; from app.spec_up import pricing_config; print(json.dumps(pricing_config()))'],
    { encoding: 'utf8', env: { ...process.env, PYTHONUTF8: '1' } }));

const stored = {};
const visits = [];  // 창이 쌓고 되돌린 방문 기록
let factory;
const doc = { addEventListener: (_name, callback) => callback(), body: { style: {} }, activeElement: null };
vm.runInNewContext(fs.readFileSync('app/static/js/app.js', 'utf8'), {
    document: doc,
    Alpine: { data: (_name, callback) => { factory = callback; } },
    window: { MECULATOR_PRICING: pricing },
    localStorage: { setItem(key, value) { stored[key] = value; }, getItem(key) { return stored[key] ?? null; } },
    history: { pushState() { visits.push('push'); }, back() { visits.push('back'); } },
});
const app = factory();

// 1. 스타포스 기대 비용 = starforce.gg/ev 기본 화면(140제 · 노작 1억 · 샤타 · 강화 최적화)의 누적 기대값
for (const [end, eok] of [[13, 0.22], [15, 1.48], [18, 6.08], [22, 59.08], [25, 948.55]]) {
    assert.ok(Math.abs(app.starforceCost(140, 1e8, 12, end) / 1e8 - eok) < 0.006, `12→${end}: ${app.starforceCost(140, 1e8, 12, end) / 1e8}`);
}
assert.equal(app.starforceCost(140, 1e8, 0, 12), 0); // 12성 미만은 계산하지 않음
const sum = [22, 23, 24].reduce((total, star) => total + app.starforceCost(200, 15e8, star, star + 1), 0);
assert.ok(Math.abs(sum - app.starforceCost(200, 15e8, 22, 25)) < 1e-3); // 단계 합 = 누적
console.log('starforce expected cost matches starforce.gg');

// 2. 노작 시세 기본값: 이름 + 부위 또는 장착 칸(무기류), 없으면 레벨별 기본값
const lookup = (name, part, slot, level) => app.defaultBasePrice({ name, part, slot, level });
assert.equal(JSON.stringify(lookup('에테르넬 시프반다나', '모자', '모자', 250)), JSON.stringify({ price: 0.1, registered: true }));
assert.equal(JSON.stringify(lookup('에테르넬 시프글러브', '장갑', '장갑', 250)), JSON.stringify({ price: 14.5, registered: true }));
assert.equal(JSON.stringify(lookup('데스티니 대거', '단검', '무기', 250)), JSON.stringify({ price: 100, registered: true }));
assert.equal(JSON.stringify(lookup('처음 보는 반지', '반지', '반지1', 200)), JSON.stringify({ price: 0.1, registered: false }));
console.log('clean-item default prices: OK');

// 3. 정렬은 100억당 최종뎀, 비용은 시세로 바로 계산 (노작·연마석 모두)
app.report = {spec_up: {unit: 1e10}, results: [
    {slot: 'a', name: '처음 보는 반지', part: '반지', level: 140,
     spec_up: [{axis: '스타포스', star: 21, target_star: 22, level: 140, gain: 100, final_damage: 0.5}]},
    {slot: 'b', name: 'B', spec_up: [{axis: '잠재', gain: 1, final_damage: 2, cost: 1e10}]},
]};
const star = () => app.specUpActions().find(a => a.item.slot === 'a');
assert.equal(star().cost, app.starforceCost(140, 1e7, 21, 22)); // 기본값 140제 0.1억
app.setSpecUpPrice({ item: { name: '처음 보는 반지' } }, 1);
assert.equal(star().cost, app.starforceCost(140, 1e8, 21, 22)); // 바꾼 시세로 바로
app.resetSpecUpPrice({ item: { name: '처음 보는 반지' } });
assert.equal(star().cost, app.starforceCost(140, 1e7, 21, 22));
app.setSpecUpPrice({ item: { name: '처음 보는 반지' } }, 1e6); // 노작 100조 → 파괴 비용이 커져 뒤로
assert.equal(app.specUpActions()[0].item.slot, 'b');
app.resetSpecUpPrice({ item: { name: '처음 보는 반지' } });
app.report.results[1].spec_up = [{axis: '시드링', gain: 1, final_damage: 1, material: {name: '생명의 연마석', count: 10, meso: 5e9}}];
const ring = () => app.specUpActions().find(a => a.item.slot === 'b');
assert.equal(ring().cost, 10 * pricing.materials['생명의 연마석'] * 1e8 + 5e9); // 기본 연마석 시세
app.setMaterialPrice({ material: { name: '생명의 연마석' } }, 1);
assert.equal(ring().cost, 10 * 1e8 + 5e9);
console.log('spec-up sorting and price edits: OK');

// 추천 카드는 처음 limit 개, 그 뒤 20개씩, 끝에서 한 번 더 누르면 접힘
app.report = {spec_up: {limit: 5, max: 50}};
app.specUpShown = 0;
const shown = [];
for (let i = 0; i < 5; i++) { shown.push(app.specUpCount(70)); app.specUpMore(70); }
assert.equal(shown.join(','), '5,25,45,50,5');
assert.equal(app.specUpCount(3), 3);

// 4. 같은 아이템 스타포스는 낮은 성부터, 연속이면 한 카드로 합치고 사이에 다른 추천이 끼면 나눔
const stage = (from, damage) => ({axis: '스타포스', star: from, target_star: from + 1, level: 200, gain: damage * 10, final_damage: damage});
app.specUpMaterials = {};
app.report = {spec_up: {unit: 1e10, final_damage_per_pct: .1}, results: [
    {slot: 'a', name: 'A', level: 200, spec_up: [stage(22, 3), stage(23, 4)]},
    {slot: 'b', name: 'B', spec_up: [{axis: '잠재', gain: 20, final_damage: 0.01, cost: 1e10}]},
]};
let chain = app.specUpActions();
assert.equal(chain.length, 2);
assert.equal(chain[0].label, '22→24성');
assert.ok(Math.abs(chain[0].cost - app.starforceCost(200, 1e7, 22, 24)) < 1e-3);
assert.ok(Math.abs(chain[0].final_damage - 7.12) < 1e-9);
assert.equal(app.specUpActions(true).length, 3);
// 잠재 효율이 22→23 과 23→24 사이면 잠재가 두 단계 사이에 끼어 카드가 나뉩니다
app.report.results[0].spec_up[1] = stage(23, 1e-9);
const efficiency22 = 3 / (app.starforceCost(200, 1e7, 22, 23) / 1e10);
app.report.results[1].spec_up[0].final_damage = efficiency22 / 2;  // 잠재 비용 100억 → 100억당 = 22→23 의 절반
chain = app.specUpActions();
assert.equal(chain.map(a => a.item.slot).join(','), 'a,b,a');
assert.equal(chain[2].star, 23);
console.log('sequential stars: unlock, merge, interleave OK');

// 5. 매물 교체: 비용 = 노작 + 스타포스 0→목표 성 + 서버 큐브·불꽃 기댓값, 아이템마다 효율이 가장 좋은 등급 하나만
app.specUpPrices = {};
app.report = {spec_up: {unit: 1e10}, results: [
    {slot: 'a', name: '처음 보는 반지', part: '반지', level: 200, spec_up: [
        {axis: '매물 교체', grade: 1, level: 200, star: 0, target_star: 17, listing_fixed: 5e9, gain: 10, final_damage: 1},
        {axis: '매물 교체', grade: 2, level: 200, star: 0, target_star: 22, listing_fixed: 9e9, gain: 30, final_damage: 3},
    ]},
]};
const listings = app.specUpActions();
assert.equal(listings.length, 1);
const expectedCost = 1e7 + app.starforceCost(200, 1e7, 0, listings[0].target_star) + listings[0].listing_fixed;  // 200제 반지 기본 노작 0.1억
assert.ok(Math.abs(listings[0].cost - expectedCost) < 1e-3);
assert.equal(app.specUpActions(true).length, 2);
console.log('listing cost and best grade per item: OK');

// 6. 교체를 추천한 칸은 그 뒤로 더 높은 수준(rank)의 교체만 남고, 지금 아이템 강화·낮은 매물은 숨깁니다
app.report = {spec_up: {unit: 1e10}, results: [
    {slot: 'a', name: '처음 보는 반지', part: '반지', level: 200, spec_up: [
        {axis: '매물 교체', grade: 4, rank: 14, level: 200, star: 0, target_star: 22, listing_fixed: 1e9, gain: 50, final_damage: 5},
        {axis: '상위 교체', grade: 2, rank: 22, level: 200, star: 0, target_star: 18, listing_fixed: 9e10, gain: 60, final_damage: 6},
        {axis: '잠재', gain: 1, final_damage: 0.1, cost: 1e10},
    ]},
    {slot: 'b', name: 'B', spec_up: [{axis: '잠재', gain: 1, final_damage: 0.05, cost: 1e10}]},
]};
const ordered = app.specUpActions().map(a => a.item.slot + ':' + a.axis);
assert.equal(ordered[0], 'a:매물 교체');
assert.ok(!ordered.includes('a:잠재'));          // 교체 뒤 지금 아이템 강화는 숨김
assert.ok(ordered.includes('a:상위 교체'));      // 더 높은 수준의 교체는 남음
assert.ok(ordered.includes('b:잠재'));           // 다른 칸은 그대로
console.log('replacement hides lower recommendations for the slot: OK');

// 7. 같은 목표 아이템(광휘 반지 등)은 한 칸에만: 먼저 추천한 칸이 가져가면 다른 칸은 남은 후보로
app.report = {spec_up: {unit: 1e10}, results: [
    {slot: 'r1', name: '마이스터링', part: '반지', level: 140, spec_up: [
        {axis: '상위 교체', grade: 4, rank: 34, level: 250, star: 0, target_star: 22, listing_fixed: 1e9, gain: 90, final_damage: 9, price_item: {name: '근원의 속삭임', level: 250}},
    ]},
    {slot: 'r2', name: '가디언 엔젤 링', part: '반지', level: 160, spec_up: [
        {axis: '상위 교체', grade: 4, rank: 34, level: 250, star: 0, target_star: 22, listing_fixed: 1e9, gain: 80, final_damage: 8, price_item: {name: '근원의 속삭임', level: 250}},
        {axis: '상위 교체', grade: 4, rank: 34, level: 250, star: 0, target_star: 22, listing_fixed: 1e9, gain: 70, final_damage: 7, price_item: {name: '황홀한 악몽', level: 250}},
    ]},
]};
const rings = app.specUpActions().map(a => a.item.slot + '→' + a.price_item.name);
assert.deepEqual(JSON.parse(JSON.stringify(rings)), ['r1→근원의 속삭임', 'r2→황홀한 악몽']);
console.log('one ring per target, the other slot gets the remaining one: OK');

// 8. 광휘 순서(chain)는 효율과 관계없이 앞 단계부터, 서로 다른 아이템 묶음은 아이템마다 노작 시세
app.report = {spec_up: {unit: 1e10}, results: [
    {slot: 'm', name: 'THE RED', part: '훈장', level: 0, spec_up: [
        {axis: '상위 교체', chain: 1, rank: 30, level: 250, star: 0, target_star: 0, listing_fixed: 0, gain: 10, final_damage: 1, price_item: {name: '불멸의 유산', level: 250}},
    ]},
    {slot: 'r', name: '마이스터링', part: '반지', level: 140, spec_up: [
        {axis: '상위 교체', chain: 2, rank: 31, level: 250, star: 0, target_star: 18, listing_fixed: 1e9, gain: 90, final_damage: 9,
         slots: ['r', 'p'], bundle: true, pieces: 2,
         price_items: [{name: '황홀한 악몽', level: 250}, {name: '죽음의 맹세', level: 250}]},
    ]},
]};
const radiant = app.specUpActions();
assert.deepEqual(JSON.parse(JSON.stringify(radiant.map(a => a.chain))), [1, 2]);  // 효율이 높아도 2단계는 1단계 뒤
const craft = name => { const clean = Math.round(app.specUpPrice({ price_item: { name, level: 250 } }) * 1e8); return clean + app.starforceCost(250, clean, 0, 18); };
assert.ok(Math.abs(radiant[1].cost - (craft('황홀한 악몽') + craft('죽음의 맹세') + 1e9)) < 1e-3);
console.log('radiant chain order and per-item prices: OK');

// 9. 광휘 교체 뒤 스타포스(after_chain)는 교체를 고른 뒤에만, 지금 아이템 스타포스와 섞이지 않고 이어지면 한 카드로
const follow = (from, damage) => ({axis: '스타포스', after_chain: 2, prefix: '근원의 속삭임 ', label: `근원의 속삭임 ${from}→${from + 1}성`,
    star: from, target_star: from + 1, level: 250, gain: damage * 10, final_damage: damage, index_gain: 1.2,
    price_item: {name: '근원의 속삭임', part: '반지', level: 250}});
app.report = {spec_up: {unit: 1e10}, results: [
    {slot: 'r', name: '마이스터링', part: '반지', level: 140, spec_up: [
        {axis: '스타포스', star: 17, target_star: 18, level: 140, gain: 1, final_damage: 0.001},
        {axis: '상위 교체', chain: 2, rank: 31, level: 250, star: 0, target_star: 18, listing_fixed: 1e9, gain: 10, final_damage: 1,
         price_item: {name: '근원의 속삭임', level: 250}},
        follow(18, 50), follow(19, 50),
    ]},
]};
const after = app.specUpActions();
assert.deepEqual([...after.map(a => a.chain || a.label)], [2, '근원의 속삭임 18→20성']);  // 교체 → 이어진 스타포스
assert.equal(after[1].index_gain, 2.4);  // 합친 카드의 지수 증가는 합
assert.ok(!after.some(a => a.label === '17→18성'));  // 교체한 칸의 지금 아이템 스타포스는 숨김
console.log('radiant follow-up starforce after the replacement: OK');

// 심볼 강화: 장비 추천과 같은 순위에 서고, 같은 심볼의 연속 레벨은 한 카드로 합칩니다
const step = (star, cost) => ({axis: '심볼 강화', star, target_star: star + 1, label: star + '→' + (star + 1) + '레벨', cost, gain: 2, final_damage: 1,
    stat_gain: 200, item: {slot: 's', name: '어센틱심볼 : 아르크스', part: '심볼', symbol: true}});
app.report = {spec_up: {unit: 1e10, symbols: [step(8, 1e9), step(9, 2e9)]}, results: [
    {slot: 'b', name: 'B', spec_up: [{axis: '잠재', gain: 1, final_damage: 1, cost: 5e9}]}]};
const ranked = app.specUpActions();
assert.equal(JSON.stringify(ranked.map(a => [a.item.slot, a.label || '', a.cost])), JSON.stringify([['s', '8→10레벨', 3e9], ['b', '', 5e9]]));
assert.ok(Math.abs(ranked[0].final_damage - 2.01) < 1e-9);
assert.equal(app.specActionNote(ranked[0]), '주스탯 +400 (% 미적용)');
console.log('symbol upgrades rank and merge: OK');

// 예산 계획: 효율 순으로 담되 남은 메소로 못 하는 추천은 건너뛰고, 그 아이템의 다음 성도 함께 빠집니다
const sf = (star, final_damage) => ({axis: '스타포스', star, target_star: star + 1, level: 140, gain: 1, final_damage});
app.report = {spec_up: {unit: 1e10}, results: [
    {slot: 'a', name: '처음 보는 반지', part: '반지', level: 140, spec_up: [sf(17, 9), sf(18, 9), sf(19, 9)]},
    {slot: 'b', name: 'B', spec_up: [{axis: '잠재', gain: 1, final_damage: 1, cost: 1e8}]},
]};
const stepCost = star => app.starforceCost(140, 1e7, star, star + 1);
const plan = app.specUpActions(false, stepCost(17) + stepCost(18) + 1e8);  // 19→20성 은 못 함
assert.equal(JSON.stringify(plan.map(a => [a.item.slot, a.label || ''])), JSON.stringify([['a', '17→19성'], ['b', '']]));
const summary = app.specUpPlan(plan);
assert.ok(Math.abs(summary.cost - (stepCost(17) + stepCost(18) + 1e8)) < 1e-3);
assert.ok(Math.abs(summary.final_damage - 100 * (1.09 * 1.09 * 1.01 - 1)) < 1e-9);
assert.equal(JSON.stringify(app.specUpActions(false, stepCost(17) - 1).map(a => a.item.slot)), JSON.stringify(['b']));  // 첫 성을 못 하면 뒤 성도 없음
app.specUpBudget = '0.5';
assert.equal(app.specUpBudgetMeso(), 5e7);
app.specUpBudget = '';
assert.equal(app.specUpBudgetMeso(), null);
console.log('budget plan: OK');

// 예산 계획은 같은 아이템의 추천을 한 카드로 묶고(떨어져 뽑힌 이어지는 성도 한 줄), 시세를 바꿔 다시 매겨도 합계가 맞습니다
app.report = {spec_up: {unit: 1e10}, results: [
    {slot: 'a', name: '처음 보는 반지', part: '반지', level: 140, spec_up: [sf(17, 9), sf(18, 1), {axis: '윗잠재', gain: 1, final_damage: 5, cost: 1e8}]},
    {slot: 'b', name: 'B', spec_up: [{axis: '에디셔널', gain: 1, final_damage: 3, cost: 1e8}]},
]};
const cards = app.specUpActions(false, 1e12);
assert.equal(JSON.stringify(cards.map(c => [c.item.slot, (c.parts || [c]).map(part => part.label || part.axis)])),
    JSON.stringify([['a', ['17→19성', '윗잠재']], ['b', ['에디셔널']]]));  // 18→19성은 B 뒤에 뽑혀도 같은 줄. 줄은 뽑힌 순서(윗잠재 먼저)가 아니라 종류 순서
assert.ok(Math.abs(cards[0].cost - (stepCost(17) + stepCost(18) + 1e8)) < 1e-3);
assert.ok(Math.abs(cards[0].final_damage - 100 * (1.09 * 1.01 * 1.05 - 1)) < 1e-9);
app.specUpFrozen = cards;
assert.ok(Math.abs(app.specUpVisibleActions()[0].cost - cards[0].cost) < 1e-3);
app.specUpFrozen = null;
assert.equal(JSON.stringify(app.specUpPlanRows(cards).map(row => [row.name, row.text])),
    JSON.stringify([['처음 보는 반지', '스타포스 17→19성 · 윗잠재'], ['B', '에디셔널']]));  // 요약 모달의 줄
console.log('budget plan merges one item into one card: OK');

// 강화를 먼저 담았더라도, 그 강화를 버리고 교체하는 쪽이 순비용 대비 더 좋으면 교체로 바꾸고 강화 비용은 돌려받습니다
const listing = (final_damage, fixed, rank) => ({axis: '매물 교체', label: '교체 ' + rank, gain: 1, final_damage, level: 140, pieces: 1, star: 0, target_star: 0, listing_fixed: fixed - 1e7, rank});
app.report = {spec_up: {unit: 1e10}, results: [
    {slot: 'a', name: '처음 보는 반지', part: '반지', level: 140, spec_up: [
        {axis: '윗잠재', gain: 1, final_damage: 2, cost: 1e9},      // 100억당 20%: 가장 먼저 담김
        {axis: '에디셔널', gain: 1, final_damage: 1, cost: 5e9},    // 100억당 2%
        listing(4, 4e9, 2),                                          // 혼자서는 100억당 10%, 윗잠재를 버리면 순비용 30억에 +1.96%
        listing(9, 40e9, 5)]},                                       // 예산 밖
]};
const swapped = app.specUpActions(false, 6e9);
assert.equal(JSON.stringify(swapped.map(c => [c.label, c.cost])), JSON.stringify([['교체 2', 4e9]]));
assert.equal(app.specUpPlanRows(swapped)[0].replace, true);  // 요약 모달에서 교체 줄로 구분
assert.equal(app.specUpPlanRows([{...swapped[0], label: '추옵 205급으로 교체'}])[0].text, '매물 교체: 추옵 205급');  // '교체'를 두 번 적지 않음
assert.equal(app.specUpPlanRows(cards)[0].replace, false);
assert.equal(app.specUpActions(false, 3e9).map(c => c.axis).join(), '윗잠재');  // 교체할 메소가 안 되면 강화 그대로
assert.equal(app.priceAction({listing_fixed: 250e8, fixed_price: true, gain: 1, final_damage: 1, level: 200, target_star: 0, item: {name: '엠블렘'}}).cost, 250e8);  // 엠블렘: 기댓값이 곧 비용
console.log('budget plan swaps upgrades for a better replacement: OK');

// 즐겨찾기: 닉네임만 브라우저에 저장, 다시 누르면 삭제, 10개까지
app.toggleFavorite('가');
for (let n = 0; n < 12; n++) app.toggleFavorite('캐릭' + n);
assert.equal(app.favorites.length, 10);
assert.equal(app.favorites.includes('캐릭9'), false);  // 11번째부터는 담지 않음
assert.equal(app.favoritesFull, true);  // 대신 경고 문구
app.toggleFavorite('가');
assert.equal(app.favoritesFull, false);
assert.equal(app.favorites.join(), 'abcdefghi'.split('').map((_, n) => '캐릭' + n).join());
const reopened = factory();
reopened.loadFavorites();
assert.equal(reopened.favorites.join(), app.favorites.join());  // 새로 열어도 남아 있음
stored.favorites = '{"broken": 1}';
reopened.loadFavorites();
assert.equal(reopened.favorites.length, 0);  // 저장값이 깨져 있으면 빈 목록
console.log('favorites are kept in the browser, up to 10: OK');

// 대화창이 열리면 뒤 화면을 끄고(inert) 스크롤을 잠그며, 닫히면 열기 전 자리로 초점을 돌려줍니다
let refocused = 0;
doc.activeElement = { focus: () => { refocused += 1; } };
app.$root = {};
app.$nextTick = () => {};  // 창 안으로 초점을 옮기는 부분은 실제 화면이 있어야 해서 여기서는 보지 않습니다
app.modalChanged(true);
assert.equal(JSON.stringify([app.$root.inert, doc.body.style.overflow, refocused]), JSON.stringify([true, 'hidden', 0]));
app.modalChanged(false);
assert.equal(JSON.stringify([app.$root.inert, doc.body.style.overflow, refocused]), JSON.stringify([false, '', 1]));
// 열 때 방문 기록을 하나 쌓아 휴대폰 뒤로가기로 닫히게 하고, 버튼으로 닫으면 그 기록을 되돌립니다
assert.equal(visits.join(), 'push,back');
// 뒤로가기로 닫힌 경우(popstate)는 기록이 이미 빠져 있으므로 다시 되돌리지 않습니다
app.modalChanged(true);
app.modalInHistory = false;
app.modalChanged(false);
assert.equal(visits.join(), 'push,back,push');
console.log('dialogs lock the page behind them and give focus back: OK');

// 메소 표기와 시세 입력: 화면에만 있는 계산이라 여기서 봅니다
assert.equal([5e3, 1.5e7, 2.5e10, 1.2345e12].map(v => app.formatMeso(v)).join(' | '), '1만 | 0.1억 | 250억 | 1조 2,345억');
const typed = { target: { value: '1a2.3.4' } };
assert.equal(app.cleanPriceInput(typed), '12.34');  // 숫자와 첫 소수점만 남깁니다
assert.equal(typed.target.value, '12.34');
assert.equal(['', '.', '1.', '.5', '12'].map(text => app.priceValid(text)).join(), 'false,false,true,true,true');
// 직접 넣은 시세: 저장 · 잘못된 값은 무시 · 되돌리기 (노작과 재료가 같은 코드)
const priced = { item: { name: '테스트 반지' }, material: { name: '테스트 연마석' } };
app.setSpecUpPrice(priced, '12.5'); app.setSpecUpPrice(priced, '-1'); app.setSpecUpPrice(priced, 'abc'); app.setMaterialPrice(priced, '3');
assert.equal(JSON.stringify([app.specUpPrices, app.specUpMaterials]), '[{"테스트 반지":12.5},{"테스트 연마석":3}]');
assert.equal(stored['specup-prices'], '{"테스트 반지":12.5}');
app.resetSpecUpPrice(priced); app.resetMaterialPrice(priced);
assert.equal(JSON.stringify([app.specUpPrices, app.specUpMaterials, stored['specup-materials']]), '[{},{},"{}"]');
console.log('meso text and price overrides: OK');

// 헥사 코어 강화도 같은 목록에 섞입니다 (app.js hexaActions). 비용 = 조각 수 × 조각 시세(기본 550만), 서버가 정한 순서대로만,
// 이어지는 레벨은 한 줄. points 한 칸 = [도달 레벨, 누적 조각, 누적 솔 에르다, 누적 최종뎀(%)]
assert.equal(pricing.materials['솔 에르다 조각'], 0.055);
app.report = {spec_up: {unit: 1e10, final_damage_per_pct: 0.5}, results: [
    {slot: 'b', name: 'B', spec_up: [{axis: '잠재', gain: 1, final_damage: 1, cost: 1e10}]},  // 100억당 1%
], hexa: {cores: [
    // M 1→2: +0.05%, 조각 100개(5.5억) = 100억당 0.91%. M 2→3: +2%, 조각 100개 = 100억당 36% 지만 1→2 뒤에만
    {core: 'M', type: '마스터리 코어', level: 1, icon: 'm.png', points: [[2, 100, 2, 0.05], [3, 200, 4, 2.051]]},
    {core: 'S', type: '스킬 코어', level: 0, icon: null, points: [[1, 500, 13, 2.1]]},  // +0.048%, 조각 300개
]}};
const mixed = () => app.specUpActions();
assert.equal(mixed().map(a => a.item.slot).join(), 'b,헥사 M,헥사 S');  // 장비가 먼저, 헥사는 순서대로
const coreM = () => mixed().find(a => a.item.slot === '헥사 M');
assert.equal([coreM().label, coreM().cost, coreM().material.count, coreM().erda].join(), '1→3레벨,1100000000,200,4');
assert.ok(Math.abs(coreM().final_damage - 2.051) < 1e-9 && Math.abs(coreM().gain - 2.051 / 0.5) < 1e-9);
assert.equal(app.materialScale(coreM()), 1e4);  // 조각 시세 칸은 만 단위 (저장은 억)
app.setMaterialPrice(coreM(), 100 / app.materialScale(coreM()));  // 조각 100만: M 1→2 가 100억당 5% 로 장비를 앞섭니다
assert.equal([mixed()[0].item.slot, coreM().cost].join(), '헥사 M,200000000');
app.resetMaterialPrice(coreM());
// 예산 계획: 6억이면 M 1→2 (5.5억)까지만, 12억이면 M 1→3 (11억). 장비(100억)와 S(27.5억)는 못 담습니다
assert.equal(app.specUpActions(false, 6e8).map(a => a.item.slot + ' ' + a.label).join(), '헥사 M 1→2레벨');
assert.equal(app.specUpActions(false, 12e8).map(a => a.item.slot + ' ' + a.label + ' ' + a.cost).join(), '헥사 M 1→3레벨 1100000000');
console.log('hexa upgrades in the spec-up order: OK');
