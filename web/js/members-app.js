/* Shared code for the members area: API client, DOM helpers, sign-in guard, navigation, toasts and dialogs.
   Everything is built with textContent / DOM nodes, never innerHTML, because team and owner names are typed by users. */
(function () {
    'use strict';

    // -- small helpers -----------------------------------------------------------------------------------------

    const store = {
        get(k) { try { return window.localStorage.getItem(k); } catch (e) { return null; } },
        set(k, v) { try { window.localStorage.setItem(k, v); } catch (e) { /* private mode: fine */ } },
    };

    /** h('div', {class: 'x', onclick: fn, dataset: {a: 1}}, 'text', childNode, [more]) */
    function h(tag, attrs) {
        const el = document.createElement(tag);
        if (attrs && typeof attrs === 'object' && !(attrs instanceof Node) && !Array.isArray(attrs)) {
            for (const [k, v] of Object.entries(attrs)) {
                if (v === null || v === undefined || v === false) continue;
                if (k === 'class') el.className = v;
                else if (k === 'dataset') Object.assign(el.dataset, v);
                else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
                else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
                else if (k === 'value') el.value = v;
                else if (v === true) el.setAttribute(k, '');
                else el.setAttribute(k, v);
            }
            add(el, Array.prototype.slice.call(arguments, 2));
        } else {
            add(el, Array.prototype.slice.call(arguments, 1));
        }
        return el;
    }

    function add(el, kids) {
        if (!Array.isArray(kids)) kids = [kids];
        for (const k of kids) {
            if (Array.isArray(k)) add(el, k);
            else if (k instanceof Node) el.appendChild(k);
            else if (k !== null && k !== undefined && k !== false) el.appendChild(document.createTextNode(String(k)));
        }
        return el;
    }

    function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }

    function mount(el, ...kids) { clear(el); add(el, kids); return el; }

    function fmtNum(n, d = 1) {
        if (n === null || n === undefined || Number.isNaN(n)) return '–';
        return Number(n).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d });
    }

    function fmtTime(iso) {
        if (!iso) return '–';
        const d = new Date(iso);
        if (Number.isNaN(d.getTime())) return String(iso);
        return d.toLocaleString(undefined, { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
    }

    function posClass(pos) { return 'pos ' + String(pos || '').replace('/', ''); }

    function posBadge(pos) { return h('span', { class: posClass(pos) }, pos || '?'); }

    // -- API -----------------------------------------------------------------------------------------------------

    class ApiError extends Error {
        constructor(status, message) { super(message); this.status = status; }
    }

    function detailText(body, status) {
        const d = body && body.detail;
        if (typeof d === 'string') return d;
        if (Array.isArray(d)) {
            return d.map((e) => {
                const where = (e.loc || []).filter((p) => p !== 'body').join('.');
                return (where ? where + ': ' : '') + (e.msg || 'invalid');
            }).join('; ');
        }
        return 'Request failed (' + status + ')';
    }

    // Another page can host a members screen (My Team mounts the trade page): FFL.configure({ base, token, ctx }) points the
    // requests at a league server on another origin (with its sign-in token) and hands over the signed-in context.
    const remote = { base: '', token: '' };
    function configure(o) {
        remote.base = (o.base || '').replace(/\/$/, ''); remote.token = o.token || '';
        if (o.ctx) Object.assign(ctx, o.ctx);
    }
    const asset = (path) => remote.base + '/' + String(path).replace(/^\//, '');   // a server file (team logos) on the league's origin

    async function api(path, opts) {
        opts = opts || {};
        const init = { method: opts.method || 'GET', credentials: remote.base ? 'omit' : 'same-origin', headers: {} };
        if (remote.token) init.headers.Authorization = 'Bearer ' + remote.token;
        path = remote.base + path;
        if (opts.body !== undefined) {
            init.method = opts.method || 'POST';
            init.headers['Content-Type'] = 'application/json';
            init.body = JSON.stringify(opts.body);
        }
        let res;
        try {
            res = await fetch(path, init);
        } catch (e) {
            throw new ApiError(0, 'Can\'t reach the server. Check your connection and try again.');
        }
        if (res.status === 204) return null;
        let body = null;
        try { body = await res.json(); } catch (e) { /* not json */ }
        if (!res.ok) throw new ApiError(res.status, detailText(body, res.status));
        return body;
    }

    const get = (p) => api(p);
    const post = (p, body) => api(p, { method: 'POST', body: body === undefined ? {} : body });
    const put = (p, body) => api(p, { method: 'PUT', body });
    const patch = (p, body) => api(p, { method: 'PATCH', body });
    const del = (p) => api(p, { method: 'DELETE' });

    // -- toasts and dialogs --------------------------------------------------------------------------------------

    function toast(message, kind) {
        let box = document.getElementById('toasts');
        if (!box) { box = h('div', { id: 'toasts', role: 'status', 'aria-live': 'polite' }); document.body.appendChild(box); }
        const t = h('div', { class: 'toast ' + (kind || '') }, message);
        box.appendChild(t);
        setTimeout(() => t.remove(), kind === 'bad' ? 7000 : 3800);
    }

    function fail(e) { toast(e && e.message ? e.message : String(e), 'bad'); }

    /** Run an async action, show its error as a toast, and disable `btn` while it runs. */
    async function run(btn, fn) {
        if (btn) btn.disabled = true;
        try { return await fn(); } catch (e) { fail(e); return undefined; } finally { if (btn) btn.disabled = false; }
    }

    /** modal({title, body: Node, buttons: [{label, primary, danger, onClick: async () => close?}]}) */
    function modal(opts) {
        const back = h('div', { class: 'modal-back', role: 'dialog', 'aria-modal': 'true' });
        const close = () => { back.remove(); document.removeEventListener('keydown', onKey); };
        const onKey = (e) => { if (e.key === 'Escape') close(); };
        const foot = h('div', { class: 'modal-foot' });
        for (const b of opts.buttons || [{ label: 'Close' }]) {
            const btn = h('button', { class: 'btn' + (b.primary ? ' primary' : '') + (b.danger ? ' danger' : ''), type: 'button' }, b.label);
            btn.addEventListener('click', async () => {
                if (!b.onClick) { close(); return; }
                btn.disabled = true;
                try { const r = await b.onClick(close); if (r !== false) close(); } catch (e) { fail(e); } finally { btn.disabled = false; }
            });
            foot.appendChild(btn);
        }
        back.appendChild(h('div', { class: 'modal' }, h('h3', {}, opts.title || ''), h('div', { class: 'modal-body' }, opts.body), foot));
        back.addEventListener('mousedown', (e) => { if (e.target === back) close(); });
        document.addEventListener('keydown', onKey);
        document.body.appendChild(back);
        const first = back.querySelector('input, select, textarea, button.primary');
        if (first) first.focus();
        return { close, el: back };
    }

    function confirmDialog(message, okLabel, danger) {
        return new Promise((resolve) => {
            let done = false;
            const finish = (v) => { if (!done) { done = true; resolve(v); } };
            const m = modal({
                title: 'Please confirm',
                body: h('p', {}, message),
                buttons: [
                    { label: 'Cancel', onClick: () => { finish(false); } },
                    { label: okLabel || 'Confirm', primary: !danger, danger: !!danger, onClick: () => { finish(true); } },
                ],
            });
            m.el.addEventListener('mousedown', (e) => { if (e.target === m.el) finish(false); });
        });
    }

    // -- session and navigation ----------------------------------------------------------------------------------

    const PAGES = [
        ['index', 'Home', 'index.html'],
        ['lineup', 'My Team', 'lineup.html'],
        ['matchups', 'Scoreboard', 'matchups.html'],
        ['standings', 'Standings', 'standings.html'],
        ['schedule', 'Schedule', 'schedule.html'],
        ['brackets', 'Playoffs', 'brackets.html'],
        ['players', 'Players', 'players.html'],
        ['trades', 'Trades', 'trades.html'],
        ['transactions', 'Activity', 'transactions.html'],
        ['draft', 'Draft', 'draft.html'],
        ['commissioner', 'Commissioner', 'commissioner.html', true],
    ];

    // Pages built on the Shakuro shell (site.js header, sub header, hero) instead of the old members navbar
    const SHELL = !!(window.SITE && document.getElementById('content'));

    const ctx = { me: null, league: null, leagueId: null, teamId: null, isCommish: false, teamsCache: null };

    function qs(name) { return new URLSearchParams(window.location.search).get(name); }

    function pageUrl(file, extra) {
        const p = new URLSearchParams(extra || {});
        if (ctx.leagueId) p.set('league', ctx.leagueId);
        const s = p.toString();
        return file + (s ? '?' + s : '');
    }

    function goLogin() {
        const here = window.location.pathname.split('/').pop() + window.location.search;
        window.location.replace('login.html?next=' + encodeURIComponent(here));
    }

    async function logout() {
        try { await post('/api/auth/logout'); } catch (e) { /* ignore */ }
        window.location.replace('login.html');
    }

    /** The league menu: the same tabs, in the same order and place, on My Team and on every league page (my-team.js
        uses it too). active: a tab key; o: { leagueId, isCommish } when this page's ctx isn't set up (My Team). */
    // League's own pages: chips under the League tab (and on each of these pages), in this order
    const LEAGUE_PAGES = [['matchups', 'Scoreboard'], ['standings', 'Standings'], ['schedule', 'Schedule'], ['brackets', 'Playoffs'], ['transactions', 'Activity']];
    const LEAGUE_KEYS = new Set(LEAGUE_PAGES.map(([k]) => k));
    /** The desktop league menu: My Team, Matchup, Free Agency, Draft (around draft time), League, Trades. Manage League is in
        the top bar (site.js). */
    function leagueTabs(active, o) {
        o = o || ctx;
        const lid = o.leagueId ? `?league=${o.leagueId}` : '';
        const team = (v) => SITE.url('pages/my-team.html#/' + v), page = (f) => SITE.url(`pages/members/${f}.html${lid}`);
        const status = o.league && o.league.status, draftTime = status === 'predraft' || status === 'drafting';
        const on = LEAGUE_KEYS.has(active) ? 'league' : active;
        return [['roster', 'My Team', team('roster')], ['matchup', 'Matchup', team('matchup')], ['players', 'Free Agency', team('players')],
            ...(draftTime || active === 'draft' ? [['draft', 'Draft', team('draft')]] : []),
            ['league', 'League', page(LEAGUE_PAGES[0][0])], ['trades', 'Trades', page('trades')]]
            .map(([key, label, href]) => ({ label, href, active: key === on }));
    }
    /** The League tab's chips: the league pages, then My Team's league views (achievements, power rankings, ...). */
    function leagueChips(active, o) {
        o = o || ctx;
        const lid = o.leagueId ? `?league=${o.leagueId}` : '';
        const page = (f) => SITE.url(`pages/members/${f}.html${lid}`), view = (s) => SITE.url('pages/my-team.html#/league/' + s);
        return [...LEAGUE_PAGES.map(([k, l]) => [k, l, page(k)]), ['achievements', 'Achievements', view('achievements')], ['power', 'Power Rankings', view('power')],
            ['draft', 'Draft Recap', view('draft')], ['board', 'Message Board', view('board')], ['settings', 'Settings', view('settings')]]
            .map(([key, label, href]) => ({ key, label, href, active: key === active }));
    }
    /** The chips row on a league page (Scoreboard, Standings, ...), at the top of its content, as on My Team's League view. */
    function leagueChipRow(active) {
        const main = document.querySelector('#content .gx-main');
        if (!main) return;
        let row = document.getElementById('league-chips');
        if (!row) { row = h('div', { id: 'league-chips', class: 'lg-chips' }); main.insertBefore(row, main.firstChild); }
        // the same chips as My Team's League view (.seg buttons): same font, same red "on" chip
        mount(row, h('div', { class: 'seg lg-seg' }, leagueChips(active).map((c) => {
            const b = h('button', { type: 'button', class: c.active ? 'on' : '' }, c.label);
            b.addEventListener('click', () => { location.href = c.href; });
            return b;
        })));
    }
    // a league page's place in that menu (the old My Team and Players pages are the My Team views now)
    const TAB_OF = { lineup: 'roster', index: null };

    /** The members section links, centered in the strip where the history pages keep their "Back to ..." button. */
    function membersNav(active) {
        if (SHELL) {
            // Shakuro shell: the league menu in the dark sub header, with no crumbs so the tabs sit where My Team has
            // them; Sign out is in the util bar (site.js)
            const key = active in TAB_OF ? TAB_OF[active] : active;
            SITE.subHeader({ crumbs: [], tabs: leagueTabs(key) });
            if (LEAGUE_KEYS.has(key)) leagueChipRow(key);
            return;
        }
        const strip = document.getElementById('members-nav');
        if (strip) {
            clear(strip);
            for (const [key, label, file, commishOnly] of PAGES) {
                if (commishOnly && !ctx.isCommish) continue;
                strip.appendChild(h('a', { href: key === 'draft' ? '../my-team.html#/draft' : pageUrl(file), class: 'back-link' + (key === active ? ' active' : '') }, label));
            }
        }
        const out = document.getElementById('signout-link');
        if (out) {
            out.hidden = false;
            out.textContent = 'SIGN OUT';
            out.title = 'Signed in as ' + ctx.me.display_name;
            out.onclick = (e) => { e.preventDefault(); logout(); };
        }
    }

    async function loadTeams(force) {
        if (!ctx.teamsCache || force) ctx.teamsCache = await get('/api/leagues/' + ctx.leagueId + '/teams');
        return ctx.teamsCache;
    }

    function teamMap(teams) { const m = {}; for (const t of teams) m[t.id] = t; return m; }

    function teamCell(t, opts) {
        opts = opts || {};
        if (!t) return h('span', { class: 'muted' }, 'TBD');
        return h('div', { class: 'team-cell' },
            t.logo ? h('img', { src: asset(t.logo), alt: '', loading: 'lazy' }) : null,
            h('div', { style: { minWidth: 0 } },
                h('div', { class: 'nm' }, t.name),
                opts.owner === false ? null : h('div', { class: 'own' }, t.owner_name || '')));
    }

    /**
     * Start a members page. `opts`: {active: nav key, title, sub: text for the "About" box, commissioner: true (page is
     * commissioner-only)}. The page shell (navbar, #members-nav, #page-head, #app) is in the HTML, like the history pages.
     * `render(ctx, body)` fills the scrolling results area. Errors are shown in the page.
     */
    async function boot(opts, render) {
        const app = document.getElementById('app');
        const head = document.getElementById('page-head');
        try {
            ctx.me = await get('/api/auth/me');
        } catch (e) {
            if (e.status === 401) { goLogin(); return; }
            mount(app, h('div', { class: 'banner bad' }, e.message));
            return;
        }
        const leagues = ctx.me.leagues || [];
        const want = Number(qs('league')) || Number(store.get('ffl.league')) || 0;
        const pick = leagues.find((l) => l.league_id === want) || leagues[0];
        document.title = (opts.title || 'Members') + (SHELL ? ' - Gridiron' : ' | Gridiron');
        if (!pick) {
            if (ctx.me.is_admin && window.SITE) { window.location.replace(SITE.url('pages/setup.html')); return; }
            membersNav(opts.active);
            mount(app, h('div', { class: 'banner warn' }, "You aren't in a league yet. Open your invite link to claim your team."));
            return;
        }
        ctx.leagueId = pick.league_id;
        ctx.teamId = pick.team_id;
        store.set('ffl.league', String(pick.league_id));
        try {
            ctx.league = await get('/api/leagues/' + ctx.leagueId);
        } catch (e) {
            mount(app, h('div', { class: 'banner bad' }, e.message));
            return;
        }
        ctx.isCommish = ctx.league.your_role === 'commissioner';
        membersNav(opts.active);
        clear(head);
        const controls = h('div', { class: 'hp-controls' }, h('div', { id: 'head-actions', style: { display: 'contents' } }),
            opts.sub ? h('div', { class: 'hp-field hp-wide' }, h('span', { class: 'hp-label' }, 'About'), h('span', { class: 'hp-value' }, opts.sub)) : null);
        if (SHELL && opts.hero === false) {
            const hero = document.getElementById('hero');
            if (hero) hero.remove();
            if (ctx.league.season) SITE.setSeason(ctx.league.season);
            add(head, [controls, h('div', { id: 'head-tabs' })]);
        } else if (SHELL) {
            SITE.hero({ title: opts.title || 'League', size: 'short', dots: false, image: opts.image || 'background-5.png',
                meta: [SITE.esc(ctx.league.name) + ' &middot; ' + ctx.league.season + ' season'] });
            if (ctx.league.season) SITE.setSeason(ctx.league.season);
            add(head, [controls, h('div', { id: 'head-tabs' })]);
        } else {
            add(head, [h('h1', { class: 'page-title' }, opts.title || 'Members'), controls, h('div', { id: 'head-tabs' })]);
        }
        if (opts.commissioner && !ctx.isCommish) {
            mount(app, h('div', { class: 'banner bad' }, 'Only the commissioner can use this page.'));
            controls.remove();
            return;
        }
        const body = h('div', { id: 'page-body' }, h('div', { class: 'hp-loading' }, 'Loading...'));
        mount(app, body);
        try {
            await render(ctx, body);
        } catch (e) {
            mount(body, h('div', { class: 'banner bad' }, e.message || String(e)));
        }
        if (!opts.sub && !document.getElementById('head-actions').children.length) controls.remove();
    }

    /** A labelled control for the controls box (same look as the Season / Manager selects on the history pages). */
    function field(label, control, wide) {
        return h('div', { class: 'hp-field' + (wide ? ' hp-wide' : '') }, h('label', { class: 'hp-label' }, label), control);
    }

    /** Tab buttons: tabs([[key, label], ...], activeKey, onPick(key)). */
    function tabs(items, active, onPick) {
        const bar = h('div', { class: 'hp-tabs', role: 'tablist' });
        for (const [k, l] of items) {
            const b = h('button', { type: 'button', role: 'tab', class: 'hp-tab' + (k === active ? ' active' : '') }, l);
            b.addEventListener('click', () => { [...bar.children].forEach((c) => c.classList.toggle('active', c === b)); onPick(k); });
            bar.appendChild(b);
        }
        return bar;
    }

    /** A panel like the history pages': tinted header bar (title left, actions right), then the content. */
    function panel(title, body, actions) {
        const flush = body instanceof Node && body.classList.contains('hp-scroll');
        return h('section', { class: 'hp-panel' },
            h('h3', { class: 'hp-panel-title' }, h('span', {}, title), actions ? h('small', {}, actions) : null),
            h('div', { class: 'hp-panel-body' + (flush ? ' flush' : '') }, body));
    }

    const LEFT_HEADERS = /^(team|player|claim|rule|opponent|players?|message|entrants?|game|manager|name)$/i;

    /** A table in the .hp-table style: hairline rows, centered cells, names left. Header cells are strings or
     * {label, num, left, w}. Rows are <tr> nodes (arrays are flattened). Give any column a width `w` (CSS length) and the
     * table gets a fixed layout: columns keep those widths (the one without `w` takes the rest) whatever the data is,
     * and long text is cut with an ellipsis instead of pushing the columns around. */
    function tableOf(headers, rows) {
        const cols = headers.map((c) => (typeof c === 'string' ? { label: c } : c));
        const left = cols.map((c) => !!c.left || (!c.num && LEFT_HEADERS.test(c.label || '')));
        const fixed = cols.some((c) => c.w);
        const flat = [];
        (function walk(x) { if (Array.isArray(x)) x.forEach(walk); else if (x) flat.push(x); })(rows);
        for (const tr of flat) [...tr.children].forEach((td, i) => { if (left[i]) td.classList.add('hp-left'); });
        const thead = h('thead', {}, h('tr', {}, cols.map((c, i) => h('th', { class: (left[i] ? 'hp-left ' : '') + (c.num ? 'num' : '') }, c.label))));
        const group = fixed ? h('colgroup', {}, cols.map((c) => h('col', c.w ? { style: { width: c.w } } : {}))) : null;
        return h('div', { class: 'hp-scroll' }, h('table', { class: 'hp-table' + (fixed ? ' fixed' : '') }, group, thead, h('tbody', {}, flat)));
    }

    function emptyBox(text) { return h('div', { class: 'empty' }, text); }

    function statusPill(status) {
        const map = { in_season: ['In season', 'good'], predraft: ['Pre-draft', 'warn'], drafting: ['Drafting', 'blue'], complete: ['Complete', ''], setup: ['Setup', 'warn'] };
        const [label, kind] = map[status] || [status, ''];
        return h('span', { class: 'pill ' + kind }, label);
    }


    /** A one-line plain-language description of a transaction row from /transactions. */
    function describeTx(tx, tmap) {
        const d = tx.detail || {};
        const team = tx.team_name || (tmap && tmap[tx.team_id] && tmap[tx.team_id].name) || 'A team';
        const nm = (p) => (p && p.name) || 'a player';
        switch (tx.kind) {
            case 'add_drop': case 'commissioner': case 'waiver': {
                const bits = [];
                if (d.add) bits.push('added ' + nm(d.add));
                if (d.drop) bits.push('dropped ' + nm(d.drop));
                const how = tx.kind === 'waiver' ? ' (waiver claim)' : tx.kind === 'commissioner' ? ' (by the commissioner)' : '';
                return team + ' ' + bits.join(' and ') + how;
            }
            case 'trade': {
                const other = tmap && tmap[d.with_team_id] ? tmap[d.with_team_id].name : 'another team';
                const items = (d.items || []).map((i) => i.name + (tmap && tmap[i.to] ? ' to ' + tmap[i.to].name : '')).join(', ');
                return team + ' traded with ' + other + ': ' + items;
            }
            case 'trade_vetoed': return 'A trade was vetoed' + (d.by === 'commissioner' ? ' by the commissioner' : ' by league vote');
            case 'draft': {
                const pl = d.player || {};
                return team + ' drafted ' + (pl.name || 'a player') + (pl.position ? ' (' + pl.position + ')' : '') +
                    ' with pick ' + d.pick_no + (d.auto ? ' (auto-pick)' : '');
            }
            default: return team + ' ' + tx.kind.replace(/_/g, ' ');
        }
    }

    /** Games back of the last team in the tier above (top tier: none). Same rule as the Play-Off Picture page. */
    function gamesBack(teams, i, auto, playin) {
        const rank = i + 1;
        if (rank <= auto) return null;
        const above = teams[(rank <= auto + playin ? auto : auto + playin) - 1];
        const t = teams[i];
        if (!above) return null;
        return ((above.wins - t.wins) + (t.losses - above.losses)) / 2;
    }

    /**
     * Standings rows for one division: #, Team, W-L, PF, PA, PDiff, Strk, GB. `teams` come from /standings in rank order;
     * `format` = standings.playoff_format ({championship_per_division, play_in_per_division}) draws the playoff lines.
     */
    function standingsTable(teams, opts) {
        opts = opts || {};
        const fmt = opts.format || {};
        const auto = fmt.championship_per_division || 0, playin = fmt.play_in_per_division || 0;
        const rows = teams.map((t, i) => {
            const rank = opts.overall ? t.overall_rank : t.rank;
            const gb = opts.overall ? null : gamesBack(teams, i, auto, playin);
            // the league's playoff format tags each row (bye, playoffs, play-in, consolation, ...); older servers do not
            const tag = t.playoff && t.playoff.tag, next = teams[i + 1];
            const tier = opts.overall ? '' : tag ? (tag === 'bye' || tag === 'playoffs' ? 'tier-in' : tag === 'play_in' ? 'tier-playin' : 'tier-out')
                : rank <= auto ? 'tier-in' : rank <= auto + playin ? 'tier-playin' : 'tier-out';
            const boundary = !opts.overall && (tag ? !!(next && next.playoff && next.playoff.tag !== tag) : (rank === auto || (playin && rank === auto + playin)));
            return h('tr', { class: [t.team_id === opts.mineId ? 'mine' : '', tier, boundary ? 'cut' : ''].join(' ').trim(), title: t.playoff ? t.playoff.label : null },
                h('td', { class: 'num rank' }, rank),
                h('td', {}, teamCell(t, { owner: opts.owner })),
                h('td', { class: 'num nowrap' }, t.wins + '-' + t.losses + (t.ties ? '-' + t.ties : '')),
                h('td', { class: 'num' }, fmtNum(t.points_for, 2)),
                h('td', { class: 'num' }, fmtNum(t.points_against, 2)),
                h('td', { class: 'num ' + (t.diff >= 0 ? 'good' : 'bad') }, (t.diff >= 0 ? '+' : '') + fmtNum(t.diff, 2)),
                h('td', { class: 'num nowrap' }, t.streak || '\u2013'),
                h('td', { class: 'num' }, gb === null ? '\u2013' : fmtNum(gb, 1)));
        });
        return tableOf(['#', 'Team', { label: 'W-L', num: true }, { label: 'PF', num: true }, { label: 'PA', num: true },
            { label: 'PDiff', num: true }, { label: 'Strk', num: true }, { label: 'GB', num: true }], rows);
    }

    /** Every division's standings, side by side (two columns; one column on a phone). */
    function divisionPanels(standings, mineId, opts) {
        opts = opts || {};
        const panels = standings.divisions.map((d) => panel(d.name, standingsTable(d.teams, { mineId, format: standings.playoff_format, owner: opts.owner }),
            opts.actions ? opts.actions : null));
        return h('div', { class: 'grid cols-2 standings-row' }, panels);
    }

    /** An NFL team's logo and abbreviation, for a column of its own. */
    function nflTag(abbr) {
        if (!abbr) return h('span', { class: 'muted' }, '\u2013');
        const key = String(abbr).toLowerCase();
        const img = h('img', { class: 'nfl-mini', src: 'https://a.espncdn.com/i/teamlogos/nfl/500/' + key + '.png', alt: '', loading: 'lazy' });
        img.addEventListener('error', () => { img.onerror = null; img.src = 'https://a.espncdn.com/i/teamlogos/leagues/500/nfl.png'; }, { once: true });
        return h('span', { class: 'nfl-tag' }, img, h('span', {}, abbr));
    }

    function playoffPill(pos) {
        if (pos === 'championship') return h('span', { class: 'pill blue' }, 'Championship');
        if (pos === 'play_in') return h('span', { class: 'pill warn' }, 'Play-in');
        if (pos === 'gulag') return h('span', { class: 'pill' }, 'Gulag');
        return h('span', { class: 'muted small' }, pos ? String(pos).replace(/_/g, ' ') : '');
    }

    const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

    window.FFL = {
        h, add, clear, mount, fmtNum, fmtTime, posBadge, posClass, store,
        api, get, post, put, patch, del, ApiError,
        toast, fail, run, modal, confirmDialog,
        ctx, boot, configure, asset, SHELL, pageUrl, qs, loadTeams, teamMap, teamCell, panel, tableOf, emptyBox, statusPill, field, tabs,
        describeTx, standingsTable, divisionPanels, nflTag, playoffPill, WEEKDAYS, leagueTabs, leagueChips,
    };
})();
