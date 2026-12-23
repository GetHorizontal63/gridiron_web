/* Importing a league's history from ESPN, and setting a season up here from it. Used by first-run setup and by
   Manage League > History. FFL.importPanel(box, {onLeague(result)}) draws everything into `box`. */
(function () {
    'use strict';
    const { h, mount, get, post, put, run, toast, panel, fmtTime } = FFL;

    function inviteList(invites) {
        const origin = window.location.origin;
        return h('div', { class: 'stack gap-sm' },
            h('p', { class: 'small' }, 'Send each manager their link. Each works once and expires in two weeks; you can make new ones in Manage League > Teams & invites.'),
            FFL.tableOf([{ label: 'Team', w: '40%' }, 'Invite link'], invites.map((i) => h('tr', {},
                h('td', { class: 'hp-left' }, (i.team || '') + (i.owner ? ' (' + i.owner + ')' : '')),
                h('td', { class: 'hp-left' }, h('input', { type: 'text', readonly: true, value: origin + '/join?token=' + i.token, style: { width: '100%' },
                    onfocus: (e) => e.target.select() }))))));
    }

    FFL.importPanel = function (box, opts) {
        opts = opts || {};
        let timer = null;
        const now = new Date();
        const season = now.getMonth() >= 2 ? now.getFullYear() : now.getFullYear() - 1;

        function form() {
            const id = h('input', { type: 'number', min: 1, placeholder: 'e.g. 1234567' });
            const first = h('input', { type: 'number', min: 2004, max: season + 1, value: season - 4 });
            const last = h('input', { type: 'number', min: 2004, max: season + 1, value: season });
            const s2 = h('input', { type: 'password', autocomplete: 'off', placeholder: 'only for private leagues' });
            const swid = h('input', { type: 'password', autocomplete: 'off', placeholder: '{XXXXXXXX-XXXX-...}' });
            return h('div', { class: 'stack' },
                h('div', { class: 'form-grid' },
                    h('label', { class: 'field' }, 'ESPN league ID', id),
                    h('label', { class: 'field' }, 'First season', first),
                    h('label', { class: 'field' }, 'Last season', last)),
                h('div', { class: 'form-grid' }, h('label', { class: 'field' }, 'espn_s2 cookie', s2), h('label', { class: 'field' }, 'SWID cookie', swid)),
                h('ul', { class: 'help-list' },
                    h('li', {}, 'The league ID is the number after ', h('code', {}, 'leagueId='), ' in your ESPN league page\'s address.'),
                    h('li', {}, 'Public leagues need nothing else. For a private league, sign in at espn.com, open your browser\'s developer tools > Application (Storage) > Cookies > espn.com, and copy ',
                        h('code', {}, 'espn_s2'), ' and ', h('code', {}, 'SWID'), '.'),
                    h('li', {}, 'The cookies are sent to ESPN for this import only and are never saved. Importing again replaces the history.')),
                h('div', {}, h('button', { class: 'btn primary', type: 'button', onclick: (e) => run(e.target, async () => {
                    if (!id.value) throw new Error('Enter the ESPN league ID.');
                    await post('/api/history/import', { espn_league_id: Number(id.value), first_season: Number(first.value), last_season: Number(last.value),
                        espn_s2: s2.value.trim() || null, swid: swid.value.trim() || null });
                    s2.value = swid.value = '';
                    watch();
                }) }, 'Import from ESPN')));
        }

        function progress(st) {
            const pct = st.total ? Math.round(100 * st.done / st.total) : 0;
            return h('div', { class: 'stack gap-sm' },
                h('div', { class: 'row between' }, h('b', {}, st.state === 'running' ? 'Importing… ' + pct + '%' : st.state === 'failed' ? 'Import stopped' : 'Import finished'),
                    h('span', { class: 'small muted' }, st.step || '')),
                h('div', { class: 'imp-progress' }, h('span', { style: { width: (st.state === 'done' ? 100 : pct) + '%' } })),
                h('div', { class: 'imp-log' }, (st.log || []).join('\n')),
                st.error ? h('div', { class: 'banner bad' }, st.error) : null);
        }

        function setUp(result) {
            const seasonSel = h('select', {}, result.seasons.slice().reverse().map((s) => h('option', { value: s }, s)));
            const ownerSel = h('select', {}, h('option', { value: '' }, 'Choose your team…'), result.owners.map((o) => h('option', { value: o }, o)));
            const name = h('input', { type: 'text', maxlength: 60, value: opts.leagueName || result.league_name || '' });
            const out = h('div', {});
            return h('div', { class: 'stack' },
                h('p', { class: 'small' }, 'Imported ' + result.seasons.length + ' season' + (result.seasons.length > 1 ? 's' : '') + ' (' + result.seasons[0] + '–' + result.latest + '). ' +
                    'The history pages show it now. To play a season here, choose it and which team is yours: if ESPN already has that season\'s rosters, they come over with its real schedule; if not, it starts ready for a draft.'),
                h('div', { class: 'form-grid' }, h('label', { class: 'field' }, 'Season to play here', seasonSel), h('label', { class: 'field' }, 'Your team (manager)', ownerSel),
                    h('label', { class: 'field' }, 'League name', name)),
                h('div', {}, h('button', { class: 'btn primary', type: 'button', onclick: (e) => run(e.target, async () => {
                    if (!ownerSel.value) throw new Error('Choose which team is yours.');
                    const r = await post('/api/history/league', { season: Number(seasonSel.value), owner: ownerSel.value, name: name.value.trim() || null });
                    toast('League set up: ' + (r.mode === 'predraft' ? 'ready for a draft' : 'rosters and schedule imported'), 'good');
                    mount(out, h('div', { class: 'stack' }, h('div', { class: 'banner good' }, 'Your league is ready. You are the commissioner.'), inviteList(r.invites),
                        h('div', {}, h('a', { class: 'btn primary', href: '/pages/members/' + (r.mode === 'predraft' ? 'draft' : 'lineup') + '.html?league=' + r.league_id },
                            r.mode === 'predraft' ? 'Go to the Draft Room' : 'Go to My Team'))));
                    if (opts.onLeague) opts.onLeague(r);
                }) }, 'Set up this season')),
                out);
        }

        async function watch() {
            clearTimeout(timer);
            let st;
            try { st = await get('/api/history/import'); } catch (e) { mount(box, h('div', { class: 'banner bad' }, e.message)); return; }
            if (st.state === 'running') {
                mount(box, progress(st));
                timer = setTimeout(watch, 1500);
            } else if (st.state === 'done') {
                mount(box, h('div', { class: 'stack' }, progress(st), setUp(st.result), opts.allowAgain === false ? null : h('details', {}, h('summary', { class: 'small muted' }, 'Import again'), form())));
            } else if (st.state === 'failed') {
                mount(box, h('div', { class: 'stack' }, progress(st), form()));
            } else {
                mount(box, form());
            }
        }

        watch();
    };

    /* One league's past seasons (Manage League > Past seasons): import them from ESPN or Sleeper into this league's own
       history, then link each team to its manager in that history so records carry straight through. */
    FFL.leagueHistoryPanel = function (box, leagueId) {
        const base = '/api/leagues/' + leagueId + '/history';
        const now = new Date();
        const season = now.getMonth() >= 2 ? now.getFullYear() : now.getFullYear() - 1;
        let timer = null, source = 'espn';

        function form(again) {
            const out = h('div', { class: 'stack' });
            const draw = () => {
                const id = h('input', { type: 'text', inputmode: 'numeric', maxlength: 40, placeholder: source === 'espn' ? 'e.g. 1234567' : 'e.g. 1048293746281957376' });
                const first = h('input', { type: 'number', min: 2004, max: season + 1, value: source === 'espn' ? season - 4 : '' , placeholder: 'All' });
                const last = h('input', { type: 'number', min: 2004, max: season + 1, value: source === 'espn' ? season : '', placeholder: 'All' });
                const s2 = h('input', { type: 'password', autocomplete: 'off', placeholder: 'private leagues only' });
                const swid = h('input', { type: 'password', autocomplete: 'off', placeholder: '{XXXXXXXX-XXXX-...}' });
                const pick = h('div', { class: 'seg' }, [['espn', 'ESPN'], ['sleeper', 'Sleeper']].map(([k, label]) =>
                    h('button', { type: 'button', class: k === source ? 'on' : '', onclick: () => { source = k; draw(); } }, label)));
                mount(out, h('div', { class: 'stack' }, pick,
                    h('div', { class: 'form-grid' },
                        h('label', { class: 'field' }, (source === 'espn' ? 'ESPN' : 'Sleeper') + ' league ID', id),
                        h('label', { class: 'field' }, 'First season', first),
                        h('label', { class: 'field' }, 'Last season', last)),
                    source === 'espn' ? h('div', { class: 'form-grid' }, h('label', { class: 'field' }, 'espn_s2 cookie', s2), h('label', { class: 'field' }, 'SWID cookie', swid)) : null,
                    h('ul', { class: 'help-list' }, source === 'espn'
                        ? [h('li', {}, 'League ID: the number after ', h('code', {}, 'leagueId='), ' in your ESPN league page\'s address.'),
                           h('li', {}, 'Private leagues: copy ', h('code', {}, 'espn_s2'), ' and ', h('code', {}, 'SWID'), ' from espn.com\'s cookies (developer tools > Application > Cookies). Used for this import only, never saved.')]
                        : [h('li', {}, 'League ID: the number after ', h('code', {}, '/leagues/'), ' in your Sleeper league\'s address (the latest season). Earlier seasons are found from it.')]),
                    h('div', {}, h('button', { class: 'btn primary', type: 'button', onclick: (e) => run(e.target, async () => {
                        const ref = id.value.trim();
                        if (!/^\d+$/.test(ref)) throw new Error('Enter the league ID (numbers only).');
                        await post(base + '/import', { source, league: ref, first_season: first.value ? Number(first.value) : null,
                            last_season: last.value ? Number(last.value) : null, espn_s2: s2.value.trim() || null, swid: swid.value.trim() || null });
                        s2.value = swid.value = '';
                        watch();
                    }) }, again ? 'Import again' : 'Import'))));
            };
            draw();
            return out;
        }

        function progress(st) {
            const pct = st.total ? Math.round(100 * st.done / st.total) : 0;
            return h('div', { class: 'stack gap-sm' },
                h('div', { class: 'row between' }, h('b', {}, st.state === 'running' ? 'Importing… ' + pct + '%' : st.state === 'failed' ? 'Import stopped' : 'Import finished'),
                    h('span', { class: 'small muted imp-step' }, st.step || '')),
                h('div', { class: 'imp-progress' }, h('span', { style: { width: (st.state === 'done' ? 100 : pct) + '%' } })),
                h('div', { class: 'imp-log' }, (st.log || []).join('\n')),
                st.error ? h('div', { class: 'banner bad' }, st.error) : null);
        }

        async function linker() {
            const got = await get(base + '/owners');
            if (!got.owners.length) return null;
            const sels = got.teams.map((t) => {
                const sel = h('select', { 'aria-label': 'Manager for ' + t.name, style: { width: '100%' } }, h('option', { value: '' }, 'Not linked'),
                    got.owners.map((o) => h('option', { value: o.owner_id, selected: o.owner_id === t.owner_id },
                        o.name + (o.first ? ' (' + (o.first === o.last ? o.first : o.first + '–' + o.last) + ')' : ''))));
                return [t, sel];
            });
            return h('div', { class: 'stack' },
                FFL.tableOf([{ label: 'Team', w: '34%' }, { label: 'Manager', w: '26%' }, 'Imported manager'], sels.map(([t, sel]) => h('tr', {},
                    h('td', { class: 'hp-left' }, t.name), h('td', { class: 'hp-left' }, t.owner_name), h('td', { class: 'hp-left' }, sel)))),
                h('div', {}, h('button', { class: 'btn primary', type: 'button', onclick: (e) => run(e.target, async () => {
                    const links = {};
                    for (const [t, sel] of sels) links[t.team_id] = sel.value ? Number(sel.value) : null;
                    await put(base + '/owners', { links });
                    toast('Managers linked', 'good');
                }) }, 'Save links')));
        }

        async function watch() {
            clearTimeout(timer);
            let st;
            try { st = await get(base); } catch (e) { mount(box, h('div', { class: 'banner bad' }, e.message)); return; }
            const job = st.job;
            if (job && job.state === 'running') {
                mount(box, panel('Importing', progress(job)));
                timer = setTimeout(watch, 1500);
                return;
            }
            const done = st.imported;
            const parts = [];
            if (job && job.state === 'failed') parts.push(panel('Import', progress(job)));
            if (done) {
                const s = done.seasons || [];
                parts.push(panel('Imported', h('ul', { class: 'kv' },
                    h('li', {}, h('span', {}, 'From'), h('b', {}, done.source === 'espn' ? 'ESPN' : 'Sleeper')),
                    h('li', {}, h('span', {}, 'League'), h('b', {}, done.league_name || done.ref)),
                    h('li', {}, h('span', {}, 'Seasons'), h('b', {}, s.length ? (s[0] === s[s.length - 1] ? s[0] : s[0] + '–' + s[s.length - 1]) + ' (' + s.length + ')' : '—')),
                    h('li', {}, h('span', {}, 'When'), h('b', {}, done.imported_at ? fmtTime(done.imported_at) : '—')))));
                const link = await linker();
                if (link) parts.push(panel('Link managers', link));
            }
            if (st.can_import) parts.push(panel(done ? 'Import again' : 'Import past seasons', form(!!done)));
            mount(box, h('div', { class: 'stack' }, parts));
        }

        watch();
        return () => clearTimeout(timer);
    };

    FFL.inviteList = inviteList;
})();
