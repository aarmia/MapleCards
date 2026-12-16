// 시세로 정해지는 비용(스타포스 기대 비용·시드링 연마석 비용)은 모두 화면이 계산합니다. 서버는 설정만 페이지에 넣습니다:
// window.MECULATOR_PRICING = { starforce: 확률·비용 분모·이벤트·파괴 방지·복구, base_price: 노작 시세 기본값 표, materials: 연마석 기본 시세(억) }
// (app/data/starforce_cost.toml · spec_up.toml). 스타포스 계산은 starforce.gg/ev 와 같은 방식이며 tests/spec_up_ui.cjs 가 그 값과 대조합니다.
const pricing = () => (typeof window !== 'undefined' && window.MECULATOR_PRICING) || null;
const STARFORCE_MEMO = new Map();
const sfRound = (x) => Math.floor(x + 0.5);

function sfStep(cfg, star, level, prevent) {
    let [success, , destroy] = cfg.odds[star];
    if (star <= cfg.event.destroy_max_star) destroy *= cfg.event.destroy_multiplier;
    if (prevent) destroy = 0;
    const base = sfRound((1000 + level ** 3 * (star + 1) ** 2.7 / cfg.cost_denominator[star]) / 100) * 100;
    return [success, destroy, sfRound(base * cfg.event.cost_multiplier + (prevent ? 2 * base : 0))];
}

function sfRestore(cfg, star, level, basePrice) {
    const meso = (cfg.restore.meso[level] || {})[star];
    return meso === undefined ? null : basePrice * cfg.restore.items[star] + meso * cfg.event.restore_multiplier;
}

// 성마다 star → star + 1 기대 메소. 15~17성은 파괴 방지·복구·그냥 중 최소, 18~22성은 복구가 더 싸면 복구 (starforce_cost.optimal_plan).
function sfStepCosts(cfg, level, basePrice) {
    const key = level + ':' + basePrice;
    if (STARFORCE_MEMO.has(key)) return STARFORCE_MEMO.get(key);
    const prevent = new Set(), restore = new Set();
    let cumulative = 0;
    for (let star = 12; star < 23; star++) {
        const [s, d, c] = sfStep(cfg, star, level, false);
        const options = [[(d * (basePrice + cumulative) + c) / s, 2]];
        const restoreCost = star >= 15 ? sfRestore(cfg, star, level, basePrice) : null;
        if (restoreCost !== null) options.push([(d * restoreCost + c) / s, 1]);
        if (cfg.prevention.stars.includes(star)) {
            const [ps, pd, pc] = sfStep(cfg, star, level, true);
            options.push([(pd * (basePrice + cumulative) + pc) / ps, 0]);
        }
        options.sort((a, b) => a[0] - b[0] || a[1] - b[1]);  // 같으면 파괴 방지 → 복구 → 그냥
        if (options[0][1] === 0) prevent.add(star); else if (options[0][1] === 1) restore.add(star);
        cumulative += options[0][0];
    }
    const costs = {};
    let total = 0, restored22 = null, since22 = 0;
    for (let star = 12; star < 30; star++) {
        const [s, d, c] = sfStep(cfg, star, level, prevent.has(star));
        const restoreCost = restore.has(star) ? sfRestore(cfg, star, level, basePrice) : null;
        let expected;
        if (restoreCost !== null) {
            expected = (d * restoreCost + c) / s;
            if (star === 22) { restored22 = restoreCost; since22 = 0; }
        } else if (restored22 !== null) {
            expected = (d * (restored22 + since22) + c) / s;
        } else {
            expected = (d * (basePrice + total) + c) / s;
        }
        costs[star] = expected;
        total += expected;
        since22 += expected;
    }
    if (STARFORCE_MEMO.size > 256) STARFORCE_MEMO.clear();
    STARFORCE_MEMO.set(key, costs);
    return costs;
}

