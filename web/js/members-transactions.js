/* League activity: adds, drops, waiver wins, trades and draft picks. */
(function () {
    'use strict';
    const { h, mount, get, panel, fmtTime, emptyBox, describeTx } = FFL;
    const KINDS = [['', 'Everything'], ['add_drop', 'Adds and drops'], ['waiver', 'Waiver claims'], ['trade', 'Trades'], ['trade_vetoed', 'Vetoed trades'], ['draft', 'Draft picks'], ['commissioner', 'Commissioner moves']];

    FFL.boot({ active: 'transactions', title: 'Activity', sub: 'Every roster move in the league' }, async (ctx, body) => {
        const id = ctx.leagueId;
        const teams = await FFL.loadTeams();
        const tmap = FFL.teamMap(teams);
        let team = '', kind = '';
        const list = h('div', {});
        const kindSel = h('select', { 'aria-label': 'Type', onchange: () => { kind = kindSel.value; load(); } }, KINDS.map(([v, l]) => h('option', { value: v }, l)));
        const teamSel = h('select', { 'aria-label': 'Team', onchange: () => { team = teamSel.value; load(); } }, h('option', { value: '' }, 'All teams'), teams.map((t) => h('option', { value: t.id }, t.name)));
        let limit = 100;

        async function load() {
            const p = new URLSearchParams({ limit });
            if (team) p.set('team_id', team);
            if (kind) p.set('kind', kind);
            const rows = await get(`/api/leagues/${id}/transactions?${p}`);
            mount(list, rows.length ? h('ul', { style: { listStyle: 'none' } }, rows.map((t) => h('li', { style: { padding: '.7rem 1rem', borderBottom: '1px solid rgba(255,255,255,.06)' } },
                h('div', {}, describeTx(t, tmap)), h('div', { class: 'small muted' }, fmtTime(t.at)))))
                : emptyBox('Nothing here yet.'),
                rows.length >= limit ? h('div', { class: 'center pad' }, h('button', { class: 'btn', type: 'button', onclick: () => { limit += 100; load(); } }, 'Show more')) : null);
        }

        mount(document.getElementById('head-actions'), FFL.field('Type', kindSel), FFL.field('Team', teamSel));
        mount(body, panel('Activity', list));
        await load();
    });
})();
