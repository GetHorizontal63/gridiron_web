/* Scoreboard: every matchup for a week, live for the current week. */
(function () {
    'use strict';
    const { h, mount, get, fmtNum, emptyBox, panel, modal } = FFL;

    FFL.boot({ active: 'matchups', title: 'Scoreboard' }, async (ctx, body) => {
        const id = ctx.leagueId, L = ctx.league;
        let week = Number(FFL.qs('week')) || L.current_week;
        let timer = null;
        const total = Math.max(L.regular_season_weeks, 1);

        async function load() {
            let data;
            try { data = await get(`/api/leagues/${id}/matchups?week=${week}`); } catch (e) { mount(body, h('div', { class: 'banner bad' }, e.message)); return; }
            draw(data);
            clearTimeout(timer);
            if (!data.final && data.week === L.current_week) timer = setTimeout(load, 30000);
        }

        function side(s, win, right) {
            return h('div', { class: 'side' + (right ? ' right' : '') }, s.logo ? h('img', { src: '/' + s.logo, alt: '' }) : null,
                h('div', { class: 'info' }, h('div', { class: 'nm' }, s.name), h('div', { class: 'small muted' }, s.owner_name)));
        }

        function draw(data) {
            const bar = h('div', { class: 'weekbar' });
            for (let w = 1; w <= total; w++) bar.appendChild(h('button', { type: 'button', class: (w === week ? 'active ' : '') + (w === L.current_week ? 'now' : ''),
                onclick: () => { week = w; history.replaceState(null, '', '?league=' + id + '&week=' + w); load(); } }, String(w)));
            const rows = data.matchups.map((m) => {
                const a = m.home.score, b = m.away.score;
                const decided = data.final && a !== null && b !== null;
                const cls = (x, y) => 'score ' + (decided ? (x > y ? 'win' : x < y ? 'lose' : '') : '');
                const mine = m.home.team_id === ctx.teamId || m.away.team_id === ctx.teamId;
                const box = h('div', { class: 'matchup' + (mine ? ' mine' : '') }, side(m.home),
                    h('div', { class: 'center' }, h('div', { style: { display: 'flex', gap: '.7rem', justifyContent: 'center' } },
                        h('span', { class: cls(a, b) }, fmtNum(a, 2)), h('span', { class: 'muted' }, '–'), h('span', { class: cls(b, a) }, fmtNum(b, 2))),
                        h('div', { class: 'mid' }, data.final ? 'FINAL' : m.live ? 'LIVE' : m.division || '')),
                    side(m.away, false, true));
                box.style.cursor = 'pointer';
                box.addEventListener('click', () => detail(m, data));
                return box;
            });
            mount(body, h('div', { class: 'stack' }, data.live_error ? h('div', { class: 'banner warn' }, data.live_error) : null,
                panel('Week ' + data.week + (data.final ? ' – final' : data.week === L.current_week ? ' – in progress' : ''), rows.length ? h('div', {}, rows) : emptyBox('No games this week.'), [bar])));
        }

        async function detail(m, data) {
            const cols = await Promise.all([m.home, m.away].map((s) => get(`/api/leagues/${id}/teams/${s.team_id}/score?week=${data.week}&breakdown=true`).catch((e) => ({ error: e.message }))));
            const line = (p) => h('tr', {},
                h('td', {}, p.slot), h('td', {}, h('div', { class: 'row gap-sm' }, FFL.posBadge(p.position), h('span', {}, p.name)),
                    h('div', { class: 'small muted' }, (p.breakdown || []).map((b) => b.category.split('.').pop() + ' ' + fmtNum(b.qty, 0)).join(' · '))),
                h('td', { class: 'num' }, fmtNum(p.points, 2)));
            const one = (s, r) => {
                if (r.error) return h('div', { class: 'banner bad' }, r.error);
                return h('div', {}, h('h4', { style: { margin: '0 0 .5rem' } }, s.name + ' – ' + fmtNum(r.total, 2)),
                    r.starters.length ? FFL.tableOf(['Slot', 'Player', { label: 'Pts', num: true }], [r.starters.map(line), r.bench.map(line)]) : h('div', { class: 'muted small' }, 'No lineup recorded.'));
            };
            modal({ title: m.home.name + ' vs ' + m.away.name, body: h('div', { class: 'grid cols-2' }, one(m.home, cols[0]), one(m.away, cols[1])) });
        }

        await load();
    });
})();
