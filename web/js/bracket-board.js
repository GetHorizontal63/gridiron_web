/* Bracket boards: draws any playoff bracket from the league server (GET /api/leagues/{id}/brackets) as a tree.
   One column per playoff week; a game sits midway between the games that feed it, with lines joining them. Works for
   every layout the server builds: single and double elimination, play-in rounds, placement games, consolation brackets
   and punishment brackets (where the loser advances). Shared by the website, My Team and the phone app; its styles are
   its own and follow the page's light or dark theme. window.BracketBoard = { html, all, tabs }. */
(function () {
    'use strict';
    const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const one = (v) => (v == null ? '' : (Math.round(Number(v) * 10) / 10).toFixed(1));

    const CSS = `
.bb-wrap{overflow-x:auto;-webkit-overflow-scrolling:touch;padding-bottom:6px}
.bb-board{position:relative}
.bb-svg{position:absolute;inset:0;pointer-events:none;overflow:visible}
.bb-svg path{fill:none;stroke:currentColor;stroke-opacity:.28;stroke-width:1.5}
.bb-head{position:absolute;top:0;font:700 11px/15px inherit;letter-spacing:.06em;text-transform:uppercase;opacity:.75;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bb-head small{display:block;font-weight:500;letter-spacing:0;text-transform:none;opacity:.8}
.bb-game{position:absolute;border:1px solid rgba(127,127,127,.32);border-radius:6px;background:rgba(127,127,127,.06);overflow:hidden}
.bb-game.live{border-color:var(--accent,#c8102e)}
.bb-cap{position:absolute;font-size:10.5px;line-height:14px;opacity:.7;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bb-side{display:grid;grid-template-columns:26px minmax(0,1fr) auto;align-items:center;gap:6px;height:30px;padding:0 8px;font-size:12.5px}
.bb-side+.bb-side{border-top:1px solid rgba(127,127,127,.22)}
.bb-side b{font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bb-side.tbd b{font-weight:400;font-style:italic;opacity:.65}
.bb-side .bb-seed{font-size:10.5px;opacity:.6;text-align:center;white-space:nowrap;overflow:hidden}
.bb-side .bb-sc{font-variant-numeric:tabular-nums;font-weight:600}
.bb-side.won{box-shadow:inset 3px 0 0 var(--accent,#c8102e)}
.bb-side.won b{font-weight:800}
.bb-side.lost{opacity:.55}
.bb-side.down b{color:var(--accent,#c8102e)}
.bb-side.me{background:rgba(127,127,127,.12)}
.bb-result{display:flex;gap:8px;align-items:baseline;margin:2px 0 10px;font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bb-result b{font-weight:800}
.bb-section{margin:0 0 22px}
.bb-section h3{margin:0 0 6px;font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bb-note{font-size:12px;opacity:.7;margin:0 0 10px}
.bb-tabs{display:flex;gap:6px;overflow-x:auto;margin:0 0 12px}
.bb-tabs button{flex:0 0 auto;border:1px solid rgba(127,127,127,.35);background:transparent;color:inherit;border-radius:999px;padding:5px 12px;font:600 12px/1.2 inherit;white-space:nowrap;cursor:pointer}
.bb-tabs button.on{background:var(--accent,#c8102e);border-color:var(--accent,#c8102e);color:#fff}`;
    function style() {
        if (document.getElementById('bb-style')) return;
        const s = document.createElement('style');
        s.id = 'bb-style';
        s.textContent = CSS;
        document.head.appendChild(s);
    }

    function seedOf(src) {
        if (!src) return '';
        if (src.kind === 'overall_rank') return '#' + src.rank;
        if (src.kind === 'division_rank') return '#' + src.rank;
        if (src.kind === 'seed') return (src.group === 'winners' ? 'D' : 'W') + src.rank;
        return '';
    }

    /** Positions for one bracket: {cols: [{week, name, x}], games: [{g, x, y, caption}], links: [[child, parent]], w, h}. */
    function layout(b, o) {
        const COL = o.col, GAP = o.gap, BOX = o.box || 61, CAP = o.nocap ? 0 : 15;   // box / nocap: the site's Playoff Bracket sizes (members-brackets.js)
        const games = b.rounds.flatMap((r) => r.games.map((g) => ({ ...g, round: r.round })));
        const byKey = new Map(games.map((g) => [g.key, g]));
        const prefer = b.advance === 'loser' ? 'loser' : 'winner';
        // each game hangs under one parent: the game its winner (or, in a punishment bracket, its loser) moves on to
        const parent = new Map(), kids = new Map(games.map((g) => [g.key, []]));
        for (const g of games) for (const s of ['a', 'b']) {
            const src = g[s].source || {};
            if (src.kind === prefer && byKey.has(src.game) && !parent.has(src.game) && src.game !== g.key) {
                parent.set(src.game, g.key);
                kids.get(g.key).push(src.game);
            }
        }
        const weeks = [...new Set(games.map((g) => g.weeks[0]))].sort((x, y) => x - y);
        const colOf = (g) => weeks.indexOf(g.weeks[0]);
        const roots = games.filter((g) => !parent.has(g.key)).sort((x, y) => colOf(y) - colOf(x) || x.slot - y.slot);
        // the main tree is the biggest one (the bracket's own path to its result); placement games hang off it
        const size = (k) => 1 + kids.get(k).reduce((s, c) => s + size(c), 0);
        const main = new Set();
        const mainRoot = roots.slice().sort((x, y) => size(y.key) - size(x.key))[0];
        (function mark(k) { main.add(k); kids.get(k).forEach(mark); })(mainRoot.key);
        // a column is headed by its main-tree round; any other game in it (or every game, when the main tree itself
        // has two rounds that week) gets a caption of its own
        const names = {}, mainNames = {};
        for (const g of games) {
            (names[g.weeks[0]] = names[g.weeks[0]] || new Set()).add(g.round_name);
            if (main.has(g.key)) (mainNames[g.weeks[0]] = mainNames[g.weeks[0]] || new Set()).add(g.round_name);
        }
        const captionOf = (g) => {
            const w = g.weeks[0];
            if (names[w].size < 2) return '';
            const m = mainNames[w] || new Set();
            return m.size === 1 && main.has(g.key) ? '' : g.round_name;
        };
        const anyCap = games.some((g) => captionOf(g));
        const ROW = BOX + o.vgap + (anyCap ? CAP : 0), TOP = (o.top != null ? o.top : 40) + (anyCap ? CAP : 0);
        let slot = 0;
        const pos = new Map();
        function place(g) {
            const ch = kids.get(g.key).map((k) => byKey.get(k)).sort((x, y) => (x.slot || 0) - (y.slot || 0));
            ch.forEach(place);
            const y = ch.length ? ch.reduce((s, c) => s + pos.get(c.key), 0) / ch.length : TOP + (slot++) * ROW;
            pos.set(g.key, y);
        }
        [mainRoot, ...roots.filter((r) => r !== mainRoot)].forEach(place);   // the main tree first, then each other tree below
        const placed = games.map((g) => {
            return { g, x: colOf(g) * (COL + GAP), y: pos.get(g.key), caption: captionOf(g) };
        });
        const cols = weeks.map((w, i) => {
            const list = games.filter((g) => g.weeks[0] === w);
            const n = [...names[w]], m = [...(mainNames[w] || [])];
            const span = list[0] && list[0].weeks.length > 1 ? `Weeks ${list[0].weeks.join(' and ')}` : `Week ${w}`;
            return { week: w, name: n.length === 1 ? n[0] : m.length === 1 ? m[0] : m.length ? m.join(' / ') : 'Placement', span, x: i * (COL + GAP) };
        });
        const h = Math.max(TOP + BOX, ...placed.map((p) => p.y + BOX)) + 8;
        return { cols, games: placed, links: [...parent.entries()], w: weeks.length * (COL + GAP) - GAP, h, COL, BOX, pos };
    }

    function sideHtml(side, g, b, o) {
        const t = side.team;
        const won = g.winner_team_id && t && (t.team_id || t.id) === g.winner_team_id;
        const lost = g.winner_team_id && t && !won && g.status === 'final';
        const cls = ['bb-side'];
        if (!t) cls.push('tbd');
        if (won) cls.push(b.advance === 'loser' ? 'lost' : 'won');
        if (lost) cls.push(b.advance === 'loser' ? 'won down' : 'lost');
        if (t && o.me && (t.team_id || t.id) === o.me) cls.push('me');
        const name = t ? (o.owner && t.owner_name ? t.owner_name : t.name) : (side.bye ? 'Bye' : side.label || 'TBD');
        return `<div class="${cls.join(' ')}"><span class="bb-seed">${esc(seedOf(side.source))}</span><b title="${esc(t ? t.name : side.label || '')}">${esc(name)}</b><span class="bb-sc">${side.score != null ? one(side.score) : ''}</span></div>`;
    }

    /** One bracket as HTML. o: {me: team id, owner: show manager names, compact: phone sizes} */
    function html(b, o = {}) {
        style();
        const opts = { col: o.compact ? 168 : 210, gap: o.compact ? 26 : 34, vgap: o.compact ? 12 : 16, ...o };
        const L = layout(b, opts);
        const by = new Map(L.games.map((p) => [p.g.key, p]));
        const mid = (p) => p.y + L.BOX / 2;
        const paths = L.links.map(([child, par]) => {
            const c = by.get(child), p = by.get(par);
            if (!c || !p) return '';
            const x1 = c.x + L.COL, y1 = mid(c), x2 = p.x, y2 = mid(p), xm = x1 + (x2 - x1) / 2;
            return `<path d="M${x1} ${y1}H${xm}V${y2}H${x2}"/>`;
        }).join('');
        const heads = L.cols.map((c) => `<div class="bb-head" style="left:${c.x}px;width:${L.COL}px">${esc(c.name)}<small>${esc(c.span)}</small></div>`).join('');
        const boxes = L.games.map((p) => {
            const live = p.g.status === 'ready' && (p.g.a.score != null || p.g.b.score != null);
            const cap = p.caption ? `<div class="bb-cap" style="left:${p.x}px;top:${p.y - 15}px;width:${L.COL}px">${esc(p.caption)}</div>` : '';
            return `${cap}<div class="bb-game${live ? ' live' : ''}" style="left:${p.x}px;top:${p.y}px;width:${L.COL}px">${sideHtml(p.g.a, p.g, b, opts)}${sideHtml(p.g.b, p.g, b, opts)}</div>`;
        }).join('');
        const res = b.result ? `<div class="bb-result"><span>${esc(b.result.label)}</span><b>${b.result.team ? esc(opts.owner && b.result.team.owner_name ? b.result.team.owner_name : b.result.team.name) : 'to be decided'}</b></div>` : '';
        return `${res}<div class="bb-wrap"><div class="bb-board" style="width:${L.w}px;height:${L.h}px"><svg class="bb-svg" width="${L.w}" height="${L.h}">${paths}</svg>${heads}${boxes}</div></div>`;
    }

    /** Every bracket of a view, one section each. */
    function all(view, o = {}) {
        style();
        if (!view || !view.brackets || !view.brackets.length) return `<p class="bb-note">${esc(view && view.problem ? view.problem : 'No playoff brackets yet.')}</p>`;
        const note = view.preview || view.projected ? `<p class="bb-note">${view.regular_season_final ? '' : 'If the season ended today. '}${esc(view.format_name || '')}</p>` : '';
        return note + view.brackets.map((b) => `<section class="bb-section"><h3>${esc(b.name)}</h3>${html(b, o)}</section>`).join('');
    }

    /** Tabs to pick one bracket (phone): returns HTML; `onPick` is wired by bindTabs. */
    function tabs(view, current) {
        style();
        return `<div class="bb-tabs">${view.brackets.map((b) => `<button type="button" data-bb="${esc(b.key)}" class="${b.key === current ? 'on' : ''}">${esc(b.name)}</button>`).join('')}</div>`;
    }

    window.BracketBoard = { html, all, tabs, layout };
})();
