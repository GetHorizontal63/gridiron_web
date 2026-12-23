/* Draft room, laid out like ESPN's and Sleeper's: a clock bar (who's on the clock, the countdown, your auto-pick), a
   ticker of every pick, then tabs for Players, Queue, Board (Round view / Roster view), Pick History and Rules, with a
   roster and position limits alongside. Polls the server every 2 seconds; the server owns the clock (this page only
   counts down what it was told) and re-checks every pick. */
(function () {
    'use strict';
    const { h, mount, get, post, put, del, panel, fmtTime, emptyBox, toast, run, posBadge, confirmDialog, nflTag } = FFL;

    const POSITIONS = ['QB', 'RB', 'WR', 'TE', 'D/ST', 'K', 'P', 'HC'];
    const FILTERS = [['', 'All'], ['QB', 'QB'], ['RB', 'RB'], ['WR', 'WR'], ['TE', 'TE'], ['FLEX', 'FLEX'], ['D/ST', 'D/ST'], ['K', 'K'], ['P', 'P'], ['HC', 'HC']];
    const SLOT_ORDER = ['QB', 'RB', 'WR', 'TE', 'FLEX', 'D/ST', 'K', 'P', 'HC', 'BE'];
    const TABS = [['players', 'Players'], ['rankings', 'My Rankings'], ['queue', 'Queue'], ['board', 'Board'], ['history', 'Pick History'], ['rules', 'Rules']];
    const RANK_POS = [['', 'Overall'], ['QB', 'QB'], ['RB', 'RB'], ['WR', 'WR'], ['TE', 'TE'], ['D/ST', 'D/ST'], ['K', 'K'], ['P', 'P'], ['HC', 'HC']];
    const posKey = (p) => String(p || '').replace('/', '');
    const fmtClock = (s) => s === null || s === undefined ? '--:--' : String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(Math.floor(s % 60)).padStart(2, '0');
    const fmt1 = (n) => n === null || n === undefined ? '–' : Number(n).toLocaleString(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
    const lastName = (n) => { const p = String(n || '').split(' '); return p.length > 1 ? p.slice(1).join(' ') : n; };
    const firstName = (n) => { const p = String(n || '').split(' '); return p.length > 1 ? p[0] : ''; };

    // opts.onPlayer(p): what a click on a player does (My Team opens its player modal); returns stop() for the poll timers
    async function room(ctx, body, opts) {
        opts = opts || {};
        const id = ctx.leagueId, L = ctx.league;
        const base = `/api/leagues/${id}/draft`;
        let d = null;                    // last state from the server
        let skew = 0;                    // server clock minus this browser's clock, ms
        let picksSeen = -1;
        let tab = FFL.store.get('ffl.draft.tab') || 'players';
        let boardView = FFL.store.get('ffl.draft.board') || 'round';
        let rosterTeam = null;           // team shown in the roster column (default: yours)
        const filters = { q: '', position: '' };
        let pool = [], poolLimit = 100, poolMore = false, poolBusy = false;
        let timer = null, ticker = null;

        const el = {
            clock: h('div', { class: 'dr-clockbar' }), strip: h('div', { class: 'dr-strip' }), settings: h('div', { class: 'dr-settings', role: 'dialog', 'aria-label': 'Draft settings', hidden: true }),
            tabs: h('div', { class: 'dr-tabs', role: 'tablist' }), main: h('div', { class: 'dr-main' }), side: h('aside', { class: 'dr-side' }),
            picks: h('aside', { class: 'dr-picks' }),
        };
        const clockText = h('div', { class: 'dr-time' }, '--:--');

        // -- loading ---------------------------------------------------------------------------------------------------

        const made = (s) => s.picks.filter((p) => p.player).length;
        const stop = () => { clearInterval(timer); clearInterval(ticker); document.removeEventListener('keydown', onKey); document.removeEventListener('mousedown', onDown); };
        // a player's name: opens the player modal when the host page gives one
        // a whole row opens the player's details (its buttons, inputs and drag grip keep their own jobs)
        const rowOpen = (p, cls) => {
            const a = { class: [cls, p && opts.onPlayer ? 'dr-row-open' : ''].filter(Boolean).join(' ') };
            if (p && opts.onPlayer) a.onclick = (e) => { if (!e.target.closest('button, input, select, a, label, .grip')) opts.onPlayer(p, actionsFor(p)); };
            return a;
        };
        const pname = (p) => opts.onPlayer ? h('button', { type: 'button', class: 'pname dr-plink', onclick: () => opts.onPlayer(p, actionsFor(p)) }, p.name) : h('span', { class: 'pname' }, p.name);
        // the modal's buttons for a player: Draft when you (or the commissioner) are on the clock, and the queue toggle
        function actionsFor(p) {
            if (!d || d.status === 'complete' || d.picks.some((x) => x.player && x.player.player_id === p.player_id)) return [];
            const qIds = d.my_queue.map((q) => q.player_id), inQ = qIds.includes(p.player_id), out = [];
            if (canPick()) out.push({ label: 'Draft', kind: 'primary', run: () => draft(null, p) });
            if (d.my_team_id) out.push({ label: inQ ? 'Remove from queue' : 'Add to queue', run: () => setQueue(inQ ? qIds.filter((x) => x !== p.player_id) : qIds.concat(p.player_id)) });
            return out;
        }
        const teamOf = (tid) => d.order.find((o) => o.team_id === tid);
        const n = () => d.order.length;
        const pickLabel = (p) => p.round + '.' + String(((p.pick_no - 1) % n()) + 1).padStart(2, '0');
        const isMine = (tid) => tid === d.my_team_id;
        const canPick = () => d && d.status === 'live' && d.on_the_clock && (isMine(d.on_the_clock.team_id) || ctx.isCommish);

        async function poll() {
            try {
                const next = await get(base);
                skew = new Date(next.server_time).getTime() - Date.now();
                const sig = (s) => [s.status, made(s), JSON.stringify(s.my_queue), JSON.stringify(s.order), s.rounds,
                    s.on_the_clock && s.on_the_clock.pick_no, JSON.stringify(s.my_auto_pick), JSON.stringify(s.autodraft), s.seconds_per_pick].join('|');
                const changed = !d || sig(next) !== sig(d);
                d = next;
                if (rosterTeam === null) rosterTeam = d.my_team_id || (d.order[0] && d.order[0].team_id);
                drawClock();
                if (changed) { drawStrip(); drawSetup(); drawSide(); drawPicks(); }
                if (made(d) !== picksSeen) { picksSeen = made(d); await loadPool(); }   // redraws the main area
                else if (changed) drawMain();
                if (d.status === 'complete') stop();
            } catch (e) {
                if (e.status === 404 && /no draft/i.test(e.message)) { stop(); noDraft(); return; }
                if (e.status === 0) { mount(el.clock, h('div', { class: 'banner bad' }, e.message)); return; }
                FFL.fail(e);
            }
        }

        async function loadPool() {
            // the server sends at most 200 players a request, so longer lists come in pages
            const fetchRows = async (extra) => {
                let out = [];
                while (out.length < poolLimit + 1) {
                    const size = Math.min(200, poolLimit + 1 - out.length);
                    const got = (await get(`${base}/players?${new URLSearchParams({ limit: size, offset: out.length, ...(filters.q ? { q: filters.q } : {}), ...extra })}`)).players;
                    out = out.concat(got);
                    if (got.length < size) break;
                }
                return out;
            };
            let rows;
            if (filters.position === 'FLEX') {
                // FLEX: the league's FLEX positions together, in overall order
                const all = await Promise.all(String(L.flex_positions || 'RB,WR,TE').split(',').map((x) => fetchRows({ position: x })));
                rows = all.flat().sort((a, b) => (a.overall_rank || 1e9) - (b.overall_rank || 1e9) || a.name.localeCompare(b.name));
            } else {
                rows = await fetchRows(filters.position ? { position: filters.position } : {});
            }
            poolMore = rows.length > poolLimit;
            pool = rows.slice(0, poolLimit);
            drawMain();
        }

        function noDraft() {
            mount(el.clock); mount(el.strip); mount(el.tabs); mount(el.side);
            el.clock.className = el.strip.className = '';
            el.side.hidden = true;
            el.tabs.hidden = true;
            const layout = el.main.closest('.dr-layout');
            if (layout) layout.classList.add('single');
            if (ctx.isCommish && L.status === 'predraft') {
                const rounds = h('input', { type: 'number', min: 1, max: 30, value: L.roster_slots.filter((s) => s.slot !== 'IR').reduce((a, s) => a + s.count, 0) });
                const secs = h('input', { type: 'number', min: 10, max: 3600, value: 90 });
                const when = h('input', { type: 'datetime-local' });
                mount(el.main, panel('Set up the draft', h('div', { class: 'stack' },
                    h('p', { class: 'muted' }, 'A snake draft: the order reverses every round. When a manager runs out of time the clock picks for them (their queue first, then the best player available).'),
                    h('div', { class: 'form-grid' }, h('label', { class: 'field' }, 'Rounds', rounds), h('label', { class: 'field' }, 'Seconds per pick', secs),
                        h('label', { class: 'field' }, 'Draft time (optional)', when)),
                    h('div', {}, h('button', { class: 'btn primary', type: 'button', onclick: (e) => run(e.target, async () => {
                        await post(base, { rounds: Number(rounds.value), seconds_per_pick: Number(secs.value), scheduled_at: when.value ? new Date(when.value).toISOString() : null });
                        window.location.reload();
                    }) }, 'Create draft')))));
            } else if (L.status === 'in_season' || L.status === 'complete') {
                mount(el.main, panel('Draft', emptyBox('This season is under way.' + (ctx.isCommish ? ' Start next season from Manage League to set up a new draft.' : ''))));
            } else {
                mount(el.main, panel('Draft', emptyBox('The commissioner hasn\'t set up the draft yet.')));
            }
            if (ctx.teamId && L.status === 'predraft') el.main.appendChild(panel('My Rankings', rankingsView()));
        }

        // -- my rankings: your own pre-draft board, overall and by position (the auto-pick uses it after your queue) -----------

        const rk = { list: null, custom: false, pos: '', saving: null, box: null };
        function rankingsView() {
            const box = h('div', { class: 'stack gap-sm dr-rk' }, h('div', { class: 'hp-loading' }, 'Loading your rankings...'));
            rk.box = box;
            (rk.list ? Promise.resolve() : loadRankings()).then(drawRankings).catch((e) => mount(box, emptyBox(e.message || String(e))));
            return box;
        }
        async function loadRankings() {
            const r = await get(`/api/leagues/${id}/draft/rankings`);
            rk.list = r.players; rk.custom = r.custom;
        }
        function saveRankings() {
            clearTimeout(rk.saving);
            rk.saving = setTimeout(async () => {
                try { const r = await put(`/api/leagues/${id}/draft/rankings`, { player_ids: rk.list.map((p) => p.player_id) }); rk.list = r.players; rk.custom = true; drawRankings(); if (d) await poll(); }
                catch (e) { FFL.fail(e); }
            }, 400);
        }
        // move inside the current view: the overall view moves the player; a position view only swaps places among that
        // position's players, so the other positions keep their overall spots
        function moveRanked(from, to) {
            const view = rk.list.filter((p) => !rk.pos || p.position === rk.pos);
            if (to < 0 || to >= view.length || from === to) return;
            const order = view.slice(); const [m] = order.splice(from, 1); order.splice(to, 0, m);
            if (!rk.pos) rk.list = order;
            else { let i = 0; rk.list = rk.list.map((p) => p.position === rk.pos ? order[i++] : p); }
            const seen = {};
            rk.list.forEach((p, i) => { p.rank = i + 1; seen[p.position] = (seen[p.position] || 0) + 1; p.pos_rank = seen[p.position]; });
            drawRankings(); saveRankings();
        }
        function drawRankings() {
            if (!rk.box) return;
            const view = rk.list.filter((p) => !rk.pos || p.position === rk.pos);
            const seg = h('div', { class: 'dr-seg' }, RANK_POS.map(([v, l]) => h('button', { type: 'button', class: v === rk.pos ? 'on' : '', onclick: () => { rk.pos = v; drawRankings(); } }, l)));
            const reset = h('button', { class: 'btn small', type: 'button', disabled: !rk.custom, onclick: (e) => run(e.target, async () => {
                if (!(await confirmDialog('Go back to the league\'s default ranking? Your order is cleared.', 'Reset', true))) return;
                const r = await del(`/api/leagues/${id}/draft/rankings`); rk.list = r.players; rk.custom = false; drawRankings(); if (d) await poll(); }) }, 'Reset to default');
            let dragFrom = null;
            const rows = view.map((p, i) => {
                const num = h('input', { type: 'number', class: 'dr-rk-num', min: 1, max: view.length, value: i + 1, 'aria-label': 'Rank',
                    onchange: (e) => moveRanked(i, Math.max(1, Math.min(view.length, Number(e.target.value) || i + 1)) - 1) });
                const tr = h('tr', { draggable: 'true', ...rowOpen(p, p.drafted ? 'dr-rk-gone' : '') },
                    h('td', { class: 'num' }, num),
                    h('td', { class: 'num muted' }, rk.pos ? (p.rank) : (p.position + p.pos_rank)),
                    h('td', { class: 'hp-left dr-rk-pl' }, posBadge(p.position), ' ', pname(p), h('span', { class: 'muted small' }, ' ' + (p.nfl_team || 'FA') + (p.drafted ? ' · drafted' : ''))),
                    h('td', { class: 'num' }, fmt1(p.pts_per_season)), h('td', { class: 'num' }, fmt1(p.avg_per_game)), h('td', { class: 'num muted' }, fmt1(p.games_per_season)),
                    h('td', { class: 'num muted' }, p.default_rank || '–'),
                    h('td', { class: 'num nowrap' },
                        h('button', { class: 'btn tiny', type: 'button', disabled: i === 0, onclick: () => moveRanked(i, 0) }, 'Top'), ' ',
                        h('button', { class: 'btn tiny', type: 'button', disabled: i === 0, onclick: () => moveRanked(i, i - 1) }, '↑'), ' ',
                        h('button', { class: 'btn tiny', type: 'button', disabled: i === view.length - 1, onclick: () => moveRanked(i, i + 1) }, '↓')));
                tr.addEventListener('dragstart', () => { dragFrom = i; tr.classList.add('dragging'); });
                tr.addEventListener('dragend', () => tr.classList.remove('dragging'));
                tr.addEventListener('dragover', (e) => { e.preventDefault(); tr.classList.add('drop-over'); });
                tr.addEventListener('dragleave', () => tr.classList.remove('drop-over'));
                tr.addEventListener('drop', (e) => { e.preventDefault(); if (dragFrom !== null) moveRanked(dragFrom, i); dragFrom = null; });
                return tr;
            });
            const table = FFL.tableOf([{ label: 'Rank', num: true, w: '72px' }, { label: rk.pos ? 'Overall' : 'Pos', num: true, w: '60px' }, 'Player',
                { label: 'Pts/Szn', num: true, w: '70px' }, { label: 'Avg/G', num: true, w: '62px' }, { label: 'G/Szn', num: true, w: '62px' },
                { label: 'League', num: true, w: '64px' }, { label: '', w: '128px' }], rows);
            table.classList.add('dr-scroll', 'dr-poolwrap');
            mount(rk.box,
                h('div', { class: 'dr-filters' }, seg, h('span', { class: 'dr-rk-state muted small' }, rk.custom ? 'Your order' : 'League default'), reset),
                view.length ? table : emptyBox('Nobody at this position.'));
        }

        // -- clock bar ------------------------------------------------------------------------------------------------------

        function secondsLeft() {
            if (!d || !d.on_the_clock) return null;
            if (d.status === 'live') return Math.max((new Date(d.on_the_clock.deadline).getTime() - (Date.now() + skew)) / 1000, 0);
            return d.on_the_clock.seconds_left;
        }

        function tick() {
            const s = d.status === 'setup' ? d.seconds_per_pick : secondsLeft();
            clockText.textContent = fmtClock(s);
            el.clock.classList.toggle('low', d.status === 'live' && s !== null && s <= 10);
        }

        function ctlButton(label, path, cls) {
            return h('button', { class: 'btn small ' + (cls || ''), type: 'button', onclick: (e) => run(e.target, async () => { await post(`${base}/${path}`); await poll(); }) }, label);
        }

        async function undo(e) {
            if (!(await confirmDialog('Take back the most recent pick? The clock restarts for that pick.', 'Undo pick', true))) return;
            await run(e.target, async () => { const r = await post(`${base}/undo`); toast('Pick ' + r.undone + ' undone', 'good'); await poll(); });
        }

        function drawClock() {
            const oc = d.on_the_clock;
            const mineOn = oc && isMine(oc.team_id) && d.status === 'live';
            const t = oc ? teamOf(oc.team_id) : null;
            el.clock.className = 'dr-clockbar' + (mineOn ? ' mine' : '') + (d.status === 'paused' ? ' paused' : '');
            let headline;
            if (d.status === 'setup') headline = d.scheduled_at ? 'Draft starts ' + fmtTime(d.scheduled_at) : 'Waiting for the commissioner to start the draft';
            else if (d.status === 'complete') headline = 'The draft is complete';
            else if (d.status === 'paused') headline = 'Draft paused · ' + (t ? t.name : '') + ' is up';
            else headline = mineOn ? 'You are on the clock!' : 'On the clock: ' + (t ? t.name : '');
            const ctl = [];
            if (ctx.isCommish) {
                if (d.status === 'setup') ctl.push(ctlButton('Start draft', 'start', 'primary'));
                if (d.status === 'live') ctl.push(ctlButton('Pause', 'pause'));
                if (d.status === 'paused') ctl.push(ctlButton('Resume', 'resume', 'primary'));
                if (d.status === 'live' || d.status === 'paused') ctl.push(h('button', { class: 'btn small danger', type: 'button', onclick: undo }, 'Undo pick'));
            }
            const auto = d.my_auto_pick;
            mount(el.clock,
                h('div', { class: 'dr-cb-left' },
                    h('div', { class: 'dr-cb-round' }, oc ? 'Round ' + oc.round : d.status === 'complete' ? 'Final' : 'Round 1'),
                    h('div', { class: 'dr-cb-pick' }, oc ? 'Pick ' + pickLabel(oc) + ' · #' + oc.pick_no + ' of ' + d.picks.length : d.rounds + ' rounds · ' + n() + ' teams')),
                h('div', { class: 'dr-cb-mid' },
                    h('div', { class: 'dr-cb-head' }, headline),
                    d.status !== 'complete' ? clockText : null,
                    auto && d.status !== 'complete' ? h('div', { class: 'dr-cb-auto' }, 'Your auto pick would be ', h('b', {}, auto.name + ', ' + auto.position + (auto.nfl_team ? ', ' + auto.nfl_team : ''))) : null),
                h('div', { class: 'dr-cb-right' }, ctl, d.status === 'complete' ? h('a', { class: 'btn small primary', href: FFL.pageUrl('lineup.html') }, 'Go to My Team') : null));
            tick();
        }

        // -- pick ticker -----------------------------------------------------------------------------------------------------

        function drawStrip() {
            el.strip.className = 'dr-strip';
            const cards = [];
            const cur = d.on_the_clock ? d.on_the_clock.pick_no : null;
            let curEl = null;
            for (const p of d.picks) {
                if ((p.pick_no - 1) % n() === 0) cards.push(h('div', { class: 'dr-tk-round' }, h('span', {}, 'Round'), h('b', {}, p.round)));
                const t = teamOf(p.team_id);
                const isCur = p.pick_no === cur;
                let card;
                if (p.player) {
                    card = h('div', { class: 'dr-tk pc-' + posKey(p.player.position) + (isMine(p.team_id) ? ' me' : '') + (opts.onPlayer ? ' dr-open' : ''), title: p.player.name + ' – ' + (t ? t.name : ''),
                        onclick: opts.onPlayer ? ((pl) => () => opts.onPlayer(pl, actionsFor(pl)))(p.player) : null },
                        h('div', { class: 'dr-tk-top' }, (firstName(p.player.name) ? firstName(p.player.name).charAt(0) + '. ' : '') + lastName(p.player.name)),
                        h('div', { class: 'dr-tk-mid' }, posBadge(p.player.position), h('span', { class: 'muted' }, p.player.nfl_team || '')),
                        h('div', { class: 'dr-tk-team' }, t ? t.name : ''));
                } else {
                    card = h('div', { class: 'dr-tk open' + (isCur ? ' cur' : '') + (isMine(p.team_id) ? ' me' : '') },
                        h('div', { class: 'dr-tk-top' }, 'Pick ' + (((p.pick_no - 1) % n()) + 1) + ' (' + p.pick_no + ')'),
                        isCur && canPick() ? h('div', { class: 'dr-tk-mid' }, h('button', { class: 'btn tiny primary', type: 'button', onclick: () => setTab('players') }, 'Make pick'))
                            : h('div', { class: 'dr-tk-mid' }, t && t.logo ? h('img', { src: FFL.asset(t.logo), alt: '', class: 'dr-tk-logo' }) : null),
                        h('div', { class: 'dr-tk-team' }, t ? t.name : ''));
                }
                if (isCur) curEl = card;
                cards.push(card);
            }
            mount(el.strip, h('div', { class: 'dr-strip-track' }, cards));
            // keep the pick on the clock in view, with a few picks of history to its left
            const anchor = curEl || (d.status === 'complete' ? cards[cards.length - 1] : null);
            if (anchor) requestAnimationFrame(() => { el.strip.scrollLeft = Math.max(anchor.offsetLeft - 3 * anchor.offsetWidth, 0); });
        }

        // -- commissioner setup ---------------------------------------------------------------------------------------------

        // -- settings: the gear in the page's top bar opens this panel at the window's top right ----------------------------
        // your autodraft, the draft order, the rounds and pick clock; the commissioner also edits the order and settings
        // (before the draft starts) and can put any team on autodraft
        let settingsOpen = false, form = null;   // form: rounds / seconds the commissioner has typed but not saved
        const GEAR_BTN = opts.settingsButton || null;
        const XICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/></svg>';
        function openSettings(on) {
            settingsOpen = on;
            el.settings.hidden = !on;
            if (GEAR_BTN) { GEAR_BTN.setAttribute('aria-expanded', String(on)); GEAR_BTN.classList.toggle('on', on); }
            if (on) drawSetup();
        }
        if (GEAR_BTN) GEAR_BTN.onclick = () => openSettings(!settingsOpen);
        const onKey = (e) => { if (e.key === 'Escape' && settingsOpen) openSettings(false); };
        const onDown = (e) => { if (settingsOpen && !el.settings.contains(e.target) && !(GEAR_BTN && GEAR_BTN.contains(e.target)) && !e.target.closest('.modal, .toast, [role=dialog]:not(.dr-settings)')) openSettings(false); };
        document.addEventListener('keydown', onKey);
        document.addEventListener('mousedown', onDown);

        const toggle = (on, label, onChange) => h('button', { type: 'button', class: 'dr-switch' + (on ? ' on' : ''), role: 'switch', 'aria-checked': String(on), 'aria-label': label,
            onclick: (e) => run(e.currentTarget, () => onChange(!on)) }, h('span', {}));
        const setAuto = async (tid, on) => { await put(`${base}/teams/${tid}/autodraft`, { on }); await poll(); };

        function drawSetup() {
            if (!settingsOpen || !d) return;
            const setup = d.status === 'setup', editing = ctx.isCommish && setup, live = d.status !== 'complete';
            const order = d.order.map((o) => o.team_id), auto = new Set(d.autodraft || []);
            const sec = (title, body, action) => h('section', { class: 'dr-set-sec' }, h('div', { class: 'dr-set-sh' }, h('h4', {}, title), action || null), body);
            const parts = [];
            if (d.my_team_id && live) {
                parts.push(sec('Autodraft', h('div', { class: 'dr-set-row' }, h('span', {}, 'Pick for me automatically'),
                    h('b', { class: 'dr-set-state' }, auto.has(d.my_team_id) ? 'On' : 'Off'), toggle(auto.has(d.my_team_id), 'Autodraft', (on) => setAuto(d.my_team_id, on)))));
            }
            const orderRows = d.order.map((o, i) => h('div', { class: 'dr-set-row dr-set-team' + (isMine(o.team_id) ? ' me' : '') },
                h('span', { class: 'dr-set-n' }, i + 1), h('span', { class: 'dr-set-tm' }, FFL.teamCell(o, { owner: false })),
                ctx.isCommish && live ? h('span', { class: 'dr-set-auto' + (auto.has(o.team_id) ? ' on' : '') }, 'Auto') : (auto.has(o.team_id) ? h('span', { class: 'dr-set-auto on' }, 'Auto') : null),
                ctx.isCommish && live ? toggle(auto.has(o.team_id), 'Autodraft for ' + o.name, (on) => setAuto(o.team_id, on)) : null,
                editing ? h('span', { class: 'dr-set-move' },
                    h('button', { class: 'btn tiny', type: 'button', disabled: i === 0, 'aria-label': 'Move up', onclick: () => reorder(order, i, -1) }, '↑'),
                    h('button', { class: 'btn tiny', type: 'button', disabled: i === order.length - 1, 'aria-label': 'Move down', onclick: () => reorder(order, i, 1) }, '↓')) : null));
            parts.push(sec('Draft order', h('div', { class: 'dr-set-list' }, orderRows),
                editing ? h('button', { class: 'btn small', type: 'button', onclick: (e) => run(e.target, async () => { await post(`${base}/randomize`, {}); await poll(); }) }, 'Randomize') : null));
            if (editing) {
                // the start time shows in this browser's local time; the draft starts by itself then (the server's clock)
                const local = (iso) => { if (!iso) return ''; const t = new Date(iso); return new Date(t.getTime() - t.getTimezoneOffset() * 60000).toISOString().slice(0, 16); };
                form = form || { rounds: d.rounds, secs: d.seconds_per_pick, when: local(d.scheduled_at) };
                const rounds = h('input', { type: 'number', min: 1, max: 30, value: form.rounds, oninput: () => { form.rounds = rounds.value; } });
                const secs = h('input', { type: 'number', min: 10, max: 3600, value: form.secs, oninput: () => { form.secs = secs.value; } });
                const when = h('input', { type: 'datetime-local', value: form.when, oninput: () => { form.when = when.value; } });
                const clear = h('button', { class: 'btn small', type: 'button', disabled: !form.when, onclick: () => { form.when = ''; when.value = ''; clear.disabled = true; } }, 'Clear');
                when.addEventListener('input', () => { clear.disabled = !when.value; });
                parts.push(sec('Settings', h('div', { class: 'stack gap-sm' },
                    h('div', { class: 'form-grid' }, h('label', { class: 'field' }, 'Rounds', rounds), h('label', { class: 'field' }, 'Seconds per pick', secs)),
                    h('label', { class: 'field' }, 'Start time', h('div', { class: 'dr-set-when' }, when, clear)),
                    h('div', {}, h('button', { class: 'btn', type: 'button', onclick: (e) => run(e.target, async () => {
                        const body = { rounds: Number(rounds.value), seconds_per_pick: Number(secs.value) };
                        if (when.value) body.scheduled_at = new Date(when.value).toISOString(); else body.clear_scheduled_at = true;
                        await put(`${base}/settings`, body); form = null; toast('Settings saved', 'good'); await poll();
                    }) }, 'Save settings')))));
            } else {
                parts.push(sec('Settings', h('div', { class: 'dr-set-facts' },
                    h('div', {}, h('span', {}, 'Rounds'), h('b', {}, d.rounds + ' (' + d.picks.length + ' picks)')),
                    h('div', {}, h('span', {}, 'Pick clock'), h('b', {}, d.seconds_per_pick + ' seconds')),
                    d.scheduled_at ? h('div', {}, h('span', {}, 'Starts'), h('b', {}, fmtTime(d.scheduled_at))) : null)));
            }
            const keep = el.settings.querySelector('.dr-set-body'), top = keep ? keep.scrollTop : 0;
            mount(el.settings,
                h('div', { class: 'dr-set-h' }, h('b', {}, 'Draft settings'), h('button', { type: 'button', class: 'dr-set-x', 'aria-label': 'Close', onclick: () => openSettings(false) }, html(XICON))),
                h('div', { class: 'dr-set-body' }, parts));
            el.settings.querySelector('.dr-set-body').scrollTop = top;
        }

        async function reorder(order, i, dir) {
            const o = order.slice(); [o[i], o[i + dir]] = [o[i + dir], o[i]];
            try { await put(`${base}/order`, { team_ids: o }); await poll(); } catch (e) { FFL.fail(e); }
        }

        // -- tabs ------------------------------------------------------------------------------------------------------------

        function setTab(k) { tab = k; FFL.store.set('ffl.draft.tab', k); drawMain(); }

        function drawTabs() {
            mount(el.tabs, TABS.map(([k, label]) => h('button', { type: 'button', role: 'tab', class: 'dr-tab' + (k === tab ? ' active' : ''), onclick: () => setTab(k) },
                label, k === 'queue' && d.my_queue.length ? h('span', { class: 'dr-count' }, d.my_queue.length) : null)));
        }

        function drawMain() {
            if (!d) return;
            drawTabs();
            const views = { players: playersView, rankings: () => rankingsView(), queue: queueView, board: boardView === 'roster' ? rosterBoard : roundBoard, history: historyView, rules: rulesView };
            const keep = document.activeElement && document.activeElement.classList && document.activeElement.classList.contains('dr-search');
            const scrollers = [...el.main.querySelectorAll('.dr-scroll')].map((x) => [x.scrollLeft, x.scrollTop]);
            // every view is a column (.stack) so its last box can reach the bottom of the window (my-team.css)
            const view = (views[tab] || playersView)();
            mount(el.main, view.classList.contains('stack') ? view : h('div', { class: 'stack' }, view));
            [...el.main.querySelectorAll('.dr-scroll')].forEach((x, i) => { if (scrollers[i]) { x.scrollLeft = scrollers[i][0]; x.scrollTop = scrollers[i][1]; } });
            if (keep) { const s = el.main.querySelector('.dr-search'); if (s) { s.focus(); s.setSelectionRange(s.value.length, s.value.length); } }
        }

        // -- players -----------------------------------------------------------------------------------------------------------

        async function draft(b, p) {
            const forTeam = ctx.isCommish && !isMine(d.on_the_clock.team_id) ? ' for ' + teamOf(d.on_the_clock.team_id).name : '';
            if (!(await confirmDialog('Draft ' + p.name + ' (' + p.position + (p.nfl_team ? ', ' + p.nfl_team : '') + ')' + forTeam + '?', 'Draft'))) return;
            await run(b, async () => { await post(`${base}/pick`, { player_id: p.player_id }); toast(p.name + ' drafted', 'good'); await poll(); });
        }

        async function setQueue(ids) {
            try { const r = await put(`${base}/teams/${d.my_team_id}/queue`, { player_ids: ids }); d.my_queue = r.queue; drawMain(); }
            catch (e) { FFL.fail(e); }
        }

        function playersView() {
            const inQ = new Set(d.my_queue.map((q) => q.player_id));
            const qIds = d.my_queue.map((q) => q.player_id);
            const search = h('input', { type: 'search', class: 'dr-search', placeholder: 'Search players', value: filters.q, 'aria-label': 'Search players' });
            let t = null;
            search.addEventListener('input', () => { clearTimeout(t); t = setTimeout(() => { filters.q = search.value.trim(); poolLimit = 100; loadPool().catch(FFL.fail); }, 250); });
            const seg = h('div', { class: 'dr-seg' }, FILTERS.map(([v, l]) => h('button', { type: 'button', class: v === filters.position ? 'on' : '',
                onclick: () => { filters.position = v; poolLimit = 100; loadPool().catch(FFL.fail); } }, l)));
            const rows = pool.map((p) => h('tr', rowOpen(p, inQ.has(p.player_id) ? 'queued' : ''),
                h('td', { class: 'num muted' }, p.overall_rank || '–'),
                h('td', { class: 'hp-left dr-rk-pl' }, posBadge(p.position), ' ', pname(p), h('span', { class: 'muted small' }, ' ' + (p.nfl_team || 'FA')),
                    p.injury_status && !/ACTIVE/i.test(p.injury_status) ? h('span', { class: 'inj' + (/QUEST|DOUBT/i.test(p.injury_status) ? ' q' : '') }, String(p.injury_status).replace(/_/g, ' ').slice(0, 3)) : null),
                h('td', { class: 'num muted' }, p.pos_rank ? p.position + p.pos_rank : '–'),
                h('td', { class: 'num' }, fmt1(p.pts_per_season)),
                h('td', { class: 'num' }, fmt1(p.avg_per_game)),
                h('td', { class: 'num muted' }, fmt1(p.games_per_season)),
                h('td', { class: 'num' }, p.points === null || p.points === undefined ? '–' : (p.score > 0 ? '+' : '') + fmt1(p.score)),
                h('td', { class: 'num nowrap' },
                    d.my_team_id && d.status !== 'complete' ? h('button', { class: 'btn tiny', type: 'button', title: inQ.has(p.player_id) ? 'Remove from queue' : 'Add to queue',
                        onclick: () => setQueue(inQ.has(p.player_id) ? qIds.filter((x) => x !== p.player_id) : qIds.concat(p.player_id)) },
                    inQ.has(p.player_id) ? '− Queue' : '+ Queue') : null, ' ',
                    canPick() ? h('button', { class: 'btn tiny primary', type: 'button', onclick: (e) => draft(e.target, p) }, 'Draft') : null)));
            const table = FFL.tableOf([{ label: 'Rk', num: true, w: '44px' }, 'Player', { label: 'Pos rk', num: true, w: '60px' },
                { label: 'Pts/Szn', num: true, w: '70px' }, { label: 'Avg/G', num: true, w: '62px' }, { label: 'G/Szn', num: true, w: '62px' }, { label: 'Value', num: true, w: '62px' },
                { label: '', w: '150px' }], rows);
            table.classList.add('dr-scroll', 'dr-poolwrap');
            table.querySelector('table').classList.add('dr-pool');
            // the next 100 players load as the list nears its end
            table.addEventListener('scroll', () => {
                if (!poolMore || poolBusy || table.scrollTop + table.clientHeight < table.scrollHeight - 400) return;
                poolBusy = true; poolLimit += 100;
                loadPool().catch(FFL.fail).finally(() => { poolBusy = false; });
            });
            return h('div', { class: 'stack gap-sm' },
                h('div', { class: 'dr-filters' }, search, seg),
                pool.length ? table : emptyBox('No players match.'));
        }

        // -- queue -------------------------------------------------------------------------------------------------------------

        function queueView() {
            if (!d.my_team_id) return emptyBox('Only managers have a queue.');
            const ids = d.my_queue.map((q) => q.player_id);
            if (!ids.length) return emptyBox('Your queue is empty.');
            let dragFrom = null;
            const rows = d.my_queue.map((q, i) => {
                const tr = h('tr', { draggable: 'true', ...rowOpen(q) },
                    h('td', { class: 'num muted' }, h('span', { class: 'grip' }, '⠇⠇'), ' ', i + 1),
                    h('td', { class: 'hp-left' }, pname(q)),
                    h('td', {}, posBadge(q.position)), h('td', {}, nflTag(q.nfl_team)),
                    h('td', { class: 'num nowrap' },
                        h('button', { class: 'btn tiny', type: 'button', disabled: i === 0, onclick: () => { const x = ids.slice(); [x[i], x[i - 1]] = [x[i - 1], x[i]]; setQueue(x); } }, '↑'), ' ',
                        h('button', { class: 'btn tiny', type: 'button', disabled: i === ids.length - 1, onclick: () => { const x = ids.slice(); [x[i], x[i + 1]] = [x[i + 1], x[i]]; setQueue(x); } }, '↓'), ' ',
                        h('button', { class: 'btn tiny danger', type: 'button', onclick: () => setQueue(ids.filter((x) => x !== q.player_id)) }, 'Remove'), ' ',
                        canPick() && isMine(d.on_the_clock.team_id) ? h('button', { class: 'btn tiny primary', type: 'button', onclick: (e) => draft(e.target, q) }, 'Draft') : null));
                tr.addEventListener('dragstart', () => { dragFrom = i; tr.classList.add('dragging'); });
                tr.addEventListener('dragend', () => tr.classList.remove('dragging'));
                tr.addEventListener('dragover', (e) => { e.preventDefault(); tr.classList.add('drop-over'); });
                tr.addEventListener('dragleave', () => tr.classList.remove('drop-over'));
                tr.addEventListener('drop', (e) => { e.preventDefault(); if (dragFrom === null || dragFrom === i) return; const x = ids.slice(); const [m] = x.splice(dragFrom, 1); x.splice(i, 0, m); setQueue(x); });
                return tr;
            });
            const table = FFL.tableOf([{ label: '#', num: true, w: '64px' }, 'Player', { label: 'Pos', w: '58px' }, { label: 'Team', w: '78px' }, { label: '', w: '250px' }], rows);
            table.classList.add('dr-scroll', 'dr-poolwrap');
            table.querySelector('table').classList.add('dr-queue');
            return h('div', { class: 'stack gap-sm' }, table);
        }

        // -- board: round view and roster view ---------------------------------------------------------------------------

        function boardSwitch() {
            return h('div', { class: 'dr-seg dr-boardseg' }, [['round', 'Round view'], ['roster', 'Roster view']].map(([k, l]) =>
                h('button', { type: 'button', class: k === boardView ? 'on' : '', onclick: () => { boardView = k; FFL.store.set('ffl.draft.board', k); drawMain(); } }, l)));
        }

        function boardHead() {
            return d.order.map((o) => h('div', { class: 'dr-bh' + (isMine(o.team_id) ? ' me' : '') + (d.on_the_clock && d.on_the_clock.team_id === o.team_id ? ' cur' : ''), title: o.name },
                o.logo ? h('img', { src: FFL.asset(o.logo), alt: '' }) : null, h('span', {}, o.name)));
        }

        function playerCell(label, p, extra) {
            const pl = p && p.player;
            const open = pl && opts.onPlayer ? { onclick: () => opts.onPlayer(pl, actionsFor(pl)), role: 'button', tabindex: '0' } : {};
            return h('div', { class: 'dr-cell' + (pl ? ' pc-' + posKey(pl.position) : '') + (pl && opts.onPlayer ? ' dr-open' : '') + (extra || ''), ...open },
                h('div', { class: 'dr-cell-top' }, h('span', {}, pl ? pl.position : label.slot || ''), h('span', {}, label.pick || '')),
                pl ? h('div', { class: 'dr-cell-name' }, h('span', {}, firstName(pl.name)), h('b', {}, lastName(pl.name))) : h('div', { class: 'dr-cell-name' }),
                pl ? h('div', { class: 'dr-cell-foot' }, (pl.nfl_team || '') + (p.auto ? ' · auto' : '')) : null);
        }

        function roundBoard() {
            const cols = n();
            const grid = h('div', { class: 'dr-board', style: { gridTemplateColumns: `repeat(${cols}, 150px)` } }, boardHead());
            const byNo = {}; for (const p of d.picks) byNo[p.pick_no] = p;
            for (let r = 1; r <= d.rounds; r++) {
                for (let c = 0; c < cols; c++) {
                    const slot = r % 2 ? c : cols - 1 - c;               // snake: even rounds run right to left
                    const p = byNo[(r - 1) * cols + slot + 1];
                    if (!p) { grid.appendChild(h('div', { class: 'dr-cell' })); continue; }
                    const cur = d.on_the_clock && d.on_the_clock.pick_no === p.pick_no;
                    grid.appendChild(playerCell({ pick: pickLabel(p) }, p, (cur ? ' cur' : '') + (isMine(p.team_id) ? ' me' : '')));
                }
            }
            return h('div', { class: 'stack gap-sm' }, boardSwitch(), h('div', { class: 'dr-board-wrap dr-scroll' }, grid));
        }

        function rosterBoard() {
            const cols = n();
            const grid = h('div', { class: 'dr-board', style: { gridTemplateColumns: `52px repeat(${cols}, 150px)` } }, h('div', { class: 'dr-bh dr-slothead' }), boardHead());
            const pickOf = {}; for (const p of d.picks) if (p.player) pickOf[p.player.player_id] = p;
            const placed = {};                                   // team -> slot -> [pick]
            for (const o of d.order) {
                placed[o.team_id] = {};
                for (const e of (d.rosters[String(o.team_id)] || [])) {
                    const p = pickOf[e.player_id];
                    if (p) (placed[o.team_id][e.slot] = placed[o.team_id][e.slot] || []).push(p);
                }
                for (const s of Object.values(placed[o.team_id])) s.sort((a, b) => a.pick_no - b.pick_no);
            }
            for (const slot of SLOT_ORDER) {
                for (let i = 0; i < (d.slots[slot] || 0); i++) {
                    grid.appendChild(h('div', { class: 'dr-slotlabel' }, slot === 'BE' ? 'BN' : slot));
                    for (const o of d.order) {
                        const p = (placed[o.team_id][slot] || [])[i];
                        grid.appendChild(playerCell({ slot: slot === 'BE' ? 'BN' : slot, pick: p ? pickLabel(p) : '' }, p, isMine(o.team_id) ? ' me' : ''));
                    }
                }
            }
            return h('div', { class: 'stack gap-sm' }, boardSwitch(), h('div', { class: 'dr-board-wrap dr-scroll' }, grid));
        }

        // -- pick history ---------------------------------------------------------------------------------------------------

        // every pick made, newest first, as the roster and free-agent pages' player cards: his headshot, the card shaded
        // with his NFL team's colour and that team's logo as a watermark behind it
        const FC = window.FT && FT.core;
        const html = (s) => { const t = document.createElement('template'); t.innerHTML = s.trim(); return t.content.firstChild; };
        function pickCard(p) {
            const t = teamOf(p.team_id), pl = p.player, nc = FC && pl.nfl_team ? FC.nflColor(pl.nfl_team) : '';
            const card = h('div', rowOpen(pl, 'dr-hc' + (isMine(p.team_id) ? ' me' : '')),
                pl.nfl_team && FC ? html(`<span class="dr-hc-wm" aria-hidden="true"><img src="${FC.nflSrc(pl.nfl_team)}" alt="" loading="lazy" onerror="this.remove()"></span>`) : null,
                h('div', { class: 'dr-hc-pick' }, h('b', {}, pickLabel(p)), h('span', {}, '#' + p.pick_no)),
                FC ? html(FC.headshot(pl.player_id, pl.nfl_team, 'dr-hc-head mtd-head')) : null,
                h('div', { class: 'dr-hc-who' }, pname(pl), h('small', {}, [pl.position, pl.nfl_team || 'FA'].filter(Boolean).join(' · '))),
                h('div', { class: 'dr-hc-team' }, t ? FFL.teamCell(t, { owner: false }) : ''),
                h('div', { class: 'dr-hc-end' }, p.auto ? h('span', { class: 'pill warn' }, 'Auto') : null,
                    h('span', { class: 'muted small' }, p.picked_at ? new Date(p.picked_at).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' }) : '')));
            if (nc) card.style.setProperty('--nc', nc);
            return card;
        }
        function historyView() {
            const done = d.picks.filter((p) => p.player).reverse();
            if (!done.length) return emptyBox('No picks yet.');
            return h('div', { class: 'stack' }, h('div', { class: 'dr-hcs dr-scroll' }, done.map(pickCard)));
        }

        // -- rules -----------------------------------------------------------------------------------------------------------

        function rulesView() {
            const slotText = SLOT_ORDER.filter((s) => d.slots[s]).map((s) => d.slots[s] + ' ' + (s === 'BE' ? 'bench' : s)).join(', ');
            const lim = Object.entries(d.position_limits).map(([p, x]) => p + ' ' + x).join(', ');
            return h('div', { class: 'stack' }, h('div', { class: 'grid cols-2' },
                panel('This draft', h('div', { class: 'stack gap-sm small' },
                    h('div', {}, h('b', {}, 'Format: '), 'snake – the order reverses every round'),
                    h('div', {}, h('b', {}, 'Rounds: '), d.rounds + ' (' + d.picks.length + ' picks)'),
                    h('div', {}, h('b', {}, 'Pick clock: '), d.seconds_per_pick + ' seconds'),
                    d.scheduled_at ? h('div', {}, h('b', {}, 'Scheduled: '), fmtTime(d.scheduled_at)) : null,
                    h('div', {}, h('b', {}, 'Roster: '), slotText),
                    h('div', {}, h('b', {}, 'Position limits: '), lim || 'none'))),
                panel('Auto pick', h('div', { class: 'stack gap-sm small' },
                    h('p', {}, 'When the clock runs out, the team\'s queue is used first: the first queued player who is still available and fits the roster.'),
                    h('p', {}, 'With an empty queue, the best-ranked player who fits is taken. Late in the draft it only takes positions the team still needs to fill a starting slot, so nobody finishes without a kicker.'),
                    h('p', {}, 'The commissioner can pause the draft, pick for any team, and undo the last pick.')))));
        }

        // -- roster column ----------------------------------------------------------------------------------------------------

        function drawSide() {
            if (!d.order.length) { mount(el.side); return; }
            const sel = h('select', { 'aria-label': 'Team', onchange: () => { rosterTeam = Number(sel.value); drawSide(); } },
                d.order.map((o) => h('option', { value: o.team_id, selected: o.team_id === rosterTeam }, o.name + (isMine(o.team_id) ? ' (you)' : ''))));
            const pickOf = {}; for (const p of d.picks) if (p.player) pickOf[p.player.player_id] = p;
            const entries = (d.rosters[String(rosterTeam)] || []).map((e) => ({ ...e, pick: pickOf[e.player_id] })).filter((e) => e.pick);
            const rows = [];
            for (const slot of SLOT_ORDER) {
                const here = entries.filter((e) => e.slot === slot).sort((a, b) => a.pick.pick_no - b.pick.pick_no);
                for (let i = 0; i < (d.slots[slot] || 0); i++) {
                    const e = here[i];
                    rows.push(h('tr', rowOpen(e && e.pick.player), h('td', {}, h('span', { class: 'slot-tag' + (slot === 'BE' ? ' bench' : '') }, slot === 'BE' ? 'BN' : slot)),
                        e ? h('td', { class: 'hp-left' }, pname(e.pick.player), h('span', { class: 'muted small' }, ' ' + (e.pick.player.nfl_team || '')))
                            : h('td', { class: 'hp-left muted' }, 'Empty'),
                        h('td', { class: 'num muted small' }, e ? pickLabel(e.pick) : '')));
                }
            }
            const have = {}; for (const e of entries) have[e.position] = (have[e.position] || 0) + 1;
            const limits = POSITIONS.map((p) => h('div', { class: 'dr-lim' + (d.position_limits[p] !== undefined && (have[p] || 0) >= d.position_limits[p] ? ' full' : '') },
                h('span', {}, p), h('b', {}, (have[p] || 0) + '/' + (d.position_limits[p] === undefined ? '–' : d.position_limits[p]))));
            mount(el.side,
                panel('Roster', h('div', { class: 'stack gap-sm' }, h('div', { class: 'dr-teamsel' }, sel),
                    FFL.tableOf([{ label: 'Slot', w: '64px' }, 'Player', { label: 'Pick', num: true, w: '52px' }], rows))),
                panel('Position limits', h('div', { class: 'dr-lims' }, limits)));
        }

        // -- picks column: every pick made, newest first (like ESPN's) -------------------------------------------------------

        // rounds the manager opened or closed by hand; otherwise the round being picked is open and earlier ones are closed
        const pickRoundOpen = {};
        const CHEVRON = '<svg class="dr-rh-chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>';
        function drawPicks() {
            if (!d.order.length) { mount(el.picks); return; }
            const done = d.picks.filter((p) => p.player).reverse();
            const pickCard = (p) => {
                const t = teamOf(p.team_id);
                // the pick history's player card, smaller: headshot, NFL team shade and logo watermark
                const pl = p.player, nc = FC && pl.nfl_team ? FC.nflColor(pl.nfl_team) : '';
                const card = h('div', rowOpen(pl, 'dr-pk' + (isMine(p.team_id) ? ' me' : '')),
                    pl.nfl_team && FC ? html(`<span class="dr-hc-wm" aria-hidden="true"><img src="${FC.nflSrc(pl.nfl_team)}" alt="" loading="lazy" onerror="this.remove()"></span>`) : null,
                    FC ? html(FC.headshot(pl.player_id, pl.nfl_team, 'dr-pk-head mtd-head')) : null,
                    h('div', { class: 'dr-pk-txt' },
                        h('div', { class: 'dr-pk-top' }, pname(pl), posBadge(pl.position), h('span', { class: 'muted small' }, pl.nfl_team || '')),
                        h('div', { class: 'dr-pk-sub' }, 'R' + p.round + ', P' + (((p.pick_no - 1) % n()) + 1) + ' · ' + (t ? t.name : '') + (p.auto ? ' · Auto' : ''))));
                if (nc) card.style.setProperty('--nc', nc);
                return card;
            };
            // a header for each round that has picks, newest round first; click it to collapse or expand the round
            const rounds = [...new Set(done.map((p) => p.round))], latest = rounds[0];
            const list = done.length ? h('div', { class: 'dr-picklist' }, rounds.map((r) => {
                const picks = done.filter((p) => p.round === r), open = pickRoundOpen[r] !== undefined ? pickRoundOpen[r] : r === latest;
                return h('section', { class: 'dr-rgroup' + (open ? ' open' : '') },
                    h('button', { type: 'button', class: 'dr-rh', 'aria-expanded': String(open), onclick: () => { pickRoundOpen[r] = !open; drawPicks(); } },
                        html(CHEVRON), h('b', {}, 'Round ' + r), h('span', {}, picks.length + ' of ' + n() + ' picks')),
                    open ? h('div', { class: 'dr-rbody' }, picks.map(pickCard)) : null);
            })) : h('p', { class: 'muted small' }, 'No picks yet.');
            const body = () => el.picks.querySelector('.hp-panel-body'), keep = body() ? body().scrollTop : 0;
            mount(el.picks, panel('Picks', list));
            body().scrollTop = keep;
        }

        // -- start --------------------------------------------------------------------------------------------------------------

        // the round and the clock sit in a box at the top of the left column, above the roster (gridiron.css)
        mount(body, h('div', { class: 'dr' }, el.strip, el.settings, h('div', { class: 'dr-layout' },
            h('div', { class: 'dr-leftcol' }, el.clock, el.side), h('div', { class: 'dr-left' }, el.tabs, el.main), el.picks)));
        await poll();
        if (d) { timer = setInterval(poll, 2000); ticker = setInterval(() => { if (d) tick(); }, 250); }
        return stop;
    }
    window.FFL_DRAFT = { room };
    if (document.body.dataset.page === 'draft') FFL.boot({ active: 'draft', title: 'Draft Room', hero: false }, room);
})();
