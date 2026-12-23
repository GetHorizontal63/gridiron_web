/* Regular-season schedule. Everyone can read it; the commissioner can edit any week that hasn't started. */
(function () {
    'use strict';
    const { h, mount, get, post, put, panel, fmtNum, emptyBox, toast, run, confirmDialog } = FFL;

    FFL.boot({ active: 'schedule', title: 'Schedule', sub: 'Regular season matchups' }, async (ctx, body) => {
        const id = ctx.leagueId;
        let L = ctx.league;
        const teams = await FFL.loadTeams();
        const tmap = FFL.teamMap(teams);
        let sched = null, check = null;
        let week = Math.min(Math.max(L.current_week, 1), L.regular_season_weeks);
        let teamFilter = ctx.teamId || 0;
        let edit = false;

        async function load() {
            [sched, check, L] = await Promise.all([get(`/api/leagues/${id}/schedule`), get(`/api/leagues/${id}/schedule/check`), get(`/api/leagues/${id}`)]);
            ctx.league = L;
            draw();
        }

        const locked = (w) => w <= L.locked_week;

        function byWeek(w) { return sched.matchups.filter((m) => m.week === w); }

        function gameRow(m) {
            const side = (s) => h('div', { class: 'side' }, s.logo ? h('img', { src: '/' + s.logo, alt: '' }) : null,
                h('div', { class: 'info' }, h('div', { class: 'nm' }, s.name), h('div', { class: 'small muted' }, s.owner_name)));
            const played = m.home.score !== null && m.home.score !== undefined;
            const mine = m.home.team_id === ctx.teamId || m.away.team_id === ctx.teamId;
            const sc = played ? fmtNum(m.home.score, 2) + ' – ' + fmtNum(m.away.score, 2) : 'vs';
            const away = side(m.away);
            return h('div', { class: 'matchup' + (mine ? ' mine' : '') }, side(m.home),
                h('div', { class: 'center' }, h('div', { class: played ? 'score' : 'mid' }, sc), h('div', { class: 'mid' }, m.division || '')),
                h('div', { class: 'side right' }, ...away.childNodes));
        }

        function weekbar() {
            const bar = h('div', { class: 'weekbar' });
            for (let w = 1; w <= L.regular_season_weeks; w++) {
                bar.appendChild(h('button', { type: 'button', class: (w === week ? 'active ' : '') + (w === L.current_week ? 'now' : ''), title: locked(w) ? 'Started' : '',
                    onclick: () => { week = w; draw(); } }, String(w)));
            }
            return bar;
        }

        function teamSchedule() {
            const rows = [];
            for (let w = 1; w <= L.regular_season_weeks; w++) {
                const m = byWeek(w).find((x) => x.home.team_id === teamFilter || x.away.team_id === teamFilter);
                if (!m) { rows.push(h('tr', {}, h('td', {}, 'Week ' + w), h('td', { class: 'muted' }, 'Bye'), h('td'), h('td'))); continue; }
                const home = m.home.team_id === teamFilter;
                const me = home ? m.home : m.away, opp = home ? m.away : m.home;
                const played = me.score !== null && me.score !== undefined;
                const res = !played ? '' : me.score > opp.score ? 'W' : me.score < opp.score ? 'L' : 'T';
                rows.push(h('tr', { class: w === week ? 'mine' : '' }, h('td', {}, h('button', { class: 'linklike', type: 'button', onclick: () => { week = w; draw(); } }, 'Week ' + w)),
                    h('td', {}, FFL.teamCell(tmap[opp.team_id])),
                    h('td', { class: 'num' }, played ? fmtNum(me.score, 2) + ' – ' + fmtNum(opp.score, 2) : ''),
                    h('td', { class: res === 'W' ? 'good' : res === 'L' ? 'bad' : '' }, res)));
            }
            return FFL.tableOf(['Week', 'Opponent', { label: 'Score', num: true }, ''], rows);
        }

        // -- commissioner tools ---------------------------------------------------------------------------------

        function weekEditor() {
            const games = byWeek(week);
            if (locked(week)) return h('div', { class: 'banner warn' }, 'Week ' + week + ' has started, so it can\'t be changed.');
            const selects = games.map((m) => {
                const mk = (sel) => h('select', {}, teams.map((t) => h('option', { value: t.id, selected: t.id === sel }, t.name)));
                return [mk(m.home.team_id), mk(m.away.team_id)];
            });
            const status = h('div', { class: 'small' });
            const read = () => selects.map(([a, b]) => [Number(a.value), Number(b.value)]);
            const rows = selects.map(([a, b], i) => h('div', { class: 'row' }, h('span', { class: 'pill blue' }, 'Game ' + (i + 1)), a, h('span', { class: 'muted' }, 'vs'), b));
            const validate = (btn) => run(btn, async () => {
                const r = await post(`/api/leagues/${id}/schedule/validate`, { weeks: { [week]: read() } });
                const mine = r.issues.filter((i) => i.week === week || i.week === null);
                mount(status, mine.length ? mine.map((i) => h('div', { class: i.level === 'error' ? 'bad' : 'warn' }, (i.level === 'error' ? 'Error: ' : 'Note: ') + i.message)) : h('span', { class: 'good' }, 'Looks good.'));
            });
            const save = (btn) => run(btn, async () => {
                await put(`/api/leagues/${id}/schedule`, { weeks: { [week]: read() } });
                toast('Week ' + week + ' saved', 'good');
                await load();
            });
            return h('div', { class: 'stack' }, h('div', { class: 'muted small' }, 'Every team must play exactly once. Change the teams in any game, then check and save.'),
                rows, status, h('div', { class: 'row' }, h('button', { class: 'btn', type: 'button', onclick: (e) => validate(e.target) }, 'Check'),
                    h('button', { class: 'btn primary', type: 'button', onclick: (e) => save(e.target) }, 'Save week ' + week)));
        }

        function swapTeamsTool() {
            const opts = (skip) => teams.map((t) => h('option', { value: t.id }, t.name));
            const a = h('select', {}, opts()), b = h('select', {}, opts());
            b.selectedIndex = 1;
            return h('div', { class: 'stack gap-sm' }, h('div', { class: 'muted small' }, 'Swap two teams within week ' + week + ': each takes the other\'s opponent.'),
                h('div', { class: 'row' }, a, h('span', { class: 'muted' }, '⇄'), b, h('button', { class: 'btn', type: 'button', disabled: locked(week), onclick: (e) => run(e.target, async () => {
                    await post(`/api/leagues/${id}/schedule/swap-teams`, { week, team_a: Number(a.value), team_b: Number(b.value) });
                    toast('Swapped', 'good'); await load();
                }) }, 'Swap')));
        }

        function swapWeeksTool() {
            const wk = () => h('input', { type: 'number', min: 1, max: L.regular_season_weeks });
            const a = wk(), b = wk();
            a.value = week; b.value = Math.min(week + 1, L.regular_season_weeks);
            return h('div', { class: 'stack gap-sm' }, h('div', { class: 'muted small' }, 'Exchange two whole weeks that haven\'t started.'),
                h('div', { class: 'row' }, 'Week', a, h('span', { class: 'muted' }, '⇄'), 'week', b, h('button', { class: 'btn', type: 'button', onclick: (e) => run(e.target, async () => {
                    await post(`/api/leagues/${id}/schedule/swap-weeks`, { week_a: Number(a.value), week_b: Number(b.value) });
                    toast('Weeks exchanged', 'good'); await load();
                }) }, 'Exchange')));
        }

        function regenTool() {
            const seed = h('input', { type: 'number', value: 1, min: 1 });
            return h('div', { class: 'stack gap-sm' }, h('div', { class: 'muted small' },
                'Rebuild every week that hasn\'t started as a division double round-robin. Played weeks are kept. Different numbers give different schedules.'),
                h('div', { class: 'row' }, 'Shuffle #', seed, h('button', { class: 'btn danger', type: 'button', onclick: async (e) => {
                    if (!(await confirmDialog('Replace all unplayed weeks (from week ' + (L.locked_week + 1) + ') with a generated schedule? Any changes you made to them are lost.', 'Rebuild', true))) return;
                    await run(e.target, async () => { const r = await post(`/api/leagues/${id}/schedule/generate`, { seed: Number(seed.value) }); toast('Rebuilt from week ' + r.from_week, 'good'); await load(); });
                } }, 'Rebuild unplayed weeks')));
        }

        function lengthTool() {
            const n = h('input', { type: 'number', value: L.regular_season_weeks, min: 1, max: 18 });
            return h('div', { class: 'stack gap-sm' }, h('div', { class: 'muted small' }, 'Regular season length. Shortening it leaves more weeks for longer playoff rounds; the schedule is adjusted to fit.'),
                h('div', { class: 'row' }, n, 'weeks', h('button', { class: 'btn', type: 'button', onclick: (e) => run(e.target, async () => {
                    await put(`/api/leagues/${id}/regular-season`, { weeks: Number(n.value) });
                    toast('Season length updated', 'good'); await load();
                }) }, 'Update')));
        }

        function importTool() {
            const ta = h('textarea', { rows: 6, placeholder: 'Paste a week per line:\n3: Team A vs Team B, Team C vs Team D, ...' });
            return h('div', { class: 'stack gap-sm' }, h('div', { class: 'muted small' }, 'Paste weeks from ESPN. One week per line: "3: Team A vs Team B, Team C vs Team D, ...". Team names must match exactly; only weeks that haven\'t started are accepted.'),
                ta, h('button', { class: 'btn', type: 'button', onclick: (e) => run(e.target, async () => {
                    const byName = {}; for (const t of teams) { byName[t.name.toLowerCase()] = t.id; byName[t.owner_name.toLowerCase()] = t.id; byName[t.abbrev.toLowerCase()] = t.id; }
                    const weeks = {};
                    for (const line of ta.value.split('\n').map((s) => s.trim()).filter(Boolean)) {
                        const m = /^(?:week\s*)?(\d+)\s*:\s*(.+)$/i.exec(line);
                        if (!m) throw new Error('Can\'t read: ' + line);
                        weeks[m[1]] = m[2].split(',').map((g) => {
                            const parts = g.split(/\s+(?:vs\.?|v|@|-)\s+/i).map((s) => s.trim());
                            if (parts.length !== 2 || !(parts[0].toLowerCase() in byName) || !(parts[1].toLowerCase() in byName)) throw new Error('Unknown team in "' + g.trim() + '" (week ' + m[1] + ')');
                            return [byName[parts[0].toLowerCase()], byName[parts[1].toLowerCase()]];
                        });
                    }
                    if (!Object.keys(weeks).length) throw new Error('Nothing to import');
                    await put(`/api/leagues/${id}/schedule`, { weeks });
                    toast('Imported ' + Object.keys(weeks).length + ' week(s)', 'good'); await load();
                }) }, 'Import weeks'));
        }

        function checkPanel() {
            const errs = check.issues.filter((i) => i.level === 'error'), warns = check.issues.filter((i) => i.level !== 'error');
            const list = (xs, cls) => h('ul', { class: 'stack gap-sm', style: { listStyle: 'none' } }, xs.map((i) => h('li', { class: cls + ' small' }, (i.week ? 'Week ' + i.week + ': ' : '') + i.message)));
            return panel('Schedule check', check.issues.length ? h('div', { class: 'stack' }, errs.length ? list(errs, 'bad') : h('div', { class: 'good small' }, 'No errors.'),
                warns.length ? h('details', {}, h('summary', { class: 'small muted' }, warns.length + ' note(s)'), list(warns, 'warn')) : null) : h('div', { class: 'good small' }, 'The schedule is complete and consistent.'));
        }

        // -- page ---------------------------------------------------------------------------------------------------

        function draw() {
            const actions = document.getElementById('head-actions');
            const sel = h('select', { 'aria-label': 'Team', onchange: () => { teamFilter = Number(sel.value); draw(); } },
                h('option', { value: 0 }, 'All teams'), teams.map((t) => h('option', { value: t.id, selected: t.id === teamFilter }, t.name)));
            const editToggle = ctx.isCommish ? h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: edit, onchange: (e) => { edit = e.target.checked; draw(); } }), 'Edit') : null;
            mount(actions, FFL.field('Team', sel), editToggle ? FFL.field('Commissioner', editToggle) : null);
            if (!sched.matchups.length) { mount(body, emptyBox('No schedule yet.')); return; }

            const src = { generated: 'generated', 'legacy+generated': 'first weeks from ESPN, the rest generated', none: 'none' }[sched.schedule_source] || sched.schedule_source;
            const main = [];
            if (sched.schedule_source !== 'espn' && sched.schedule_source !== 'manual') {
                main.push(h('div', { class: 'banner warn' }, 'Some of this schedule is a placeholder (' + src + ') until the real one is imported.'));
            }
            main.push(panel('Week ' + week + (week === L.current_week ? ' (current)' : ''), byWeek(week).length ? h('div', {}, byWeek(week).map(gameRow)) : emptyBox('No games this week.'), [weekbar()]));
            if (teamFilter) main.push(panel((tmap[teamFilter] || {}).name + ' – season', teamSchedule()));

            if (edit && ctx.isCommish) {
                main.push(panel('Edit week ' + week, weekEditor()));
                main.push(h('div', { class: 'grid cols-2' }, panel('Swap teams', swapTeamsTool()), panel('Swap weeks', swapWeeksTool())));
                main.push(h('div', { class: 'grid cols-2' }, panel('Season length', lengthTool()), panel('Rebuild', regenTool())));
                main.push(panel('Import from ESPN', importTool()));
            }
            mount(body, h('div', { class: 'grid cols-main' }, h('div', { class: 'stack' }, main), h('div', { class: 'stack' }, edit || check.issues.some((i) => i.level === 'error') ? checkPanel() : null,
                !edit ? panel('About', h('p', { class: 'small muted' }, 'Each team plays its six division rivals twice and one rival once over ' + L.regular_season_weeks + ' weeks. The top teams in each division go on to the playoffs.')) : null)));
        }

        await load();
    });
})();
