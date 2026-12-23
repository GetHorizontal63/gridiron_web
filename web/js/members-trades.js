/* Trades: build an offer with any number of teams, answer offers, vote to veto during the review period, and the
   commissioner's approve / veto. In the builder, drag a player onto another team to send him there, or onto one of that
   team's players to swap the two; tapping a player does the same without dragging (phones). Open with
   ?with=<team id>[,<team id>] to start an offer with those teams (the trade buttons on My Team and the manager pages). */
(function () {
    'use strict';
    const { h, mount, get, post, fmtTime, emptyBox, toast, run, posBadge, confirmDialog, modal } = FFL;

    const STATUS = { proposed: ['Waiting for answers', 'blue'], accepted: ['In review', 'warn'], executed: ['Completed', 'good'],
        declined: ['Declined', ''], cancelled: ['Cancelled', ''], vetoed: ['Vetoed', 'bad'], failed: ['Failed', 'bad'] };
    const ANSWER = { proposer: ['Proposed', 'blue'], pending: ['Waiting', 'warn'], accepted: ['Accepted', 'good'], declined: ['Declined', 'bad'] };
    const MAX_TEAMS = 6;
    const SLOT_ORDER = ['QB', 'RB', 'WR', 'TE', 'FLEX', 'D/ST', 'K', 'P', 'HC', 'BE', 'IR'];

    // the trade page: drawn by its own page (pages/members/trades.html) and mounted by My Team (FFL_TRADES.render).
    // opts.with: team ids to start an offer with (else ?with= on the page's own URL)
    async function render(ctx, body, opts) {
        opts = opts || {};
        const qWith = opts.with != null ? String(opts.with) : FFL.qs('with'), qNew = opts.new != null ? opts.new : FFL.qs('new');
        const id = ctx.leagueId, L = ctx.league, mine = ctx.teamId;
        const teams = await FFL.loadTeams();
        const tmap = FFL.teamMap(teams);
        const open = L.status === 'in_season';
        const settings = await get(`/api/leagues/${id}/transaction-settings`);
        const name = (tid) => (tmap[tid] ? tmap[tid].name : 'Team');
        const logo = (tid, cls) => (tmap[tid] && tmap[tid].logo ? h('img', { src: FFL.asset(tmap[tid].logo), alt: '', class: cls || 'tr-logo' }) : h('span', { class: cls || 'tr-logo' }));
        const canTrade = !!(mine && open);
        let filter = canTrade && (qWith || qNew) ? 'new' : 'foryou';
        let lastDue = 0;
        const builderBox = h('div', {});
        const list = h('div', { class: 'stack' });

        // == trade analysis (shared by the builder and the trade cards) ======================================================

        const analysisCache = {};

        function fetchAnalysis(pids) {
            const key = pids.slice().sort((a, b) => a - b).join(',');
            if (!analysisCache[key]) analysisCache[key] = post(`/api/leagues/${id}/trade-analysis`, { player_ids: pids }).catch((e) => { delete analysisCache[key]; throw e; });
            return analysisCache[key];
        }

        const f1 = (n) => (n === null || n === undefined ? '–' : Number(n).toFixed(1));
        const signed = (n) => (n > 0 ? '+' : '') + Number(n).toFixed(1);

        function weekTip(w) {
            if (w.bye) return 'Bye';
            const where = (w.home ? 'vs ' : 'at ') + w.opp;
            const league = 'league-wide, ' + w.opp + ' gives up ' + Math.round((w.league_factor - 1) * 100) + '% vs. the average at this position (' + w.league_games + ' games)';
            return where + ': ' + (w.source === 'player' ? 'he has averaged ' + w.vs_avg + ' in ' + w.vs_games + ' game' + (w.vs_games > 1 ? 's' : '') + ' against them; ' : 'no games against them; ') + league;
        }

        /** moves: {player id: {from, to}}. Team totals (what each team gets minus what it gives) and a week-by-week table. */
        function analysisView(data, moves, parties) {
            const byId = {}; for (const p of data.players) byId[p.player_id] = p;
            const teamsBox = h('div', { class: 'ta-teams' }, parties.map((tid) => {
                let gets = 0, gives = 0, reg = 0, po = 0;
                for (const [pid, m] of Object.entries(moves)) {
                    const p = byId[pid];
                    if (!p) continue;
                    if (m.to === tid) { gets += p.rest_of_season; reg += p.regular; po += p.playoffs; }
                    if (m.from === tid) { gives += p.rest_of_season; reg -= p.regular; po -= p.playoffs; }
                }
                const net = gets - gives;
                return h('div', { class: 'ta-team' + (tid === mine ? ' me' : '') },
                    h('div', { class: 'ta-team-head' }, logo(tid), h('b', {}, name(tid))),
                    h('div', { class: 'ta-net ' + (net > 0.05 ? 'good' : net < -0.05 ? 'bad' : '') }, signed(net)),
                    h('div', { class: 'ta-sub' }, 'Gets ' + f1(gets) + ' · gives ' + f1(gives) + ' projected pts'),
                    h('div', { class: 'ta-sub' }, 'Regular season ' + signed(reg) + ' · playoffs ' + signed(po)));
            }));
            const weeks = data.players.length ? data.players[0].weeks.map((w) => w.week) : [];
            const cols = [h('col', { style: { width: '230px' } }), h('col', { style: { width: '120px' } }), ...['64px', '64px', '64px', '64px', '64px'].map((w) => h('col', { style: { width: w } })),
                ...weeks.map(() => h('col', { style: { width: '58px' } }))];
            const head = h('tr', {}, h('th', { class: 'hp-left' }, 'Player'), h('th', { class: 'hp-left' }, 'Moves'),
                h('th', { class: 'num', title: 'This season: points per game' }, 'Avg'), h('th', { class: 'num', title: 'Projected points per game before matchups' }, 'Rate'),
                h('th', { class: 'num', title: 'Projected points for the rest of the season' }, 'ROS'), h('th', { class: 'num', title: 'Rest of the regular season' }, 'Reg'), h('th', { class: 'num', title: 'Playoff weeks' }, 'PO'),
                weeks.map((w) => h('th', { class: 'ta-wh' + (w > data.regular_season_weeks ? ' po' : '') }, 'Wk ' + w)));
            const rows = Object.entries(moves).map(([pid, m]) => {
                const p = byId[pid];
                if (!p) return null;
                return h('tr', {},
                    h('td', { class: 'hp-left' }, h('div', { class: 'ta-player' }, posBadge(p.position), h('span', { class: 'pname' }, p.name),
                        p.injury_status && !/ACTIVE/i.test(p.injury_status) ? h('span', { class: 'inj' + (/QUEST|DOUBT/i.test(p.injury_status) ? ' q' : '') }, String(p.injury_status).replace(/_/g, ' ').slice(0, 3)) : null)),
                    h('td', { class: 'hp-left muted small' }, (tmap[m.from] ? tmap[m.from].abbrev : '') + ' → ' + (tmap[m.to] ? tmap[m.to].abbrev : '')),
                    h('td', { class: 'num', title: p.season.games + ' games this season' + (p.last_season_avg !== null ? '; ' + p.last_season_avg + ' per game last season' : '') }, f1(p.season.avg)),
                    h('td', { class: 'num' }, f1(p.rate)),
                    h('td', { class: 'num ta-ros' }, f1(p.rest_of_season)), h('td', { class: 'num' }, f1(p.regular)), h('td', { class: 'num' }, f1(p.playoffs)),
                    p.weeks.map((w) => h('td', { class: 'ta-wk' + (w.bye ? ' bye' : w.factor >= 1.08 ? ' easy' : w.factor <= 0.92 ? ' hard' : '') + (w.playoffs ? ' po' : '') + (w.source === 'player' ? ' own' : ''), title: weekTip(w) },
                        w.bye ? h('span', { class: 'ta-opp' }, 'BYE') : [h('span', { class: 'ta-opp' }, (w.home ? '' : '@') + w.opp), h('b', {}, f1(w.proj))])));
            });
            return h('div', { class: 'ta' },
                teamsBox,
                h('div', { class: 'ta-scroll' }, h('table', { class: 'hp-table fixed ta-table' }, h('colgroup', {}, cols), h('thead', {}, head), h('tbody', {}, rows))),
                h('p', { class: 'ta-legend small muted' },
                    h('span', { class: 'ta-key easy' }), 'easier matchup ', h('span', { class: 'ta-key hard' }), 'tougher matchup ', h('span', { class: 'ta-key own' }), 'based on his own games against that team · ',
                    'Estimates from this league\'s scoring: this season\'s points per game blended with last season\'s, adjusted for how each opponent has done against the position across the league (and against him, when he has played them). Hover a week for details.'));
        }

        // == the list of trades ===============================================================================================

        const myAnswerDue = (t) => t.status === 'proposed' && t.parties.some((p) => p.team_id === mine && p.response === 'pending');
        const involves = (t, tid) => t.parties.some((p) => p.team_id === tid);

        async function load() {
            const all = await get(`/api/leagues/${id}/trades`);
            const active = (t) => t.status === 'proposed' || t.status === 'accepted';
            const shown = { foryou: all.filter(myAnswerDue), active: all.filter(active), mine: all.filter((t) => involves(t, mine)), all }[filter];
            lastDue = all.filter(myAnswerDue).length;
            drawTabs();
            showView();
            if (filter === 'new') return;
            const empty = { foryou: 'Nothing is waiting for your answer.', active: 'No trades in progress.', mine: 'You haven\'t been in any trades yet.', all: 'No trades yet.' }[filter];
            mount(list, shown.length ? shown.map(card) : emptyBox(empty));
        }

        function drawTabs() {
            const items = [...(canTrade ? [['new', 'New trade']] : []), ['foryou', 'Waiting on you' + (lastDue ? ' (' + lastDue + ')' : '')],
                ['active', 'In progress'], ['mine', 'My trades'], ['all', 'All trades']];
            mount(document.getElementById('head-tabs'), FFL.tabs(items, filter, (k) => {
                filter = k;
                if (k === 'new') { if (!B.parties.length) openBuilder([]); else { showView(); drawTabs(); } }
                else load().catch(FFL.fail);
            }));
        }

        /** Only the chosen tab's view is on the page: the trade builder, or one list of trades. */
        function showView() {
            builderBox.hidden = filter !== 'new';
            list.hidden = filter === 'new';
        }

        async function act(btn, path, msg, confirmText) {
            if (confirmText && !(await confirmDialog(confirmText, 'Yes', true))) return;
            await run(btn, async () => {
                const r = await post(`/api/leagues/${id}/trades/${path}`);
                const extra = r && r.waiting ? '. On hold: ' + r.waiting
                    : r && r.status === 'failed' ? '. It failed: ' + (r.reason || '')
                        : r && r.waiting_on && r.waiting_on.length ? ' – still waiting on ' + r.waiting_on.map(name).join(', ') : '';
                toast(msg + extra, r && (r.waiting || r.status === 'failed') ? 'bad' : 'good');
                await load();
            });
        }

        /** Room on a roster for a trade: players outside IR after it (minus drops) against the lineup + bench spots. IR spots
            only hold injured players, so they don't count as room. Returns how many players over that is. */
        function overBy(entries, slots, outIds, incoming, drops) {
            const active = Object.entries(slots).filter(([slot]) => slot !== 'IR').reduce((a, [, n]) => a + n, 0);
            const staying = entries.filter((e) => e.slot !== 'IR' && !outIds.has(e.player_id) && !(drops && drops.has(e.player_id))).length;
            return staying + incoming - active;
        }

        const ROOM_PROBLEM = /room|at most|spots|roster/i;

        /** Accept for `tid`. If the trade would leave that roster over the limit (or the server says it would), choose who
            to drop first. */
        async function acceptFlow(btn, t, tid) {
            const r = await run(btn, () => get(`/api/leagues/${id}/teams/${tid}/roster`));
            if (!r) return;
            const outIds = new Set(t.items.filter((i) => i.from_team_id === tid).map((i) => i.player_id));
            const incoming = t.items.filter((i) => i.to_team_id === tid).length;
            const need = overBy(r.entries, r.slots, outIds, incoming);
            const label = tid === mine ? 'Accepted' : 'Accepted for ' + name(tid);
            if (need > 0) { dropPicker(t, tid, r, outIds, need, null, label); return; }
            btn.disabled = true;
            try {
                const res = await post(`/api/leagues/${id}/trades/${t.id}/accept?team_id=${tid}`);
                const gone = (res.cancelled_trades || []).length;
                toast(label + (res.waiting ? '. ' + res.waiting : res.waiting_on && res.waiting_on.length ? ' – still waiting on ' + res.waiting_on.map(name).join(', ') : '')
                    + (gone ? '. ' + gone + ' other offer' + (gone > 1 ? 's' : '') + ' with these players ' + (gone > 1 ? 'were' : 'was') + ' cancelled.' : ''), 'good');
                await load();
            } catch (e) {
                if (e.status === 409 && ROOM_PROBLEM.test(e.message)) dropPicker(t, tid, r, outIds, 1, e.message, label);
                else FFL.fail(e);
            } finally { btn.disabled = false; }
        }

        function dropPicker(t, tid, r, outIds, need, why, label) {
            const boxes = r.entries.filter((e) => !outIds.has(e.player_id)).map((e) => {
                const cb = h('input', { type: 'checkbox', value: e.player_id });
                return { cb, el: h('label', { class: 'tb-pick' }, cb, posBadge(e.position), h('b', {}, e.name),
                    h('span', { class: 'muted small' }, (e.nfl_team || '') + ' · ' + (e.slot === 'BE' ? 'Bench' : e.slot === 'IR' ? 'IR' : 'Starting ' + e.slot))) };
            });
            const who = tid === mine ? 'You' : name(tid);
            modal({ title: 'Make room to accept', body: h('div', { class: 'stack gap-sm' },
                why ? h('div', { class: 'banner warn' }, why) : null,
                h('p', {}, who + ' need' + (tid === mine ? '' : 's') + ' to drop ', h('b', {}, (why ? 'at least ' : '') + need + ' player' + (need > 1 ? 's' : '')),
                    ' to fit this trade (IR spots only hold injured players). They go to waivers when the trade goes through.'),
                h('div', { class: 'tb-picks' }, boxes.map((x) => x.el))),
            buttons: [{ label: 'Cancel' }, { label: 'Accept and drop', primary: true, onClick: async () => {
                const drops = boxes.filter((x) => x.cb.checked).map((x) => Number(x.cb.value));
                if (drops.length < need) throw new Error('Choose at least ' + need + ' player' + (need > 1 ? 's' : '') + ' to drop.');
                const res = await post(`/api/leagues/${id}/trades/${t.id}/accept?team_id=${tid}`, { drops });
                const gone = (res.cancelled_trades || []).length;
                toast(label + ' (dropping ' + drops.length + ')' + (res.waiting ? '. ' + res.waiting : '') + (gone ? '. ' + gone + ' other offer' + (gone > 1 ? 's were' : ' was') + ' cancelled.' : ''), 'good');
                await load();
            } }] });
        }

        function card(t) {
            const [label, kind] = STATUS[t.status] || [t.status, ''];
            const amIn = involves(t, mine), amProposer = t.proposer.team_id === mine;
            const multi = t.parties.length > 2;
            const b = (text, path, msg, cls, confirm) => h('button', { class: 'btn small ' + (cls || ''), type: 'button', onclick: (e) => act(e.target, `${t.id}/${path}`, msg, confirm) }, text);
            const btns = [];
            if (t.status === 'proposed') {
                if (myAnswerDue(t)) btns.push(h('button', { class: 'btn small primary', type: 'button', onclick: (e) => acceptFlow(e.target, t, mine) }, 'Accept'), b('Decline', 'decline?team_id=' + mine, 'Declined', '', 'Decline this trade? It ends the offer for every team.'));
                if (amProposer || ctx.isCommish) btns.push(b('Cancel offer', 'cancel', 'Offer cancelled'));
                if (ctx.isCommish) {
                    for (const p of t.parties.filter((x) => x.response === 'pending' && x.team_id !== mine)) {
                        btns.push(h('button', { class: 'btn small', type: 'button', onclick: (e) => acceptFlow(e.target, t, p.team_id) }, 'Accept for ' + p.name));
                    }
                }
            } else if (t.status === 'accepted') {
                if (!amIn) btns.push(b('Vote to veto', 'veto', 'Vote counted', 'danger', 'Vote to veto this trade? It is cancelled if ' + settings.trade_veto_votes + ' members vote against it.'));
                if (ctx.isCommish) btns.push(b('Approve now', 'approve', 'Approved', 'primary'), b('Veto', 'commissioner-veto', 'Vetoed', 'danger', 'Veto this trade?'));
            }
            const sides = t.parties.map((p) => {
                const gets = t.items.filter((i) => i.to_team_id === p.team_id);
                const [al, ak] = ANSWER[p.response] || [p.response, ''];
                return h('div', { class: 'tc-side' + (p.team_id === mine ? ' me' : '') },
                    h('div', { class: 'tc-side-head' }, logo(p.team_id), h('b', {}, p.name), h('span', { class: 'tc-answer ' + ak }, al)),
                    h('div', { class: 'tc-gets-label' }, 'Gets'),
                    gets.length ? gets.map((i) => h('div', { class: 'tc-player' }, posBadge(i.position), h('span', { class: 'pname' }, i.name),
                        h('span', { class: 'muted' }, (i.nfl_team || '') + (multi ? ' · from ' + name(i.from_team_id) : ''))))
                        : h('div', { class: 'tc-player muted' }, 'Nothing'),
                    (t.drops || []).some((d) => d.team_id === p.team_id) ? [h('div', { class: 'tc-gets-label' }, 'Drops'),
                        t.drops.filter((d) => d.team_id === p.team_id).map((d) => h('div', { class: 'tc-player tc-drop' }, posBadge(d.position), h('span', { class: 'pname' }, d.name),
                            h('span', { class: 'muted' }, (d.nfl_team || '') + ' · to waivers')))] : null);
            });
            const box = h('div', { class: 'tc-analysis' });
            const toggle = h('button', { class: 'btn small', type: 'button', onclick: () => {
                if (box.childNodes.length) { mount(box); toggle.textContent = 'Analysis'; return; }
                toggle.textContent = 'Hide analysis';
                mount(box, h('div', { class: 'hp-loading' }, 'Working out projections...'));
                const moves = {}; for (const i of t.items) moves[i.player_id] = { from: i.from_team_id, to: i.to_team_id };
                fetchAnalysis(t.items.map((i) => i.player_id)).then((d) => mount(box, analysisView(d, moves, t.parties.map((p) => p.team_id))))
                    .catch((e) => mount(box, h('div', { class: 'banner bad' }, e.message)));
            } }, 'Analysis');
            btns.unshift(toggle);
            const meta = ['Offered by ' + t.proposer.name, fmtTime(t.proposed_at)];
            if (t.status === 'accepted' && t.review_ends_at) meta.push('review ends ' + fmtTime(t.review_ends_at), 'veto votes ' + t.veto_votes + '/' + settings.trade_veto_votes);
            if (t.executed_at) meta.push('completed ' + fmtTime(t.executed_at));
            return h('article', { class: 'tc' + (myAnswerDue(t) ? ' due' : '') },
                h('header', { class: 'tc-head' },
                    h('div', { class: 'tc-logos' }, t.parties.map((p) => logo(p.team_id, 'tc-logo'))),
                    h('div', { class: 'tc-title' }, t.parties.map((p) => p.name).join('  ⇄  ')),
                    h('span', { class: 'pill ' + kind }, label)),
                h('div', { class: 'tc-sides', style: { gridTemplateColumns: `repeat(${Math.min(t.parties.length, 3)}, minmax(0, 1fr))` } }, sides),
                t.note ? h('div', { class: 'tc-note' }, '“' + t.note + '”') : null,
                t.reason ? h('div', { class: 'tc-note ' + (t.status === 'accepted' ? 'hold' : 'bad') }, (t.status === 'accepted' ? 'On hold: ' : '') + t.reason) : null,
                h('footer', { class: 'tc-foot' }, h('div', { class: 'tc-meta' }, meta.join(' · ')), btns.length ? h('div', { class: 'tc-actions' }, btns) : null),
                box);
        }

        // == the trade builder ================================================================================================

        const B = { parties: [], rosters: {}, caps: {}, picks: {}, drops: new Set(), note: '', choosing: null };   // picks: player id -> {from, to}
        let drag = null;                                                            // {pid, from} while a player is being dragged

        function openBuilder(withIds) {
            if (!mine) { toast('Only managers can propose trades.', 'bad'); return; }
            B.parties = [mine, ...withIds.filter((x) => x !== mine && tmap[x])].slice(0, MAX_TEAMS);
            B.picks = {}; B.drops = new Set(); B.note = ''; B.choosing = null;
            filter = 'new';
            showView();
            drawTabs();
            drawBuilder();
            Promise.all(B.parties.map(loadRoster)).then(drawBuilder).catch(FFL.fail);
            requestAnimationFrame(() => builderBox.scrollIntoView({ behavior: 'smooth', block: 'start' }));
        }

        function closeBuilder(next) {
            B.parties = []; B.picks = {}; B.drops = new Set(); B.choosing = null;
            drawBuilder();
            filter = next || 'foryou';
            load().catch(FFL.fail);
        }

        async function loadRoster(tid) {
            if (!B.rosters[tid]) {
                const r = await get(`/api/leagues/${id}/teams/${tid}/roster`);
                B.rosters[tid] = r.entries;
                B.caps[tid] = r.slots;
            }
        }

        const player = (pid) => { for (const tid of B.parties) { const e = (B.rosters[tid] || []).find((x) => x.player_id === Number(pid)); if (e) return e; } return null; };

        function addParty(tid) {
            if (!tid || B.parties.includes(tid) || B.parties.length >= MAX_TEAMS) return;
            B.parties.push(tid);
            drawBuilder();
            const cols = builderBox.querySelector('.tb-cols');
            if (cols) cols.scrollLeft = cols.scrollWidth;
            loadRoster(tid).then(drawBuilder).catch(FFL.fail);
        }

        function removeParty(tid) {
            B.parties = B.parties.filter((x) => x !== tid);
            for (const [pid, pk] of Object.entries(B.picks)) {
                if (pk.from === tid || pk.to === tid) delete B.picks[pid];
            }
            drawBuilder();
        }

        /** Send a player to a team (back to his own team = take him out of the trade). */
        function send(pid, from, to) {
            if (to === from) delete B.picks[pid];
            else { B.picks[pid] = { from, to }; B.drops.delete(Number(pid)); }
            B.choosing = null;
        }

        /** Drop player X (from team A) on player Y of team B: X goes to B and Y comes to A. */
        function swap(xpid, xfrom, ypid, yteam) {
            send(xpid, xfrom, yteam);
            send(ypid, yteam, xfrom);
        }

        function tap(pid, tid) {
            if (B.drops.has(pid)) { B.drops.delete(pid); drawBuilder(); return; }
            if (B.picks[pid]) { delete B.picks[pid]; B.choosing = null; }
            else if (B.parties.length === 2) send(pid, tid, B.parties.find((x) => x !== tid));
            else B.choosing = B.choosing === pid ? null : pid;
            drawBuilder();
        }

        function draggable(el, pid, from) {
            el.setAttribute('draggable', 'true');
            el.addEventListener('dragstart', (ev) => {
                drag = { pid, from };
                ev.dataTransfer.effectAllowed = 'move';
                try { ev.dataTransfer.setData('text/plain', String(pid)); } catch (x) { /* not needed */ }
                requestAnimationFrame(() => { builderBox.classList.add('tb-dragging'); el.classList.add('dragging'); });
            });
            el.addEventListener('dragend', () => {
                drag = null;
                builderBox.classList.remove('tb-dragging');
                builderBox.querySelectorAll('.drop-on, .swap-on, .dragging').forEach((x) => x.classList.remove('drop-on', 'swap-on', 'dragging'));
            });
        }

        function playerRow(e, tid) {
            const pk = B.picks[e.player_id];
            const out = pk && pk.from === tid;
            const dropped = B.drops.has(e.player_id);
            const dropBtn = tid === mine && !out ? h('button', { type: 'button', class: 'tb-dropbtn' + (dropped ? ' on' : ''), title: dropped ? 'Keep him' : 'Drop him when the trade goes through (to make room)',
                onclick: (ev) => { ev.stopPropagation(); if (dropped) B.drops.delete(e.player_id); else B.drops.add(e.player_id); B.choosing = null; drawBuilder(); } }, dropped ? 'Keep' : 'Drop') : null;
            const row = h('div', { class: 'tb-p' + (out ? ' out' : '') + (dropped ? ' dropped' : '') + (B.choosing === e.player_id ? ' choosing' : ''),
                title: out ? 'Tap to take him out of the trade' : dropped ? 'Dropped with the trade' : 'Drag onto another team, or tap' },
                h('span', { class: 'tb-grip', 'aria-hidden': 'true' }, '⠿'),
                posBadge(e.position),
                h('div', { class: 'tb-name' }, h('b', {}, e.name), h('span', {}, (e.nfl_team || 'FA') + ' · ' + (e.slot === 'BE' ? 'Bench' : e.slot === 'IR' ? 'IR' : 'Starting ' + e.slot))),
                h('div', { class: 'tb-acts' }, out ? h('span', { class: 'tb-to' }, '→ ' + name(pk.to)) : dropped ? h('span', { class: 'tb-to bad' }, 'Dropped') : null, dropBtn));
            row.addEventListener('click', () => tap(e.player_id, tid));
            draggable(row, e.player_id, tid);
            // dropping someone else's player on this one = a swap
            row.addEventListener('dragover', (ev) => {
                if (!drag || drag.from === tid) return;
                ev.preventDefault(); ev.stopPropagation();
                row.classList.add('swap-on');
            });
            row.addEventListener('dragleave', () => row.classList.remove('swap-on'));
            row.addEventListener('drop', (ev) => {
                if (!drag || drag.from === tid) return;
                ev.preventDefault(); ev.stopPropagation();
                swap(drag.pid, drag.from, e.player_id, tid);
                drag = null;
                drawBuilder();
            });
            if (B.choosing !== e.player_id) return row;
            const choices = h('div', { class: 'tb-choose' }, h('span', {}, 'Send to'),
                B.parties.filter((x) => x !== tid).map((x) => h('button', { type: 'button', class: 'btn tiny', onclick: (ev) => { ev.stopPropagation(); send(e.player_id, tid, x); drawBuilder(); } }, name(x))),
                h('button', { type: 'button', class: 'linklike small', onclick: (ev) => { ev.stopPropagation(); B.choosing = null; drawBuilder(); } }, 'Cancel'));
            return h('div', {}, row, choices);
        }

        function incomingRow(pid, pk) {
            const e = player(pid);
            if (!e) return null;
            const row = h('div', { class: 'tb-in-p' }, posBadge(e.position),
                h('div', { class: 'tb-name' }, h('b', {}, e.name), h('span', {}, (e.nfl_team || 'FA') + ' · from ' + name(pk.from))),
                h('button', { type: 'button', class: 'tb-x', title: 'Take him out of the trade', 'aria-label': 'Remove ' + e.name,
                    onclick: () => { delete B.picks[pid]; drawBuilder(); } }, '×'));
            draggable(row, Number(pid), pk.from);
            return row;
        }

        function column(tid) {
            const entries = (B.rosters[tid] || []).slice().sort((a, b) => SLOT_ORDER.indexOf(a.slot) - SLOT_ORDER.indexOf(b.slot) || a.name.localeCompare(b.name));
            const picks = Object.entries(B.picks);
            const gets = picks.filter(([, p]) => p.to === tid), gives = picks.filter(([, p]) => p.from === tid);
            const size = entries.length;
            const drops = tid === mine ? [...B.drops] : [];
            const after = size - gives.length + gets.length - drops.length;
            const over = B.caps[tid] ? overBy(entries, B.caps[tid], new Set(gives.map(([pid]) => Number(pid))), gets.length, tid === mine ? B.drops : null) : 0;
            const idle = B.rosters[tid] && !gets.length && !gives.length;
            const col = h('section', { class: 'tb-col' + (tid === mine ? ' me' : '') },
                h('header', { class: 'tb-col-head' }, logo(tid),
                    h('div', { class: 'tb-col-title' }, h('b', {}, name(tid)), h('span', {}, tid === mine ? 'Your team' : (tmap[tid] && tmap[tid].owner_name) || '')),
                    h('div', { class: 'tb-col-count' + (over > 0 ? ' over' : ''), title: 'Roster size before → after' }, size + ' → ' + after),
                    tid !== mine ? h('button', { type: 'button', class: 'tb-x', title: 'Remove this team', 'aria-label': 'Remove ' + name(tid), onclick: () => removeParty(tid) }, '×') : null),
                h('div', { class: 'tb-in' + (gets.length ? '' : ' empty') },
                    h('div', { class: 'tb-label' }, 'Receives'),
                    gets.length ? gets.map(([pid, p]) => incomingRow(pid, p)) : h('div', { class: 'tb-drop-hint' }, idle ? 'Not in the trade yet – drop a player here' : 'Drop a player here')),
                over > 0 ? h('div', { class: 'tb-over' }, tid === mine ? 'Over the roster limit by ' + over + ': press Drop on ' + (over > 1 ? over + ' players' : 'a player') + ' below.'
                    : 'Over the roster limit by ' + over + ': they choose who to drop when they accept.') : null,
                h('div', { class: 'tb-label tb-roster-label' }, 'Roster'),
                B.rosters[tid] ? h('div', { class: 'tb-roster', dataset: { team: tid } }, entries.map((e) => playerRow(e, tid))) : h('div', { class: 'hp-loading' }, 'Loading roster...'));
            col.addEventListener('dragover', (ev) => { if (!drag) return; ev.preventDefault(); col.classList.add('drop-on'); });
            col.addEventListener('dragleave', (ev) => { if (!col.contains(ev.relatedTarget)) col.classList.remove('drop-on'); });
            col.addEventListener('drop', (ev) => { if (!drag) return; ev.preventDefault(); send(drag.pid, drag.from, tid); drag = null; drawBuilder(); });
            return col;
        }

        const analysisBox = h('div', { class: 'tb-analysis' });
        let analysisTimer = null;

        function refreshAnalysis() {
            clearTimeout(analysisTimer);
            const moves = {}; for (const [pid, p] of Object.entries(B.picks)) moves[pid] = { from: p.from, to: p.to };
            const pids = Object.keys(moves).map(Number);
            if (!pids.length) { mount(analysisBox); return; }
            analysisTimer = setTimeout(() => {
                if (!analysisBox.childNodes.length) mount(analysisBox, h('div', { class: 'hp-loading' }, 'Working out projections...'));
                const parties = B.parties.slice();
                fetchAnalysis(pids).then((d) => {
                    const still = Object.keys(B.picks).map(Number).sort().join(',') === pids.slice().sort().join(',');
                    if (still) mount(analysisBox, h('div', { class: 'tb-label tb-analysis-label' }, 'Trade analysis'), analysisView(d, moves, parties));
                }).catch((e) => mount(analysisBox, h('div', { class: 'banner bad' }, e.message)));
            }, 350);
        }

        function drawBuilder() {
            if (!B.parties.length) { mount(builderBox); builderBox.className = ''; mount(analysisBox); return; }
            // a redraw rebuilds the columns; keep where each roster (and the row of columns) was scrolled to
            const keep = {};
            builderBox.querySelectorAll('.tb-roster').forEach((x) => { keep[x.dataset.team] = x.scrollTop; });
            const colsEl = builderBox.querySelector('.tb-cols');
            const keepLeft = colsEl ? colsEl.scrollLeft : 0;
            builderBox.className = 'tb';
            const addable = teams.filter((t) => !B.parties.includes(t.id));
            const adder = B.parties.length < MAX_TEAMS && addable.length ? h('select', { class: 'tb-add', 'aria-label': 'Add a team', onchange: (e) => addParty(Number(e.target.value)) },
                h('option', { value: '' }, B.parties.length === 1 ? 'Choose a team to trade with' : '+ Add another team'), addable.map((t) => h('option', { value: t.id }, t.name))) : null;
            const picks = Object.entries(B.picks);
            const silent = B.parties.filter((tid) => B.rosters[tid] && !picks.some(([, p]) => p.from === tid || p.to === tid));
            const mineOver = B.caps[mine] ? overBy(B.rosters[mine] || [], B.caps[mine], new Set(picks.filter(([, p]) => p.from === mine).map(([pid]) => Number(pid))),
                picks.filter(([, p]) => p.to === mine).length, B.drops) : 0;
            const ready = B.parties.length >= 2 && picks.length && !silent.length && mineOver <= 0;
            const note = h('input', { type: 'text', class: 'tb-note', maxlength: 200, placeholder: 'Add a message (optional)', value: B.note, oninput: (e) => { B.note = e.target.value; } });
            const sendBtn = h('button', { class: 'btn primary', type: 'button', disabled: !ready, onclick: (e) => run(e.target, async () => {
                const items = picks.map(([pid, p]) => ({ player_id: Number(pid), from_team_id: p.from, to_team_id: p.to }));
                await post(`/api/leagues/${id}/trades`, { from_team_id: mine, items, drops: [...B.drops], note: B.note.trim() || null });
                toast('Offer sent to ' + B.parties.filter((x) => x !== mine).map(name).join(', '), 'good');
                closeBuilder('active');
            }) }, B.parties.length > 2 ? 'Send ' + B.parties.length + '-team offer' : 'Send offer');
            const status = B.parties.length < 2 ? 'Choose a team to trade with.'
                : !picks.length ? 'Drag a player onto another team, or onto one of their players to swap them. Tap a player instead on a phone.'
                    : silent.length ? silent.map(name).join(', ') + (silent.length > 1 ? ' aren\'t' : ' isn\'t') + ' in the trade yet.'
                        : mineOver > 0 ? 'You\'d be over the roster limit by ' + mineOver + ': drop ' + (mineOver > 1 ? mineOver + ' players' : 'a player') + ' to send this.'
                        : picks.length + ' player' + (picks.length > 1 ? 's' : '') + ' moving between ' + B.parties.length + ' teams.';
            mount(builderBox,
                h('header', { class: 'tb-head' },
                    h('h2', {}, B.parties.length > 2 ? B.parties.length + '-team trade' : 'New trade'),
                    adder,
                    h('button', { type: 'button', class: 'linklike small tb-close', onclick: () => closeBuilder() }, 'Close')),
                h('div', { class: 'tb-cols' + (B.parties.length > 3 ? ' scrolls' : ''), style: '--cols:' + Math.min(B.parties.length, 3) }, B.parties.map(column)),
                B.parties.length > 3 ? h('div', { class: 'tb-more small muted' }, 'Scroll sideways for the other ' + (B.parties.length - 3) + ' team' + (B.parties.length > 4 ? 's' : '') + ' →') : null,
                analysisBox,
                h('footer', { class: 'tb-foot' },
                    h('div', { class: 'tb-status' + ((silent.length || mineOver > 0) && picks.length ? ' warn' : '') }, status),
                    note,
                    h('div', { class: 'tb-buttons' }, h('button', { class: 'btn', type: 'button', onclick: () => closeBuilder() }, 'Discard'), sendBtn)));
            builderBox.querySelectorAll('.tb-roster').forEach((x) => { if (keep[x.dataset.team]) x.scrollTop = keep[x.dataset.team]; });
            const newCols = builderBox.querySelector('.tb-cols');
            if (newCols) newCols.scrollLeft = keepLeft;
            refreshAnalysis();
        }

        // == page ===============================================================================================================

        mount(body, h('div', { class: 'stack' },
            !open ? h('div', { class: 'banner warn' }, 'Trades open once the draft is finished.') : null,
            settings.trade_deadline ? h('div', { class: 'banner small' }, 'Trade deadline: ' + fmtTime(settings.trade_deadline) + '.') : null,
            builderBox, list,
            h('p', { class: 'small muted' }, 'Every team in a trade has to accept. Then it is reviewed for ' + settings.trade_review_hours + ' hours, and ' + settings.trade_veto_votes +
                ' veto votes from managers not in it cancel it. Rosters are checked again when it goes through.')));
        const withIds = (qWith || '').split(',').map(Number).filter(Boolean);
        if (filter === 'new') openBuilder(withIds);
        await load();
    }
    window.FFL_TRADES = { render };
    if (document.body.dataset.page === 'trades') FFL.boot({ active: 'trades', title: 'Trades' }, render);
})();
