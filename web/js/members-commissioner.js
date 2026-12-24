/* Commissioner tools: scoring rules, roster slots and limits, waiver/trade settings, tiebreak, invites, next season. */
(function () {
    'use strict';
    const { h, mount, get, post, put, patch, del, panel, fmtTime, emptyBox, toast, run, modal, confirmDialog, WEEKDAYS } = FFL;

    const GROUP_TITLES = { passing: 'Passing', rushing: 'Rushing', receiving: 'Receiving', kicking: 'Kicking', punting: 'Punting', defense: 'Team defense / special teams', coach: 'Head coach', misc: 'Other' };
    const SLOT_NAMES = { QB: 'Quarterback', RB: 'Running back', WR: 'Wide receiver', TE: 'Tight end', FLEX: 'Flex', 'D/ST': 'Defense / special teams', K: 'Kicker', P: 'Punter', HC: 'Head coach', BE: 'Bench', IR: 'Injured reserve' };
    const TIEBREAKS = [['h2h_diff_pf', 'Head-to-head, then point differential, then points for'], ['h2h_pf_diff', 'Head-to-head, then points for, then point differential'], ['diff_pf', 'Point differential, then points for']];

    FFL.boot({ active: 'commissioner', title: 'Manage League', commissioner: true }, async (ctx, body) => {
        const id = ctx.leagueId;
        let L = ctx.league;
        let tab = FFL.qs('tab') || 'scoring';
        const content = h('div', {});
        // site-wide tabs (the site's name and logo, its history, hosting other leagues) are the site admin's only
        const admin = !!(ctx.me && ctx.me.is_admin);
        const tabs = [...(admin ? [['branding', 'League & logo']] : []), ['scoring', 'Scoring'], ['roster', 'Roster & lineup'], ['moves', 'Waivers & trades'], ['league', 'Season'], ['divisions', 'Divisions'], ['playoffs', 'Playoffs'],
            ['people', 'Teams & invites'], ['past', 'Past seasons'], ...(admin ? [['history', 'Site history'], ['hosting', 'Hosting']] : [])];
        if (!tabs.some(([k]) => k === tab)) tab = 'scoring';
        const bar = FFL.tabs(tabs, tab, (k) => { tab = k; draw(); });
        mount(document.getElementById('head-tabs'), bar);
        mount(body, content);

        async function draw() {
            mount(content, h('div', { class: 'spinner' }, 'Loading...'));
            try { mount(content, await ({ branding, scoring, roster, moves, league, divisions, playoffs, people, past, history, hosting }[tab] || scoring)()); } catch (e) { mount(content, h('div', { class: 'banner bad' }, e.message)); }
        }

        // -- scoring ----------------------------------------------------------------------------------------------------

        async function scoring() {
            const [s, hist] = await Promise.all([get(`/api/leagues/${id}/scoring/settings`), get(`/api/leagues/${id}/scoring/history`)]);
            const week = h('input', { type: 'number', min: s.editable_from_week, max: s.max_week, value: s.editable_from_week });
            const note = h('input', { type: 'text', maxlength: 300, placeholder: 'Why (shown to the league)' });
            const inputs = [];
            const groups = {};
            for (const r of s.rules) (groups[r.group] = groups[r.group] || []).push(r);
            const panels = Object.keys(groups).map((g) => {
                const rows = groups[g].map((r) => {
                    const inp = h('input', { type: 'number', step: r.kind === 'per_unit' ? '0.01' : '0.5', value: r.points, style: { width: '6.5rem' }, 'aria-label': r.name });
                    inputs.push({ r, inp });
                    const reset = h('button', { class: 'linklike small', type: 'button', onclick: () => { inp.value = r.default; } }, 'default ' + r.default);
                    return h('tr', {}, h('td', {}, r.name, r.support !== 'exact' ? h('span', { class: 'pill warn', style: { marginLeft: '.4rem' }, title: r.note || '' }, r.support === 'approx' ? 'approximate' : 'not scored yet') : null),
                        h('td', { class: 'muted small' }, r.kind === 'per_unit' ? 'per yard/unit' : 'each'), h('td', {}, inp), h('td', { class: 'small' }, Number(r.points) !== Number(r.default) ? reset : h('span', { class: 'muted' }, 'default')));
                });
                return panel(GROUP_TITLES[g] || g, FFL.tableOf(['Rule', { label: '', w: '86px' }, { label: 'Points', w: '120px' }, { label: '', w: '96px' }], rows));
            });
            const save = (b) => run(b, async () => {
                const changes = {};
                for (const { r, inp } of inputs) { const v = Number(inp.value); if (Number.isNaN(v)) throw new Error(r.name + ': enter a number'); if (v !== Number(r.points)) changes[r.category] = v; }
                if (!Object.keys(changes).length) throw new Error('Nothing changed.');
                const res = await put(`/api/leagues/${id}/scoring`, { effective_week: Number(week.value), changes, note: note.value.trim() || null });
                toast(Object.keys(res.changes).length + ' rule(s) change from week ' + res.effective_week, 'good');
                await draw();
            });
            const sched = s.scheduled.length ? panel('Scheduled changes', h('div', { class: 'stack' }, s.scheduled.map((x) => h('div', { class: 'row between' },
                h('div', {}, h('b', {}, 'From week ' + x.effective_week), h('div', { class: 'small muted' }, x.changes.map((c) => c.category.split('.').pop() + ' ' + c.from + ' → ' + c.to).join(', '))),
                h('button', { class: 'btn small danger', type: 'button', onclick: (e) => run(e.target, async () => { await del(`/api/leagues/${id}/scoring/scheduled/${x.effective_week}`); toast('Cancelled', 'good'); await draw(); }) }, 'Cancel'))))) : null;
            const hp = panel('Change history', hist.length ? h('div', { class: 'stack gap-sm' }, hist.map((x) => h('div', { class: 'small' }, h('b', {}, fmtTime(x.at)), ' · ' + (x.by || 'system') + ' · ' +
                (x.action === 'scoring.cancel' ? 'cancelled the changes for week ' + x.effective_week : 'from week ' + x.effective_week + ': ' + Object.entries(x.changes).map(([c, v]) => c.split('.').pop() + ' ' + v[0] + ' → ' + v[1]).join(', ')) + (x.note ? ' – ' + x.note : '')))) : emptyBox('No changes yet.'));
            return h('div', { class: 'stack' },
                h('div', { class: 'banner' }, 'Weeks up to ' + s.locked_week + ' have started and keep the rules they were played under. Changes apply from the week you choose (week ' + s.editable_from_week + ' at the earliest) and everyone can see the history.'),
                panel('Save changes', h('div', { class: 'row' }, h('label', { class: 'field' }, 'Takes effect in week', week), h('label', { class: 'field', style: { flex: 1, minWidth: '14rem' } }, 'Note', note),
                    h('button', { class: 'btn primary', type: 'button', onclick: (e) => save(e.target) }, 'Save scoring changes'))),
                sched, h('div', { class: 'grid cols-2' }, panels), hp);
        }

        // -- roster slots and position limits ---------------------------------------------------------------------------------

        async function roster() {
            const [lg, st] = await Promise.all([get(`/api/leagues/${id}`), get(`/api/leagues/${id}/transaction-settings`)]);
            L = lg; ctx.league = lg;
            const counts = {}; for (const s of lg.roster_slots) counts[s.slot] = s.count;
            const slotInputs = {};
            const slotRows = ['QB', 'RB', 'WR', 'TE', 'FLEX', 'D/ST', 'K', 'P', 'HC', 'BE', 'IR'].map((s) => {
                const inp = h('input', { type: 'number', min: 0, max: 30, value: counts[s] || 0 }); slotInputs[s] = inp;
                const name = s === 'FLEX' ? `Flex (${String(lg.flex_positions || 'RB,WR,TE').split(',').join('/')})` : SLOT_NAMES[s];
                return h('tr', {}, h('td', {}, name), h('td', {}, inp));
            });
            const extras = h('input', { type: 'checkbox' });
            // which positions the FLEX slots take
            const flexNow = String(lg.flex_positions || 'RB,WR,TE').split(',');
            const flexBoxes = ['QB', 'RB', 'WR', 'TE', 'K', 'P', 'D/ST', 'HC'].map((p) => {
                const cb = h('input', { type: 'checkbox', checked: flexNow.includes(p) });
                return { p, cb, el: h('label', { class: 'check' }, cb, p) };
            });
            const limInputs = {};
            const limRows = Object.keys({ QB: 1, RB: 1, WR: 1, TE: 1, K: 1, P: 1, 'D/ST': 1, HC: 1 }).map((p) => {
                const inp = h('input', { type: 'number', min: 0, max: 30, placeholder: 'none', value: st.position_limits[p] === undefined ? '' : st.position_limits[p] }); limInputs[p] = inp;
                return h('tr', {}, h('td', {}, p), h('td', {}, inp));
            });
            return h('div', { class: 'grid cols-2' },
                panel('Lineup slots per team', h('div', { class: 'stack' }, FFL.tableOf(['Slot', { label: 'Count', w: '130px' }], slotRows),
                    h('div', { class: 'field-group' }, h('span', { class: 'field-h' }, 'FLEX eligible positions'), h('div', { class: 'row' }, flexBoxes.map((x) => x.el))),
                    h('label', { class: 'check' }, extras, 'If a team would have too many players, move extras to the bench'),
                    h('div', { class: 'small muted' }, 'Can\'t change while a week is in progress. Total spots = roster size.'),
                    h('div', {}, h('button', { class: 'btn primary', type: 'button', onclick: (e) => run(e.target, async () => {
                        const slots = {}; for (const [s, i] of Object.entries(slotInputs)) slots[s] = Number(i.value);
                        const flex_positions = flexBoxes.filter((x) => x.cb.checked).map((x) => x.p);
                        if (!flex_positions.length) throw new Error('Pick at least one FLEX position.');
                        await put(`/api/leagues/${id}/roster-slots`, { slots, move_extras_to_bench: extras.checked, flex_positions });
                        toast('Lineup slots updated', 'good'); await draw();
                    }) }, 'Save slots')))),
                panel('Position limits', h('div', { class: 'stack' }, FFL.tableOf(['Position', { label: 'Max on a roster', w: '150px' }], limRows), h('div', { class: 'small muted' }, 'Leave empty for no limit. A team already over a limit isn\'t blocked from unrelated moves.'),
                    h('div', {}, h('button', { class: 'btn primary', type: 'button', onclick: (e) => run(e.target, async () => {
                        const position_limits = {}; for (const [p, i] of Object.entries(limInputs)) position_limits[p] = i.value === '' ? null : Number(i.value);
                        await put(`/api/leagues/${id}/transaction-settings`, { position_limits });
                        toast('Position limits updated', 'good'); await draw();
                    }) }, 'Save limits')))));
        }

        // -- waivers and trades --------------------------------------------------------------------------------------------------

        async function moves() {
            const [st, wv] = await Promise.all([get(`/api/leagues/${id}/transaction-settings`), get(`/api/leagues/${id}/waivers`)]);
            const wh = h('input', { type: 'number', min: 0, max: 168, value: st.waiver_hours });
            const days = WEEKDAYS.map((n, i) => { const cb = h('input', { type: 'checkbox', checked: st.waiver_process_days.includes(i) }); return { i, cb, el: h('label', { class: 'check' }, cb, n.slice(0, 3)) }; });
            const hour = h('input', { type: 'number', min: 0, max: 23, value: st.waiver_process_hour });
            const tz = h('input', { type: 'text', value: st.timezone });
            const rev = h('input', { type: 'number', min: 0, max: 168, value: st.trade_review_hours });
            const votes = h('input', { type: 'number', min: 1, max: 15, value: st.trade_veto_votes });
            const dl = h('input', { type: 'datetime-local', value: st.trade_deadline ? toLocalInput(st.trade_deadline) : '' });
            const order = wv.order.map((o) => o.team_id);
            const orderBox = h('div', {});
            function drawOrder() {
                mount(orderBox, FFL.tableOf([{ label: '#', w: '48px' }, 'Team', { label: '', w: '96px' }], order.map((tid, i) => { const o = wv.order.find((x) => x.team_id === tid); return h('tr', {}, h('td', { class: 'num' }, i + 1), h('td', {}, o.name),
                    h('td', { class: 'num nowrap' }, h('button', { class: 'btn tiny', type: 'button', disabled: i === 0, onclick: () => { [order[i], order[i - 1]] = [order[i - 1], order[i]]; drawOrder(); } }, '↑'),
                        h('button', { class: 'btn tiny', type: 'button', disabled: i === order.length - 1, onclick: () => { [order[i], order[i + 1]] = [order[i + 1], order[i]]; drawOrder(); } }, '↓'))); })));
            }
            drawOrder();
            return h('div', { class: 'grid cols-2' },
                panel('Waivers & trades', h('div', { class: 'stack' }, h('div', { class: 'form-grid' },
                    h('label', { class: 'field' }, 'Hours a dropped player stays on waivers', wh), h('label', { class: 'field' }, 'Waivers run at (hour, 0–23)', hour), h('label', { class: 'field' }, 'Time zone', tz),
                    h('label', { class: 'field' }, 'Trade review hours', rev), h('label', { class: 'field' }, 'Veto votes to cancel a trade', votes), h('label', { class: 'field' }, 'Trade deadline (optional)', dl)),
                    h('div', {}, h('div', { class: 'muted small' }, 'Waivers run on'), h('div', { class: 'row' }, days.map((d) => d.el))),
                    h('div', {}, h('button', { class: 'btn primary', type: 'button', onclick: (e) => run(e.target, async () => {
                        const payload = { waiver_hours: Number(wh.value), waiver_process_days: days.filter((d) => d.cb.checked).map((d) => d.i), waiver_process_hour: Number(hour.value), timezone: tz.value.trim(),
                            trade_review_hours: Number(rev.value), trade_veto_votes: Number(votes.value) };
                        if (dl.value) payload.trade_deadline = new Date(dl.value).toISOString(); else payload.clear_trade_deadline = true;
                        await put(`/api/leagues/${id}/transaction-settings`, payload);
                        toast('Settings saved', 'good'); await draw();
                    }) }, 'Save')))),
                panel('Waiver order', h('div', { class: 'stack' }, orderBox, h('div', {}, h('button', { class: 'btn primary', type: 'button', onclick: (e) => run(e.target, async () => {
                    await put(`/api/leagues/${id}/waiver-order`, { ids: order }); toast('Waiver order saved', 'good');
                }) }, 'Save order')))));
        }

        const SCHEDULE_SOURCES = { imported: 'imported from a schedule file', generated: 'generated by Gridiron', 'legacy+generated': 'played weeks from history, the rest generated' };

        /** Pick a schedule file (gridiron-schedule/1, e.g. schedule_2026.json from the weekly update), preview, then import. */
        function importScheduleFile() {
            const input = h('input', { type: 'file', accept: '.json,application/json' });
            input.addEventListener('change', async () => {
                const f = input.files && input.files[0];
                if (!f) return;
                let doc;
                try { doc = JSON.parse(await f.text()); } catch (e) { toast(f.name + ' is not a JSON file', 'bad'); return; }
                let r;
                try { r = await post(`/api/leagues/${id}/schedule/import-file?dry_run=true`, doc); } catch (e) { FFL.fail(e); return; }
                modal({
                    title: 'Import schedule',
                    body: h('div', { class: 'stack gap-sm' },
                        h('p', {}, 'Replace weeks ', h('b', {}, r.weeks[0] + '–' + r.weeks[r.weeks.length - 1]), ' with ' + r.games + ' games from ', h('b', {}, f.name),
                            (r.source ? ' (' + r.source.toUpperCase() + ')' : '') + '.'),
                        h('p', { class: 'small' }, r.changed_games ? r.changed_games + ' of those games are different from the current schedule.' : 'The schedule already matches; nothing changes.'),
                        r.skipped.length ? h('div', { class: 'small muted' }, r.skipped.map((x) => h('div', {}, 'Skipped ' + x))) : null),
                    buttons: [{ label: 'Cancel' }, { label: 'Import', primary: true, onClick: async () => {
                        const done = await post(`/api/leagues/${id}/schedule/import-file`, doc);
                        toast('Schedule imported: weeks ' + done.weeks[0] + '–' + done.weeks[done.weeks.length - 1], 'good');
                        await draw();
                    } }],
                });
            });
            input.click();
        }

        function toLocalInput(iso) {
            const d = new Date(iso); const p = (n) => String(n).padStart(2, '0');
            return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) + 'T' + p(d.getHours()) + ':' + p(d.getMinutes());
        }

        // -- season and tiebreak ---------------------------------------------------------------------------------------------------

        async function league() {
            const lg = await get(`/api/leagues/${id}`);
            L = lg; ctx.league = lg;
            const tb = h('select', {}, TIEBREAKS.map(([v, l]) => h('option', { value: v, selected: v === lg.tiebreak }, l)));
            const yr = h('input', { type: 'number', min: lg.season + 1, value: lg.season + 1 });
            return h('div', { class: 'grid cols-2' },
                panel('Standings tiebreak', h('div', { class: 'stack' }, h('label', { class: 'field' }, 'Teams level on record are ordered by', tb),
                    h('div', { class: 'small muted' }, 'Locked once the regular season is over.'),
                    h('div', {}, h('button', { class: 'btn primary', type: 'button', onclick: (e) => run(e.target, async () => { await put(`/api/leagues/${id}/tiebreak`, { tiebreak: tb.value }); toast('Tiebreak saved', 'good'); }) }, 'Save')))),
                panel('Schedule & playoffs', h('div', { class: 'stack' }, h('p', { class: 'small muted' }, 'The regular season is ' + lg.regular_season_weeks + ' weeks. Divisions, the schedule format and the playoff format are on their own tabs.'),
                    lg.schedule_source ? h('p', { class: 'small' }, 'Schedule: ', h('b', {}, SCHEDULE_SOURCES[lg.schedule_source] || lg.schedule_source)) : null,
                    h('div', { class: 'row' }, h('a', { class: 'btn', href: FFL.pageUrl('schedule.html') }, 'Edit schedule'), h('a', { class: 'btn', href: FFL.pageUrl('brackets.html') }, 'Edit brackets'),
                        h('button', { class: 'btn primary', type: 'button', onclick: importScheduleFile }, 'Import schedule file')))),
                panel('Next season', h('div', { class: 'stack' }, h('p', { class: 'small muted' }, 'Start the next season with the same teams, managers, slots, limits and scoring, empty rosters, and a draft to set up. This season is closed.'),
                    h('div', { class: 'row' }, h('label', { class: 'field' }, 'Season', yr),
                        h('button', { class: 'btn danger', type: 'button', onclick: async (e) => {
                            if (!(await confirmDialog('Start the ' + yr.value + ' season? ' + lg.name + ' ' + lg.season + ' will be marked complete.', 'Start season', true))) return;
                            await run(e.target, async () => { const r = await post(`/api/leagues/${id}/rollover`, { season: Number(yr.value) }); FFL.store.set('ffl.league', String(r.league_id)); window.location.href = 'draft.html?league=' + r.league_id; });
                        } }, 'Start new season')))));
        }

        // -- divisions and the schedule format -----------------------------------------------------------------------------------

        // the same rules as the server's matchups/formats.py check(): why a schedule format can't be used, or ''
        function scheduleProblem(fmt, sizes, weeks) {
            if (fmt === 'auto' || fmt === 'balanced') return '';
            if (sizes.length < 2 && fmt !== 'division_only') return 'Needs at least two divisions.';
            if (fmt === 'division_only') return sizes.some((s) => s % 2 || s < 2) ? 'Needs an even number of teams in every division.' : '';
            const m = fmt === 'division_triple' ? 3 : 2, worst = Math.max(...sizes);
            return m * (worst - 1) > weeks ? `A division of ${worst} needs ${m * (worst - 1)} weeks for its own games; the season has ${weeks}.` : '';
        }

        async function divisions() {
            const data = await get(`/api/leagues/${id}/divisions`);
            const teams = data.teams;
            let divs = data.divisions.filter((d) => d.team_ids.length).map((d) => ({ name: d.name, team_ids: [...d.team_ids] }));
            let fmt = data.schedule_format;
            let weeks = data.regular_season_weeks, replay = false;
            const box = h('div', {});
            const PRESETS = [1, 2, 4, 6, 8];

            function split(n) {
                const names = divs.map((d) => d.name);
                const order = [...teams].sort((a, b) => a.id - b.id);
                divs = Array.from({ length: n }, (_, i) => ({ name: names[i] || (n === 1 ? 'League' : 'Division ' + (i + 1)), team_ids: [] }));
                order.forEach((t, i) => divs[i % n].team_ids.push(t.id));
                draw_();
            }
            function sizes() { return divs.map((d) => d.team_ids.length).filter((n) => n); }

            function draw_() {
                const lockedNote = data.locked ? h('div', { class: 'banner' }, 'The season has started, so the divisions are fixed.') : null;
                const count = h('input', { type: 'number', min: 1, max: 16, value: divs.length, style: { width: '5.5rem' } });
                const presetRow = h('div', { class: 'row' },
                    PRESETS.map((n) => h('button', { class: 'btn small' + (divs.length === n ? ' primary' : ''), type: 'button', disabled: data.locked || teams.length < n * 2,
                        title: `${n} division${n > 1 ? 's' : ''} of about ${Math.round(teams.length / n)}`, onclick: () => split(n) }, `${n} division${n > 1 ? 's' : ''}`)),
                    h('label', { class: 'field' }, 'Or any number', count),
                    h('button', { class: 'btn small', type: 'button', disabled: data.locked, onclick: () => { const n = Math.max(1, Math.min(16, Number(count.value) || 1)); split(n); } }, 'Split'));
                const nameRow = h('div', { class: 'row' }, divs.map((d, i) => {
                    const inp = h('input', { type: 'text', maxlength: 40, value: d.name, disabled: data.locked, style: { width: '11rem' }, oninput: () => { d.name = inp.value; } });
                    return h('label', { class: 'field' }, `${d.team_ids.length} team${d.team_ids.length === 1 ? '' : 's'}`, inp);
                }));
                const rows = [...teams].sort((a, b) => a.id - b.id).map((t) => {
                    const cur = divs.findIndex((d) => d.team_ids.includes(t.id));
                    const sel = h('select', { disabled: data.locked, onchange: () => {
                        divs.forEach((d) => { d.team_ids = d.team_ids.filter((x) => x !== t.id); });
                        divs[Number(sel.value)].team_ids.push(t.id);
                        draw_();
                    } }, divs.map((d, i) => h('option', { value: i, selected: i === cur }, d.name || 'Division ' + (i + 1))));
                    return h('tr', {}, h('td', { class: 'hp-left' }, t.name, h('div', { class: 'small muted' }, t.owner_name)), h('td', {}, sel));
                });
                const weeksIn = h('input', { type: 'number', min: 1, max: 18, value: weeks, style: { width: '6rem' },
                    onchange: () => { weeks = Math.max(1, Math.min(18, Number(weeksIn.value) || 1)); draw_(); } });
                const replayBox = h('input', { type: 'checkbox', checked: replay, onchange: () => { replay = replayBox.checked; } });
                const radios = data.formats.map((f) => {
                    const problem = scheduleProblem(f.key, sizes(), weeks);
                    const rb = h('input', { type: 'radio', name: 'sched-fmt', value: f.key, checked: f.key === fmt, disabled: !!problem, onchange: () => { fmt = f.key; } });
                    return h('label', { class: 'check', style: { alignItems: 'flex-start', opacity: problem ? 0.55 : 1 } }, rb,
                        h('span', {}, h('b', {}, f.name), h('div', { class: 'small muted' }, problem || f.about)));
                });
                const save = h('button', { class: 'btn primary', type: 'button', onclick: (e) => run(e.target, async () => {
                    if (!data.locked) {
                        if (divs.some((d) => !d.team_ids.length)) throw new Error('Every division needs at least one team.');
                        await put(`/api/leagues/${id}/divisions`, { divisions: divs, schedule_format: 'auto' });   // the format is set next, with the new season length
                    }
                    const r = await put(`/api/leagues/${id}/season`, { regular_season_weeks: weeks, schedule_format: fmt, replay });
                    toast(`${r.regular_season_weeks}-week regular season: ${r.games} games scheduled`, 'good');
                    if (r.playoff_problem) toast('Playoffs: ' + r.playoff_problem, 'bad');
                    await draw();
                }) }, data.locked ? 'Rebuild the schedule' : 'Save divisions and rebuild the schedule');
                mount(box, h('div', { class: 'stack' }, lockedNote,
                    h('div', { class: 'grid cols-2' },
                        panel('Divisions', h('div', { class: 'stack' },
                            h('div', { class: 'field-group' }, h('span', { class: 'field-h' }, 'Presets'), presetRow),
                            h('div', { class: 'field-group' }, h('span', { class: 'field-h' }, 'Names'), nameRow),
                            FFL.tableOf(['Team', { label: 'Division', w: '200px' }], rows))),
                        panel('Schedule format', h('div', { class: 'stack' },
                            h('div', { class: 'small muted' }, `${weeks} regular-season weeks, ${teams.length} teams in ${sizes().length} division${sizes().length === 1 ? '' : 's'} of ${[...new Set(sizes())].sort((a, b) => a - b).join(' or ')}.`),
                            h('div', { class: 'row' }, h('label', { class: 'field' }, 'Regular-season weeks', weeksIn),
                                data.locked ? h('label', { class: 'check' }, replayBox, h('span', {}, 'Redo weeks already played')) : null),
                            ...radios,
                            h('div', { class: 'row' }, save, h('a', { class: 'btn', href: FFL.pageUrl('schedule.html') }, 'Edit the schedule by hand')))))));
            }
            draw_();
            return box;
        }

        // -- playoff format ------------------------------------------------------------------------------------------------------------

        async function playoffs() {
            const info = await get(`/api/leagues/${id}/brackets/format`);
            const f = { ...info.format };
            const box = h('div', {}), opts = h('div', { class: 'stack' }), preview = h('div', {}), weeksNote = h('div', { class: 'small muted' });
            let timer = 0;
            const num = (key, label, min, max) => {
                const inp = h('input', { type: 'number', min, max, value: f[key] ?? min, style: { width: '6rem' }, oninput: () => { f[key] = Number(inp.value); later(); } });
                return h('label', { class: 'field' }, label, inp);
            };
            const check = (key, label) => {
                const cb = h('input', { type: 'checkbox', checked: !!f[key], onchange: () => { f[key] = cb.checked; later(); } });
                return h('label', { class: 'check' }, cb, label);
            };
            const text = (key, label) => {
                const inp = h('input', { type: 'text', maxlength: 30, value: f[key] || '', style: { width: '11rem' }, oninput: () => { f[key] = inp.value; later(); } });
                return h('label', { class: 'field' }, label, inp);
            };
            const select = (key, label, choices) => {
                const sel = h('select', { onchange: () => { f[key] = /^\d+$/.test(sel.value) ? Number(sel.value) : sel.value; later(); } },
                    choices.map(([v, l]) => h('option', { value: v, selected: String(f[key]) === String(v) }, l)));
                return h('label', { class: 'field' }, label, sel);
            };
            const per = Math.floor(info.teams / Math.max(info.divisions, 1)), auto = per >= 4 ? 2 : 1;
            const playin = Math.max(0, Math.min(4, per - auto)) - (Math.max(0, Math.min(4, per - auto)) % 2);
            const DEFAULTS = {
                top_half: { teams: Math.max(2, Math.floor(info.teams / 2)) },
                wild_card: { teams: Math.max(info.divisions, Math.min(info.teams, info.divisions >= 4 ? 8 : 6)) },
                play_in: { auto_per_division: auto, play_in_per_division: playin, pairing: 'division' },
                wild_card_play_in: { teams: Math.min(info.teams - 2, Math.max(info.divisions, 6)), play_in: 2 },
                double_elim: { teams: Math.min(info.teams, 4), reset: false },
            };
            function drawOptions() {
                const k = f.format, parts = [];
                if (k === 'top_half' || k === 'wild_card' || k === 'double_elim') parts.push(num('teams', 'Playoff teams', k === 'wild_card' ? info.divisions : 2, info.teams));
                if (k === 'wild_card_play_in') parts.push(num('teams', 'Teams straight in', info.divisions, info.teams), num('play_in', 'Wild cards in the play-in', 2, info.teams));
                if (k === 'play_in') {
                    parts.push(num('auto_per_division', 'Straight in per division', 0, 16), num('play_in_per_division', 'Play-in teams per division', 0, 16));
                    if (info.divisions === 2) parts.push(select('pairing', 'Play-in games', [['division', 'Inside each division (3 v 6, 4 v 5)'], ['cross', 'Across the two divisions (A3 v B6, B4 v A5)']]));
                }
                parts.push(select('final_weeks', 'The final lasts', [[1, 'One week'], [2, 'Two weeks']]));
                if (k === 'double_elim') parts.push(check('reset', 'Play a second final if the losers-bracket champion wins the first'));
                else parts.push(select('placement', 'Placement games', [['none', 'None'], ['third', 'A third-place game'], ['all', 'A game for every place']]));
                parts.push(h('div', { class: 'field-group' }, h('span', { class: 'field-h' }, 'Teams outside the playoffs'),
                    h('div', { class: 'row' }, check('consolation', 'Consolation bracket (the winner advances)'), text('consolation_name', 'Called')),
                    h('div', { class: 'row' }, check('punishment', 'Punishment bracket (the loser advances to last place)'), text('punishment_name', 'Called')),
                    h('div', { class: 'small muted' }, 'With both, the better half of those teams play the consolation bracket and the rest the punishment bracket.')));
                mount(opts, h('div', { class: 'stack' }, parts));
            }
            function later() { clearTimeout(timer); timer = setTimeout(showPreview, 350); }
            async function showPreview() {
                try {
                    const v = await post(`/api/leagues/${id}/brackets/format/preview`, { format: f });
                    const weeks = v.brackets.flatMap((b) => b.rounds.flatMap((r) => r.games.flatMap((g) => g.weeks)));
                    weeksNote.textContent = weeks.length ? `${Math.min(...weeks) === Math.max(...weeks) ? `Playoff week ${weeks[0]}` : `Playoff weeks ${Math.min(...weeks)} to ${Math.max(...weeks)}`}. The regular season is ${info.regular_season_weeks} weeks; the NFL season ends after week ${info.last_week}.` : '';
                    const el = h('div', {}); el.innerHTML = window.BracketBoard.all(v, { owner: false });
                    mount(preview, el);
                } catch (e) {
                    weeksNote.textContent = '';
                    mount(preview, h('div', { class: 'banner bad' }, e.message.charAt(0).toUpperCase() + e.message.slice(1)));
                }
            }
            const cards = info.formats.map((x) => {
                const rb = h('input', { type: 'radio', name: 'po-fmt', value: x.key, checked: x.key === f.format, disabled: info.started, onchange: () => {
                    f.format = x.key; Object.assign(f, DEFAULTS[x.key] || {}); drawOptions(); later();
                } });
                return h('label', { class: 'check', style: { alignItems: 'flex-start' } }, rb, h('span', {}, h('b', {}, x.name), h('div', { class: 'small muted' }, x.about)));
            });
            const save = h('button', { class: 'btn primary', type: 'button', disabled: info.started, onclick: (e) => run(e.target, async () => {
                await put(`/api/leagues/${id}/brackets/format`, { format: f });
                toast('Playoff format saved. The brackets were rebuilt.', 'good');
                await draw();
            }) }, 'Save playoff format');
            drawOptions();
            mount(box, h('div', { class: 'stack' },
                info.started ? h('div', { class: 'banner' }, 'The playoffs have started, so the format is fixed. Single games can still be edited on the Playoffs page.') : null,
                h('div', { class: 'grid cols-2' },
                    panel('Format', h('div', { class: 'stack' }, ...cards)),
                    panel('Options', h('div', { class: 'stack' }, opts, weeksNote,
                        h('div', { class: 'row' }, save, h('a', { class: 'btn', href: FFL.pageUrl('brackets.html') }, 'Edit single games'))))),
                panel(info.saved ? 'Preview' : 'Preview (not saved yet)', preview)));
            showPreview();
            return box;
        }

        // -- teams and invites ---------------------------------------------------------------------------------------------------------

        // -- the league's name and logo (every page shows them) ---------------------------------------------------------------

        async function branding() {
            const site = await get('/api/site');
            const name = h('input', { type: 'text', maxlength: 80, value: site.name, style: { width: '100%' } });
            const img = h('img', { src: site.logo_url, alt: 'League logo' });
            const file = h('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp' });
            file.addEventListener('change', () => {
                const f = file.files && file.files[0];
                if (!f) return;
                if (f.size > 2 * 1024 * 1024) { toast('The logo must be 2 MB or smaller.', 'bad'); return; }
                const reader = new FileReader();
                reader.onload = () => run(null, async () => {
                    const r = await post('/api/site/logo', { filename: f.name, data: reader.result });
                    img.src = r.logo_url;
                    document.querySelectorAll('.brand img').forEach((x) => { x.src = r.logo_url; });
                    toast('Logo updated', 'good');
                    await draw();
                });
                reader.readAsDataURL(f);
            });
            return h('div', { class: 'grid cols-2' },
                panel('League name', h('div', { class: 'stack' },
                    h('label', { class: 'field' }, 'Shown at the top of every page', name),
                    h('div', {}, h('button', { class: 'btn primary', type: 'button', onclick: (e) => run(e.target, async () => {
                        await put('/api/site', { name: name.value.trim() });
                        toast('Name saved', 'good');
                        window.location.reload();
                    }) }, 'Save name')),
                    h('p', { class: 'small muted' }, 'This is the site\'s name. Each season\'s league also has a name of its own (used for invites and history).'))),
                panel('Logo', h('div', { class: 'brand-edit' }, img, h('div', { class: 'stack gap-sm' },
                    h('label', { class: 'field' }, 'Upload a PNG, JPEG or WebP (square works best, up to 2 MB)', file),
                    site.custom_logo ? h('div', {}, h('button', { class: 'btn small', type: 'button', onclick: (e) => run(e.target, async () => {
                        await del('/api/site/logo'); toast('Back to the default logo', 'good'); window.location.reload();
                    }) }, 'Use the default logo')) : h('p', { class: 'small muted' }, 'Using the default logo.')))));
        }

        // -- this league's past seasons (ESPN or Sleeper) ------------------------------------------------------------------

        async function past() {
            const box = h('div', {});
            FFL.leagueHistoryPanel(box, id);
            return box;
        }

        // -- league history from ESPN ------------------------------------------------------------------------------------------

        async function history() {
            const box = h('div', {});
            FFL.importPanel(box, { leagueName: L.name });
            return h('div', { class: 'stack' },
                h('div', { class: 'banner' }, 'Bring in your league\'s past seasons from ESPN: results, rosters, drafts, standings and records. They appear on the history, stats and record book pages. ',
                    'You can also set a season up here from the import (a new league, separate from ' + L.name + ' ' + L.season + ').'),
                panel('Import from ESPN', box));
        }

        // -- hosting: other people's leagues on this install --------------------------------------------------------------------

        async function hosting() {
            const links = await get('/api/host-links');
            const days = h('input', { type: 'number', min: 1, max: 60, value: 14 });
            const note = h('input', { type: 'text', maxlength: 80, placeholder: 'Who it is for (only you see this)' });
            const out = h('div', {});
            const label = { pending: 'Waiting', redeemed: 'Signed up, no league yet', league: 'League started', expired: 'Expired' };
            return h('div', { class: 'stack' },
                panel('Start another league yourself', h('div', { class: 'stack' },
                    h('p', { class: 'small' }, 'A second league run by you on this server, such as a test league. You choose whether it shows on the public pages.'),
                    h('div', {}, h('a', { class: 'btn primary', href: SITE.url('pages/setup.html') + '?new=1' }, 'Start a league')))),
                panel('New host link', h('div', { class: 'stack' },
                    h('p', { class: 'small' }, 'A host link lets one person start their own league on this server, as its commissioner. It works once. Their league is private to its members: it never shows on this site\'s public pages.'),
                    h('div', { class: 'form-grid' }, h('label', { class: 'field' }, 'Note', note), h('label', { class: 'field' }, 'Days it lasts', days)),
                    h('div', {}, h('button', { class: 'btn primary', type: 'button', onclick: (e) => run(e.target, async () => {
                        const r = await post('/api/host-links', { days: Number(days.value), note: note.value.trim() || null });
                        mount(out, h('label', { class: 'field' }, 'Send this link (shown once)', h('input', { type: 'text', readonly: true, value: window.location.origin + '/host?token=' + r.token, style: { width: '100%' }, onfocus: (ev) => ev.target.select() })));
                        toast('Host link made', 'good');
                    }) }, 'Make link')), out)),
                panel('Host links', links.length ? FFL.tableOf([{ label: 'Note', w: '28%' }, { label: 'Status', w: '22%' }, { label: 'League', w: '26%' }, { label: 'Expires', w: '14%' }, { label: '', w: '10%' }],
                    links.map((l) => h('tr', {},
                        h('td', { class: 'hp-left' }, l.note || '-'),
                        h('td', { class: 'hp-left' }, label[l.status] + (l.used_by_name ? ' (' + l.used_by_name + ')' : '')),
                        h('td', { class: 'hp-left' }, l.league_name ? l.league_name + ' ' + l.season : '-'),
                        h('td', {}, l.status === 'pending' ? fmtTime(l.expires_at) : '-'),
                        h('td', {}, l.status === 'pending' || l.status === 'expired' ? h('button', { class: 'btn small', type: 'button', onclick: (e) => run(e.target, async () => { await del('/api/host-links/' + l.id); await draw(); }) }, 'Remove') : ''))))
                    : emptyBox('No host links yet.')));
        }

        async function people() {
            const [teams, invites, lg] = await Promise.all([FFL.loadTeams(true), get(`/api/leagues/${id}/invites`), get(`/api/leagues/${id}`)]);
            const editable = !!lg.teams_editable;
            const pending = new Map(invites.filter((i) => i.status === 'pending').map((i) => [i.team_id, i]));
            const rows = teams.map((t) => {
                const inv = pending.get(t.id);
                return h('tr', {}, h('td', {}, FFL.teamCell(t)), h('td', {}, t.division || ''),
                    h('td', {}, t.claimed ? h('span', { class: 'pill good' }, 'Joined') : inv ? h('span', { class: 'pill warn' }, 'Invited') : h('span', { class: 'pill' }, 'Open')),
                    h('td', { class: 'num nowrap' }, !t.claimed ? h('button', { class: 'btn small', type: 'button', onclick: () => invite(t) }, inv ? 'New link' : 'Invite') : null,
                        ' ', inv ? h('button', { class: 'btn small danger', type: 'button', onclick: (e) => run(e.target, async () => { await del(`/api/leagues/${id}/invites/${inv.id}`); toast('Invite revoked', 'good'); await draw(); }) }, 'Revoke') : null,
                        ' ', h('button', { class: 'btn small', type: 'button', onclick: () => rename(t) }, 'Edit'),
                        t.claimed && !t.is_yours ? [' ', h('button', { class: 'btn small', type: 'button', title: 'Make a one-time link for ' + (t.owner_name || 'this manager') + ' to choose a new password',
                            onclick: (e) => resetLink(e.target, t) }, 'Password reset')] : null,
                        t.claimed && !t.is_yours ? [' ', h('button', { class: 'btn small', type: 'button', onclick: () => handOver(t) }, 'Hand over')] : null,
                        editable && !t.is_yours ? [' ', h('button', { class: 'btn small danger', type: 'button', onclick: (e) => removeTeam(e.target, t) }, 'Remove')] : null));
            });
            const add = editable ? h('button', { class: 'btn small primary', type: 'button', onclick: () => addTeam(lg) }, 'Add team') : null;
            return panel('Teams', FFL.tableOf(['Team', { label: 'Division', w: '160px' }, { label: 'Status', w: '110px' }, { label: '', w: '440px' }], rows), add);
        }

        /** Commissioner: the team stays (name, logo, roster, record); its manager leaves with their own history. */
        function handOver(t) {
            const owner = h('input', { type: 'text', maxlength: 40, placeholder: t.owner_name || '' });
            modal({ title: 'Hand over ' + t.name, body: h('div', { class: 'stack' },
                h('p', {}, h('b', {}, t.owner_name || 'The manager'), ' leaves the league and keeps their own history. The team keeps its name, logo, roster and record for the next manager.'),
                h('label', { class: 'field' }, 'New manager name', owner)),
            buttons: [{ label: 'Cancel' }, { label: 'Hand over', primary: true, onClick: async () => {
                await post(`/api/leagues/${id}/teams/${t.id}/release`, { owner_name: owner.value.trim() || null });
                toast(t.name + ' is open for a new manager', 'good');
                await invite({ ...t, owner_name: owner.value.trim() || t.owner_name, claimed: false });
            } }] });
        }

        function addTeam(lg) {
            const name = h('input', { type: 'text', maxlength: 40, placeholder: 'Team name' });
            const owner = h('input', { type: 'text', maxlength: 40, placeholder: 'Manager name' });
            const divs = lg.divisions || [];
            const div = divs.length > 1 ? h('select', {}, h('option', { value: '' }, 'Smallest division'), divs.map((d) => h('option', { value: d.id }, d.name))) : null;
            modal({ title: 'Add a team', body: h('div', { class: 'form-grid' }, h('label', { class: 'field' }, 'Team name', name), h('label', { class: 'field' }, 'Manager name', owner),
                div ? h('label', { class: 'field' }, 'Division', div) : null),
            buttons: [{ label: 'Cancel' }, { label: 'Add team', primary: true, onClick: async () => {
                const r = await post(`/api/leagues/${id}/teams`, { name: name.value.trim() || null, owner_name: owner.value.trim() || null, division_id: div && div.value ? Number(div.value) : null });
                showLink('Invite for ' + r.name, r.owner_name, r.invite.join_path);
                await draw();
            } }] });
        }

        async function removeTeam(btn, t) {
            if (!(await confirmDialog('Remove ' + t.name + ' from the league? Its games come off the schedule and the draft order closes up.', 'Remove'))) return;
            await run(btn, async () => { await del(`/api/leagues/${id}/teams/${t.id}`); toast(t.name + ' removed', 'good'); await draw(); });
        }

        function showLink(title, who, path) {
            const link = window.location.origin + path;
            const box = h('input', { type: 'text', readonly: true, value: link, style: { width: '100%' } });
            modal({ title, body: h('div', { class: 'stack' }, h('p', {}, 'Send this link to ', h('b', {}, who || 'the manager'), '. It works once and expires in two weeks.'), box),
            buttons: [{ label: 'Copy link', primary: true, onClick: async () => { box.select(); try { await navigator.clipboard.writeText(link); toast('Copied', 'good'); } catch (e) { toast('Press Ctrl+C to copy', ''); } return false; } }, { label: 'Done' }] });
        }

        async function invite(t) {
            const pendings = await get(`/api/leagues/${id}/invites`);
            const old = pendings.find((i) => i.team_id === t.id && i.status === 'pending');
            if (old) await del(`/api/leagues/${id}/invites/${old.id}`);
            const r = await post(`/api/leagues/${id}/invites`, { team_id: t.id, role: 'manager' });
            const link = window.location.origin + r.join_path;
            const box = h('input', { type: 'text', readonly: true, value: link, style: { width: '100%' } });
            modal({ title: 'Invite for ' + t.name, body: h('div', { class: 'stack' }, h('p', {}, 'Send this link to ', h('b', {}, t.owner_name || 'the manager'), '. It works once and expires in two weeks.'), box,
                h('div', { class: 'small muted' }, 'It is only shown now; make a new link if you lose it.')),
            buttons: [{ label: 'Copy link', primary: true, onClick: async () => { box.select(); try { await navigator.clipboard.writeText(link); toast('Copied', 'good'); } catch (e) { toast('Press Ctrl+C to copy', ''); } return false; } }, { label: 'Done' }] });
            await draw();
        }

        /** A one-time password reset link for a team's manager (Gridiron sends no email: the commissioner passes it on). */
        async function resetLink(btn, t) {
            if (!(await confirmDialog('Make a password reset link for ' + (t.owner_name || t.name) + '? Anyone with the link can set a new password for their account, so send it only to them. Using it signs them out everywhere.', 'Make link'))) return;
            await run(btn, async () => {
                const r = await post(`/api/leagues/${id}/teams/${t.id}/password-reset`);
                const url = window.location.origin + r.reset_path;
                const box = h('input', { type: 'text', readonly: true, value: url, style: { width: '100%' } });
                modal({ title: 'Password reset for ' + r.display_name, body: h('div', { class: 'stack' },
                    h('p', {}, 'Send this link to ', h('b', {}, r.display_name), ' (' + r.team + '). It works once and expires ' + fmtTime(r.expires_at) + '.'),
                    box,
                    h('div', { class: 'small muted' }, 'It is only shown now. Making another link cancels this one.')),
                buttons: [{ label: 'Copy link', primary: true, onClick: async () => { box.select(); try { await navigator.clipboard.writeText(url); toast('Copied', 'good'); } catch (e) { toast('Press Ctrl+C to copy', 'bad'); return false; } } }, { label: 'Done' }] });
            });
        }

        function rename(t) {
            const name = h('input', { type: 'text', value: t.name, maxlength: 40 });
            const ab = h('input', { type: 'text', value: t.abbrev, maxlength: 5 });
            modal({ title: 'Edit team', body: h('div', { class: 'form-grid' }, h('label', { class: 'field' }, 'Team name', name), h('label', { class: 'field' }, 'Abbreviation (2–5)', ab)),
                buttons: [{ label: 'Cancel' }, { label: 'Save', primary: true, onClick: async () => { await patch(`/api/leagues/${id}/teams/${t.id}`, { name: name.value.trim(), abbrev: ab.value.trim().toUpperCase() }); toast('Saved', 'good'); await draw(); } }] });
        }

        await draw();
    });
})();