// 티어 이름 → 화면 스타일. 각 티어의 점수 기준은 서버의 app/data/grades.toml 이 정합니다.
const CARD_CLASS = {
    transcendent: 'border-[3px] border-indigo-500 shadow-[0_0_15px_rgba(99,102,241,0.4)] bg-indigo-50/30',
    legendary: 'border-[3px] border-green-500 shadow-[0_0_10px_rgba(34,197,94,0.2)] bg-green-50/30',
    unique: 'border-[3px] border-yellow-400 shadow-[0_0_10px_rgba(250,204,21,0.2)] bg-yellow-50/30',
    epic: 'border-[3px] border-purple-500 shadow-[0_0_10px_rgba(168,85,247,0.2)] bg-purple-50/30',
    none: 'border border-neutral-200 bg-neutral-50',
};
document.addEventListener('alpine:init', () => {
    Alpine.data('meculatorApp', () => ({
        nickname: '',
        favorites: [],  // 즐겨찾기한 닉네임. 이 브라우저(localStorage)에만 저장하고 서버로 보내지 않습니다
        favoritesFull: false,  // 10개가 찬 채로 더 넣으려 했을 때 경고 문구를 띄웁니다
        report: null,
        loading: false,
        errorMessage: '',
        errorStatus: null,
        errorCode: null,
        retryCountdown: 0,
        retryTimer: null,
        autoRetried: false,
        activeRequestNickname: '',
        requestController: null,
        requestId: '',
        statusPollTimer: null,
        loadingStage: 'character',
        queuePosition: null,
        queueEstimatedWait: null,
        viewMode: 'equip',
        // 스펙업 추천: 사용자가 바꾼 노작 시세(아이템 이름 → 억)와 그 시세로 다시 계산한 스타포스 비용(슬롯 → 메소)
        specUpShown: 0,  // 더 보기로 펼친 추천 카드 수 (0 = 처음 limit 개만)
        specUpPrices: {},
        specUpMaterials: {},  // 사용자가 바꾼 연마석 시세 (이름 → 억)
        // 시세 입력 중에는 카드 순서를 고정하고 비용·효율만 바로 바꿉니다. 순서가 바뀌어 카드가 움직이면 입력칸 포커스가 풀리기 때문입니다.
        specUpFrozen: null,
        specUpFreezeToken: 0,
        specUpBudget: '',  // 보유 메소(억). 넣으면 이 메소 안에서 할 수 있는 추천만 담습니다
        planSaving: false,     // 예산 계획 이미지를 만드는 중
        planSaveError: '',
        // 장비창 배치 [슬롯, 열, 행]. 7열 격자: 1·2열 왼쪽 블록, 3~5열 캐릭터(1~4행)와 무기류(5행), 6·7열 오른쪽 블록.
        // 슬롯 이름은 넥슨 응답의 item_equipment_slot 과 같고, 칭호는 장비창에 보이지 않습니다.
        equipLayout: [
            ['반지1', 1, 1], ['얼굴장식', 2, 1], ['모자', 6, 1], ['망토', 7, 1],
            ['반지2', 1, 2], ['눈장식', 2, 2], ['상의', 6, 2], ['장갑', 7, 2],
            ['반지3', 1, 3], ['귀고리', 2, 3], ['하의', 6, 3], ['신발', 7, 3],
            ['반지4', 1, 4], ['펜던트', 2, 4], ['어깨장식', 6, 4], ['뱃지', 7, 4],
            ['벨트', 1, 5], ['펜던트2', 2, 5], ['무기', 3, 5], ['보조무기', 4, 5], ['엠블렘', 5, 5], ['훈장', 6, 5], ['기계 심장', 7, 5],
            ['포켓 아이템', 1, 6], ['예비 특수 반지', 2, 6],
        ],
        showHelp: false,
        helpTab: 'guide',
        showDetail: false,
        planOpen: false,     // 예산 계획 창 (_spec_up.html). 창 3개가 뒤 화면을 함께 잠그도록 여기 둡니다 (modalChanged)
        modalOpener: null,   // 창을 열기 직전에 초점이 있던 요소
        modalInHistory: false,  // 창을 열면서 쌓은 방문 기록이 아직 남아 있는지 (modalChanged)
        showPowerNote: false,
        selectedItem: null,
        labelMap: {
            'str': 'STR', 'dex': 'DEX', 'int': 'INT', 'luk': 'LUK',
            'max_hp': '최대 HP', 'max_mp': '최대 MP',
            'attack_power': '공격력', 'magic_power': '마력',
            'armor': '방어력', 'speed': '이동속도', 'jump': '점프력',
            'boss_damage': '보스 공격력(%)', 'all_stat': '올스탯(%)',
            'ignore_monster_armor': '방어율 무시(%)', 'damage': '데미지(%)'
        },

        getTodayDate() {
            const now = new Date();
            return `${now.getFullYear()}.${String(now.getMonth() + 1).padStart(2, '0')}.${String(now.getDate()).padStart(2, '0')}`;
        },

        reset() {
            if (this.requestController) {
                this.requestController.abort();
                this.requestController = null;
            }
            this.report = null;
            this.nickname = '';
            this.errorMessage = '';
            this.errorStatus = null;
            this.errorCode = null;
            this.cancelRetry();
            this.autoRetried = false;
            this.loading = false;
            this.activeRequestNickname = '';
            this.stopStatusPolling();
            this.requestId = '';
            this.loadingStage = 'character';
            this.queuePosition = null;
            this.queueEstimatedWait = null;
            this.viewMode = 'equip';
        },

        cancelRetry() {
            if (this.retryTimer) {
                clearInterval(this.retryTimer);
                this.retryTimer = null;
            }
            this.retryCountdown = 0;
        },

        scheduleRetry(seconds) {
            // 대기열 초과(503 QUEUE_*)는 서버가 알려준 시간 뒤 한 번만 자동으로 다시 시도합니다. 폭주를 막기 위해 1회로 제한합니다.
            this.cancelRetry();
            this.retryCountdown = Math.max(1, Math.min(60, Math.round(seconds)));
            this.retryTimer = setInterval(() => {
                this.retryCountdown -= 1;
                if (this.retryCountdown > 0) return;
                this.cancelRetry();
                this.autoRetried = true;
                this.fetchReport({ auto: true });
            }, 1000);
        },

        stopStatusPolling() {
            if (this.statusPollTimer) {
                clearInterval(this.statusPollTimer);
                this.statusPollTimer = null;
            }
        },

        async pollRequestStatus() {
            if (!this.requestId || !this.loading) return;
            try {
                const response = await fetch(`/request-status/${encodeURIComponent(this.requestId)}`);
                if (!response.ok) return;
                const status = await response.json();
                if (status.stage === 'waiting') {
                    this.loadingStage = 'waiting';
                    this.queuePosition = status.queue_position;
                    this.queueEstimatedWait = status.estimated_wait_seconds ?? null;
                } else if (['character', 'equipment', 'analysis'].includes(status.stage)) {
                    this.loadingStage = status.stage;
                    this.queuePosition = null;
                    this.queueEstimatedWait = null;
                }
            } catch (_) {
                // 상태 조회 실패는 본 진단 요청에 영향을 주지 않습니다.
            }
        },

        startStatusPolling() {
            this.stopStatusPolling();
            this.pollRequestStatus();
            this.statusPollTimer = setInterval(() => this.pollRequestStatus(), 700);
        },

        async fetchReport({ auto = false } = {}) {
            const trimmedNickname = this.nickname.trim();
            if (!trimmedNickname) return;

            this.cancelRetry();
            if (!auto) this.autoRetried = false;

            if (this.loading && this.requestController && trimmedNickname === this.activeRequestNickname) {
                return;
            }

            if (this.requestController) {
                this.requestController.abort();
            }

            const controller = new AbortController();
            this.requestController = controller;
            this.activeRequestNickname = trimmedNickname;
            this.nickname = trimmedNickname;
            this.loading = true;
            this.loadingStage = 'character';
            this.queuePosition = null;
            this.requestId = globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`;
            this.errorMessage = '';
            this.errorStatus = null;
            this.errorCode = null;
            this.favoritesFull = false;
            this.viewMode = 'equip';
            this.startStatusPolling();

            try {
                const res = await fetch(`/check-items/${encodeURIComponent(trimmedNickname)}?request_id=${encodeURIComponent(this.requestId)}`, {
                    signal: controller.signal
                });
                const data = await this.parseJsonSafely(res);

                if (!res.ok) {
                    throw this.createServerError(this.extractErrorMessage(data), res.status, data);
                }

                if (!data || data.error) {
                    throw this.createServerError(
                        this.extractErrorMessage(data, '서버 응답을 해석할 수 없습니다.'),
                        res.status,
                        data
                    );
                }

                this.loadingStage = 'analysis';
                await new Promise(resolve => setTimeout(resolve, 250));
                this.report = data;
                this.autoRetried = false;
                this.applySavedSpecUpPrices();
            } catch(e) {
                if (e.name === 'AbortError') {
                    return;
                }

                this.report = null;
                if (e.isServerError) {
                    // 서버가 상태 코드별로 만든 메시지(404/429/503/504 등)를 그대로 보여줍니다.
                    this.errorMessage = e.message;
                    this.errorStatus = e.status;
                    this.errorCode = e.code;
                    if (!this.autoRetried && (e.code === 'QUEUE_FULL' || e.code === 'QUEUE_TIMEOUT')) {
                        this.scheduleRetry(e.retryAfter || 5);
                    }
                } else {
                    this.errorMessage = '서버에 연결할 수 없습니다. 네트워크 상태를 확인한 뒤 다시 시도해주세요.';
                    this.errorStatus = null;
                    this.errorCode = null;
                }
            } finally {
                if (this.requestController === controller) {
                    this.requestController = null;
                    this.loading = false;
                    this.activeRequestNickname = '';
                    this.stopStatusPolling();
                    this.requestId = '';
                    this.queuePosition = null;
                    this.queueEstimatedWait = null;
                }
            }
        },

        async parseJsonSafely(response) {
            try {
                return await response.json();
            } catch (_) {
                // 프록시가 HTML 오류 페이지를 돌려주는 등 JSON이 아닌 응답
                return null;
            }
        },

        extractErrorMessage(data, fallback = '서버 요청에 실패했습니다. 잠시 후 다시 시도해주세요.') {
            if (typeof data?.error === 'string' && data.error) return data.error;
            if (typeof data?.detail === 'string' && data.detail) return data.detail;
            return fallback;
        },

        createServerError(message, status, data = null) {
            const error = new Error(message);
            error.isServerError = true;
            error.status = status;
            // 서버가 내려주는 기계용 코드(넥슨 OPENAPI000xx, QUEUE_FULL 등)와 재시도 권장 시간
            error.code = typeof data?.code === 'string' ? data.code : null;
            error.retryAfter = Number.isFinite(Number(data?.retry_after)) ? Number(data.retry_after) : null;
            return error;
        },

        getErrorHint() {
            switch (this.errorCode) {
                case 'QUEUE_FULL':
                case 'QUEUE_TIMEOUT':
                    return this.retryCountdown > 0
                        ? '서버가 혼잡합니다. ' + this.retryCountdown + '초 후 자동으로 다시 시도합니다.'
                        : '서버가 혼잡합니다. 잠시 후 다시 시도해주세요.';
                case 'OPENAPI00010': return '메이플스토리 점검 중에는 넥슨 API가 캐릭터 정보를 주지 않습니다. 점검이 끝난 뒤 이용해주세요.';
                case 'OPENAPI00011': return '넥슨 Open API 점검 중입니다. 점검이 끝난 뒤 이용해주세요.';
                case 'OPENAPI00009': return '넥슨 쪽 데이터가 아직 준비되지 않았습니다. 몇 분 뒤 다시 시도해주세요.';
                case 'OPENAPI00007': return '넥슨 API 호출 한도에 도달했습니다. 잠시 후 다시 시도해주세요.';
                case 'OPENAPI00002':
                case 'OPENAPI00005':
                case 'OPENAPI00006':
                case 'INVALID_NICKNAME': return '메이플스토리 닉네임은 한글 6자, 영문·숫자 12자까지이며 띄어쓰기가 없습니다.';
                case 'NEXON_KEY_MISSING': return '서버 설정 문제입니다. 계속되면 운영자에게 알려주세요.';
                default: break;
            }
            switch (this.errorStatus) {
                case 404: return '닉네임의 철자와 띄어쓰기를 확인한 뒤 다시 시도해주세요.';
                case 429: return '동시에 많은 진단 요청이 들어와 넥슨 API 호출 한도에 도달했습니다.';
                case 503: return '서버 설정 문제로 조회할 수 없습니다. 계속되면 운영자에게 알려주세요.';
                case 504: return '넥슨 API가 느리게 응답하고 있습니다. 잠시 후 다시 시도해주세요.';
                default: return '문제가 계속되면 잠시 후 다시 시도해주세요.';
            }
        },

        // 큰 메소 값을 조·억 단위로 (예: 1조 2,670억, 95.9억)
        formatMeso(value) {
            const n = Number(value) || 0;
            const jo = Math.floor(n / 1e12), eok = (n - jo * 1e12) / 1e8;
            if (jo > 0) return jo.toLocaleString() + '조' + (eok >= 1 ? ' ' + Math.round(eok).toLocaleString() + '억' : '');
            if (eok >= 100) return Math.round(eok).toLocaleString() + '억';
            if (eok >= 0.1) return eok.toFixed(1) + '억';
            return Math.round(n / 1e4).toLocaleString() + '만';
        },

        // 스펙업 추천: 100억당 최종뎀으로 정렬. 사용자 변경 시세도 같은 기준으로 반영합니다.
        // 시세로 비용·효율을 다시 매깁니다. 스타포스는 노작 시세로 star → target_star 기대 비용, 시드링은 연마석 시세, 잠재·추옵은 서버가 준 고정 비용.
        priceAction(action, unit = this.report?.spec_up?.unit || 1e10) {
            let cost = action.cost;
            if (action.axis === '스타포스') {
                cost = this.starforceCost(action.level, Math.round(this.specUpPrice(action) * 1e8), action.star, action.target_star ?? action.star + 1);
            }
            if (action.material) cost = action.material.count * this.materialPrice(action) * 1e8 + action.material.meso;
            if (action.listing_fixed !== undefined) {  // 매물 = 직접 만드는 기댓값: (노작 + 스타포스 0→목표 성) × 부위 수 + 큐브·불꽃·주문서(서버)
                const craft = (priced, level) => {
                    const clean = Math.round(this.specUpPrice(priced) * 1e8);
                    return clean + this.starforceCost(level, clean, 0, action.target_star);
                };
                cost = action.fixed_price ? action.listing_fixed  // 엠블렘: 매물 기댓값이 곧 비용 (노작·스타포스 없음)
                    : action.price_items  // 서로 다른 아이템 묶음(광휘 반지 + 죽음의 맹세)은 아이템마다 노작 시세
                    ? action.price_items.reduce((sum, item) => sum + craft({ price_item: item }, item.level), 0) + action.listing_fixed
                    : craft(action, action.level) * (action.pieces || 1) + action.listing_fixed;
            }
            return { ...action, cost, efficiency: cost > 0 ? action.gain / (cost / unit) : 0,
                damage_efficiency: cost > 0 ? action.final_damage / (cost / unit) : 0 };
        },

        // 화면에 보이는 목록: 시세 입력 중이면 고정한 순서 그대로 비용만 다시 계산, 아니면 전체를 다시 정렬
        specUpVisibleActions() {
            const reprice = action => action.parts ? this.mergeParts(action.parts.map(part => this.priceAction(part))) : this.priceAction(action);
            return this.specUpFrozen ? this.specUpFrozen.map(reprice) : this.specUpActions(false, this.specUpBudgetMeso());
        },

        specUpBudgetMeso() {
            const eok = Number(this.specUpBudget);
            return eok > 0 ? eok * 1e8 : null;
        },

        // 예산 계획 요약: 담은 추천의 기대 비용 합과 최종뎀. 최종뎀은 단순 곱이라 추천끼리 겹치는 효과는 반영하지 않은 근사입니다.
        specUpPlan(actions) {
            return { cost: actions.reduce((sum, a) => sum + a.cost, 0),
                final_damage: 100 * (actions.reduce((rate, a) => rate * (1 + a.final_damage / 100), 1) - 1) };
        },

        // 예산 계획을 이미지 한 장으로 그립니다. 화면을 찍는 것이 아니라 목록 전체를 캔버스에 직접 그려서,
        // 작은 화면에서 스크롤 아래에 가려진 줄까지 모두 들어갑니다. 아이콘 서버(Nexon)는 다른 출처에서 읽기를 허용합니다(CORS *).
        async specUpPlanCanvas(actions) {
            const rows = this.specUpPlanRows(actions), plan = this.specUpPlan(actions), budget = this.specUpBudgetMeso() || 0;
            const W = 720, pad = 32, icon = 52, gap = 16, textX = pad + icon + gap, textW = W - textX - pad;
            const family = getComputedStyle(document.body).fontFamily || 'sans-serif';
            const font = (weight, size) => `${weight} ${size}px ${family}`;
            const who = [this.report?.character, this.report?.class, this.report?.level ? 'Lv.' + this.report.level : ''].filter(Boolean).join(' · ');
            const summaryText = '보유 메소 ' + this.formatMeso(budget) + ' · 추천 ' + actions.length + '개 · 기대 비용 ' + this.formatMeso(plan.cost) + ' · 최종뎀 약 +' + plan.final_damage.toFixed(2) + '%';
            const today = new Date(), two = n => String(n).padStart(2, '0');
            const footer = 'MECULATOR · ' + today.getFullYear() + '.' + two(today.getMonth() + 1) + '.' + two(today.getDate())
                + ' · 기대 비용은 평균값이며 실제와 다를 수 있습니다';
            // 글꼴(Pretendard)은 글자 조각별로 받습니다. 캔버스는 아직 안 받은 글자를 기기 기본 글꼴로 그리므로,
            // 폭을 재거나 그리기 전에 이 그림에 쓸 글자의 조각을 받아 둡니다. 못 받아도 기본 글꼴로 그대로 저장됩니다
            await document.fonts?.load(font(700, 19), ['예산 계획 강화 교체', who, summaryText, footer, ...rows.flatMap(row => [row.name, row.text])].join(' ')).catch(() => {});
            const measure = document.createElement('canvas').getContext('2d');
            // 띄어쓰기에서 줄을 바꾸고, 한 단어가 칸보다 길 때만 글자 단위로 자릅니다
            const wrap = (text, style, width) => {
                measure.font = style;
                const lines = [];
                let line = '';
                for (const word of String(text || '').split(' ')) {
                    const next = line ? line + ' ' + word : word;
                    if (measure.measureText(next).width <= width) { line = next; continue; }
                    if (line) lines.push(line);
                    line = '';
                    for (const ch of word) {
                        if (line && measure.measureText(line + ch).width > width) { lines.push(line); line = ''; }
                        line += ch;
                    }
                }
                if (line) lines.push(line);
                return lines;
            };
            const nameFont = font(900, 22), textFont = font(700, 19), nameLine = 30, textLine = 27, rowPad = 16;
            const laid = rows.map(row => {
                const name = wrap(row.name, nameFont, textW), text = wrap(row.text, textFont, textW);
                return { ...row, name, text, height: Math.max(icon, name.length * nameLine + 4 + text.length * textLine) + rowPad * 2 };
            });
            const summaryFont = font(900, 21);
            const summary = wrap(summaryText, summaryFont, W - pad * 2);
            const headerH = pad + 40 + 30 + 14 + summary.length * 30 + 12 + 26 + 20, footerH = 64;
            const H = headerH + laid.reduce((sum, row) => sum + row.height, 0) + footerH;

            const images = await Promise.all(laid.map(row => new Promise(resolve => {
                if (!row.icon) return resolve(null);
                const img = new Image();
                img.crossOrigin = 'anonymous';   // 없으면 다른 출처 그림을 그린 캔버스는 저장할 수 없습니다
                img.onload = () => resolve(img);
                img.onerror = () => resolve(null);
                img.src = row.icon;
            })));

            // 선명하게 2배로 그리되, 줄이 아주 많으면 브라우저 캔버스 한도(약 1,600만 화소)에 맞춰 줄입니다
            const scale = Math.min(2, Math.sqrt(15e6 / (W * H)));
            const canvas = document.createElement('canvas');
            canvas.width = Math.round(W * scale);
            canvas.height = Math.round(H * scale);
            const ctx = canvas.getContext('2d');
            ctx.scale(scale, scale);
            ctx.textBaseline = 'top';
            const draw = (text, x, y, style, color) => { ctx.font = style; ctx.fillStyle = color; ctx.fillText(text, x, y); };
            ctx.fillStyle = '#ffffff';
            ctx.fillRect(0, 0, W, H);

            let y = pad;
            draw('예산 계획', pad, y, font(900, 32), '#0f172a');
            y += 40;
            draw(who, pad, y + 4, font(700, 19), '#64748b');
            y += 30 + 14;
            for (const line of summary) { draw(line, pad, y, summaryFont, '#047857'); y += 30; }
            y += 12;
            let x = pad;
            const legendFont = font(700, 17);
            for (const [label, fill, stroke] of [['강화', '#bfdbfe', '#60a5fa'], ['교체', '#bbf7d0', '#4ade80']]) {
                ctx.fillStyle = fill; ctx.fillRect(x, y + 4, 16, 16);
                ctx.strokeStyle = stroke; ctx.lineWidth = 1; ctx.strokeRect(x + 0.5, y + 4.5, 15, 15);
                draw(label, x + 22, y + 1, legendFont, '#334155');
                x += 22 + ctx.measureText(label).width + 24;
            }
            y = headerH;

            laid.forEach((row, index) => {
                ctx.fillStyle = row.replace ? '#f0fdf4' : '#eff6ff';   // 화면과 같은 구분: 교체는 옅은 초록, 강화는 옅은 파랑
                ctx.fillRect(0, y, W, row.height);
                ctx.fillStyle = '#e2e8f0';
                ctx.fillRect(0, y, W, 1);
                const boxY = y + rowPad;
                ctx.fillStyle = '#ffffff'; ctx.fillRect(pad, boxY, icon, icon);
                ctx.strokeStyle = '#e2e8f0'; ctx.lineWidth = 1; ctx.strokeRect(pad + 0.5, boxY + 0.5, icon - 1, icon - 1);
                const img = images[index];
                if (img && img.naturalWidth) {
                    const fit = Math.min((icon - 8) / img.naturalWidth, (icon - 8) / img.naturalHeight);
                    const w = img.naturalWidth * fit, h = img.naturalHeight * fit;
                    ctx.imageSmoothingEnabled = false;   // 도트 아이콘은 번지지 않게
                    ctx.drawImage(img, pad + (icon - w) / 2, boxY + (icon - h) / 2, w, h);
                }
                let ty = boxY;
                for (const line of row.name) { draw(line, textX, ty, nameFont, '#1e293b'); ty += nameLine; }
                ty += 4;
                for (const line of row.text) { draw(line, textX, ty, textFont, '#475569'); ty += textLine; }
                y += row.height;
            });
            ctx.fillStyle = '#e2e8f0';
            ctx.fillRect(0, y, W, 1);
            draw(footer, pad, y + 22, font(700, 16), '#94a3b8');
            return canvas;
        },

        // 예산 계획 이미지 저장: 휴대폰은 공유 창(사진에 저장 등)을 열고, 안 되거나 PC 면 파일로 내려받습니다
        async saveSpecUpPlanImage(actions) {
            if (this.planSaving) return;
            this.planSaving = true;
            this.planSaveError = '';
            try {
                const canvas = await this.specUpPlanCanvas(actions);
                const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
                if (!blob) throw new Error('empty image');
                const today = new Date(), two = n => String(n).padStart(2, '0');
                const name = 'meculator-plan-' + (this.report?.character || 'character') + '-'
                    + today.getFullYear() + two(today.getMonth() + 1) + two(today.getDate()) + '.png';
                const file = typeof File === 'function' ? new File([blob], name, { type: 'image/png' }) : null;
                if (file && globalThis.matchMedia?.('(pointer: coarse)').matches && navigator.canShare?.({ files: [file] })) {
                    try {
                        await navigator.share({ files: [file] });
                        return;
                    } catch (e) {
                        if (e.name === 'AbortError') return;   // 사용자가 공유 창을 닫음
                    }
                }
                const url = URL.createObjectURL(blob), link = document.createElement('a');
                link.href = url;
                link.download = name;
                document.body.appendChild(link);
                link.click();
                link.remove();
                setTimeout(() => URL.revokeObjectURL(url), 10000);
            } catch (e) {
                this.planSaveError = '이미지를 만들지 못했습니다. 잠시 후 다시 시도해주세요.';
            } finally {
                this.planSaving = false;
            }
        },

        freezeSpecUp(actions) {
            this.specUpFreezeToken += 1;
            if (!this.specUpFrozen) this.specUpFrozen = actions;
        },

        // 입력칸을 벗어나면 순서를 다시 정합니다. 같은 카드의 '기본 시세로' 버튼 클릭이 먼저 처리되도록 잠깐 기다립니다.
        unfreezeSpecUp() {
            const token = this.specUpFreezeToken;
            setTimeout(() => { if (this.specUpFreezeToken === token) this.specUpFrozen = null; }, 200);
        },

        // 시세 입력값 검사: 숫자와 소수점 하나만 남깁니다 (입력칸에도 바로 반영). 반영할 수 있는 숫자인지는 priceValid 로 봅니다.
        cleanPriceInput(event) {
            const el = event.target;
            let text = el.value.replace(/[^0-9.]/g, '');
            const dot = text.indexOf('.');
            if (dot >= 0) text = text.slice(0, dot + 1) + text.slice(dot + 1).replace(/\./g, '');
            if (text !== el.value) el.value = text;
            return text;
        },

        priceValid(text) {
            return text !== '' && text !== '.' && Number.isFinite(Number(text));
        },

        specUpActions(raw = false, budget = null) {
            if (!this.report?.results) return [];
            const unit = this.report.spec_up?.unit || 1e10;
            const rows = [];
            for (const item of this.report.results) {
                for (const action of item.spec_up || []) rows.push(this.priceAction({ ...action, item }, unit));
            }
            for (const action of this.report.spec_up?.symbols || []) rows.push(this.priceAction(action, unit));
            for (const action of this.hexaActions()) rows.push(this.priceAction(action, unit));
            if (raw) return rows;
            const planning = budget != null;
            // 매물 교체는 아이템마다 효율이 가장 좋은 등급 하나만 남깁니다 (시세에 따라 바뀌므로 화면에서 고릅니다).
            // 예산 계획은 모든 등급을 후보로 둡니다: 가장 좋은 등급을 못 사도 더 싼 등급은 살 수 있습니다.
            const bestListing = {};
            for (const a of planning ? [] : rows) {
                if (a.listing_fixed === undefined) continue;
                const key = a.item.slot + a.axis + (a.slots ? a.slots.length : '') + (a.price_item ? a.price_item.name : '');  // 매물·상위 교체(목표 아이템별)·묶음 크기를 따로
                const kept = bestListing[key];
                if (!kept || a.damage_efficiency > kept.damage_efficiency) bestListing[key] = a;
            }
            for (let i = rows.length - 1; i >= 0; i--) {
                const key = rows[i].item.slot + rows[i].axis + (rows[i].slots ? rows[i].slots.length : '') + (rows[i].price_item ? rows[i].price_item.name : '');
                if (!planning && rows[i].listing_fixed !== undefined && bestListing[key] !== rows[i]) rows.splice(i, 1);
            }
            // 같은 아이템의 스타포스는 낮은 성부터: 슬롯별 대기열의 맨 앞만 고를 수 있습니다.
            // 광휘 교체 뒤 스타포스(after_chain)는 지금 아이템과 따로 줄을 섭니다
            const queue = a => a.item.slot + '|' + (a.after_chain || '');
            const queues = {};
            for (const a of rows) if (a.axis === '스타포스') (queues[queue(a)] ||= []).push(a);
            for (const queue of Object.values(queues)) queue.sort((a, b) => a.star - b.star);
            // 헥사 강화는 서버가 정한 순서대로만: 각 강화의 최종뎀이 바로 앞 강화까지 한 상태 대비입니다
            const hexaQueue = rows.filter(a => a.item.hexa);
            const pending = new Set(rows), result = [], pickedChains = new Set();
            const slotCache = new Map();  // 칸 목록은 추천마다 한 번만 만듭니다 (예산 계획은 후보를 수천 번 비교)
            const slotsOf = a => { let slots = slotCache.get(a); if (!slots) slotCache.set(a, slots = a.slots || [a.item.slot]); return slots; };
            let remaining = budget ?? Infinity;
            // 후보 a 를 지금 고를 때의 효율. 예산 계획에서 교체를 고르면 그 칸에 이미 담은 추천(강화·낮은 교체)은 버리게 되므로,
            // 교체는 그 비용을 돌려받고 그 이득을 뺀 순비용·순이득으로 봅니다. 강화보다 싸고 더 좋은 교체(순비용 ≤ 0)는 바로 대신합니다.
            // 남은 메소로 못 하면 null. 그 뒤에 서는 단계(같은 아이템의 다음 성, 광휘 순서)는 아래 대기 규칙으로 함께 막힙니다.
            const offer = a => {
                const over = planning && a.listing_fixed !== undefined
                    ? result.filter(p => !p.after_chain && slotsOf(p).some(slot => slotsOf(a).includes(slot))) : [];
                if (!over.length) return a.cost <= remaining ? { over, damage: a.final_damage, efficiency: a.damage_efficiency } : null;
                // shortcut: 광휘 순서 교체와 묶음 교체의 일부만 덮는 교체는 되돌리는 계산을 하지 않고 후보에서 뺍니다. 그런 조합이 실제로 아쉬우면 묶음 단위 환불을 추가합니다.
                if (over.some(p => p.chain || !slotsOf(p).every(slot => slotsOf(a).includes(slot)))) return null;
                const cost = a.cost - over.reduce((sum, p) => sum + p.cost, 0);
                const damage = 100 * ((1 + a.final_damage / 100) / over.reduce((rate, p) => rate * (1 + p.final_damage / 100), 1) - 1);
                return damage > 0 && cost <= remaining ? { over, damage, efficiency: cost > 0 ? damage / (cost / unit) : Infinity } : null;
            };
            while (pending.size) {
                let action = null, best = null;
                for (const a of pending) {
                    if (a.axis === '스타포스' && queues[queue(a)][0] !== a) continue;
                    if (a.item.hexa && hexaQueue[0] !== a) continue;
                    if (a.chain && [...pending].some(p => p.chain && p.chain < a.chain)) continue;  // 광휘는 정해진 순서대로
                    if (a.after_chain && !pickedChains.has(a.after_chain)) continue;  // 그 광휘 교체를 고른 뒤에만
                    const now = offer(a);
                    if (now && (!best || now.efficiency > best.efficiency
                        || (now.efficiency === best.efficiency && now.efficiency === Infinity && now.damage > best.damage))) { action = a; best = now; }
                }
                if (!action) break;
                pending.delete(action);
                for (const p of best.over) { result.splice(result.indexOf(p), 1); remaining += p.cost; }
                remaining -= action.cost;
                if (action.chain) pickedChains.add(action.chain);
                // 교체(매물·상위)를 추천했으면, 그 칸의 이후 추천은 더 높은 수준의 교체만 남깁니다 (지금 아이템 강화·낮은 매물 숨김)
                if (action.listing_fixed !== undefined) {
                    // 같은 아이템(예: 광휘 반지)은 한 칸에만: 다른 칸의 같은 목표 교체는 빼고 남은 후보로 추천합니다
                    const target = !action.bundle && action.price_item ? action.price_item.name : null;
                    if (target) for (const p of [...pending]) if (p.price_item && p.price_item.name === target && !p.bundle && !p.after_chain && p.item.slot !== action.item.slot) pending.delete(p);
                    const covered = new Set(slotsOf(action));
                    for (const p of [...pending]) {
                        if (p.after_chain) continue;  // 광휘 교체 뒤 스타포스는 그 교체가 남아 있는 동안 유지
                        const higher = p.listing_fixed !== undefined && ((p.rank || 0) > (action.rank || 0)
                            || ((p.rank || 0) === (action.rank || 0) && slotsOf(p).length > slotsOf(action).length));  // 더 큰 묶음
                        if (slotsOf(p).some(slot => covered.has(slot)) && !higher) pending.delete(p);
                    }
                }
                if (action.axis === '스타포스') queues[queue(action)].shift();
                if (action.item.hexa) hexaQueue.shift();
                const previous = result[result.length - 1];
                if (!(previous && this.joinStep(previous, action, unit))) result.push({ ...action });
            }
            if (!planning) return result;
            // 예산 계획은 같은 아이템의 추천을 한 카드로 묶습니다 (바꿀 아이템이 다르면 따로, 여러 칸을 한꺼번에 바꾸는 추천은 그대로)
            const groups = new Map();
            for (const a of result) {
                const key = a.swaps?.length > 1 ? a : a.item.slot + '|' + (this.specTarget(a) || '');
                const parts = groups.get(key) || groups.set(key, []).get(key);
                if (!parts.some(part => this.joinStep(part, a, unit))) parts.push({ ...a });  // 떨어져 뽑힌 이어지는 성·레벨도 한 줄로
            }
            return [...groups.values()].map(parts => this.mergeParts(parts, unit));
        },

        // 같은 아이템의 이어지는 단계(스타포스 성, 심볼 레벨, 헥사 코어 레벨)면 action 을 previous 에 합치고 true 를 돌려줍니다.
        // 낮은 단계가 더 싸서(심볼) 또는 대기열 규칙으로(스타포스·헥사) 항상 낮은 단계가 먼저 옵니다.
        joinStep(previous, action, unit) {
            const symbol = !!action.item.symbol, hexa = !!action.item.hexa;
            if (!(action.axis === '스타포스' || symbol || hexa) || previous.axis !== action.axis || previous.item.slot !== action.item.slot
                || previous.target_star !== action.star || (previous.after_chain || 0) !== (action.after_chain || 0)) return false;
            const perPct = previous.stat_conversion || this.report.spec_up?.final_damage_per_pct || previous.final_damage / previous.gain;
            previous.final_damage = 100 * ((1 + previous.final_damage / 100) * (1 + action.final_damage / 100) - 1);
            previous.gain = previous.final_damage / perPct;
            previous.cost += action.cost;
            previous.target_star = action.target_star;
            previous.label = (previous.prefix || '') + previous.star + '→' + previous.target_star + (symbol || hexa ? '레벨' : '성');
            if (symbol) previous.stat_gain += action.stat_gain;
            if (hexa) {  // 비용은 조각 수 × 시세로 다시 매기므로(priceAction) 조각 수를 합칩니다
                previous.material = { ...previous.material, count: previous.material.count + action.material.count };
                previous.erda += action.erda;
            }
            if (previous.index_gain != null || action.index_gain != null)
                previous.index_gain = Math.round(((previous.index_gain || 0) + (action.index_gain || 0)) * 10) / 10;
            previous.efficiency = previous.gain / (previous.cost / unit);
            previous.damage_efficiency = previous.final_damage / (previous.cost / unit);
            return true;
        },

        // 요약 모달의 줄: 카드마다 아이콘·이름·강화(교체) 내용만. 여러 칸을 한꺼번에 바꾸는 추천은 칸마다 한 줄. replace = 교체하는 아이템
        specUpPlanRows(actions) {
            return actions.flatMap(action => {
                const replace = (action.parts || [action]).some(part => part.listing_fixed !== undefined);
                // 교체 줄은 축 이름에 이미 '교체'가 있어 끝의 '(으)로 교체'를 뗍니다 ("상위 교체: 22성 · 윗잠 33% …")
                const text = (action.parts || [action]).map(part => part.listing_fixed !== undefined
                    ? part.axis + ': ' + (this.specActionLabel(part) || '').replace(/(으)?로 교체$/, '')
                    : (part.axis + ' ' + (this.specActionLabel(part) || '')).trim()).join(' · ');
                return action.swaps?.length > 1
                    ? action.swaps.map(swap => ({ icon: swap.icon || action.item.icon, name: swap.to, text, replace }))
                    : [{ icon: action.icon || action.item.icon, name: this.specTarget(action) || action.item.name, text, replace }];
            });
        },

        // 한 아이템의 추천 여러 개를 카드 하나로: 비용은 합, 최종뎀은 곱, 주스탯% 환산은 합. 카드의 줄·시세 입력은 parts 로 그립니다.
        // 줄 순서는 뽑힌 순서가 아니라 종류 순서로 고정합니다 (카드마다 같은 모양): 교체 → 스타포스 → 윗잠재 → 에디셔널 → 추가옵션 → 그 외
        mergeParts(parts, unit = this.report?.spec_up?.unit || 1e10) {
            if (parts.length === 1) return parts[0];
            const order = part => (['매물 교체', '상위 교체', '스타포스', '윗잠재', '에디셔널', '추가옵션'].indexOf(part.axis) + 7) % 7;
            parts = [...parts].sort((a, b) => order(a) - order(b));
            const cost = parts.reduce((sum, part) => sum + part.cost, 0), gain = parts.reduce((sum, part) => sum + part.gain, 0);
            const final_damage = 100 * (parts.reduce((rate, part) => rate * (1 + part.final_damage / 100), 1) - 1);
            const indexed = parts.filter(part => part.index_gain != null);
            return { ...parts[0], parts, cost, gain, final_damage, efficiency: cost > 0 ? gain / (cost / unit) : 0,
                damage_efficiency: cost > 0 ? final_damage / (cost / unit) : 0,
                index_gain: indexed.length ? Math.round(indexed.reduce((sum, part) => sum + part.index_gain, 0) * 10) / 10 : null };
        },

        // 헥사 강화 후보: 서버가 정한 순서(report.hexa.cores, app/hexa.py)를 강화 한 번씩으로 풉니다.
        // 줄의 points 한 칸 = [도달 레벨, 누적 조각, 누적 솔 에르다, 누적 최종뎀(%)]. 비용은 조각 수 × 조각 시세(material)로 매깁니다.
        // 장비처럼 다루려고 코어를 아이템 자리에 둡니다 (item.hexa, 칸 이름 = '헥사 ' + 코어 이름)
        hexaActions() {
            const perPct = this.report?.spec_up?.final_damage_per_pct || 0;
            let last = [0, 0, 0, 0];
            return (this.report?.hexa?.cores || []).flatMap(row => {
                let from = row.level;
                return row.points.map(point => {
                    const damage = 100 * ((1 + point[3] / 100) / (1 + last[3] / 100) - 1);
                    const action = { axis: '헥사', label: from + '→' + point[0] + '레벨', star: from, target_star: point[0],
                        final_damage: damage, gain: perPct > 0 ? damage / perPct : 0, erda: point[2] - last[2],
                        material: { name: '솔 에르다 조각', count: point[1] - last[1], meso: 0, unit: '만' },
                        item: { hexa: true, slot: '헥사 ' + row.core, name: row.core, part: row.type, icon: row.icon } };
                    from = point[0];
                    last = point;
                    return action;
                });
            });
        },

        formatEfficiency(value) {
            const n = Number(value) || 0;
            return n >= 0.1 ? n.toFixed(2) : n.toFixed(3);
        },

        // 노작 시세(억): 사용자가 바꾼 값, 없으면 기본값 표(starforce_cost.toml base_price)에서 찾은 값
        // 노작 시세의 대상: 상위 교체는 바꿀 아이템(price_item), 그 외는 지금 아이템
        // 다른 아이템으로 바꾸는 추천(상위 교체와 그 뒤의 스타포스)의 바꿀 아이템 이름. 같은 아이템이면 null
        specTarget(action) {
            if (!action?.icon || action.swaps?.length > 1) return null;
            const name = action.price_item?.name;
            return name && name !== action.item?.name ? name : null;
        },

        // 카드 설명 줄: 매물 교체는 없음, 상위 교체는 세트 변화만, 나머지는 서버 설명 그대로
        specActionNote(action) {
            if (action.axis === '매물 교체') return '';
            if (action.item.symbol) return '주스탯 +' + action.stat_gain + ' (% 미적용)';
            if (action.item.hexa) return '솔 에르다 조각 ' + action.material.count.toLocaleString() + '개 · 솔 에르다 ' + action.erda + '개 (솔 에르다는 비용에 넣지 않습니다)';
            if (action.axis === '상위 교체') return action.set_change || '';
            return action.detail || '';
        },

        // 카드 제목이 바꿀 아이템이면 설명 앞의 같은 이름을 뺍니다 ("근원의 속삭임 18→19성" → "18→19성").
        specActionLabel(action) {
            const label = action.swaps?.length > 1 ? action.spec_label : action.label;
            const target = this.specTarget(action);
            if (!target || !label?.startsWith(target)) return label;
            const rest = label.slice(target.length);
            return /^( · | (?=\d))/.test(rest) ? rest.replace(/^( · | )/, '') : label;
        },

        priceItem(action) {
            return action.price_item || action.item;
        },

        specUpPrice(action) {
            const saved = this.specUpPrices[this.priceItem(action).name];
            return saved ?? this.defaultBasePrice(this.priceItem(action)).price;
        },

        // 노작 시세 기본값: 이름에 name 이 들어 있고 (parts 가 있으면 부위나 장착 칸도 맞는) 첫 항목, 없으면 레벨별 기본값.
        // 무기류는 부위가 무기 종류(단검 등)라 장착 칸(무기·보조무기)으로 맞춥니다.
        defaultBasePrice(item) {
            const table = pricing()?.base_price;
            if (!table) return { price: 0, registered: false };
            const name = item.name || '';
            const hit = table.item.find(row => name.includes(row.name)
                && (!row.parts || row.parts.includes(item.part) || row.parts.includes(item.slot)));
            if (hit) return { price: hit.price, registered: true };
            const band = table.default.find(([floor]) => (item.level || 0) >= floor);
            return { price: band ? band[1] : 0, registered: false };
        },

        basePriceRegistered(action) {
            return this.defaultBasePrice(this.priceItem(action)).registered;
        },

        // start 성에서 end 성까지 기대 메소 (12성 미만은 0). 설정이 없으면 0 입니다.
        starforceCost(level, basePrice, start, end) {
            const cfg = pricing()?.starforce;
            if (!cfg) return 0;
            const costs = sfStepCosts(cfg, level, basePrice);
            let sum = 0;
            for (let star = Math.max(start, 12); star < Math.min(end, 30); star++) sum += costs[star];
            return sum;
        },

        specUpPriceCustom(action) {
            return this.specUpPrices[this.priceItem(action).name] !== undefined;
        },

        // 직접 넣은 시세 저장(value 가 undefined 면 되돌리기). store: 'specUpPrices'(노작) · 'specUpMaterials'(재료)
        saveOverride(store, storageKey, name, value) {
            const prices = { ...this[store] };
            if (value === undefined) delete prices[name];
            else if (value === '' || !Number.isFinite(Number(value)) || Number(value) < 0) return;
            else prices[name] = Number(value);
            this[store] = prices;
            try { localStorage.setItem(storageKey, JSON.stringify(prices)); } catch (e) { /* 저장 불가(사생활 보호 모드 등) */ }
        },

        setSpecUpPrice(action, value) { this.saveOverride('specUpPrices', 'specup-prices', this.priceItem(action).name, value ?? ''); },
        resetSpecUpPrice(action) { this.saveOverride('specUpPrices', 'specup-prices', this.priceItem(action).name); },

        // 시드링 연마석 시세(억): 사용자가 바꾼 값, 없으면 기본 시세. 같은 연마석을 쓰는 모든 반지에 함께 적용됩니다.
        materialPrice(action) {
            const saved = this.specUpMaterials[action.material.name];
            return saved ?? (pricing()?.materials?.[action.material.name] || 0);
        },

        // 시세 입력 칸의 단위: 기본은 억, 솔 에르다 조각은 만 (저장하는 값은 모두 억)
        materialScale(action) { return action.material.unit === '만' ? 1e4 : 1; },

        materialPriceCustom(action) {
            return this.specUpMaterials[action.material.name] !== undefined;
        },

        setMaterialPrice(action, value) { this.saveOverride('specUpMaterials', 'specup-materials', action.material.name, value ?? ''); },
        resetMaterialPrice(action) { this.saveOverride('specUpMaterials', 'specup-materials', action.material.name); },

        // 추천 카드는 20개씩 더 봅니다: 50개를 한 번에 그리면 폰에서 1초 넘게 멈춥니다.
        specUpCap(total) { return Math.min(total, this.report?.spec_up?.max || 50); },
        specUpCount(total) { return Math.min(this.specUpCap(total), Math.max(this.specUpShown, this.report?.spec_up?.limit || 5)); },
        specUpMore(total) { this.specUpShown = this.specUpCount(total) >= this.specUpCap(total) ? 0 : this.specUpCount(total) + 20; },

        applySavedSpecUpPrices() {
            try { this.specUpMaterials = JSON.parse(localStorage.getItem('specup-materials') || '{}') || {}; } catch (e) { this.specUpMaterials = {}; }
            try { this.specUpPrices = JSON.parse(localStorage.getItem('specup-prices') || '{}') || {}; } catch (e) { this.specUpPrices = {}; }
            this.specUpShown = 0;
            this.specUpFrozen = null;
        },

        // 모바일 장비창: 무기류 → 방어구 → 장신구 → 특수. 그룹 안은 점수 높은 순, 점수 없는 장비와 빈 칸은 뒤로.
        // 시드링(리레·컨티 등)은 꽂힌 반지 칸과 관계없이 특수로, 마도서(포켓)와 기계 심장은 장신구로 둡니다.
        mobileEquipGroups() {
            const ringSlots = ['반지1', '반지2', '반지3', '반지4', '예비 특수 반지'];
            const seedRing = slot => ringSlots.includes(slot) && !!this.getSlotItem(slot)?.is_special;
            const groups = [
                { title: '무기류', slots: ['무기', '보조무기', '엠블렘'] },
                { title: '방어구', slots: ['모자', '상의', '하의', '신발', '장갑', '망토', '어깨장식'] },
                { title: '장신구', slots: ['반지1', '반지2', '반지3', '반지4', '펜던트', '펜던트2', '얼굴장식', '눈장식', '귀고리', '벨트', '포켓 아이템', '기계 심장']
                    .filter(slot => !seedRing(slot)) },
                { title: '특수', slots: [...ringSlots.filter(seedRing), '훈장', '뱃지'] },
            ];
            const rank = slot => {
                const item = this.getSlotItem(slot);
                if (!item) return -Infinity;                    // 빈 칸은 맨 뒤
                return item.scored === false ? -1e9 : Number(item.total_score) || 0;
            };
            return groups.map(group => ({ ...group, slots: [...group.slots].sort((a, b) => rank(b) - rank(a)) }))
                .filter(group => group.slots.length);
        },

        // 탭을 누르면 바뀐 영역이 보이도록 그 위치로 스크롤합니다(모바일에서 탭이 결과보다 위에 있기 때문).
        setViewMode(mode) {
            this.viewMode = mode;
            if (!window.matchMedia('(max-width: 767px)').matches) return;
            this.$nextTick(() => this.$refs.views?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
        },

        equipCells() {
            const cells = [{ slot: 'char', style: 'grid-row: 1 / span 4; grid-column: 3 / span 3;' }];
            this.equipLayout.forEach(([slot, col, row]) => cells.push({ slot, style: `grid-row: ${row}; grid-column: ${col};` }));
            return cells;
        },

        getSlotItem(slot) {
            const results = this.report?.results || [];
            // 한벌옷은 상의 자리에 표시합니다.
            return results.find(item => item.slot === slot) || (slot === '상의' ? results.find(item => item.slot === '한벌옷') : null) || null;
        },

        // ── 상세 모달 환산 요약 ──
        axisEntries(item, category, includeHidden = false) {
            // hidden 줄(소울 옵션 첫 줄)은 점수에는 들어가지만 목록에는 보이지 않습니다.
            return (item?.scoring_basis?.recognized_options || []).filter(entry => entry.category === category && (includeHidden || !entry.hidden));
        },

        categoryColor(category) {
            return { '윗잠재': 'text-red-300', '에디셔널': 'text-blue-400', '소울': 'text-amber-400', '추가옵션': 'text-emerald-300', '익셉셔널': 'text-rose-400', '고유 옵션': 'text-violet-300' }[category] || 'text-neutral-300';
        },

        entryValueText(item, entry) {
            return '+' + entry.value + (item?.is_wse ? '% (공)' : '%');
        },

        axisTotalText(item, category) {
            const entries = this.axisEntries(item, category, true);
            if (!entries.length) return '-';
            const crit = entries.filter(entry => /크리티컬 데미지/.test(entry.option));
            const total = entries.reduce((sum, entry) => sum + entry.value, 0);
            if (item?.part === '장갑' && crit.length) {
                const rest = total - crit.reduce((sum, entry) => sum + entry.value, 0);
                return '크'.repeat(crit.length) + (rest > 0.05 ? ` + ${rest.toFixed(1)}%` : '');  // 1크 → 크, 2크 → 크크, 3크 → 크크크
            }
            return total.toFixed(1) + (item?.is_wse ? '% (공)' : '%');
        },

        addSummaryLines(item) {
            if (!item) return [];
            if (item.is_wse) return this.axisEntries(item, '추가옵션').map(entry => entry.option);
            const add = item.raw_options?.add || {};
            const main = (item.scoring_basis?.main_stat || '').toLowerCase();
            const keys = main === 'all_stat' ? ['str', 'dex', 'luk'] : main === 'hp' ? ['max_hp'] : [main];
            const lines = [];
            keys.forEach(key => { if (Number(add[key] || 0)) lines.push(`${this.labelMap[key] || key.toUpperCase()} +${add[key]}`); });
            if (Number(add.all_stat || 0)) lines.push(`올스탯 +${add.all_stat}%`);
            const attack = main === 'int' ? 'magic_power' : 'attack_power';
            if (Number(add[attack] || 0)) lines.push(`${this.labelMap[attack]} +${add[attack]}`);
            const subs = main === 'all_stat' ? [] : main === 'hp' ? ['str'] : main === 'int' ? ['luk'] : main === 'luk' ? ['dex'] : main === 'dex' ? ['str'] : ['dex'];
            const subKeys = ['섀도어', '듀얼블레이더', '카데나'].includes(this.report?.class) ? ['str', 'dex'] : subs;
            subKeys.forEach(key => { if (Number(add[key] || 0)) lines.push(`${this.labelMap[key]} +${add[key]}`); });
            return lines;
        },

        optionBlocks(item) {
            if (!item) return [];
            const raw = item.raw_options || {};
            const blocks = [
                { key: 'potential', title: 'Potential', grade: raw.potential_grade, options: (raw.potential_options || []).filter(Boolean), category: '윗잠재' },
                { key: 'additional', title: 'Additional', grade: raw.additional_grade, options: (raw.additional_options || []).filter(Boolean), category: '에디셔널' },
                { key: 'soul', title: 'Soul', grade: raw.soul_grade || null, stage: raw.soul_stage || null, options: raw.soul_options || [], category: '소울' },
            ];
            return blocks.filter(block => block.options.length || this.axisEntries(item, block.category).length);
        },

        // 원본 잠재 줄과 환산 줄을 한 줄로 합칩니다. 같은 문구가 여러 줄이면 순서대로 짝을 짓고,
        // 짝이 없는 원본 줄은 미반영 사유(배지)나 '-' 로, 원본에 없는 환산 줄(숨김 줄 제외)은 뒤에 붙입니다.
        mergedLines(item, block) {
            const entries = this.axisEntries(item, block.category).slice();
            const unrecognized = (item?.scoring_basis?.unrecognized_options || []).filter(entry => entry.category === block.category).slice();
            const take = (list, text) => {
                const index = list.findIndex(entry => entry.option === text);
                return index < 0 ? null : list.splice(index, 1)[0];
            };
            const rows = block.options.map(text => {
                const entry = take(entries, text);
                const skipped = entry ? null : take(unrecognized, text);
                return { text, entry, skipped };
            });
            entries.forEach(entry => rows.push({ text: entry.option, entry, skipped: null }));
            return rows.map((row, index) => ({
                ...row,
                key: block.key + index,
                dot: block.key === 'soul' ? '#fbbf24' : this.getOptionLineColor(row.text, item?.level, item?.is_wse, block.grade, block.key === 'additional'),
            }));
        },

        // 잠재 카드에 줄별로 표시되지 않는 미반영 옵션 (추가옵션 등 다른 분류)
        otherUnrecognized(item) {
            const inline = new Set(this.optionBlocks(item).map(block => block.category));
            return (item?.scoring_basis?.unrecognized_options || []).filter(entry => !inline.has(entry.category));
        },

        // 상세 모달에서 기본 옵션만 보여주는 부위 (뱃지: 점수·환산 없음)
        baseOnly(item) {
            return item?.part === '뱃지';
        },

        // 상세 옵션 카드: 추가옵션 → 익셉셔널 → 윗잠재 → 에디셔널 → 소울. 모두 같은 줄 모양
        // { text, sub(환산 규칙), value(환산값) | badge(미반영 사유) } 으로 맞춥니다.
        optionCards(item) {
            if (!item || this.baseOnly(item)) return [];
            const rows = Object.fromEntries((item.scoring_basis?.breakdown || []).map(row => [row.key, row]));
            const cards = [];
            const exceptional = rows.exceptional && Number(rows.exceptional.raw) > 0 ? rows.exceptional : null;
            if (rows.add) {
                // 합산된 옵션마다 오르는 수치: 방어구·장신구는 급수, 무기는 공/마 불꽃 단계(N추)와 나머지의 데미지 %p 환산
                const entries = this.axisEntries(item, '추가옵션');
                let total = `${rows.add.raw}급`;
                let lines = entries.length
                    ? entries.map(entry => ({ text: entry.option, value: `+${entry.value}` }))
                    : this.addSummaryLines(item).map(text => ({ text }));
                if (item.is_wse) {
                    const perPct = this.report?.profile?.weapon?.boss_per_pct || 0;  // 보공·데미지 1% 의 공% 가치
                    const flat = /^(공격력|마력) \+\d+$/;
                    const tier = item.scoring_basis?.add_attack_tier;
                    const chu = tier ? `${8 - tier}추` : '단계 ?';  // 불꽃 7단계 = 1추
                    const damage = entry => perPct ? Number((entry.value / perPct).toFixed(1)) : 0;
                    const rest = entries.filter(entry => !flat.test(entry.option));
                    lines = entries.map(entry => ({ text: entry.option, value: flat.test(entry.option) ? chu : `+${damage(entry)}%p` }));
                    const sum = Number(rest.reduce((s, entry) => s + entry.value / (perPct || 1), 0).toFixed(1));
                    total = [entries.some(entry => flat.test(entry.option)) ? chu : null, rest.length ? `데미지${sum}%` : null]
                        .filter(Boolean).join(' + ') || '-';
                }
                cards.push({ key: 'add', title: '추가옵션', color: this.categoryColor('추가옵션'), dot: '#34d399', total, lines, wide: !exceptional });
            }
            if (exceptional) {
                const lines = this.exceptionalLines(item).map(text => ({ text }));
                cards.push({ key: 'exceptional', title: '익셉셔널', color: this.categoryColor('익셉셔널'), dot: '#fb7185',
                             total: `${exceptional.raw}회`, lines, wide: !rows.add });
            }
            this.optionBlocks(item).forEach(block => {
                cards.push({
                    key: block.key, title: block.category, color: this.categoryColor(block.category), grade: block.grade, stage: block.stage,
                    total: this.axisTotalText(item, block.category), wide: block.key === 'soul',
                    lines: this.mergedLines(item, block).map(line => ({
                        text: line.text, sub: line.entry?.rule, dot: line.dot,
                        value: line.entry ? this.entryValueText(item, line.entry) : null,
                        badge: !line.entry && line.skipped ? line.skipped.reason : null,
                    })),
                });
            });
            return cards.map(card => ({ ...card, lines: card.lines.map((line, index) => ({ dot: card.dot, ...line, key: card.key + index })) }));
        },

        exceptionalLines(item) {
            // 익셉셔널 강화로 오른 스탯. 네 스탯이 같으면 올스탯, 공/마·HP/MP 가 같으면 묶습니다.
            const ex = item?.raw_options?.exceptional || {};
            const n = key => Number(ex[key] || 0);
            const lines = [];
            const stats = ['str', 'dex', 'int', 'luk'].map(n);
            if (stats.every(v => v === stats[0]) && stats[0] > 0) lines.push(`올스탯 +${stats[0]}`);
            else ['str', 'dex', 'int', 'luk'].forEach(key => { if (n(key)) lines.push(`${this.labelMap[key]} +${n(key)}`); });
            if (n('max_hp') && n('max_hp') === n('max_mp')) lines.push(`최대 HP/MP +${n('max_hp')}`);
            else { if (n('max_hp')) lines.push(`최대 HP +${n('max_hp')}`); if (n('max_mp')) lines.push(`최대 MP +${n('max_mp')}`); }
            if (n('attack_power') && n('attack_power') === n('magic_power')) lines.push(`공/마 +${n('attack_power')}`);
            else { if (n('attack_power')) lines.push(`공격력 +${n('attack_power')}`); if (n('magic_power')) lines.push(`마력 +${n('magic_power')}`); }
            return lines;
        },

        loadFavorites() {
            try {
                const saved = JSON.parse(localStorage.getItem('favorites') || '[]');
                this.favorites = Array.isArray(saved) ? saved.filter(name => typeof name === 'string' && name).slice(0, 10) : [];
            } catch (e) { this.favorites = []; }
        },

        // 있으면 빼고 없으면 넣습니다. 10개가 차면 더 넣지 않고 경고 문구만 띄웁니다.
        toggleFavorite(name) {
            if (!name) return;
            const kept = this.favorites.filter(saved => saved !== name);
            this.favoritesFull = kept.length === this.favorites.length && kept.length >= 10;
            if (this.favoritesFull) return;
            if (kept.length === this.favorites.length) kept.push(name);
            this.favorites = kept;
            try { localStorage.setItem('favorites', JSON.stringify(kept)); } catch (e) { /* 저장 불가(사생활 보호 모드 등) */ }
        },

        init() {
            this.loadFavorites();
            // 창 3개는 휴대폰 뒤로가기로 닫힙니다. 열 때 기록을 하나 쌓고(modalChanged), 뒤로가기(popstate)에 닫습니다.
            window.addEventListener('popstate', () => {
                this.modalInHistory = false;
                this.showDetail = this.showHelp = this.planOpen = false;
            });
            this.$watch('showDetail || showHelp || planOpen', open => this.modalChanged(open));
        },

        // 창(아이템 상세 · 검진 안내 · 예산 계획)이 열리고 닫힐 때. 창은 x-teleport 로 body 에 그려 $root 밖에 있습니다.
        // 열린 동안 뒤 화면은 스크롤을 잠그고 inert 로 꺼서 Tab 초점이 창 안에만 머뭅니다
        // (Pines modal 의 x-trap.inert.noscroll 이 하는 일을 플러그인 없이 브라우저 기능으로).
        modalChanged(open) {
            document.body.style.overflow = open ? 'hidden' : '';
            this.$root.inert = open;
            if (!open) {
                // 버튼·Esc 로 닫았으면 열 때 쌓은 기록을 되돌립니다. 뒤로가기로 닫힌 경우는 이미 빠져 있습니다 (popstate)
                if (this.modalInHistory) { this.modalInHistory = false; history.back(); }
                return this.modalOpener?.focus?.({ preventScroll: true });  // 닫으면 열기 전 자리로
            }
            // 기록을 쌓았는지는 history.state 가 아니라 여기서 기억합니다: 새로고침하면 state 는 남고 쌓은 기록은 의미가 없어집니다
            history.pushState({ meculatorModal: true }, '');
            this.modalInHistory = true;
            this.modalOpener = document.activeElement;
            // x-show 는 갱신 중에 건 requestAnimationFrame 에서 보이게 하므로, 갱신이 끝난 뒤에 건 것이라야 그다음에 옵니다
            this.$nextTick(() => requestAnimationFrame(() => {
                const dialog = [...document.querySelectorAll('[role="dialog"]')].find(el => el.getClientRects().length);
                (dialog?.querySelector('[data-autofocus]') || dialog)?.focus({ preventScroll: true });
            }));
        },

        openItemDetail(item) {
            this.selectedItem = item;
            this.showDetail = true;
        },

        closeDetail() {
            this.showDetail = false;
        },

        getSafeValue(val) {
            return Number(val) || 0;
        },

        getTotalStat(item, key) {
            if (!item || !item.raw_options) return 0;
            const b = this.getSafeValue(item.raw_options.base?.[key]);
            const a = this.getSafeValue(item.raw_options.add?.[key]);
            const e = this.getSafeValue(item.raw_options.etc?.[key]);
            const s = this.getSafeValue(item.raw_options.starforce?.[key]);
            const ex = this.getSafeValue(item.raw_options.exceptional?.[key]);
            return b + a + e + s + ex;
        },

        formatTotalStat(item, key, label) {
            const total = this.getTotalStat(item, key);
            return label.includes('%') ? total + '%' : total;
        },

        getGrades() {
            // 서버가 페이지에 심어 둔 컷오프. 진단 응답에 같은 값이 있으면 그것을 우선합니다.
            return this.report?.grades || window.MECULATOR_GRADES || {};
        },

        pickTier(bands, value, fallback) {
            const hit = (bands || []).find(([min, , exclusive]) => exclusive ? value > min : value >= min);
            return hit ? hit[1] : fallback;
        },

        getBorderColor(score) {
            const grades = this.getGrades();
            const tier = this.pickTier(grades.card_highlight, score, grades.card_highlight_default || 'none');
            return CARD_CLASS[tier] || CARD_CLASS.none;
        },

        getGradeColor(grade) {
            if (!grade) return '#475569';
            if (grade.includes('레전드리') || grade.includes('레전더리')) return '#b2e52c';
            if (grade.includes('유니크')) return '#ffb900';
            if (grade.includes('에픽')) return '#a855f7';
            if (grade.includes('레어')) return '#3b82f6';
            return '#475569';
        },

        getOptionLineColor(optText, itemLevel, isWse, fallbackGrade, isAdditional = false) {
            if (!optText) return '#475569';

            const isMatch = (keywords) => keywords.some(k =>
                Array.isArray(k) ? k.every(word => optText.includes(word)) : optText.includes(k)
            );

            if (isWse) {
                if (isMatch(['+13%', '+12%', '올스탯 +10%', '올스탯 +9%', '공격력 +32', '마력 +32', '방어율 무시 +45%', '방어율 무시 +40%', '방어율 무시 +35%', '보스 몬스터 데미지 +45%', '보스 몬스터 데미지 +40%', '보스 몬스터 데미지 +35%'])) return '#b2e52c';
                if (isMatch(['+10%', '+9%', '올스탯 +7%', '올스탯 +6%', '방어율 무시 +30%', '보스 몬스터 데미지 +30%'])) return '#ffb900';
                if (isMatch(['+7%', '+6%', '크리티컬 확률 +9%', '크리티컬 확률 +8%', '올스탯 +4%', '올스탯 +3%', '370의 HP 회복', '195의 MP 회복', '방어율 무시 +20%', '방어율 무시 +15%'])) return '#a855f7';
                if (isMatch(['+13', '+12', '+125', '+120', '+4%', '+3%', '크리티컬 확률 +5%', '크리티컬 확률 +4%', '올스탯 +6', '올스탯 +5', '250의 HP 회복', '125의 MP 회복', '7레벨 중독'])) return '#3b82f6';
            }
            else if (isAdditional) {
                if (isMatch(['+21', '+20', '+375', '+360', '공격력 +17', '공격력 +16', '마력 +17', '마력 +16', 'STR +9%', 'DEX +9%', 'INT +9%', 'LUK +9%', 'STR +8%', 'DEX +8%', 'INT +8%', 'LUK +8%', '최대 HP +12%', '최대 HP +11%', '올스탯 +7%', '올스탯 +6%', '크리티컬 데미지', ['9레벨 당', '+2'], '재사용 대기시간 -1초', '메소', '아이템 드롭률'])) return '#b2e52c';
                if (isMatch(['+19', '+18', '+315', '+300', '공격력 +15', '공격력 +14', '마력 +15', '마력 +14', '+7%', '+6%', '최대 HP +9%', '최대 HP +8%', '올스탯 +5%', ['9레벨 당', '+1'], '+20%'])) return '#ffb900';
                if (isMatch(['+15', '+14', '+195', '+180', '방어력 +150', '방어력 +120', '공격력 +12', '공격력 +11', '마력 +12', '마력 +11', '이동속도 +9', '이동속도 +8', '점프력 +9', '+5%', '+4%', '최대 HP +6%', '최대 HP +5%', '올스탯 +3%', '올스탯 +2%'])) return '#a855f7';
                if (isMatch(['+11', '+10', '+125', '+100', '방어력 +125', '방어력 +100', '공격력 +10', '마력 +10', '+3%', '+2%', '올스탯 +4', '올스탯 +3'])) return '#3b82f6';
            }
            else {
                if (isMatch(['+13%', '+12%', '올스탯 +10%', '올스탯 +9%', '크리티컬 데미지 +8%', '데미지의 20% 무시', '데미지의 40% 무시', '무적시간 +3초', '재사용 대기시간', '메소 획득량', '아이템 드롭률'])) return '#b2e52c';
                if (isMatch(['+10%', '+9%', '올스탯 +7%', '올스탯 +6%', '+34', '+32', '무적시간 +2초', '반사', '회복 스킬 효율 +30%', '샤프 아이즈', '헤이스트'])) return '#ffb900';
                if (isMatch(['+7%', '+6%', '올스탯 +4%', '올스탯 +3%', '방어력 +7%', '방어력 +6%', '100의 HP 회복', '95의 HP 회복'])) return '#a855f7';
                if (isMatch(['+13', '+12', '+125', '+120', '이동속도 +9', '이동속도 +8', '올스탯 +6', '올스탯 +5', '+4%', '+3%'])) return '#3b82f6';
            }

            return this.getGradeColor(fallbackGrade);
        },

        unrecognizedLabel(reason) {
            return { other_stat: '다른 직업 스탯', ignored: '점수 제외', unsupported: '미지원' }[reason] || reason;
        },

        unrecognizedBadgeClass(reason) {
            return reason === 'unsupported'
                ? 'bg-amber-500/20 text-amber-300 border border-amber-400/40'
                : 'bg-neutral-700/60 text-neutral-400 border border-neutral-600';
        }
    }));
});
