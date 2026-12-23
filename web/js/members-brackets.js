/* Playoff brackets: everyone sees them; the commissioner can build, edit and override them. */
(function () {
    'use strict';
    const { h, mount, get, post, patch, put, del, panel, fmtNum, fmtTime, emptyBox, toast, run, modal, confirmDialog } = FFL;
    const E = FFL.editors;

    const STATUS_LABEL = { pending: 'Waiting', ready: 'Upcoming', final: 'Final', bye: 'Bye', void: 'Not played' };

    FFL.boot({ active: 'brackets', title: 'Playoffs', sub: 'Championship, play-in and consolation brackets' }, async (ctx, body) => {
        const id = ctx.leagueId, L = ctx.league;
        const teams = await FFL.loadTeams();
        const tmap = FFL.teamMap(teams);
        // before the regular season ends the bracket shows who'd be in it if the season ended today (the site's Bracket Outlook)
        let mode = { projected: true, live: false, edit: false };
        let data = null;
        const records = {};
        let standingsData = null;
        try {
            const st = await get(`/api/leagues/${id}/standings`);
            standingsData = st;
            for (const d of st.divisions) for (const t of d.teams) records[t.team_id] = t.wins + '-' + t.losses + (t.ties ? '-' + t.ties : '');
        } catch (e) { /* records are a nicety */ }

        const actions = document.getElementById('head-actions');

        async function load() {
            const q = [mode.projected ? 'projected=true' : '', mode.live ? 'live=true' : ''].filter(Boolean).join('&');
            data = await get(`/api/leagues/${id}/brackets${q ? '?' + q : ''}`);
            draw();
        }

        function toggle(label, key, help) {
            const cb = h('input', { type: 'checkbox', checked: mode[key], onchange: () => { mode[key] = cb.checked; if (key === 'edit') draw(); else load().catch(FFL.fail); } });
            return h('label', { class: 'check', title: help }, cb, label);
        }

        function allGames() {
            const out = [];
            for (const b of data.brackets) for (const r of b.rounds) for (const g of r.games) out.push({ key: g.key, label: `${b.name}: ${g.round_name} #${g.slot}`, game: g, bracket: b });
            return out;
        }

        function env(excludeKey) {
            return { teams: teams.map((t) => ({ id: t.id, name: t.name })), divisions: L.divisions.map((d) => ({ id: d.id, name: d.name })),
                games: allGames().filter((g) => g.key !== excludeKey).map((g) => ({ key: g.key, label: g.label })) };
        }

        // -- the bracket tree, drawn like the Play-Off Picture page (css/bracket.css) -----------------------------------------------

        /** Who feeds whom. A game's children are the games whose WINNER plays in it (in a punishment bracket, where the loser
         *  advances, the games whose LOSER plays in it, within that bracket); each game has one parent, any other
         *  "winner/loser of" entrant is just a label. Games that feed a game in another bracket (the play-in) are drawn
         *  inside that tree. */
        function treeModel() {
            const all = [];
            data.brackets.forEach((b) => b.rounds.forEach((r) => r.games.forEach((g) => all.push({ g, b }))));
            const byKey = new Map(all.map((x) => [x.g.key, x]));
            const claimed = new Set();
            const kids = new Map();
            for (const x of all) {
                const list = [];
                for (const side of ['a', 'b']) {
                    const src = x.g[side].source, want = x.b.role === 'punishment' ? 'loser' : 'winner';
                    if (src.kind === want && byKey.has(src.game) && !claimed.has(src.game) && src.game !== x.g.key
                        && (want === 'winner' || byKey.get(src.game).b === x.b)) {
                        claimed.add(src.game);
                        list.push(byKey.get(src.game));
                    }
                }
                kids.set(x.g.key, list);
            }
            return { all, kids, claimed };
        }

        function depthOf(x, kids) { const c = kids.get(x.g.key); return c.length ? 1 + Math.max(...c.map((k) => depthOf(k, kids))) : 0; }

        function weeksTag(g) {
            const wk = g.weeks.length > 1 ? 'Wks ' + g.weeks[0] + '\u2013' + g.weeks[g.weeks.length - 1] : 'Wk ' + g.weeks[0];
            return wk + (g.only_if ? ' \u00b7 if needed' : '') + (g.manual_winner_id ? ' \u00b7 set by commissioner' : '');
        }

        function entrantRow(side, g) {
            if (side.bye) return h('div', { class: 'pp-bracket-team pp-bracket-placeholder' }, h('span', { class: 'pp-bracket-name' }, 'Bye'));
            if (!side.team) return h('div', { class: 'pp-bracket-team pp-bracket-placeholder', title: side.label || '' }, h('span', { class: 'pp-bracket-name' }, shortLabel(side.label)));
            const src = side.source || {};
            const seed = (src.kind === 'division_rank' || src.kind === 'overall_rank') ? '#' + src.rank + ' ' : '';
            const won = g.winner_team_id === side.team.team_id;
            const sub = side.score !== null && side.score !== undefined ? fmtNum(side.score, 2) : (records[side.team.team_id] || '');
            return h('div', { class: 'pp-bracket-team' + (won ? ' pp-winner' : ''), title: side.team.name },
                h('span', { class: 'pp-bracket-name' }, seed + (side.team.owner_name || side.team.name)), sub ? h('span', { class: 'pp-bracket-score' }, sub) : null);
        }

        /** Trim a server label to what fits a bracket box: "Winner of Play-in (division 2: 4 v 5)" -> "Winner of play-in 4 v 5". */
        function shortLabel(label) {
            return String(label || 'TBD')
                .replace(/Play-in \(division \d+: (\d+ v \d+)\)/, 'play-in $1')
                .replace(/ of (Championship|Gulag|Play-In) /, ' of ');
        }

        function gameCard(x) {
            const g = x.g;
            const card = h('div', { class: 'pp-bracket-game' + (mode.edit ? ' clickable' : '') + (g.status === 'void' ? ' inactive' : ''), title: g.key },
                h('div', { class: 'br-tag' }, weeksTag(g)), entrantRow(g.a, g), entrantRow(g.b, g));
            if (mode.edit) card.addEventListener('click', () => editGame(g, x.b));
            return card;
        }

        function treeNode(x, kids) {
            const children = kids.get(x.g.key);
            const node = h('div', { class: 'br-node' });
            if (children.length) node.appendChild(h('div', { class: 'br-children' }, children.map((c) => h('div', { class: 'br-branch' }, treeNode(c, kids)))));
            node.appendChild(h('div', { class: 'br-game' + (children.length ? ' br-has-feeders' : '') }, gameCard(x)));
            return node;
        }

        function columnLabels(root, kids) {
            const levels = [];
            (function walk(x, d) { (levels[d] = levels[d] || []).push(x); kids.get(x.g.key).forEach((k) => walk(k, d + 1)); })(root, 0);
            return levels.map((list) => {
                const x = list[0];
                return x.b.kind === 'play_in' ? 'Play-in' : x.g.round_name;
            }).reverse();
        }

        function bracketPanel(b, roots, kids) {
            const trees = roots.map((root) => {
                const labels = columnLabels(root, kids);
                return h('div', { class: 'br-scroll', style: { '--cols': labels.length } }, h('div', { class: 'br-inner' },
                    h('div', { class: 'br-heads' }, labels.map((l) => h('div', { class: 'br-head' }, l))), treeNode(root, kids)));
            });
            return h('section', { class: 'hp-panel br-panel' }, h('h3', { class: 'hp-panel-title' }, h('span', {}, b.name)), trees);
        }

        // -- drawn like the site's Playoff Bracket page (competitions.js): the seed tables, then each bracket as columns of
        //    games, every game midway between the two that feed it, joined by lines (shakuro.css .bracket-* / .pj-*)
        const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
        const node = (html) => { const t = document.createElement('template'); t.innerHTML = html.trim(); return t.content.firstChild; };
        const LETTERS = 'ABCDEFGH';
        const divs = () => (standingsData ? standingsData.divisions : []);
        const letterOf = (divId) => { const i = divs().findIndex((d) => d.division_id === divId); return divs().length > 1 && i >= 0 ? LETTERS[i] : ''; };
        const seedLabel = (src) => !src ? '' : src.kind === 'division_rank' ? src.rank + letterOf(src.division_id) : (src.kind === 'overall_rank' || src.kind === 'seed') ? '#' + src.rank : '';
        const logoOf = (t) => { const full = t && (tmap[t.team_id] || t); return full && full.logo ? FFL.asset(full.logo) : ''; };
        const nameOf = (t) => { const full = tmap[t.team_id] || t; return full.owner_name || t.owner_name || full.name || t.name; };
        const pts = (v) => fmtNum(v, 1);
        const weekText = (g) => g.weeks.length > 1 ? 'Weeks ' + g.weeks.join(' and ') : 'Week ' + g.weeks[0];

        function seedTables() {
            if (!divs().length) return null;
            const tables = divs().map((dv, di) => {
                const L1 = divs().length > 1 ? LETTERS[di] : '';
                const rows = dv.teams.map((t, i) => {
                    const next = dv.teams[i + 1], cut = next && (next.playoff || {}).tag !== (t.playoff || {}).tag;
                    const diff = t.points_for - t.points_against, logo = logoOf(t);
                    return `<tr class="${cut ? 'pj-cut' : ''}${t.team_id === ctx.teamId ? ' me' : ''}"><td><b>${t.rank}${L1}</b></td>
                        <td><span class="team-cell">${logo ? `<img src="${esc(logo)}" alt="">` : ''}<b>${esc(nameOf(t))}</b></span></td>
                        <td class="num">${t.wins}-${t.losses}${t.ties ? '-' + t.ties : ''}</td><td class="num">${(diff >= 0 ? '+' : '') + pts(diff)}</td>
                        <td class="num">${pts(t.points_for)}</td><td class="muted">${esc((t.playoff || {}).label || '')}</td></tr>`;
                }).join('');
                return `<div class="panel" style="margin:0"><h3 class="panel-title" style="margin-bottom:12px">${L1 ? L1 + ' · ' : ''}${esc(dv.name || 'League')}</h3>
                    <div class="table-scroll"><table class="data-table" style="min-width:540px"><colgroup><col style="width:11%"><col style="width:35%"><col style="width:11%"><col style="width:13%"><col style="width:13%"><col style="width:17%"></colgroup>
                    <thead><tr><th>Seed</th><th>Manager</th><th class="num">W-L</th><th class="num">Diff</th><th class="num">PF</th><th>Path</th></tr></thead><tbody>${rows}</tbody></table></div></div>`;
            });
            return node(`<div class="pj-seeds${tables.length > 1 ? ' two' : ''}">${tables.join('')}</div>`);
        }

        /** Each bracket's board. Play-in games whose winners move into a bracket are drawn as that bracket's first column. */
        function boardPanels() {
            const owner = new Map();   // game key -> its bracket
            data.brackets.forEach((b) => b.rounds.forEach((r) => r.games.forEach((g) => owner.set(g.key, b))));
            const feeds = new Map(), merged = new Set();
            for (const b of data.brackets) {
                if (b.role === 'punishment' || b.advance === 'loser') continue;
                const fed = new Set();
                b.rounds.forEach((r) => r.games.forEach((g) => ['a', 'b'].forEach((s) => {
                    const src = g[s].source || {};
                    const ob = src.kind === 'winner' ? owner.get(src.game) : null;
                    if (ob && ob !== b && !merged.has(ob)) fed.add(ob);
                })));
                for (const ob of fed) {
                    const all = ob.rounds.flatMap((r) => r.games);
                    const intoB = all.every((g) => b.rounds.some((r) => r.games.some((x) => ['a', 'b'].some((s) => (x[s].source || {}).kind === 'winner' && x[s].source.game === g.key))));
                    if (intoB) { merged.add(ob); feeds.set(b, [...(feeds.get(b) || []), ob]); }
                }
            }
            return data.brackets.filter((b) => !merged.has(b)).map((b) => {
                const rounds = [...(feeds.get(b) || []).flatMap((ob) => ob.rounds), ...b.rounds];
                const loser = b.role === 'punishment' || b.advance === 'loser';
                const title = `${esc(b.name)}${loser ? ' <span class="muted" style="font-size:12px">(loser advances)</span>' : ''}`;
                const el = node(`<div class="panel"><h3 class="panel-title" style="margin-bottom:14px">${title}</h3>${board({ ...b, advance: loser ? 'loser' : 'winner', rounds })}</div>`);
                if (mode.edit) el.querySelectorAll('[data-game]').forEach((m) => m.addEventListener('click', () => editGame(m._g || findGame(m.dataset.game), owner.get(m.dataset.game))));
                return el;
            });
        }
        function findGame(key) { for (const b of data.brackets) for (const r of b.rounds) for (const g of r.games) if (g.key === key) return g; return null; }

        function board(sb) {
            const weeks = new Set(sb.rounds.flatMap((r) => r.games.map((g) => g.weeks[0])));
            const n = weeks.size;
            const avail = Math.min(body.clientWidth || 1140, 1140) - 46;                    // panel padding + border
            const GAPX = n > 1 ? Math.max(22, Math.min(56, Math.floor((avail - n * 250) / (n - 1)))) : 0;
            const COLW = Math.max(190, Math.min(250, Math.floor((avail - (n - 1) * GAPX) / n)));
            const L = BracketBoard.layout(sb, { col: COLW, gap: GAPX, vgap: 18, box: 106, top: 30, nocap: true });
            const by = new Map(L.games.map((p) => [p.g.key, p]));
            const mid = (p) => p.y + 53;
            const lines = L.links.map(([child, par]) => {
                const c = by.get(child), p = by.get(par);
                if (!c || !p) return '';
                const x1 = c.x + COLW, xm = x1 + (p.x - x1) / 2;
                return `<path d="M${x1} ${mid(c)} H${xm} V${mid(p)} H${p.x}"/>`;
            }).join('');
            const row = (side, g) => {
                const seed = `<span class="pj-seed">${esc(seedLabel(side.source))}</span>`;
                if (!side.team) return `<div class="pj-tbd">${seed}<span>${esc(side.bye ? 'Bye' : shortLabel(side.label))}</span><span></span></div>`;
                const t = side.team, won = !!g.winner_team_id && g.winner_team_id === t.team_id, logo = logoOf(t);
                const sc = side.score != null ? pts(side.score) : (records[t.team_id] || '');
                return `<div class="${t.team_id === ctx.teamId ? 'pj-me' : ''}">${seed}<span class="pj-name">${logo ? `<img src="${esc(logo)}" alt="">` : ''}<a${won ? ' class="w"' : ''}>${esc(nameOf(t))}</a></span>
                    <span class="s${won ? ' w' : ''}">${esc(sc)}</span></div>`;
            };
            const boxes = L.games.map((p) => {
                const g = p.g, live = g.status === 'ready' && (g.a.score != null || g.b.score != null);
                const foot = `${g.round_name} · ${weekText(g)}${g.status === 'final' ? ' · Final' : live ? ' · Live' : g.only_if ? ' · if needed' : ''}`;
                return `<div class="bracket-slot" style="left:${p.x}px;top:${p.y}px;width:${COLW}px"><div class="match pj-match${mode.edit ? ' row-link' : ''}" data-game="${esc(g.key)}">${row(g.a, g)}${row(g.b, g)}
                    <span class="match-open pj-foot">${esc(foot)}</span></div></div>`;
            }).join('');
            const heads = L.cols.map((c) => `<h4 class="bracket-round" style="left:${c.x}px;width:${COLW}px">${esc(c.name)} · ${esc(c.span.replace(/^Weeks? /, (m) => m.startsWith('Weeks') ? 'Wks ' : 'Wk '))}</h4>`).join('');
            return `<div class="bracket-scroll"><div class="bracket-board" style="width:${L.w}px;height:${L.h}px">
                <svg class="bracket-lines" width="${L.w}" height="${L.h}" aria-hidden="true">${lines}</svg>${heads}${boxes}</div></div>`;
        }

        function adminPanel() {
            const rows = data.brackets.map((b) => h('tr', {}, h('td', { class: 'hp-left' }, b.name), h('td', {}, b.kind.replace(/_/g, ' ')),
                h('td', { class: 'num' }, b.rounds.reduce((n, r) => n + r.games.length, 0) + ' games'),
                h('td', { class: 'num' }, h('button', { class: 'btn small danger', type: 'button', onclick: () => removeBracket(b) }, 'Delete'))));
            return panel('Manage brackets', FFL.tableOf(['Bracket', 'Type', { label: 'Games', num: true }, ''], rows));
        }

        function draw() {
            const actions = document.getElementById('head-actions');
            mount(actions, FFL.field('View', h('div', { class: 'row' }, toggle('Projected from today\'s standings', 'projected', 'Preview the bracket using current standings'),
                toggle('Live scores', 'live', 'Include this week\'s in-progress scores'))),
                ctx.isCommish && !data.preview ? FFL.field('Commissioner', h('div', { class: 'row' }, toggle('Edit', 'edit', 'Change games, weeks and entrants'),
                    mode.edit ? h('button', { class: 'btn small primary', type: 'button', onclick: newBracket }, '+ New bracket') : null)) : null);
            const parts = [];
            if (data.preview && !data.problem) parts.push(h('div', { class: 'banner' }, (data.format_name || 'Playoffs') + ', seeded from today\'s standings.',
                ctx.isCommish ? h('a', { href: `commissioner.html?league=${id}&tab=playoffs`, style: { marginLeft: '8px' } }, 'Change the format') : null));
            if (data.live_error) parts.push(h('div', { class: 'banner bad' }, data.live_error));
            if (!data.brackets.length && data.problem) parts.push(h('div', { class: 'banner bad' }, data.problem.charAt(0).toUpperCase() + data.problem.slice(1),
                ctx.isCommish ? h('a', { href: `commissioner.html?league=${id}&tab=playoffs`, style: { marginLeft: '8px' } }, 'Change the format') : null));
            if (!data.brackets.length) {
                parts.push(panel('No brackets yet', h('div', { class: 'stack' },
                    h('p', { class: 'muted' }, ctx.isCommish
                        ? 'Build the playoff structure: start from the 2026 layout, or make your own (single elimination, double elimination, play-in round).'
                        : 'The commissioner hasn\'t set up the playoff brackets yet.'),
                    ctx.isCommish ? h('div', { class: 'row' },
                        h('button', { class: 'btn primary', type: 'button', onclick: preset }, 'Use the 2026 layout'),
                        h('button', { class: 'btn', type: 'button', onclick: newBracket }, 'Build my own')) : null)));
            }
            if (data.brackets.length) { const s = seedTables(); if (s) parts.push(s); parts.push(...boardPanels()); }
            if (mode.edit && data.brackets.length) parts.push(adminPanel());
            mount(body, h('div', { class: 'stack' }, parts));
        }

        // -- commissioner actions -----------------------------------------------------------------------------------

        async function preset() {
            const R = L.regular_season_weeks;
            const playin = E.weeksInput([R + 1], {});
            const champ = [1, 2, 3].map((i) => E.weeksInput([R + 1 + i], {}));
            const body2 = h('div', { class: 'stack' },
                h('p', { class: 'muted small' }, 'Top 2 per division go to the championship bracket, ranks 3–6 play in (3 v 6, 4 v 5), play-in winners join the championship bracket, everyone else goes to the Gulag. Change any week below (a final can span two weeks, e.g. "17, 18"). Everything stays editable afterwards.'),
                h('div', { class: 'form-grid' },
                    h('label', { class: 'field' }, 'Play-in week', playin),
                    h('label', { class: 'field' }, 'Round 1 weeks', champ[0]),
                    h('label', { class: 'field' }, 'Round 2 weeks', champ[1]),
                    h('label', { class: 'field' }, 'Final weeks', champ[2])));
            modal({ title: '2026 playoff layout', body: body2, buttons: [{ label: 'Cancel' }, { label: 'Create', primary: true, onClick: async () => {
                const weeks = { playin: E.parseWeeks(playin.value, 'Play-in'), championship: champ.map((c, i) => E.parseWeeks(c.value, 'Round ' + (i + 1))) };
                weeks.gulag = weeks.championship;
                await post(`/api/leagues/${id}/brackets/preset/2026`, { weeks });
                toast('Brackets created', 'good');
                mode.edit = true;
                await load();
            } }] });
        }

        async function removeBracket(b) {
            if (!(await confirmDialog('Delete the "' + b.name + '" bracket and all its games? This can\'t be undone.', 'Delete', true))) return;
            try { await del(`/api/leagues/${id}/brackets/${encodeURIComponent(b.key)}`); toast('Bracket deleted', 'good'); await load(); } catch (e) { FFL.fail(e); }
        }

        function editGame(g, b) {
            const locked = g.status === 'final' || g.status === 'bye' || Math.min(...g.weeks) <= L.locked_week;
            const name = h('input', { type: 'text', value: g.round_name, maxlength: 60 });
            const weeks = E.weeksInput(g.weeks);
            const e = env(g.key);
            const ea = E.sourceEditor(g.a.source, e), eb = E.sourceEditor(g.b.source, e);
            const winSel = h('select', {}, h('option', { value: '' }, 'Use the scores'),
                g.a.team ? h('option', { value: g.a.team.team_id, selected: g.manual_winner_id === g.a.team.team_id }, g.a.team.name + ' wins') : null,
                g.b.team ? h('option', { value: g.b.team.team_id, selected: g.manual_winner_id === g.b.team.team_id }, g.b.team.name + ' wins') : null);
            const bodyEl = h('div', { class: 'stack' },
                h('div', { class: 'muted small' }, b.name + ' · game ' + g.key),
                locked ? h('div', { class: 'banner warn' }, 'This game has started or finished, so its weeks and entrants are locked. You can still decide the result by hand below.') : null,
                h('div', { class: 'form-grid' }, h('label', { class: 'field' }, 'Round name', name), h('label', { class: 'field' }, 'Weeks it counts (scores add up)', weeks)),
                h('div', { class: 'stack gap-sm' }, h('div', { class: 'muted small' }, 'FIRST entrant (higher seed, wins a tie)'), ea.el,
                    h('div', { class: 'muted small' }, 'SECOND entrant'), eb.el),
                h('hr', { style: { border: 'none', borderTop: '1px solid var(--line)' } }),
                h('div', { class: 'stack gap-sm' }, h('div', { class: 'muted small' }, 'Decide the result by hand (both teams must be known)'),
                    h('div', { class: 'row' }, winSel, h('button', { class: 'btn small', type: 'button', onclick: (ev) => run(ev.target, async () => {
                        await put(`/api/leagues/${id}/brackets/games/${encodeURIComponent(g.key)}/winner`, { team_id: winSel.value ? Number(winSel.value) : null });
                        toast('Result saved', 'good');
                        m.close();
                        await load();
                    }) }, 'Apply result'))));
            const m = modal({ title: 'Edit game', body: bodyEl, buttons: [{ label: 'Cancel' }, { label: 'Save changes', primary: true, onClick: async () => {
                if (locked) throw new Error('This game is locked; use "Apply result" to decide it.');
                await patch(`/api/leagues/${id}/brackets/games/${encodeURIComponent(g.key)}`,
                    { weeks: E.parseWeeks(weeks.value), a: ea.get(), b: eb.get(), round_name: name.value.trim() || g.round_name });
                toast('Game updated', 'good');
                await load();
            } }] });
        }

        function slug(s) { return s.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 24); }

        function newBracket() {
            const R = L.regular_season_weeks;
            const type = h('select', {}, h('option', { value: 'single_elim' }, 'Single elimination'), h('option', { value: 'double_elim' }, 'Double elimination'),
                h('option', { value: 'play_in' }, 'Play-in round (separate games)'));
            const name = h('input', { type: 'text', maxlength: 40, placeholder: 'e.g. Championship' });
            const key = h('input', { type: 'text', maxlength: 24, placeholder: 'short id, e.g. champ' });
            name.addEventListener('input', () => { if (!key.dataset.touched) key.value = slug(name.value); });
            key.addEventListener('input', () => { key.dataset.touched = '1'; });
            const e = env(null);
            const area = h('div', { class: 'stack' });
            let build = null;

            function rounds(n) { return Math.max(1, Math.ceil(Math.log2(Math.max(n, 2)))); }

            function weekRow(label, count, start) {
                const inputs = [];
                for (let i = 0; i < count; i++) inputs.push(E.weeksInput([start + i]));
                return { inputs, el: h('div', { class: 'form-grid' }, inputs.map((inp, i) => h('label', { class: 'field' }, label + ' ' + (i + 1), inp))) };
            }

            function drawType() {
                const t = type.value;
                if (t === 'play_in') {
                    const pairsBox = h('div', { class: 'stack' });
                    const pairs = [];
                    const addPair = () => {
                        const list = E.entrantList([{ kind: 'overall_rank', rank: pairs.length * 2 + 1 }, { kind: 'overall_rank', rank: pairs.length * 2 + 2 }], e, { pairs: true });
                        const wk = E.weeksInput([R + 1]);
                        const nm = h('input', { type: 'text', maxlength: 60, placeholder: 'Name (optional)' });
                        pairs.push({ list, wk, nm });
                        pairsBox.appendChild(h('div', { class: 'panel-body', style: { border: '1px solid var(--line)', borderRadius: '8px' } }, nm, h('div', { style: { height: '.5rem' } }), list.el,
                            h('label', { class: 'field', style: { marginTop: '.6rem' } }, 'Week(s)', wk)));
                    };
                    addPair();
                    mount(area, pairsBox, h('button', { class: 'btn small', type: 'button', onclick: addPair }, '+ Add game'));
                    build = () => ({ type: 'play_in', pairs: pairs.map((p) => {
                        const s = p.list.get();
                        if (s.length !== 2) throw new Error('each play-in game needs exactly two entrants');
                        return { a: s[0], b: s[1], weeks: E.parseWeeks(p.wk.value), name: p.nm.value.trim() || undefined };
                    }) });
                    return;
                }
                const wrap = h('div', { class: 'stack' });
                const entrants = E.entrantList([1, 2, 3, 4].map((r) => ({ kind: 'overall_rank', rank: r })), e, { onChange: drawWeeks });
                const weekArea = h('div', { class: 'stack' });
                const third = h('input', { type: 'checkbox' });
                const reset = h('input', { type: 'checkbox', checked: true });
                let rowsA = null, rowsB = null, finalW = null, resetW = null, thirdW = null;
                function drawWeeks() {
                    const n = entrants.size(), r = rounds(n);
                    const start = R + 1;
                    if (t === 'single_elim') {
                        rowsA = weekRow('Round', r, start);
                        thirdW = E.weeksInput([start + r - 1]);
                        mount(weekArea, h('div', { class: 'muted small' }, 'Weeks each round is played (a final can span two, e.g. "17, 18"). ' + n + ' entrants = ' + r + ' round' + (r > 1 ? 's' : '') + (n & (n - 1) ? '; the top seeds get byes.' : '.')),
                            rowsA.el, h('label', { class: 'check' }, third, 'Add a third-place game'), h('label', { class: 'field' }, 'Third-place week(s)', thirdW));
                    } else {
                        const lb = 2 * (r - 1);
                        rowsA = weekRow('Winners round', r, start);
                        rowsB = weekRow('Losers round', lb, start + 1);
                        finalW = E.weeksInput([start + r + lb]);
                        resetW = E.weeksInput([start + r + lb + 1]);
                        mount(weekArea, h('div', { class: 'muted small' }, 'Winners bracket (' + r + ' rounds), losers bracket (' + lb + ' rounds), then the grand final.'),
                            rowsA.el, rowsB.el, h('div', { class: 'form-grid' }, h('label', { class: 'field' }, 'Grand final week(s)', finalW)),
                            h('label', { class: 'check' }, reset, 'Grand-final reset game (only played if the losers-bracket champion wins the first)'),
                            h('label', { class: 'field' }, 'Reset game week(s)', resetW));
                    }
                }
                drawWeeks();
                mount(area, h('div', { class: 'muted small' }, 'Entrants in seed order, best first. Use ranks or pick specific teams.'), entrants.el, weekArea);
                build = () => {
                    const list = entrants.get();
                    if (list.length < 2) throw new Error('add at least two entrants');
                    const weeksOf = (r, label) => r.inputs.map((inp, i) => E.parseWeeks(inp.value, label + ' ' + (i + 1)));
                    if (t === 'single_elim') {
                        const out = { type: t, entrants: list, weeks_by_round: weeksOf(rowsA, 'Round') };
                        if (third.checked) { out.third_place = true; out.third_place_weeks = E.parseWeeks(thirdW.value, 'Third place'); }
                        return out;
                    }
                    const out = { type: t, entrants: list, winners_weeks: weeksOf(rowsA, 'Winners round'), losers_weeks: weeksOf(rowsB, 'Losers round'),
                        final_weeks: E.parseWeeks(finalW.value, 'Grand final'), reset: reset.checked };
                    if (reset.checked) out.reset_weeks = E.parseWeeks(resetW.value, 'Reset game');
                    return out;
                };
            }
            type.addEventListener('change', drawType);
            drawType();
            modal({ title: 'New bracket', body: h('div', { class: 'stack' }, h('div', { class: 'form-grid' },
                h('label', { class: 'field' }, 'Type', type), h('label', { class: 'field' }, 'Name', name), h('label', { class: 'field' }, 'Id', key)), area),
            buttons: [{ label: 'Cancel' }, { label: 'Create bracket', primary: true, onClick: async () => {
                if (!name.value.trim()) throw new Error('give the bracket a name');
                if (!key.value.trim()) throw new Error('give the bracket a short id');
                await post(`/api/leagues/${id}/brackets`, { key: key.value.trim(), name: name.value.trim(), template: build() });
                toast('Bracket created', 'good');
                await load();
            } }] });
        }

        await load();
    });
})();
