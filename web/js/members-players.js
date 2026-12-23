/* Player finder: add free agents, drop players, and put in waiver claims. */
(function () {
    'use strict';
    const { h, mount, get, post, put, del, panel, fmtNum, fmtTime, emptyBox, toast, run, modal, posBadge, confirmDialog } = FFL;

    FFL.boot({ active: 'players', title: 'Players' }, async (ctx, body) => {
        const id = ctx.leagueId, L = ctx.league;
        const teams = await FFL.loadTeams();
        const tmap = FFL.teamMap(teams);
        const mine = ctx.teamId;
        const open = L.status === 'in_season';
        let filters = { q: '', position: '', state: 'available' };
        let results = [], more = false, page = 0, roster = null, claims = [], waivers = null, recent = [];
        const PAGE = 30;

        const capacity = () => Object.values(L.roster_slots.reduce((o, s) => { o[s.slot] = s.count; return o; }, {})).reduce((a, b) => a + b, 0);

        async function loadSide() {
            waivers = await get(`/api/leagues/${id}/waivers`);
            if (!mine) return;
            [roster, claims] = await Promise.all([get(`/api/leagues/${id}/teams/${mine}/roster`), get(`/api/leagues/${id}/teams/${mine}/waiver-claims`)]);
        }

        /** The three latest pickups/drops (trades and draft picks don't count). */
        async function loadRecent() {
            const txs = await get(`/api/leagues/${id}/transactions?kind=add_drop,waiver,commissioner&limit=30`);
            recent = txs.filter((t) => t.detail && (t.detail.add || t.detail.drop)).slice(0, 3);
        }

        async function search() {
            const p = new URLSearchParams({ state: filters.state, limit: PAGE + 1, offset: page * PAGE });
            if (filters.q) p.set('q', filters.q);
            if (filters.position) p.set('position', filters.position);
            const got = await get(`/api/leagues/${id}/players?${p}`);
            if (!got.length && page > 0) { page = 0; return search(); }      // the last page emptied out (someone was added)
            more = got.length > PAGE;
            results = got.slice(0, PAGE);
            drawResults();
        }

        /** Availability: always two short lines (a pill, then a note), so every row is the same size. */
        function statusCell(p) {
            if (p.state === 'rostered') return [h('div', { class: 'small' }, tmap[p.team_id] ? tmap[p.team_id].name : 'Rostered'), h('div', { class: 'sub' }, 'Rostered')];
            if (p.state === 'waivers') return [h('div', {}, h('span', { class: 'pill warn' }, 'Waivers')), h('div', { class: 'sub', title: 'Clears ' + fmtTime(p.available_at) }, 'Clears ' + fmtTime(p.available_at))];
            return [h('div', {}, h('span', { class: 'pill good' }, 'Free agent')), h('div', { class: 'sub' }, 'Add right now')];
        }

        function actionCell(p) {
            if (!mine || !open || p.state === 'rostered') return null;
            const label = p.state === 'waivers' ? 'Claim' : 'Add';
            return h('button', { class: 'btn small primary', type: 'button', onclick: () => addFlow(p) }, label);
        }

        function addFlow(p) {
            const full = roster.entries.length >= capacity();
            const drop = h('select', {}, h('option', { value: '' }, full ? 'Choose who to drop...' : 'No one (open roster spot)'),
                roster.entries.map((e) => h('option', { value: e.player_id }, e.position + ' ' + e.name + (e.injury_status && !/ACTIVE/i.test(e.injury_status) ? ' (' + e.injury_status + ')' : ''))));
            const isClaim = p.state === 'waivers';
            modal({
                title: (isClaim ? 'Waiver claim: ' : 'Add ') + p.name,
                body: h('div', { class: 'stack' }, h('div', { class: 'row' }, posBadge(p.position), h('b', {}, p.name), h('span', { class: 'muted' }, p.nfl_team || '')),
                    isClaim ? h('div', { class: 'banner' }, 'On waivers until ' + fmtTime(p.available_at) + '. Claims are processed in waiver order; if yours loses, nothing changes.') : null,
                    full ? h('div', { class: 'banner warn' }, 'Your roster is full, so you have to drop someone.') : null,
                    h('label', { class: 'field' }, 'Drop', drop)),
                buttons: [{ label: 'Cancel' }, { label: isClaim ? 'Submit claim' : 'Add player', primary: true, onClick: async () => {
                    if (full && !drop.value) throw new Error('Choose a player to drop.');
                    const payload = { add_player_id: p.player_id, drop_player_id: drop.value ? Number(drop.value) : null };
                    if (isClaim) await post(`/api/leagues/${id}/teams/${mine}/waiver-claims`, payload);
                    else await post(`/api/leagues/${id}/teams/${mine}/add-drop`, payload);
                    toast(isClaim ? 'Claim submitted' : p.name + ' added', 'good');
                    await refresh();
                } }],
            });
        }

        async function refresh() { await Promise.all([loadSide(), loadRecent()]); await search(); drawSide(); }

        // -- drawing --------------------------------------------------------------------------------------------------

        const resultsBox = h('div', {});
        const pagerTop = h('span', { class: 'pager' });
        const sideBox = h('div', { class: 'stack' });

        function pager() {
            const from = page * PAGE + 1;
            const go = (d) => (e) => run(e.currentTarget, async () => { page += d; await search(); const f = document.querySelector('.frozen-body'); if (f) f.scrollTop = 0; });
            return h('span', { class: 'pager' },
                h('button', { class: 'btn tiny', type: 'button', disabled: page === 0, onclick: go(-1) }, '\u2039 Prev'),
                h('span', { class: 'pager-info' }, results.length ? 'Players ' + from + '\u2013' + (from + results.length - 1) : 'No players'),
                h('button', { class: 'btn tiny', type: 'button', disabled: !more, onclick: go(1) }, 'Next \u203a'));
        }

        function drawResults() {
            const rows = results.map((p) => h('tr', { class: 'player-row' }, h('td', {}, posBadge(p.position)),
                h('td', {}, h('div', { class: 'nm' }, p.name), h('div', { class: 'sub' }, p.nfl_team || '')),
                h('td', {}, p.injury_status && !/ACTIVE/i.test(p.injury_status) ? h('span', { class: 'inj' }, String(p.injury_status).replace(/_/g, ' ')) : ''),
                h('td', {}, statusCell(p)), h('td', { class: 'num' }, actionCell(p))));
            mount(pagerTop, pager());
            mount(resultsBox, results.length
                ? FFL.tableOf([{ label: 'Pos', w: '4.6rem' }, { label: 'Player' }, { label: 'Status', w: '8.5rem' }, { label: 'Availability', w: '11.5rem' }, { label: '', w: '6.2rem' }], rows)
                : emptyBox('No players match.'),
                results.length || page ? h('div', { class: 'pager-foot' }, pager()) : null);
        }

        function drawSide() {
            const claimRows = claims.map((c, i) => h('tr', {}, h('td', {}, '#' + (i + 1)),
                h('td', {}, h('div', {}, 'Add ' + (c.add_name || c.add_player_id)), c.drop_player_id ? h('div', { class: 'small muted' }, 'Drop ' + (c.drop_name || c.drop_player_id)) : null),
                h('td', { class: 'num nowrap' },
                    h('button', { class: 'btn tiny', type: 'button', disabled: i === 0, onclick: () => moveClaim(i, -1) }, '↑'),
                    h('button', { class: 'btn tiny', type: 'button', disabled: i === claims.length - 1, onclick: () => moveClaim(i, 1) }, '↓'),
                    h('button', { class: 'btn tiny danger', type: 'button', onclick: () => cancelClaim(c) }, '✕'))));
            const myPrio = waivers.order.find((o) => o.team_id === mine);
            mount(sideBox,
                panel('Recent pickups & drops', recentList()),
                panel('Waiver order', waiverOrder(), myPrio ? [h('span', { class: 'small muted' }, 'Your priority: ' + myPrio.priority)] : null),
                claims.length ? panel('Waiver claims', FFL.tableOf(['', 'Claim', ''], claimRows)) : null);   // only when you have pending claims
        }

        /** Numbered, first in line highlighted, your own team marked. */
        function waiverOrder() {
            return h('ol', { class: 'wo-list' }, waivers.order.map((o, i) => {
                const t = tmap[o.team_id] || o;
                return h('li', { class: o.team_id === mine ? 'mine' : '' },
                    h('span', { class: 'wo-no' }, i + 1), FFL.teamCell(t, { owner: false }),
                    o.team_id === mine ? h('span', { class: 'pill blue wo-tag' }, 'You') : (i === 0 ? h('span', { class: 'pill wo-tag' }, 'Next') : h('span', {})));
            }));
        }

        /** A +/- line for each player in a pickup or drop, newest transaction first. */
        function recentList() {
            if (!recent.length) return emptyBox('No pickups or drops yet.');
            const line = (kind, p) => p ? h('div', { class: 'tx-line tx-' + kind },
                h('span', { class: 'tx-sign' }, kind === 'add' ? '+' : '\u2212'), p.position ? posBadge(p.position) : h('span', {}),
                h('span', { class: 'tx-name', title: p.name }, p.name)) : null;
            return h('ul', { class: 'tx-list' }, recent.map((t) => h('li', {},
                h('div', { class: 'tx-head' }, h('span', { class: 'tx-team' }, t.team_name || (tmap[t.team_id] && tmap[t.team_id].name) || 'A team'),
                    h('span', { class: 'tx-when' }, (t.kind === 'waiver' ? 'Waiver \u00b7 ' : t.kind === 'commissioner' ? 'Commish \u00b7 ' : '') + fmtTime(t.at))),
                line('add', t.detail.add), line('drop', t.detail.drop))));
        }

        async function moveClaim(i, d) {
            const ids = claims.map((c) => c.id);
            [ids[i], ids[i + d]] = [ids[i + d], ids[i]];
            try { await put(`/api/leagues/${id}/teams/${mine}/waiver-claims/order`, { ids }); await refresh(); } catch (e) { FFL.fail(e); }
        }

        async function cancelClaim(c) {
            try { await del(`/api/leagues/${id}/waiver-claims/${c.id}`); toast('Claim cancelled', 'good'); await refresh(); } catch (e) { FFL.fail(e); }
        }

        const q = h('input', { type: 'search', placeholder: 'Search players', 'aria-label': 'Search', value: filters.q });
        const pos = h('select', { 'aria-label': 'Position' }, h('option', { value: '' }, 'All positions'), ['QB', 'RB', 'WR', 'TE', 'K', 'P', 'D/ST', 'HC'].map((p) => h('option', { value: p }, p)));
        const state = h('select', { 'aria-label': 'Availability' }, [['available', 'Available'], ['free', 'Free agents'], ['waivers', 'On waivers'], ['rostered', 'Rostered'], ['all', 'Everyone']].map(([v, l]) => h('option', { value: v }, l)));
        let t = null;
        const go = () => { filters = { q: q.value.trim(), position: pos.value, state: state.value }; page = 0; run(null, () => search()); };
        q.addEventListener('input', () => { clearTimeout(t); t = setTimeout(go, 300); });
        pos.addEventListener('change', go);
        state.addEventListener('change', go);

        mount(document.getElementById('head-actions'), FFL.field('Search', q), FFL.field('Position', pos), FFL.field('Show', state));
        await Promise.all([loadSide(), loadRecent()]);
        await search();
        drawSide();
        mount(body, h('div', { class: 'stack' },
            !open ? h('div', { class: 'banner warn' }, L.status === 'complete' ? 'This season is over; rosters are closed.' : 'Adds, drops and claims open once the draft is finished.') : null,
            h('div', { class: 'grid cols-main' }, h('div', { class: 'stack' }, panel('Players', resultsBox, pagerTop)), sideBox)));
    });
})();
