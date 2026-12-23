/* Lineup editor. Drag a player onto a slot (every slot he can go into lights up), or click a player and then a slot
   (this also works on touch screens, where drag-and-drop doesn't). Dropping onto an occupied slot swaps the two players.
   Save sends the whole lineup; the server re-checks every rule. Player numbers (opponent, points, last game's line) load
   after the roster, from /player-stats. */
(function () {
    'use strict';
    const { h, mount, get, put, post, panel, fmtNum, emptyBox, toast, run, posBadge, nflTag, confirmDialog } = FFL;

    const ELIGIBLE = { QB: ['QB'], RB: ['RB'], WR: ['WR'], TE: ['TE'], FLEX: ['RB', 'WR', 'TE'], 'D/ST': ['D/ST'], K: ['K'], P: ['P'], HC: ['HC'], BE: null, IR: null };
    const ORDER = ['QB', 'RB', 'WR', 'TE', 'FLEX', 'D/ST', 'K', 'P', 'HC', 'BE', 'IR'];
    const IR_OK = ['OUT', 'IR', 'INJURY_RESERVE', 'INJURED_RESERVE', 'SUSPENSION'];
    const SECTIONS = { QB: 'Starting lineup', BE: 'Bench', IR: 'Injured reserve' };   // a heading row above the first slot of each
    // fixed column widths (Player takes the rest): the table never resizes with its data
    const COLUMNS = [{ label: 'Slot', w: '66px' }, 'Player', { label: 'Pos', w: '64px' }, { label: 'Team', w: '78px' }, { label: 'Opp', w: '62px' },
        { label: 'Game', w: '118px' }, { label: 'Wk pts', num: true, w: '72px' }, { label: 'Last wk', num: true, w: '78px' }, { label: 'Season', num: true, w: '70px' },
        { label: 'Avg', num: true, w: '58px' }, { label: 'Last game', left: true, w: '190px' }, { label: '', w: '84px' }];
    const HELP = 'Drag a player to a slot, or click a player and then a slot. Slots he can play light up. Players whose game has started are locked.';

    const norm = (s) => (s ? String(s).trim().toUpperCase().replace(/ /g, '_') : '');

    /** The live NFL game line (from the /live stream) for a player's team, if there is one. */
    function liveGame(games, abbr) {
        if (!games || !abbr) return null;
        const a = String(abbr).toUpperCase();
        for (const g of Object.values(games)) if (String(g.home).toUpperCase() === a || String(g.away).toUpperCase() === a) return g;
        return null;
    }

    function fmtGame(st, g) {
        if (g && g.state === 'in') {
            return h('span', { class: 'game-live' }, h('span', { class: 'live-dot' }), (g.detail || 'LIVE') + ' · ' + g.away_score + '-' + g.home_score);
        }
        if (g && g.state === 'post') return 'FINAL ' + g.away_score + '-' + g.home_score;
        if (!st) return '';
        if (st.bye) return 'BYE';
        if (st.game_state === 'in') return 'LIVE';
        if (st.game_state === 'post') return 'FINAL';
        if (!st.kickoff) return '';
        return new Date(st.kickoff).toLocaleString(undefined, { weekday: 'short', hour: 'numeric', minute: '2-digit' });
    }

    FFL.boot({ active: 'lineup', title: 'My Team' }, async (ctx, body) => {
        const id = ctx.leagueId;
        const teams = await FFL.loadTeams();
        let teamId = Number(FFL.qs('team')) || ctx.teamId || teams[0].id;
        let data = null, entries = [], original = {}, points = {}, stats = null;
        let selected = null;          // player id picked up (by drag or click)
        let rowEls = [];              // [{tr, row}] for the slot rows on screen, so highlights don't need a redraw
        let tableEl = null;
        let games = {};               // live NFL game lines by game id, from the /live stream
        let liveWeek = null;

        async function load() {
            selected = null;
            stats = null;
            data = await get(`/api/leagues/${id}/teams/${teamId}/roster`);
            if (data.flex_positions) ELIGIBLE.FLEX = data.flex_positions;      // the league's FLEX positions
            entries = data.entries.map((e) => ({ ...e }));
            original = {};
            for (const e of entries) original[e.player_id] = e.slot;
            points = {};
            if (liveWeek === data.week) applyLive(lastSnap, false);
            draw();
            const mine = teamId;
            // the numbers arrive a moment later; they never block the lineup
            get(`/api/leagues/${id}/teams/${mine}/player-stats`).then((s) => {
                if (mine !== teamId) return;
                stats = s.players;
                for (const [pid, st] of Object.entries(stats)) if (st.week_pts !== null && st.week_pts !== undefined) points[pid] = st.week_pts;
                if (selected === null) draw();
            }).catch(() => { /* no numbers: the lineup still works */ });
        }

        const dirty = () => entries.some((e) => original[e.player_id] !== e.slot);

        const canPlay = (e, slot) => {
            const ok = ELIGIBLE[slot];
            if (ok && !ok.includes(e.position)) return false;
            if (slot === 'IR' && original[e.player_id] !== 'IR' && !IR_OK.includes(norm(e.injury_status))) return false;
            return true;
        };

        function slotsList() {
            const out = [];
            for (const s of ORDER) {
                const n = data.slots[s] || 0;
                const here = entries.filter((e) => e.slot === s);
                for (let i = 0; i < Math.max(n, here.length); i++) out.push({ slot: s, idx: i, entry: here[i] || null });
            }
            return out;
        }

        const heldPlayer = () => (selected === null ? null : entries.find((x) => x.player_id === selected));

        /** Can the held player go into this row? (He and whoever is there both have to be allowed in each other's slot.) */
        function isTarget(row) {
            const a = heldPlayer();
            if (!a || row.slot === a.slot) return false;
            if (row.entry && row.entry.locked) return false;
            return canPlay(a, row.slot) && (!row.entry || canPlay(row.entry, a.slot));
        }

        /** Why the held player can't go into this row, for the click path. */
        function whyNot(row) {
            const a = heldPlayer();
            if (row.entry && row.entry.locked) return row.entry.name + '\'s game has started; he can\'t move.';
            if (!canPlay(a, row.slot)) return a.name + ' can\'t play ' + row.slot + (row.slot === 'IR' ? ' (not injured)' : '') + '.';
            if (row.entry && !canPlay(row.entry, a.slot)) return row.entry.name + ' can\'t play ' + a.slot + ', so those two can\'t swap.';
            return '';
        }

        // -- highlighting while a player is held (no redraw: a redraw would cancel a drag in progress) --------------

        function highlight() {
            if (!tableEl) return;
            tableEl.classList.add('moving');
            for (const { tr, row } of rowEls) {
                const held = row.entry && row.entry.player_id === selected;
                tr.classList.toggle('picked', !!held);
                tr.classList.toggle('drop-ok', isTarget(row));
                tr.classList.toggle('drop-no', !held && !isTarget(row));
            }
            const help = document.getElementById('lineup-help');
            if (help) help.textContent = 'Now drop (or click) a highlighted slot. Click the player again to put him back.';
        }

        function clearHighlight() {
            if (!tableEl) return;
            tableEl.classList.remove('moving');
            for (const { tr } of rowEls) tr.classList.remove('picked', 'drop-ok', 'drop-no', 'drop-over', 'dragging');
            const help = document.getElementById('lineup-help');
            if (help) help.textContent = HELP;
        }

        /** Move the held player into `row` (swapping with whoever is there). Redraws. */
        function place(row) {
            const a = heldPlayer();
            const e = row.entry;
            if (!a) return;
            if (!isTarget(row)) { const why = whyNot(row); if (why) toast(why, 'bad'); selected = null; draw(); return; }
            const from = a.slot;
            a.slot = row.slot;
            if (e) e.slot = from;
            selected = null;
            draw();
        }

        function onClick(row) {
            if (!data.can_edit) return;
            const e = row.entry;
            if (selected === null) {
                if (!e) return;
                if (e.locked) { toast(e.name + '\'s game has started; he\'s locked in.', 'bad'); return; }
                selected = e.player_id;
                highlight();
                return;
            }
            if (e && e.player_id === selected) { selected = null; clearHighlight(); return; }
            place(row);
        }

        // -- drawing ---------------------------------------------------------------------------------------------------

        const num = (v, d) => (v === null || v === undefined ? h('span', { class: 'muted' }, '–') : fmtNum(v, d));

        function slotRow(row) {
            const e = row.entry;
            const st = e && stats ? stats[String(e.player_id)] : null;
            const canDrag = data.can_edit && e && !e.locked;
            const tag = h('span', { class: 'slot-tag ' + (row.slot === 'BE' ? 'bench' : row.slot === 'IR' ? 'ir' : '') }, row.slot === 'BE' ? 'BN' : row.slot);
            const cells = [h('td', {}, tag)];
            if (e) {
                cells.push(h('td', { class: 'hp-left' }, h('div', { class: 'row gap-sm' },
                    canDrag ? h('span', { class: 'grip', 'aria-hidden': 'true' }, '⠇⠇') : null,
                    h('span', { class: 'pname' }, e.name),
                    e.injury_status && norm(e.injury_status) !== 'ACTIVE' ? h('span', { class: 'inj' + (/QUEST|DOUBT/i.test(e.injury_status) ? ' q' : '') }, String(e.injury_status).replace(/_/g, ' ').slice(0, 12)) : null,
                    e.locked ? h('span', { class: 'lock', title: 'Game started' }, '🔒') : null,
                    h('span', { class: 'drop-hint' }, 'swap'))));
                cells.push(h('td', {}, posBadge(e.position)), h('td', {}, nflTag(e.nfl_team)));
                cells.push(h('td', { class: 'nowrap' }, st ? (st.bye ? h('span', { class: 'muted' }, 'BYE') : st.opp || '') : ''));
                const g = liveGame(games, e.nfl_team);
                cells.push(h('td', { class: 'nowrap small' }, st || g ? fmtGame(st, g) : ''));
                const live = points[String(e.player_id)];
                cells.push(h('td', { class: 'num live-pts', dataset: { pid: String(e.player_id) } }, live !== undefined ? (row.slot === 'BE' || row.slot === 'IR' ? h('span', { class: 'muted' }, fmtNum(live, 2)) : fmtNum(live, 2)) : h('span', { class: 'muted' }, '–')));
                cells.push(h('td', { class: 'num', title: st && st.last_week ? 'Week ' + st.last_week : '' }, st ? num(st.last_pts, 1) : ''));
                cells.push(h('td', { class: 'num' }, st ? num(st.season_pts, 1) : ''));
                cells.push(h('td', { class: 'num' }, st ? num(st.avg, 1) : ''));
                cells.push(h('td', { class: 'hp-left small muted lastline' }, st ? st.last_line || '' : ''));
                cells.push(h('td', {}, data.can_edit && !e.locked && ctx.league.status === 'in_season'
                    ? h('button', { class: 'btn tiny lu-drop', type: 'button', title: 'Release ' + e.name + ' to waivers', onclick: (ev) => { ev.stopPropagation(); dropPlayer(ev.target, e); } }, 'Drop') : null));
            } else {
                cells.push(h('td', { class: 'hp-left muted', colspan: COLUMNS.length - 1 }, 'Empty', h('span', { class: 'drop-hint' }, 'drop here')));
            }
            const tr = h('tr', { class: (e ? 'has-player ' : '') + (e && e.locked ? 'locked-row' : ''), draggable: canDrag ? 'true' : null }, cells);
            rowEls.push({ tr, row });

            tr.addEventListener('click', () => onClick(row));
            if (canDrag) {
                tr.addEventListener('dragstart', (ev) => {
                    selected = e.player_id;
                    ev.dataTransfer.effectAllowed = 'move';
                    try { ev.dataTransfer.setData('text/plain', String(e.player_id)); } catch (x) { /* some browsers refuse; not needed */ }
                    setTimeout(() => { tr.classList.add('dragging'); highlight(); }, 0);   // after the browser has taken its drag image
                });
                tr.addEventListener('dragend', () => { selected = null; clearHighlight(); });
            }
            tr.addEventListener('dragover', (ev) => {
                if (!isTarget(row)) return;
                ev.preventDefault();
                ev.dataTransfer.dropEffect = 'move';
                tr.classList.add('drop-over');
            });
            tr.addEventListener('dragleave', () => tr.classList.remove('drop-over'));
            tr.addEventListener('drop', (ev) => { ev.preventDefault(); if (heldPlayer()) place(row); });
            return tr;
        }

        /** A heading row: a visible break between the starting lineup, the bench and injured reserve. */
        const breakRow = (label) => h('tr', { class: 'lineup-break' }, h('td', { colspan: COLUMNS.length }, label));

        function draw() {
            const actions = document.getElementById('head-actions');
            const sel = h('select', { 'aria-label': 'Team', onchange: () => { teamId = Number(sel.value); history.replaceState(null, '', '?league=' + id + '&team=' + teamId); load().catch(FFL.fail); } },
                teams.map((t) => h('option', { value: t.id, selected: t.id === teamId }, t.name + (t.id === ctx.teamId ? ' (you)' : ''))));
            const tradeOk = ctx.teamId && ctx.league.status === 'in_season';
            const trade = !tradeOk ? null : teamId === ctx.teamId
                ? h('a', { class: 'btn primary', href: FFL.pageUrl('trades.html', { new: 1 }) }, 'New trade')
                : h('a', { class: 'btn primary', href: FFL.pageUrl('trades.html', { with: teamId }) }, 'Trade with ' + data.team.name);
            mount(actions, FFL.field('Team', sel), trade ? FFL.field('Trade', trade) : null);

            rowEls = [];
            const rows = [];
            const startersTotal = entries.filter((e) => e.slot !== 'BE' && e.slot !== 'IR').reduce((s, e) => s + (points[String(e.player_id)] || 0), 0);
            let lastSlot = null;
            for (const row of slotsList()) {
                if (SECTIONS[row.slot] && row.slot !== lastSlot) {
                    rows.push(breakRow(SECTIONS[row.slot]));
                }
                if (row.slot === 'BE' && lastSlot !== 'BE') {
                    // (the total goes under the last starter, before the bench heading)
                    const at = rows.length - 1;
                    rows.splice(at, 0, h('tr', { class: 'lineup-total' }, h('td', { colspan: 6 }, 'Starters total'),
                        h('td', { class: 'num' }, fmtNum(startersTotal, 2)), h('td', { colspan: COLUMNS.length - 7 })));
                }
                rows.push(slotRow(row));
                lastSlot = row.slot;
            }

            const table = FFL.tableOf(COLUMNS, rows);
            tableEl = table.querySelector('table');
            tableEl.classList.add('lineup-table');

            const bar = data.can_edit ? h('div', { class: 'row' },
                h('button', { class: 'btn primary', type: 'button', disabled: !dirty(), onclick: (ev) => run(ev.target, save) }, 'Save lineup'),
                h('button', { class: 'btn', type: 'button', disabled: !dirty(), onclick: () => { for (const e of entries) e.slot = original[e.player_id]; selected = null; draw(); } }, 'Reset'),
                dirty() ? h('span', { class: 'warn small' }, 'Unsaved changes') : null) : null;

            mount(body, h('div', { class: 'stack' },
                data.can_edit ? h('div', { class: 'banner', id: 'lineup-help' }, HELP)
                    : h('div', { class: 'banner' }, 'Viewing ' + data.team.name + '. Only their manager can change the lineup.'),
                entries.length ? panel(data.team.name + ' – Week ' + data.week, table, [h('span', { class: 'muted small' }, stats ? 'Points use this league\'s scoring' : 'Loading player numbers...')])
                    : emptyBox('This team has no players yet' + (ctx.league.status !== 'in_season' ? ' – the draft comes first.' : '.')),
                bar));
        }

        // -- live scoring: the server pushes points and game clocks while games are on (no refresh needed) ------------

        let lastSnap = null;

        /** Take a snapshot / scores event. Returns the player ids whose points changed (for this team). */
        function applyLive(ev, partial) {
            if (!ev || !data || ev.week !== data.week) return [];
            const changed = [];
            for (const p of ev.players || []) {
                if (p.team_id !== teamId) continue;
                const k = String(p.player_id);
                if (points[k] !== p.points) { points[k] = p.points; changed.push(k); }
            }
            if (!partial) for (const g of ev.games || []) games[g.id] = g;
            return changed;
        }

        /** Points changed without a redraw (a redraw would drop a drag in progress): patch the cells and the total. */
        function patchPoints(changed) {
            if (!tableEl) return;
            for (const k of changed) {
                const td = tableEl.querySelector('td.live-pts[data-pid="' + k + '"]');
                if (!td) continue;
                td.textContent = fmtNum(points[k], 2);
                td.classList.remove('flash'); void td.offsetWidth; td.classList.add('flash');
            }
            const tot = tableEl.querySelector('tr.lineup-total td.num');
            if (tot) tot.textContent = fmtNum(entries.filter((e) => e.slot !== 'BE' && e.slot !== 'IR').reduce((s, e) => s + (points[String(e.player_id)] || 0), 0), 2);
        }

        function startLive() {
            if (!window.EventSource) return;
            const es = new EventSource(`/api/leagues/${id}/live`);
            es.addEventListener('snapshot', (m) => {
                lastSnap = JSON.parse(m.data);
                liveWeek = lastSnap.week;
                games = {};
                applyLive(lastSnap, false);
                if (selected === null && data) draw();
            });
            es.addEventListener('scores', (m) => {
                const ev = JSON.parse(m.data);
                if (lastSnap && ev.week === lastSnap.week) {
                    for (const p of ev.players || []) {
                        const i = lastSnap.players.findIndex((x) => x.team_id === p.team_id && x.player_id === p.player_id);
                        if (i >= 0) lastSnap.players[i] = p; else lastSnap.players.push(p);
                    }
                }
                patchPoints(applyLive(ev, true));
            });
            es.addEventListener('games', (m) => {
                const ev = JSON.parse(m.data);
                if (!data || ev.week !== data.week) return;
                let kicked = false;
                for (const g of ev.games || []) {
                    const was = games[g.id];
                    games[g.id] = g;
                    if (lastSnap) { const i = lastSnap.games.findIndex((x) => x.id === g.id); if (i >= 0) lastSnap.games[i] = g; else lastSnap.games.push(g); }
                    if (g.state !== 'pre' && (!was || was.state === 'pre')) {
                        // kickoff: that team's players lock now (the server enforces it too)
                        for (const e of entries) if (liveGame({ x: g }, e.nfl_team)) { e.locked = true; kicked = true; }
                    }
                }
                if (selected === null) draw();
                else if (kicked) toast('A game just kicked off; those players are now locked.', 'bad');
            });
        }

        /** Release a player to waivers right away (the add/drop move with nobody added). */
        async function dropPlayer(btn, e) {
            const warn = dirty() ? ' Your unsaved lineup changes will be lost.' : '';
            if (!(await confirmDialog('Drop ' + e.name + ' (' + e.position + (e.nfl_team ? ', ' + e.nfl_team : '') + ')? He goes on waivers, and other teams can claim him.' + warn, 'Drop', true))) return;
            await run(btn, async () => {
                await post(`/api/leagues/${id}/teams/${teamId}/add-drop`, { drop_player_id: e.player_id });
                toast(e.name + ' dropped', 'good');
                await load();
            });
        }

        async function save() {
            const assignments = entries.map((e) => ({ player_id: e.player_id, slot: e.slot }));
            await put(`/api/leagues/${id}/teams/${teamId}/lineup`, { assignments });
            toast('Lineup saved', 'good');
            await load();
        }

        await load();
        startLive();
    });
})();
