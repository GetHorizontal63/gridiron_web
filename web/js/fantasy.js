/* My Team: league management against a Gridiron league server.

   Two parts:
     FT.core  shared by every client: the API (sign in, league context), lineup moves, roster actions (add, drop,
              claim, trade), the projected playoff bracket, formatting helpers, sheets and toasts.
     FT.render  the PHONE layout (the Android apps): four tabs along the top (Roster, Matchup, Players, League) and
              on Roster and League a swipeable row of chips that opens that tab's extra pages.
   The websites draw their own desktop layout from FT.core (Shakuro Style: js/pages/my-team.js).

   Rights come from the server: a manager edits only their own team; the commissioner also gets the league settings
   controls. Everything typed by people is escaped before it reaches the page. */
(function () {
    'use strict';

    // ================================================================== core: settings, storage, helpers
    const cfg = { prefix: '#/team/', fixedServer: null, defaultServer: '' };
    const KEY = { server: 'gridiron.server', token: 'gridiron.token', name: 'gridiron.name', league: 'gridiron.league' };
    const store = {
        get: k => { try { return localStorage.getItem(k); } catch (_) { return null; } },
        set: (k, v) => { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch (_) { /* private mode */ } }
    };
    const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const one = n => (n == null || Number.isNaN(Number(n))) ? '–' : Number(n).toFixed(1);
    const sameOrigin = () => cfg.fixedServer === 'same-origin';      // page served by the league server: share its cookie
    const server = () => (sameOrigin() ? location.origin : (cfg.fixedServer || store.get(KEY.server) || cfg.defaultServer || '')).replace(/\/+$/, '');
    const token = () => store.get(KEY.token) || '';
    const signedIn = () => sameOrigin() || !!(server() && token());
    const SLOT_ORDER = ['QB', 'RB', 'WR', 'TE', 'FLEX', 'D/ST', 'K', 'P', 'HC', 'BE', 'IR'];
    const ELIGIBLE = { QB: ['QB'], RB: ['RB'], WR: ['WR'], TE: ['TE'], FLEX: ['RB', 'WR', 'TE'], 'D/ST': ['D/ST'], K: ['K'], P: ['P'], HC: ['HC'] };
    const IR_OK = new Set(['OUT', 'IR', 'INJURY_RESERVE', 'INJURED_RESERVE', 'SUSPENSION']);
    const POSITIONS = ['QB', 'RB', 'WR', 'TE', 'K', 'P', 'D/ST', 'HC'];
    const FILTERS = ['QB', 'RB', 'WR', 'TE', 'FLEX', 'K', 'P', 'D/ST', 'HC'];   // the player finder's position chips (FLEX = RB, WR or TE)
    const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
    const TIEBREAKS = { h2h_diff_pf: 'Head-to-head, then point differential, then points for', h2h_pf_diff: 'Head-to-head, then points for, then point differential', diff_pf: 'Point differential, then points for' };
    const ICON = {
        top: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 5h12M7 15l5-5 5 5"/></svg>',
        up: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 15l6-6 6 6"/></svg>',
        down: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>',
        star: '<svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor" aria-hidden="true"><path d="M12 2.8l2.8 5.8 6.3.9-4.6 4.4 1.1 6.3L12 17.2l-5.6 3 1.1-6.3L2.9 9.5l6.3-.9z"/></svg>',
        lock: '<svg class="i-lock" viewBox="0 0 24 24" role="img" aria-label="Locked"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>',
        pin: '<svg class="i-pin" viewBox="0 0 24 24" role="img" aria-label="Pinned"><path d="M9 3h6l-1 6 4 4H6l4-4zM12 13v8"/></svg>',
        chat: '<svg class="i-chat" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16v11H9l-5 4z"/></svg>',
        mail: '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18v12H3z"/><path d="M3 7l9 6 9-6"/></svg>',
        clip: '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 11.5l-8.6 8.6a5 5 0 0 1-7.1-7.1l8.6-8.6a3.4 3.4 0 0 1 4.8 4.8l-8.6 8.6a1.7 1.7 0 0 1-2.4-2.4l7.9-7.9"/></svg>',
        back: '<svg class="i-back" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 5l-7 7 7 7"/></svg>',
        plus: '<svg class="i-act" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>',
        minus: '<svg class="i-act" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14"/></svg>',
        swap: '<svg class="i-act" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 7h11l-3-3M17 17H6l3 3"/></svg>'
    };

    const normStatus = s => s ? String(s).trim().toUpperCase().replace(/ /g, '_') : '';
    const canSlot = (e, slot) => slot === 'BE' || (slot === 'IR' ? (e.slot === 'IR' || IR_OK.has(normStatus(e.injury_status))) : (ELIGIBLE[slot] || []).includes(e.position));
    const short = name => {
        const n = String(name || '');
        if (/D\/ST$/.test(n) || !n.includes(' ')) return n;
        const [first, ...rest] = n.split(' ');
        return `${first[0]}. ${rest.join(' ')}`;
    };
    const injuryCode = s => ({ QUESTIONABLE: 'Q', DOUBTFUL: 'D', OUT: 'O', IR: 'IR', INJURY_RESERVE: 'IR', INJURED_RESERVE: 'IR', SUSPENSION: 'SSPD', PROBABLE: 'P' }[normStatus(s)] || '');
    const injury = (s, cls = 'mt-inj') => { const c = injuryCode(s); return c ? `<span class="${cls} ${cls}-${c.toLowerCase()}" title="${esc(s)}">${c}</span>` : ''; };
    const nflSrc = abbr => `https://a.espncdn.com/i/teamlogos/nfl/500/${esc(String(abbr).toLowerCase())}.png`;
    const nflLogo = (abbr, cls = 'mt-nfl') => abbr ? `<img class="${cls}" src="${nflSrc(abbr)}" alt="${esc(abbr)}" loading="lazy" onerror="this.style.visibility='hidden'">` : '';
    const headshotSrc = id => `https://a.espncdn.com/combiner/i?img=/i/headshots/nfl/players/full/${Number(id)}.png&w=96&h=70&cb=1`;
    const headshot = (id, abbr, cls = 'mt-head') => id > 0
        ? `<span class="${cls}"><img src="${headshotSrc(id)}" alt="" loading="lazy" onerror="this.style.visibility='hidden'"></span>`
        : `<span class="${cls} ${cls}-team">${abbr ? `<img src="${nflSrc(abbr)}" alt="" loading="lazy" onerror="this.style.visibility='hidden'">` : ''}</span>`;
    const logoSrc = t => t && t.logo ? (/^https?:/.test(t.logo) ? t.logo : `${server()}/${String(t.logo).replace(/^\/+/, '')}`) : '';
    const teamLogo = (t, cls = 'mt-logo') => {
        const src = logoSrc(t);
        const ini = esc(((t && (t.abbrev || t.name)) || '?').slice(0, 2).toUpperCase());
        return `<span class="${cls}"><i>${ini}</i>${src ? `<img src="${esc(src)}" alt="" loading="lazy" onerror="this.remove()">` : ''}</span>`;
    };
    const when = iso => {
        if (!iso) return '';
        const d = new Date(iso);
        if (Number.isNaN(d.getTime())) return esc(iso);
        const mins = (Date.now() - d.getTime()) / 60000;
        if (mins >= 0 && mins < 1) return 'just now';
        if (mins >= 0 && mins < 60) return `${Math.floor(mins)}m ago`;
        if (mins >= 0 && mins < 1440) return `${Math.floor(mins / 60)}h ago`;
        return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
    };
    const kickoff = iso => {
        if (!iso) return '';
        const d = new Date(iso);
        return Number.isNaN(d.getTime()) ? '' : d.toLocaleString(undefined, { weekday: 'short', hour: 'numeric', minute: '2-digit' });
    };
    const record = s => s ? `${s.wins}-${s.losses}${s.ties ? '-' + s.ties : ''}` : '0-0';
    const ordinal = n => { const v = n % 100; return n + (['th', 'st', 'nd', 'rd'][(v - 20) % 10] || ['th', 'st', 'nd', 'rd'][v] || 'th'); };
    const gameLine = s => !s ? '' : s.bye ? 'BYE' : `${s.opp || ''}${s.game_state === 'pre' ? ' · ' + kickoff(s.kickoff) : s.game_detail ? ' · ' + s.game_detail : ''}`;
    // a player's score this week: his points once his game has started, otherwise nothing yet ("--")
    // NFL team primary colours (the site's data.js NFL_COLOR), for the team-shaded player chips
    const NFL_COLOR = { ARI: '#97233F', ATL: '#A71930', BAL: '#241773', BUF: '#00338D', CAR: '#0085CA', CHI: '#0B162A', CIN: '#FB4F14', CLE: '#311D00', DAL: '#003594',
        DEN: '#FB4F14', DET: '#0076B6', GB: '#203731', HOU: '#03202F', IND: '#002C5F', JAX: '#006778', KC: '#E31837', LAC: '#0080C6', LAR: '#003594', LA: '#003594',
        LV: '#000000', MIA: '#008E97', MIN: '#4F2683', NE: '#002244', NO: '#D3BC8D', NYG: '#0B2265', NYJ: '#125740', PHI: '#004C54', PIT: '#FFB612', SEA: '#002244',
        SF: '#AA0000', TB: '#D50A0A', TEN: '#0C2340', WAS: '#5A1414', WSH: '#5A1414' };
    const nflColor = abbr => NFL_COLOR[String(abbr || '').toUpperCase()] || '';
    // the NFL game's score, his team first, coloured by the result: {text, cls} ('' before kickoff)
    const nflResult = s => !s || s.team_score == null || s.opp_score == null ? { text: '', cls: '' }
        : { text: `${s.team_score}-${s.opp_score}`, cls: s.game_state !== 'post' ? '' : s.team_score > s.opp_score ? 'win' : s.team_score < s.opp_score ? 'loss' : '' };
    // a score against its projection: 'win' when he beat it, 'loss' when he fell short
    const vsProj = (a, p) => a == null || p == null ? '' : a > p ? 'win' : a < p ? 'loss' : '';
    // stats (and projections) for any players: free agents, waivers, other teams' rosters
    async function statsFor(ids) {
        const out = {};
        const list = [...new Set(ids.filter(Boolean))];
        for (let i = 0; i < list.length; i += 100) {
            const r = await api(L(`/player-stats?ids=${list.slice(i, i + 100).join(',')}`)).catch(() => null);
            if (r) Object.assign(out, r.players || {});
        }
        return out;
    }
    const actual = s => (s && s.week_pts != null && s.game_state && s.game_state !== 'pre') ? s.week_pts : null;
    // is he on the field right now? 'onfield' (his offense has the ball; for a D/ST, the other team has it), 'redzone'
    // (the same, with the ball inside the 20), or '' (no live drive, or he's off the field)
    const fieldState = (pos, s) => {
        if (!s || s.game_state !== 'in' || !s.possession || pos === 'HC') return '';
        const on = pos === 'D/ST' ? s.possession === 'them' : s.possession === 'us';
        return on ? (s.red_zone ? 'redzone' : 'onfield') : '';
    };
    const phi = z => {            // standard normal CDF (Abramowitz-Stegun 7.1.26)
        const t = 1 / (1 + 0.3275911 * Math.abs(z) / Math.SQRT2);
        const e = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-z * z / 2);
        return z >= 0 ? (1 + e) / 2 : (1 - e) / 2;
    };

    // ================================================================== core: API and session
    class ApiError extends Error { constructor(status, message) { super(message); this.status = status; } }
    const state = { ctx: null, root: null, route: null, timers: [], lineup: null };
    async function api(path, { method = 'GET', body } = {}) {
        const headers = { Accept: 'application/json' };
        if (!sameOrigin()) headers['X-Gridiron-App'] = '1';                 // token sign-in instead of a cookie
        if (token() && !sameOrigin()) headers.Authorization = 'Bearer ' + token();
        if (body !== undefined) headers['Content-Type'] = 'application/json';
        let r;
        try {
            r = await fetch(server() + path, { method, headers, credentials: sameOrigin() ? 'same-origin' : 'omit', body: body === undefined ? undefined : JSON.stringify(body) });
        } catch (_) {
            throw new ApiError(0, `Can't reach the league server${server() ? ` (${server().replace(/^https?:\/\//, '')})` : ''}. Check your connection.`);
        }
        if (r.status === 204) return null;
        let data = null;
        try { data = await r.json(); } catch (_) { /* empty */ }
        if (r.status === 401 && path !== '/api/auth/login') { store.set(KEY.token, null); state.ctx = null; }
        if (!r.ok) {
            const d = data && data.detail;
            throw new ApiError(r.status, typeof d === 'string' ? d : Array.isArray(d) ? d.map(x => x.msg).join('; ') : `Request failed (${r.status})`);
        }
        return data;
    }
    const L = path => `/api/leagues/${state.ctx.leagueId}${path}`;
    const cache = new Map();
    async function cached(path, ttl = 30000) {
        const hit = cache.get(path);
        if (hit && Date.now() - hit.at < ttl) return hit.data;
        const data = await api(path);
        cache.set(path, { at: Date.now(), data });
        return data;
    }
    const invalidate = () => cache.clear();
    async function context() {
        if (state.ctx && Date.now() - state.ctx.at < 60000) return state.ctx;
        const me = await api('/api/auth/me');
        const leagues = me.leagues || [];
        if (!leagues.length) throw new ApiError(403, 'Your account isn\'t in a league yet. Open the invite link your commissioner sent you.');
        const want = Number(store.get(KEY.league));
        const m = leagues.find(l => l.league_id === want) || leagues[0];
        const [league, teams] = await Promise.all([api(`/api/leagues/${m.league_id}`), api(`/api/leagues/${m.league_id}/teams`)]);
        ELIGIBLE.FLEX = league.flex_positions ? String(league.flex_positions).split(',') : ['RB', 'WR', 'TE'];   // the league's FLEX positions
        state.ctx = { at: Date.now(), me, leagues, leagueId: m.league_id, league, teams, role: league.your_role,
                      myTeam: teams.find(t => t.is_yours) || null, byId: Object.fromEntries(teams.map(t => [t.id, t])) };
        // the phone app talks to a league server: the player card reads that server's player files (this league's scoring)
        // and this league's own league.db, as My Team does on the server's own site
        if (!sameOrigin() && server()) {
            window.PLAYER_STATS_URL = `${server()}/api/leagues/${m.league_id}/player_stats`;
            if (!window.LEAGUE_DB_FALLBACK) window.LEAGUE_DB_FALLBACK = window.LEAGUE_DB_URL;
            window.LEAGUE_DB_URL = `${server()}/api/leagues/${m.league_id}/history/league.db`;
        }
        return state.ctx;
    }
    const isCommish = () => !!state.ctx && state.ctx.role === 'commissioner';
    const teamName = id => (state.ctx.byId[id] || {}).name || 'A team';
    const isMine = team => !!(state.ctx.myTeam && team && team.id === state.ctx.myTeam.id);
    const inSeason = () => state.ctx.league.status === 'in_season';
    function normalizeServer(raw) {
        let s = String(raw || '').trim();
        if (!s) throw new Error('Enter your league server\'s address.');
        if (!/^https?:\/\//i.test(s)) s = (/^(\d{1,3}\.){3}\d{1,3}(:\d+)?(\/|$)|^localhost|:\d+(\/|$)/i.test(s) ? 'http://' : 'https://') + s;
        const u = new URL(s);
        return u.origin + u.pathname.replace(/\/+$/, '');
    }
    async function login(serverRaw, email, password) {
        if (!cfg.fixedServer) store.set(KEY.server, normalizeServer(serverRaw));
        const site = await fetch(server() + '/api/site').then(r => r.ok ? r.json() : null).catch(() => null);
        if (!site) throw new ApiError(0, 'Couldn\'t reach a Gridiron league at that address.');
        try {
            const body = await api('/api/auth/login', { method: 'POST', body: { email: String(email).trim(), password } });
            if (!sameOrigin()) store.set(KEY.token, body.token);
        } catch (e) { throw e.status === 429 ? new ApiError(429, 'Too many tries: wait a few minutes.') : e; }
        store.set(KEY.name, site.name || '');
        state.ctx = null; invalidate();
    }
    async function signOut() {
        try { await api('/api/auth/logout', { method: 'POST', body: {} }); } catch (_) { /* gone anyway */ }
        store.set(KEY.token, null); state.ctx = null; invalidate();
    }
    const setLeague = id => { store.set(KEY.league, String(id)); state.ctx = null; invalidate(); };

    // ================================================================== core: lineup
    // every slot row of a roster, starters first: [{slot, e: entry|null}]
    function lineupRows(roster) {
        const out = [];
        for (const slot of SLOT_ORDER) {
            const n = roster.slots[slot] || 0;
            const here = roster.entries.filter(e => e.slot === slot);
            for (let i = 0; i < Math.max(n, here.length); i++) out.push({ slot, e: here[i] || null });
        }
        return out;
    }
    // can the player in row `from` go to row `to` (swapping with whoever is there)?
    function canMove(rows, from, to) {
        const a = rows[from] && rows[from].e, b = rows[to] && rows[to].e;
        if (!a || from === to || a.locked) return false;
        if (rows[from].slot === rows[to].slot) return false;
        if (!canSlot(a, rows[to].slot)) return false;
        return !b || !b.locked;
    }
    // move a player (row `from`) into row `to`; whoever was there takes the old slot, or the bench if he can't
    async function movePlayer(teamId, roster, from, to) {
        const rows = lineupRows(roster), a = rows[from].e, b = rows[to].e;
        if (a.locked) throw new Error(`${a.name} is locked: his game has started.`);
        if (b && b.locked) throw new Error(`${b.name} is locked: his game has started.`);
        if (!canSlot(a, rows[to].slot)) throw new Error(`${a.name} can't play ${rows[to].slot}.`);
        const assign = new Map(roster.entries.map(e => [e.player_id, e.slot]));
        assign.set(a.player_id, rows[to].slot);
        if (b) assign.set(b.player_id, canSlot(b, rows[from].slot) ? rows[from].slot : 'BE');
        await api(L(`/teams/${teamId}/lineup`), { method: 'PUT', body: { assignments: [...assign].map(([player_id, slot]) => ({ player_id, slot })) } });
        roster.entries.forEach(e => { e.slot = assign.get(e.player_id); });
    }
    // the rows a player could move to right now, for a "Move to" menu
    const moveTargets = (roster, from) => { const rows = lineupRows(roster); return rows.map((r, i) => i).filter(i => canMove(rows, from, i)); };
    const rosterRoom = roster => Object.entries(roster.slots).filter(([s]) => s !== 'IR').reduce((a, [, n]) => a + n, 0) - roster.entries.filter(e => e.slot !== 'IR').length;

    // ================================================================== core: roster and league actions
    const actions = {
        drop: (teamId, pid) => api(L(`/teams/${teamId}/add-drop`), { method: 'POST', body: { drop_player_id: pid } }),
        add: (teamId, pid, dropId) => api(L(`/teams/${teamId}/add-drop`), { method: 'POST', body: { add_player_id: pid, drop_player_id: dropId } }),
        claim: (teamId, pid, dropId) => api(L(`/teams/${teamId}/waiver-claims`), { method: 'POST', body: { add_player_id: pid, drop_player_id: dropId } }),
        cancelClaim: id => api(L(`/waiver-claims/${id}`), { method: 'DELETE' }),
        orderClaims: (teamId, ids) => api(L(`/teams/${teamId}/waiver-claims/order`), { method: 'PUT', body: { ids } }),
        proposeItems: (items, note) => api(L('/trades'), { method: 'POST', body: { from_team_id: state.ctx.myTeam.id, items, note: note || null } }),
        propose: (to, give, get, note) => api(L('/trades'), { method: 'POST', body: { from_team_id: state.ctx.myTeam.id, to_team_id: to, give, get, note: note || null } }),
        trade: (id, verb) => api(L(`/trades/${id}/${verb}`), { method: 'POST', body: {} }),
        chat: (text, mediaId) => api(L('/chat'), { method: 'POST', body: { body: text, media_id: mediaId || null } }),
        pm: (to, text, mediaId) => api(L(`/messages/${to}`), { method: 'POST', body: { body: text, media_id: mediaId || null } }),
        upload: file => uploadMedia(file),
        editTeam: (teamId, changes) => api(L(`/teams/${teamId}`), { method: 'PATCH', body: changes }),
        uploadLogo: (teamId, file) => new Promise((ok, no) => {
            if (file.size > 2 * 1024 * 1024) return no(new Error('The logo must be 2 MB or smaller.'));
            const rd = new FileReader();
            rd.onload = () => api(L(`/teams/${teamId}/logo`), { method: 'POST', body: { filename: file.name, data: String(rd.result) } }).then(ok, no);
            rd.onerror = () => no(new Error('That file couldn\'t be read.'));
            rd.readAsDataURL(file);
        }),
        chatDelete: id => api(L(`/chat/${id}`), { method: 'DELETE' }),
        post: (title, body) => api(L('/board'), { method: 'POST', body: { title, body } }),
        reply: (id, body) => api(L(`/board/${id}/replies`), { method: 'POST', body: { body } }),
        pin: (id, pinned) => api(L(`/board/${id}/pin`), { method: 'PUT', body: { pinned } }),
        postDelete: id => api(L(`/board/${id}`), { method: 'DELETE' }),
        replyDelete: id => api(L(`/board/replies/${id}`), { method: 'DELETE' }),
        saveSettings: body => api(L('/transaction-settings'), { method: 'PUT', body }),
        saveTiebreak: tiebreak => api(L('/tiebreak'), { method: 'PUT', body: { tiebreak } }),
        saveWaiverOrder: ids => api(L('/waiver-order'), { method: 'PUT', body: { ids } }),
        invite: teamId => api(`/api/leagues/${state.ctx.leagueId}/invites`, { method: 'POST', body: { team_id: teamId, role: 'manager' } }),
        resetLink: teamId => api(`/api/leagues/${state.ctx.leagueId}/teams/${teamId}/password-reset`, { method: 'POST', body: {} }),
        handOver: (teamId, owner_name) => api(`/api/leagues/${state.ctx.leagueId}/teams/${teamId}/release`, { method: 'POST', body: { owner_name } }),
        addTeam: body => api(`/api/leagues/${state.ctx.leagueId}/teams`, { method: 'POST', body }),
        removeTeam: teamId => api(`/api/leagues/${state.ctx.leagueId}/teams/${teamId}`, { method: 'DELETE' })
    };
    // Add a free agent or claim a waiver player: a sheet to pick who to drop (or nobody, when there's room)
    async function addOrClaim(pid, name, claim, done) {
        const mine = state.ctx.myTeam;
        const roster = await api(L(`/teams/${mine.id}/roster`));
        const room = rosterRoom(roster);
        const opts = roster.entries.filter(e => e.slot !== 'IR').sort((a, b) => SLOT_ORDER.indexOf(a.slot) - SLOT_ORDER.indexOf(b.slot))
            .map(e => `<label class="mt-pick"><input type="radio" name="drop" value="${e.player_id}"${e.locked ? ' disabled' : ''}><span><b>${esc(e.name)}</b><small>${esc(e.position)} · ${esc(e.nfl_team || '')} · ${esc(e.slot)}${e.locked ? ' · locked' : ''}</small></span></label>`).join('');
        const html = `<p class="mt-p">${room > 0 ? `You have room for ${esc(name)}. Pick a player to drop only if you want to.` : `Your roster is full: pick a player to drop for ${esc(name)}.`}</p>
            ${room > 0 ? '<label class="mt-pick"><input type="radio" name="drop" value="" checked><span><b>Don\'t drop anyone</b></span></label>' : ''}${opts}`;
        sheet(claim ? `Claim ${name}` : `Add ${name}`, html, [{ label: 'Cancel' }, { label: claim ? 'Submit claim' : 'Add player', kind: 'primary', run: async (el) => {
            const v = (el.querySelector('input[name=drop]:checked') || {}).value;
            if (!v && room <= 0) throw new Error('Pick a player to drop.');
            await (claim ? actions.claim : actions.add)(mine.id, pid, v ? Number(v) : null);
            toast(claim ? `Claim submitted for ${name}` : `Added ${name}`);
            invalidate(); if (done) done();
        } }]);
    }
    function confirmDrop(teamId, e, done) {
        if (e.locked) return toast(`${e.name} is locked: his game has started.`, true);
        return confirmSheet(`Drop ${e.name}?`, 'He goes on waivers. This can\'t be undone.', 'Drop', async () => {
            await actions.drop(teamId, e.player_id); toast(`Dropped ${e.name}`); invalidate(); if (done) done();
        }, 'danger');
    }

    // ================================================================== core: league summaries
    function waiverRule() {
        const lg = state.ctx.league;
        let days = []; try { days = JSON.parse(lg.waiver_process_days); } catch (_) { /* shown without days */ }
        const hour = lg.waiver_process_hour, h12 = `${(hour % 12) || 12}${hour < 12 ? 'am' : 'pm'}`;
        return `Dropped players wait ${lg.waiver_hours}h; claims run ${days.map(d => DAYS[d]).join(', ')} at ${h12}. A successful claim moves a team to the back.`;
    }
    const txLabel = k => ({ add_drop: 'Move', waiver: 'Waiver', commissioner: 'Commish', trade: 'Trade', trade_vetoed: 'Veto', draft: 'Draft' }[k] || k);
    function describeTx(tx) {
        const d = tx.detail || {}, team = tx.team_name || teamName(tx.team_id), nm = p => (p && p.name) || 'a player';
        switch (tx.kind) {
            case 'add_drop': case 'commissioner': case 'waiver': {
                const bits = [];
                if (d.add) bits.push('added ' + nm(d.add));
                if (d.drop) bits.push('dropped ' + nm(d.drop));
                return `${team} ${bits.join(' and ')}${tx.kind === 'waiver' ? ' (waiver claim)' : tx.kind === 'commissioner' ? ' (commissioner)' : ''}`;
            }
            case 'trade': return `${team} traded with ${teamName(d.with_team_id)}: ${(d.items || []).map(i => `${i.name} to ${teamName(i.to)}`).join(', ')}`;
            case 'trade_vetoed': return 'A trade was vetoed' + (d.by === 'commissioner' ? ' by the commissioner' : ' by league vote');
            case 'draft': return `${team} drafted ${nm(d.player)}${d.player && d.player.position ? ` (${d.player.position})` : ''} with pick ${d.pick_no}${d.auto ? ' (auto)' : ''}`;
            default: return `${team} ${String(tx.kind).replace(/_/g, ' ')}`;
        }
    }
    // Chance the home side wins. Each team's final = points so far + the projection (or season average) of every
    // starter whose game hasn't finished, half of it for games in progress; spread ~8 points per unplayed starter.
    function winProb(m, hs, as, hp, ap, hRow, aRow, final) {
        if (final && m.home.score != null && m.away.score != null) return { p: m.home.score > m.away.score ? 1 : m.home.score < m.away.score ? 0 : 0.5, proj: [m.home.score, m.away.score] };
        const est = (s, stats, row) => {
            if (!s) { const g = row ? row.wins + row.losses + row.ties : 0; return { mean: g ? row.points_for / g : 110, var: 900 }; }
            let mean = 0, v = 9;
            for (const p of s.starters) {
                const st = stats[p.player_id] || {};
                const left = st.game_state === 'post' || st.bye ? 0 : st.game_state === 'in' ? 0.5 : st.game_state === 'pre' ? 1 : 0;
                const exp = st.proj != null ? st.proj : (st.avg || 0);
                mean += (left === 1 ? 0 : (p.points || 0)) + left * exp;
                v += left * 64;
            }
            return { mean, var: v };
        };
        const h = est(hs, hp, hRow), a = est(as, ap, aRow);
        return { p: phi((h.mean - a.mean) / Math.sqrt(h.var + a.var)), proj: [h.mean, a.mean] };
    }
    // The playoff bracket as if the season ended today, for leagues without a bracket set up on the server: per
    // division the top N go straight to the championship, the next M play a play-in (best vs worst), the rest go to
    // consolation. Seeds: division winners first, then the rest by division rank; each round pairs best vs worst.
    function projectedBracket(standings, league) {
        const f = standings.playoff_format || {};
        const auto = f.championship_per_division ?? league.playoff_auto_per_division ?? 2;
        const playin = f.play_in_per_division ?? league.playoff_playin_per_division ?? 0;
        const divs = standings.divisions;
        const tag = (d, r) => `${d.name || 'Division'} #${r}`;
        const seeds = [], playins = [], consolation = [];
        for (let r = 1; r <= auto; r++) divs.forEach(d => { const t = d.teams[r - 1]; if (t) seeds.push({ team: t, label: tag(d, r) }); });
        divs.forEach(d => {
            const pool = d.teams.slice(auto, auto + playin);
            for (let i = 0; i < Math.floor(pool.length / 2); i++) {
                const a = pool[i], b = pool[pool.length - 1 - i];
                playins.push({ a: { team: a, label: tag(d, a.rank) }, b: { team: b, label: tag(d, b.rank) } });
            }
            d.teams.slice(auto + playin).forEach(t => consolation.push(t));
        });
        const rounds = [];
        let week = league.regular_season_weeks + 1;
        if (playins.length) { rounds.push({ name: 'Play-In', week, games: playins }); week++; }
        const names = n => n === 2 ? 'Final' : n === 4 ? 'Semifinals' : n === 8 ? 'Quarterfinals' : `Round of ${n}`;
        const abbr = t => t.abbrev || t.name;
        let field = [...seeds, ...playins.map(g => ({ label: `Winner ${abbr(g.a.team)} / ${abbr(g.b.team)}` }))];
        while (field.length >= 2) {
            const games = [];
            for (let i = 0; i < Math.floor(field.length / 2); i++) games.push({ a: field[i], b: field[field.length - 1 - i] });
            const nm = names(field.length);
            rounds.push({ name: nm, week, games });
            field = games.map((g, i) => ({ label: `Winner ${nm === 'Semifinals' ? 'semi' : nm.toLowerCase()} ${i + 1}` }));
            week++;
        }
        return { rounds, consolation, playinLosers: playins.length };
    }
    // the bracket to show: the server's (real once the regular season is final, its own projection before that);
    // a league with no bracket set up gets one projected here from today's standings
    async function bracketData() {
        const v = await serverBrackets();
        if (v) return { real: v, projected: !v.regular_season_final };
        const s = await cached(L('/standings'));
        return { local: projectedBracket(s, state.ctx.league), projected: true, through: s.through_week };
    }
    // the league's brackets from the server in its playoff format: the stored ones with live scores folded in, seeded
    // from today's standings until the regular season is final (a preview when none are stored yet); null when none
    async function serverBrackets() {
        const v = await api(L('/brackets?live=true&projected=true')).catch(() => null);
        return v && v.brackets && v.brackets.length ? v : null;
    }
    // a standings row ends a playoff group (bye, playoffs, play-in, consolation, ...) when the next row is in another;
    // `f` = standings.playoff_format for a server that does not tag the rows
    function playoffCut(teams, i, f) {
        const t = teams[i], n = teams[i + 1];
        if (!n) return false;
        if (t.playoff && n.playoff) return t.playoff.tag !== n.playoff.tag;
        const auto = (f || {}).championship_per_division, playin = (f || {}).play_in_per_division;
        return t.rank === auto || (!!playin && t.rank === auto + playin);
    }
    // ------------------------------------------------------------------ the playoff picture, as the site draws it
    // A port of the site's Bracket Outlook (js/pages/competitions.js projection()), on the league server's data: seeds
    // 1-8 in each division from the standings (the server ranks them with the league tiebreak); the first division is
    // A, the second B. Championship: play-in the week after the regular season (4B-5A, 3A-6B, 4A-5B, 3B-6A); then 1A,
    // 2B, 1B, 2A meet the play-in winners; then single elimination. Gulag (loser advances): 8A, 7B, 8B, 7A meet the
    // play-in losers. A game is decided by the two teams' scores that week. Before the regular season ends the seeds
    // are a projection ("if the season ended today").
    async function playoffPicture() {
        const lg = state.ctx.league, regEnd = lg.regular_season_weeks;
        const st = await cached(L('/standings'));
        const divs = (st.divisions || []).slice(0, 2);
        if (divs.length !== 2 || divs.some(d => d.teams.length < 8)) return null;
        const now = {}, keyOf = {};
        divs.forEach((d, i) => d.teams.forEach(t => { const key = `${t.rank}${'AB'[i]}`; now[key] = { ...t, key, seed: t.rank, div: 'AB'[i], divName: d.name }; keyOf[t.team_id] = key; }));
        const through = st.through_week || 0, seedsFinal = through >= regEnd;
        const weeks = [1, 2, 3, 4].map(n => regEnd + n).filter(w => w <= lg.current_week);
        const totals = {};
        if (seedsFinal) await Promise.all(Object.values(now).flatMap(t => weeks.map(w => cached(L(`/teams/${t.team_id}/score?week=${w}`))
            .then(r => { totals[`${t.team_id}|${w}`] = r.total; }).catch(() => {}))));
        const weekScore = (id, w) => { const v = totals[`${id}|${w}`]; return v == null ? null : { v, live: w > lg.finalized_week }; };
        const node = (week, a, b, foot) => ({ week, a, b, foot });
        const S = key => ({ key }), W = (from, label) => ({ from, pick: 'winner', label }), Lo = (from, label) => ({ from, pick: 'loser', label });
        const ownerOf = src => src.key ? (now[src.key] || {}).team_id || null : outcome(src.from)[src.pick];
        function outcome(n) {
            if (n.res) return n.res;
            const a = ownerOf(n.a), c = ownerOf(n.b);
            const sa = seedsFinal && a && c ? weekScore(a, n.week) : null, sc = seedsFinal && a && c ? weekScore(c, n.week) : null;
            const scored = !!(sa && sc) && (!(sa.live || sc.live) || sa.v || sc.v);
            const done = scored && !sa.live && !sc.live && sa.v !== sc.v;
            const aWon = done && sa.v > sc.v;
            return (n.res = { a, b: c, sa: scored ? sa.v : null, sb: scored ? sc.v : null, live: scored && (sa.live || sc.live), done,
                              winner: done ? (aWon ? a : c) : null, loser: done ? (aWon ? c : a) : null });
        }
        const wk = n => regEnd + n;
        const PLAYIN = [['4B', '5A'], ['3A', '6B'], ['4A', '5B'], ['3B', '6A']];
        const pi = PLAYIN.map(([x, y]) => node(wk(1), S(x), S(y), `Play-in · week ${wk(1)}`));
        const qf = [['1A', 0], ['2B', 1], ['1B', 2], ['2A', 3]].map(([k, i]) => node(wk(2), S(k), W(pi[i], `Winner ${PLAYIN[i].join(' / ')}`), `Quarterfinal · week ${wk(2)}`));
        const sf = [node(wk(3), W(qf[0], 'Winner 1A side'), W(qf[1], 'Winner 2B side'), `Semifinal · week ${wk(3)}`),
                    node(wk(3), W(qf[2], 'Winner 1B side'), W(qf[3], 'Winner 2A side'), `Semifinal · week ${wk(3)}`)];
        const fin = [node(wk(4), W(sf[0], 'Semifinal winner'), W(sf[1], 'Semifinal winner'), `Championship · week ${wk(4)}`)];
        const g1 = [['8A', 2], ['7B', 3], ['8B', 0], ['7A', 1]].map(([k, i]) => node(wk(2), S(k), Lo(pi[i], `Loser ${PLAYIN[i].join(' / ')}`), `Week ${wk(2)} · loser advances`));
        const g2 = [node(wk(3), Lo(g1[0], 'Loser 8A game'), Lo(g1[1], 'Loser 7B game'), `Week ${wk(3)} · loser advances`),
                    node(wk(3), Lo(g1[2], 'Loser 8B game'), Lo(g1[3], 'Loser 7A game'), `Week ${wk(3)} · loser advances`)];
        const g3 = [node(wk(4), Lo(g2[0], `Week ${wk(3)} loser`), Lo(g2[1], `Week ${wk(3)} loser`), `Gulag final · week ${wk(4)}`)];
        // placement games: every team plays every playoff week (as the league's real seasons: Post-WP / Post-LP and the
        // 3rd-13th place games). Quarterfinal losers play for 5th-8th, Gulag round 1 winners for 9th-12th.
        const wp = [node(wk(3), Lo(qf[0], 'Loser 1A side'), Lo(qf[1], 'Loser 2B side'), `Placement · week ${wk(3)}`),
                    node(wk(3), Lo(qf[2], 'Loser 1B side'), Lo(qf[3], 'Loser 2A side'), `Placement · week ${wk(3)}`)];
        const lp = [node(wk(3), W(g1[0], 'Winner 8A game'), W(g1[1], 'Winner 7B game'), `Gulag placement · week ${wk(3)}`),
                    node(wk(3), W(g1[2], 'Winner 8B game'), W(g1[3], 'Winner 7A game'), `Gulag placement · week ${wk(3)}`)];
        const third = node(wk(4), Lo(sf[0], 'Semifinal loser'), Lo(sf[1], 'Semifinal loser'), `3rd place · week ${wk(4)}`);
        const fifth = node(wk(4), W(wp[0], 'Placement winner'), W(wp[1], 'Placement winner'), `5th place · week ${wk(4)}`);
        const seventh = node(wk(4), Lo(wp[0], 'Placement loser'), Lo(wp[1], 'Placement loser'), `7th place · week ${wk(4)}`);
        const ninth = node(wk(4), W(lp[0], 'Gulag placement winner'), W(lp[1], 'Gulag placement winner'), `9th place · week ${wk(4)}`);
        const eleventh = node(wk(4), Lo(lp[0], 'Gulag placement loser'), Lo(lp[1], 'Gulag placement loser'), `11th place · week ${wk(4)}`);
        const thirteenth = node(wk(4), W(g2[0], `Week ${wk(3)} winner`), W(g2[1], `Week ${wk(3)} winner`), `13th place · week ${wk(4)}`);
        const pathOf = r => {
            const n = pi.find(x => outcome(x).a === r.team_id || outcome(x).b === r.team_id);
            if (r.seed <= 2) return 'Bye to quarterfinals';
            if (n && outcome(n).done) return outcome(n).winner === r.team_id ? 'Won play-in' : 'Lost play-in · Gulag';
            return r.seed <= 6 ? 'Play-in' : 'Gulag';
        };
        // a game as two sides: {key, team (standings row), score, won, label (when not decided yet), record}
        const sides = n => { const r = outcome(n);
            const one_ = (src, id, sc, won) => id ? { key: keyOf[id], team: now[keyOf[id]], score: sc, won } : { key: src.key || '', team: null, label: src.key ? 'TBD' : src.label };
            return { a: one_(n.a, r.a, r.sa, r.done && r.winner === r.a), b: one_(n.b, r.b, r.sb, r.done && r.winner === r.b), foot: `${n.foot}${r.done ? ' · Final' : r.live ? ' · Live' : ''}`, done: r.done, live: r.live }; };
        return { now, divNames: divs.map(d => d.name), regEnd, through, seedsFinal, pathOf,
                 champ: { names: ['Play-in', 'Quarterfinals', 'Semifinals', 'Final'], weeks: [1, 2, 3, 4].map(wk), rounds: [pi, qf, sf, fin].map(r => r.map(sides)) },
                 gulag: { names: ['Round 1', 'Round 2', 'Gulag Final'], weeks: [2, 3, 4].map(wk), rounds: [g1, g2, g3].map(r => r.map(sides)) },
                 place: [[wk(3), 'Placement', wp], [wk(3), 'Gulag placement', lp], [wk(4), '3rd place', [third]], [wk(4), '5th place', [fifth]], [wk(4), '7th place', [seventh]],
                         [wk(4), '9th place', [ninth]], [wk(4), '11th place', [eleventh]], [wk(4), '13th place', [thirteenth]]].map(([week, name, list]) => ({ week, name, games: list.map(sides) })) };
    }
    // games of the server's brackets in one shape: {name, rounds:[{name, week, games:[{a,b}]}]} where a side is {team, label, score, won}
    const bracketSide = s => ({ team: s.team || null, label: s.team ? '' : s.bye ? 'Bye' : (s.label || 'TBD'), score: s.score, won: false });
    function bracketList(d) {
        if (d.local) return [{ name: 'Championship', rounds: d.local.rounds.map(r => ({ ...r, games: r.games.map(g => ({ a: { score: null, ...g.a }, b: { score: null, ...g.b } })) })) }];
        return d.real.brackets.map(br => ({ name: br.name, rounds: br.rounds.map(r => ({ name: r.name, week: r.games[0] && r.games[0].weeks ? r.games[0].weeks.join(', ') : '',
            games: r.games.map(g => { const a = bracketSide(g.a), b = bracketSide(g.b);
                if (g.winner_team_id) { a.won = !!a.team && a.team.id === g.winner_team_id; b.won = !!b.team && b.team.id === g.winner_team_id; }
                return { a, b }; }) })) }));
    }
    // both teams' starters for a matchup, side by side by slot, with stats and the win probability
    async function matchupData(m, week, final) {
        const lg = state.ctx.league;
        const scored = week <= lg.current_week;
        const [hs, as] = scored ? await Promise.all([m.home, m.away].map(s => api(L(`/teams/${s.team_id}/score?week=${week}`)).catch(() => null))) : [null, null];
        const [hp, ap] = week === lg.current_week ? await Promise.all([m.home, m.away].map(s => api(L(`/teams/${s.team_id}/player-stats`)).then(r => r.players || {}).catch(() => ({})))) : [{}, {}];
        const standings = await cached(L('/standings')).catch(() => null);
        const row = id => standings && standings.divisions.flatMap(d => d.teams).find(t => t.team_id === id);
        const rows = [];
        if (hs && as) for (const slot of SLOT_ORDER.filter(s => s !== 'BE' && s !== 'IR')) {
            const l = hs.starters.filter(p => p.slot === slot), r = as.starters.filter(p => p.slot === slot);
            for (let i = 0; i < Math.max(l.length, r.length); i++) rows.push([slot, l[i], r[i]]);
        }
        return { scored, hs, as, hp, ap, row, rows, prob: winProb(m, hs, as, hp, ap, row(m.home.team_id), row(m.away.team_id), final) };
    }
    async function tradeGroups(team) {
        const all = await api(L('/trades'));
        const mineT = all.filter(t => t.parties.some(p => p.team_id === team.id));
        const waiting = mineT.filter(t => t.status === 'proposed' && t.parties.some(p => p.team_id === team.id && p.response === 'pending'));
        return { waiting, sent: mineT.filter(t => t.status === 'proposed' && !waiting.includes(t)), review: all.filter(t => t.status === 'accepted'),
                 past: mineT.filter(t => !['proposed', 'accepted'].includes(t.status)).slice(0, 10) };
    }
    const tradeStatus = t => ({ proposed: 'Offer', accepted: `In review${t.review_ends_at ? ' until ' + when(t.review_ends_at) : ''} · ${t.veto_votes} veto vote${t.veto_votes === 1 ? '' : 's'}`, executed: 'Completed', declined: 'Declined', cancelled: 'Cancelled', vetoed: 'Vetoed', failed: 'Failed' }[t.status] || t.status);
    // the buttons a trade offers the signed-in user, as [verb, label, kind]
    function tradeVerbs(t, myId) {
        const me = t.parties.find(p => p.team_id === myId), out = [];
        if (t.status === 'proposed' && me && me.response === 'pending') out.push(['accept', 'Accept', 'primary'], ['decline', 'Decline', 'danger']);
        if (t.status === 'proposed' && me && me.response === 'proposer') out.push(['cancel', 'Cancel offer', 'danger']);
        if (t.status === 'accepted' && !me && state.ctx.myTeam) out.push(['veto', 'Vote to veto', '']);
        if (t.status === 'accepted' && isCommish()) out.push(['approve', 'Approve now', 'primary'], ['commissioner-veto', 'Veto', 'danger']);
        return out;
    }
    async function settingsData() {
        const [tx, scoring] = await Promise.all([api(L('/transaction-settings')), api(L('/scoring/settings')).catch(() => null)]);
        const lg = state.ctx.league;
        const deadline = tx.trade_deadline ? new Date(tx.trade_deadline).toLocaleString() : 'None';
        const groups = {};
        if (scoring) scoring.rules.filter(r => r.points).forEach(r => (groups[r.group] = groups[r.group] || []).push([r.name, (r.points > 0 ? '+' : '') + r.points + (r.kind === 'per_unit' ? ' each' : '')]));
        return { tx, groups,
            league: [['Name', lg.name], ['Season', lg.season], ['Status', String(lg.status).replace(/_/g, ' ')], ['Current week', lg.current_week], ['Regular season', `${lg.regular_season_weeks} weeks`],
                ['Playoffs', `Top ${lg.playoff_auto_per_division} per division to the championship; next ${lg.playoff_playin_per_division} to the play-in`],
                ['Tiebreak', TIEBREAKS[lg.tiebreak] || lg.tiebreak], ['Divisions', (lg.divisions || []).map(d => d.name).join(', ')], ['Scoring', String(lg.scoring_type || '').toUpperCase()]],
            roster: [...(lg.roster_slots || []).map(s => [s.slot === 'BE' ? 'Bench' : s.slot === 'IR' ? 'Injured reserve' : s.slot, s.count]), ...Object.entries(tx.position_limits || {}).map(([p, n]) => [`Max ${p}`, n])],
            moves: [['Waiver period', `${tx.waiver_hours} hours`], ['Claims run', `${tx.waiver_process_days.map(d => DAYS[d]).join(', ')} at ${tx.waiver_process_hour}:00 (${tx.timezone})`],
                ['Trade review', `${tx.trade_review_hours} hours`], ['Votes to veto', tx.trade_veto_votes], ['Trade deadline', deadline]] };
    }
    const toLocalInput = iso => { const d = new Date(iso); const p = n => String(n).padStart(2, '0'); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`; };
    function settingsBody(form) {
        const f = new FormData(form);
        const body = { waiver_hours: Number(f.get('waiver_hours')), waiver_process_hour: Number(f.get('waiver_process_hour')), trade_review_hours: Number(f.get('trade_review_hours')),
                       trade_veto_votes: Number(f.get('trade_veto_votes')), waiver_process_days: f.getAll('day').map(Number) };
        if (f.get('trade_deadline')) body.trade_deadline = new Date(f.get('trade_deadline')).toISOString(); else body.clear_trade_deadline = true;
        return body;
    }
    const playerWhere = pl => pl.state === 'free' ? 'Free agent' : pl.state === 'waivers' ? `Waivers until ${when(pl.available_at)}` : pl.team_id ? teamName(pl.team_id) : '';
    // the quick action a player row offers: Add (free agent), Claim (waivers), Drop (yours), Trade (someone else's)
    function playerAction(pl, cls, tradeLink) {
        const mine = state.ctx.myTeam;
        if (!mine || !inSeason()) return '';
        const d = `data-pid="${pl.player_id}" data-name="${esc(pl.name)}"`;
        if (pl.state === 'free') return `<button class="${cls.btn} ${cls.primary}" data-act="add" ${d}>Add</button>`;
        if (pl.state === 'waivers') return `<button class="${cls.btn} ${cls.primary}" data-act="claim" ${d}>Claim</button>`;
        if (pl.state === 'rostered' && pl.team_id === mine.id) return `<button class="${cls.btn} ${cls.danger}" data-act="drop-pl" ${d}>Drop</button>`;
        if (pl.state === 'rostered' && pl.team_id) return `<a class="${cls.btn}" href="${tradeLink(pl.team_id, pl.player_id)}">Trade</a>`;
        return '';
    }

    // the same quick action as a round icon (the phone list, ESPN-style, at the row's left end): green + adds a free agent,
    // yellow + claims a player on waivers, red - drops your own, the swap icon proposes a trade
    function playerIcon(pl, tradeLink) {
        const mine = state.ctx.myTeam;
        const d = `data-pid="${pl.player_id}" data-name="${esc(pl.name)}"`;
        if (!mine || !inSeason()) return '<span class="mt-act none"></span>';
        if (pl.state === 'free') return `<button class="mt-act add" data-act="add" ${d} aria-label="Add ${esc(pl.name)}">${ICON.plus}</button>`;
        if (pl.state === 'waivers') return `<button class="mt-act claim" data-act="claim" ${d} aria-label="Claim ${esc(pl.name)} off waivers">${ICON.plus}</button>`;
        if (pl.state === 'rostered' && pl.team_id === mine.id) return `<button class="mt-act drop" data-act="drop-pl" ${d} aria-label="Drop ${esc(pl.name)}">${ICON.minus}</button>`;
        if (pl.state === 'rostered' && pl.team_id) return `<a class="mt-act trade" href="${tradeLink(pl.team_id, pl.player_id)}" aria-label="Trade for ${esc(pl.name)}">${ICON.swap}</a>`;
        return '<span class="mt-act none"></span>';
    }
    // the finder, ranked: with the site's season numbers, the best of the pool first (season points), else A-Z
    async function findPlayers({ pos = '', st = 'available', text = '', page = 0, per = 50 }) {
        const p = new URLSearchParams({ state: st, limit: per, offset: page * per });
        if (pos) p.set('position', pos);
        const M = text ? null : await seasonMetrics().catch(() => null);
        if (M) p.set('ids', M.ranked(pos).slice(0, 500).join(','));
        if (text) p.set('q', text);
        return { list: await api(L(`/players?${p}`)), M, ranked: !!M };
    }

    // ================================================================== core: sheets and toasts
    function toast(msg, bad = false) {
        let box = document.getElementById('mt-toasts');
        if (!box) { box = document.createElement('div'); box.id = 'mt-toasts'; document.body.appendChild(box); }
        const t = document.createElement('div');
        t.className = 'mt-toast' + (bad ? ' bad' : '');
        t.textContent = msg;
        box.appendChild(t);
        setTimeout(() => t.remove(), bad ? 6500 : 3500);
    }
    const fail = e => toast(e && e.message ? e.message : String(e), true);
    function sheet(title, html, buttons = [], onOpen, wide = false) {
        const back = document.createElement('div');
        back.className = 'mt-sheet-back' + (wide ? ' wide' : '');
        back.innerHTML = `<div class="mt-sheet" role="dialog" aria-modal="true"><div class="mt-sheet-h"><b>${esc(title)}</b><button class="mt-x" aria-label="Close">×</button></div>
            <div class="mt-sheet-body">${html}</div>${buttons.length ? `<div class="mt-sheet-foot">${buttons.map((b, i) => `<button class="mt-sbtn ${b.kind || ''}" data-i="${i}">${esc(b.label)}</button>`).join('')}</div>` : ''}</div>`;
        const close = () => { back.remove(); window.removeEventListener('hashchange', close); };
        window.addEventListener('hashchange', close);
        back.addEventListener('click', e => { if (e.target === back || e.target.closest('.mt-x') || e.target.closest('a[href]')) close(); });
        back.querySelectorAll('.mt-sheet-foot button').forEach(btn => btn.addEventListener('click', async () => {
            const b = buttons[Number(btn.dataset.i)];
            if (!b.run) { close(); return; }
            btn.disabled = true;
            try { if (!(await b.run(back, close))) close(); } catch (e) { fail(e); } finally { btn.disabled = false; }
        }));
        document.body.appendChild(back);
        mountCharts(back);
        if (onOpen) onOpen(back, close);
        return close;
    }
    const confirmSheet = (title, text, label, run, kind = 'primary') => sheet(title, `<p class="mt-p">${esc(text)}</p>`, [{ label: 'Cancel' }, { label, kind, run }]);
    function linkSheet(title, who, link, once) {
        sheet(title, `<p class="mt-p">Send this to ${esc(who)}. It works once${once ? '' : ' and expires soon'}.</p><input class="mt-copy" readonly value="${esc(link)}">`,
            [{ label: 'Copy', kind: 'primary', run: async (s) => { const i = s.querySelector('.mt-copy'); i.select(); try { await navigator.clipboard.writeText(i.value); } catch (_) { document.execCommand('copy'); } toast('Copied'); return true; } }, { label: 'Done' }]);
    }
    // fit a one-line title by shrinking its font: never cut off, never wrapped
    function fitText(el, min = 13) {
        if (!el) return;
        el.style.fontSize = '';
        let s = parseFloat(getComputedStyle(el).fontSize);
        while (el.scrollWidth > el.clientWidth + 1 && s > min) el.style.fontSize = `${--s}px`;
    }
    function stopTimers() { state.timers.forEach(clearInterval); state.timers = []; }
    // pictures, GIFs and short videos in chat and private messages (the server checks the limits too)
    const VIDEO_LIMITS = { long: 1920, short: 1080, seconds: 60 };
    const mediaSrc = m => (sameOrigin() ? '' : server()) + m.url;
    const mediaHtml = m => !m ? '' : m.kind === 'video'
        ? `<video class="mt-media" src="${esc(mediaSrc(m))}" controls playsinline preload="metadata"></video>`
        : `<img class="mt-media" src="${esc(mediaSrc(m))}" alt="" loading="lazy" data-act="media-view" data-src="${esc(mediaSrc(m))}">`;
    function videoMeta(file) {
        return new Promise(ok => {
            const v = document.createElement('video'), url = URL.createObjectURL(file);
            v.preload = 'metadata'; v.muted = true;
            v.onloadedmetadata = () => { ok({ w: v.videoWidth, h: v.videoHeight, s: v.duration }); URL.revokeObjectURL(url); };
            v.onerror = () => { ok(null); URL.revokeObjectURL(url); };
            v.src = url;
        });
    }
    async function uploadMedia(file) {
        if (/^video\//.test(file.type)) {
            const m = await videoMeta(file);
            if (m && (Math.max(m.w, m.h) > VIDEO_LIMITS.long || Math.min(m.w, m.h) > VIDEO_LIMITS.short)) throw new Error(`Videos can be at most 1080p (this one is ${m.w}x${m.h}).`);
            if (m && m.s > VIDEO_LIMITS.seconds + 0.5) throw new Error(`Videos can be at most 60 seconds long (this one is ${Math.round(m.s)}).`);
        }
        const headers = { Accept: 'application/json', 'Content-Type': file.type || 'application/octet-stream' };
        if (!sameOrigin()) headers['X-Gridiron-App'] = '1';
        if (token() && !sameOrigin()) headers.Authorization = 'Bearer ' + token();
        let r;
        try { r = await fetch(server() + L('/media'), { method: 'POST', headers, body: file, credentials: sameOrigin() ? 'same-origin' : 'omit' }); }
        catch (_) { throw new ApiError(0, 'The upload didn\'t reach the league server. Check your connection.'); }
        const data = await r.json().catch(() => null);
        if (!r.ok) throw new ApiError(r.status, (data && typeof data.detail === 'string' && data.detail) || `Upload failed (${r.status})`);
        return data;
    }
    // the chosen attachment waits in the composer until Send
    function attachChip(box) {
        const at = box.querySelector('[data-att]');
        if (!at) return;
        const m = state.attach;
        at.hidden = !m;
        at.innerHTML = !m ? '' : m.busy ? '<span>Uploading...</span>'
            : `${m.kind === 'video' ? '<span>Video</span>' : `<img src="${esc(mediaSrc(m))}" alt="">`}<button type="button" class="mt-link" data-act="chat-unattach" aria-label="Remove the attachment">Remove</button>`;
    }
    const attachBtn = () => `<button type="button" class="mt-iconbtn mt-attach" data-act="chat-attach" aria-label="Attach a picture, GIF or video" title="Picture, GIF or video (up to 1080p, 30 fps, 60 s)">${ICON.clip}</button>`;

    // a chat log inside `log` (any layout): polls every 5 s while the element is on the page. `path`: the league chat,
    // or one private thread (/messages/<user id>)
    function runChat(log, bubble, emptyHtml, path = '/chat') {
        let latest = 0;
        state.attach = null;
        const load = async (first) => {
            if (!document.body.contains(log)) return stopTimers();
            try {
                const r = await api(L(`${path}?after=${first ? 0 : latest}`));
                if (first) log.innerHTML = r.messages.length ? '' : emptyHtml;
                if (r.messages.length) {
                    if (!first && log.querySelector('[data-empty]')) log.innerHTML = '';
                    const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 60;
                    log.insertAdjacentHTML('beforeend', r.messages.map(bubble).join(''));
                    latest = r.messages[r.messages.length - 1].id;
                    if (first || atBottom) log.scrollTop = log.scrollHeight;
                }
            } catch (e) { if (first) log.innerHTML = `<p class="mt-p">Can't load chat: ${esc(e.message)}</p>`; }
        };
        load(true);
        state.timers.push(setInterval(() => load(false), 5000));
        state.chatReload = () => { latest = 0; load(true); };
    }

    // Clicks both layouts share (data-act on buttons). Returns true when handled. `reload` redraws the page.
    async function commonAction(el, root, reload) {
        const act = el.dataset.act, id = Number(el.dataset.id), c = state.ctx;
        const run = async (fn, ok) => { el.disabled = true; try { await fn(); if (ok) toast(ok); invalidate(); reload(); } catch (err) { fail(err); el.disabled = false; } };
        switch (act) {
            case 'signout': confirmSheet('Sign out?', 'You\'ll need your email and password to sign back in.', 'Sign out', async () => { await signOut(); reload(); }); return true;
            case 'add': addOrClaim(Number(el.dataset.pid), el.dataset.name, false, reload).catch(fail); return true;
            case 'claim': addOrClaim(Number(el.dataset.pid), el.dataset.name, true, reload).catch(fail); return true;
            case 'drop-pl': confirmDrop(c.myTeam.id, { player_id: Number(el.dataset.pid), name: el.dataset.name }, reload); return true;
            case 'claim-cancel': run(() => actions.cancelClaim(id), 'Claim cancelled'); return true;
            case 'claim-up': case 'claim-down': {
                const ids = state.claims.pending.map(x => x.id), i = Number(el.dataset.i), j = act === 'claim-up' ? i - 1 : i + 1;
                [ids[i], ids[j]] = [ids[j], ids[i]];
                run(() => actions.orderClaims(state.claims.team.id, ids)); return true;
            }
            case 'trade': {
                const verb = el.dataset.verb;
                const msg = { accept: 'Trade accepted', decline: 'Trade declined', cancel: 'Offer cancelled', veto: 'Veto vote counted', approve: 'Trade processed', 'commissioner-veto': 'Trade vetoed' }[verb];
                const ask = { decline: ['Decline this trade?', 'The other team will be told.'], veto: ['Vote to veto?', 'Enough votes before the review ends stops this trade.'],
                              'commissioner-veto': ['Veto this trade?', 'As commissioner, this cancels the trade for everyone.'] }[verb];
                if (ask) confirmSheet(ask[0], ask[1], 'Confirm', () => run(() => actions.trade(id, verb), msg), 'danger');
                else run(() => actions.trade(id, verb), msg);
                return true;
            }
            case 'chat-send': {
                const wrap = el.closest('[data-composer]') || root, box = wrap.querySelector('[data-chat-in]'), text = box.value.trim();
                const att = state.attach && !state.attach.busy ? state.attach : null, to = Number(wrap.dataset.to || 0);
                if (!text && !att) return true;
                if (state.attach && state.attach.busy) { toast('Wait for the upload to finish'); return true; }
                el.disabled = true;
                try {
                    await (to ? actions.pm(to, text, att && att.id) : actions.chat(text, att && att.id));
                    box.value = ''; state.attach = null; attachChip(wrap);
                    if (state.chatReload) state.chatReload();
                } catch (err) { fail(err); }
                el.disabled = false; return true;
            }
            case 'chat-attach': {
                const wrap = el.closest('[data-composer]') || root;
                const pick = document.createElement('input');
                pick.type = 'file'; pick.accept = 'image/png,image/jpeg,image/webp,image/gif,video/mp4,video/quicktime';
                pick.onchange = async () => {
                    const f = pick.files[0];
                    if (!f) return;
                    state.attach = { busy: true }; attachChip(wrap);
                    try { state.attach = await uploadMedia(f); } catch (err) { state.attach = null; fail(err); }
                    attachChip(wrap);
                };
                pick.click();
                return true;
            }
            case 'chat-unattach': { state.attach = null; attachChip(el.closest('[data-composer]') || root); return true; }
            case 'media-view': sheet('', `<img class="mt-media-full" src="${esc(el.dataset.src)}" alt="">`, [{ label: 'Close' }], null, cfg.wideSheets); return true;
            case 'team-save': {
                const f = el.closest('form'), val = k => f.querySelector(`[data-tf=${k}]`).value.trim();
                run(async () => { await actions.editTeam(Number(el.dataset.team), { name: val('name'), abbrev: val('abbrev').toUpperCase(), owner_name: val('owner_name') }); state.ctx = null; }, 'Team saved');
                return true;
            }
            case 'team-logo': {
                const pick = document.createElement('input');
                pick.type = 'file'; pick.accept = 'image/png,image/jpeg,image/webp';
                pick.onchange = () => { if (pick.files[0]) run(async () => { await actions.uploadLogo(Number(el.dataset.team), pick.files[0]); state.ctx = null; }, 'Logo updated'); };
                pick.click();
                return true;
            }
            case 'team-logo-reset': run(async () => { await actions.editTeam(Number(el.dataset.team), { logo: '' }); state.ctx = null; }, 'Logo removed'); return true;
            case 'chat-del': try { await actions.chatDelete(id); if (state.chatReload) state.chatReload(); } catch (err) { fail(err); } return true;
            case 'reply': run(() => actions.reply(id, root.querySelector('[data-reply]').value), 'Reply posted'); return true;
            case 'pin': run(() => actions.pin(id, el.dataset.pinned === '1')); return true;
            case 'reply-del': run(() => actions.replyDelete(id), 'Reply deleted'); return true;
            case 'save-tx': run(async () => { await actions.saveSettings(settingsBody(el.closest('form'))); state.ctx = null; }, 'Settings saved'); return true;
            case 'save-tiebreak': run(async () => { await actions.saveTiebreak(root.querySelector('[data-tiebreak]').value); state.ctx = null; }, 'Tiebreak saved'); return true;
            case 'save-worder': run(() => actions.saveWaiverOrder(state.waiverOrder), 'Waiver order saved'); return true;
            case 'team-manage': {
                const team = Number(el.dataset.team), t = c.byId[team] || {};
                const pick = a => async () => { await commonAction({ dataset: { act: a, team: String(team) } }, root, reload); };
                sheet(t.name || 'Team', `<p class="mt-p">${esc(t.owner_name || '')} · ${t.claimed ? 'Signed up' : 'No account yet'}</p>`,
                    [...(t.claimed ? [{ label: 'Password reset', run: pick('reset-link') }, { label: 'Hand over', kind: 'primary', run: pick('team-handover') }]
                        : [{ label: 'Invite link', kind: 'primary', run: pick('invite') }]),
                     ...(c.league.teams_editable ? [{ label: 'Remove', kind: 'danger', run: pick('team-remove') }] : [])]);
                return true;
            }
            case 'team-handover': {
                const team = Number(el.dataset.team), t = c.byId[team] || {};
                sheet(`Hand over ${t.name || 'team'}`, `<p class="mt-p">${esc(t.owner_name || 'The manager')} leaves the league and keeps their own history. The team keeps its name, logo, roster and record.</p>
                    <label class="mt-field"><span>New manager name</span><input type="text" maxlength="40" data-owner placeholder="${esc(t.owner_name || '')}"></label>`,
                [{ label: 'Cancel' }, { label: 'Hand over', kind: 'primary', run: async (s) => {
                    const owner = s.querySelector('[data-owner]').value.trim() || null;
                    await actions.handOver(team, owner);
                    const r = await actions.invite(team);
                    state.ctx = null; invalidate(); reload();
                    linkSheet('Invite link', `${owner || t.owner_name || 'the new manager'}`, server() + r.join_path, true);
                } }]);
                return true;
            }
            case 'team-add': {
                sheet('Add a team', `<div class="mt-form"><label class="mt-field"><span>Team name</span><input type="text" maxlength="40" data-name></label>
                    <label class="mt-field"><span>Manager name</span><input type="text" maxlength="40" data-owner></label></div>`,
                [{ label: 'Cancel' }, { label: 'Add team', kind: 'primary', run: async (s) => {
                    const r = await actions.addTeam({ name: s.querySelector('[data-name]').value.trim() || null, owner_name: s.querySelector('[data-owner]').value.trim() || null });
                    state.ctx = null; invalidate(); reload();
                    linkSheet('Invite link', `${r.owner_name}`, server() + r.invite.join_path, true);
                } }]);
                return true;
            }
            case 'team-remove': {
                const team = Number(el.dataset.team);
                confirmSheet(`Remove ${teamName(team)}?`, 'Its games come off the schedule and the draft order closes up.', 'Remove',
                    async () => { await actions.removeTeam(team); toast('Team removed'); state.ctx = null; invalidate(); reload(); }, 'danger');
                return true;
            }
            case 'invite': case 'reset-link': {
                el.disabled = true;
                try {
                    const team = Number(el.dataset.team), r = act === 'invite' ? await actions.invite(team) : await actions.resetLink(team);
                    linkSheet(act === 'invite' ? 'Invite link' : 'Password reset link', `${teamName(team)}'s manager`, server() + (r.join_path || r.reset_path), act === 'invite');
                } catch (err) { fail(err); }
                el.disabled = false; return true;
            }
            default: return false;
        }
    }

    // ================================================================== PHONE layout
    const href = (view, panel = '', params = {}) => {
        const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)).toString();
        return `${cfg.prefix}${view}${panel ? '/' + panel : ''}${q ? '?' + q : ''}`;
    };
    function go(view, panel = '', params = {}, replace = false) {
        const h = href(view, panel, params);
        if (replace) location.replace(h); else location.hash = h;
    }
    function refresh() { if (state.root && state.route) render(state.root, state.route); }
    const QB = { btn: 'mt-qbtn', primary: 'primary', danger: 'danger' };
    const tradeHref = (withId, pid) => href('players', 'trade', { with: withId, get: pid });

    // header: the team name on one line (shrinks to fit), one line of facts, the chat button; then the four tabs
    const TABS = [['roster', 'Roster'], ['matchup', 'Matchup'], ['players', 'Players'], ['league', 'League']];
    const drafting = () => ['predraft', 'drafting'].includes(state.ctx.league.status);
    function shell(view, team, st, inner) {
        const c = state.ctx, mine = isMine(team);
        const facts = [team.owner_name, st ? record(st) : '', st ? `${ordinal(st.rank)} ${st.division || ''}`.trim() : '', st ? `${one(st.points_for)} PF` : ''].filter(Boolean);
        return `<div class="mt-top">
            ${view === 'matchup' ? '' : `<div class="mt-headrow"><div class="mt-headtxt"><h1 class="mt-name">${esc(team.name)}</h1><small>${facts.map(esc).join(' · ')}</small></div>
                <span class="mt-headbtns"><a class="mt-iconbtn" href="${href('roster', 'messages')}" aria-label="Messages">${ICON.mail}</a><a class="mt-iconbtn" href="${href('roster', 'chat')}" aria-label="League chat">${ICON.chat}</a></span></div>`}
            <nav class="mt-tabs${drafting() ? ' five' : ''}">${(drafting() ? [...TABS.slice(0, 3), ['draft', 'Draft'], TABS[3]] : TABS).map(([k, l]) => `<a href="${href(k)}" class="${k === view ? 'on' : ''}">${l}</a>`).join('')}</nav>
        </div><div class="mt-body">${inner}</div>`;
    }
    const chips = (items, active) => `<div class="mt-chips">${items.map(([key, label, link, badge]) =>
        `<a class="mt-chip${key === active ? ' on' : ''}" href="${link}">${esc(label)}${badge ? `<em>${esc(badge)}</em>` : ''}</a>`).join('')}</div>`;
    // a player row is the app's top-performer row (.tp-row): the whole row takes his NFL team's colour as a soft shade
    // and the team logo as a watermark behind it; the score sits at the row's right end
    const shade = abbr => { const c = nflColor(abbr); return c ? ` style="--nc:${c}"` : ''; };
    const wm = abbr => abbr ? `<span class="mt-wm" aria-hidden="true"><img src="${nflSrc(abbr)}" alt="" loading="lazy" onerror="this.remove()"></span>` : '';
    const scoreHtml = (a, p) => `<span class="mt-score"><b>${a == null ? '--' : one(a)}</b><small>${p == null ? '' : p === '-' ? 'proj -' : one(p)}</small></span>`;
    const panelHead = (title, backView, backParams = {}, backPanel = '') => `<div class="mt-panel-h"><a class="mt-back" href="${href(backView, backPanel, backParams)}" aria-label="Back">${ICON.back}</a><h2>${esc(title)}</h2><span></span></div>`;
    const empty = (title, text = '') => `<div class="mt-empty" data-empty><b>${esc(title)}</b>${text ? `<p>${esc(text)}</p>` : ''}</div>`;
    const section = (title, html, extra = '') => `<section class="mt-sec"><div class="mt-sec-h"><h3>${esc(title)}</h3>${extra}</div>${html}</section>`;

    function loginView(message = '') {
        const saved = server().replace(/^https?:\/\//, '');
        return `<div class="mt-login">
            <h1>My Team</h1>
            <p>Sign in with your league account to manage your team: lineups, adds and drops, waiver claims and trades.</p>
            ${cfg.fixedServer ? '' : `<label>League server<input id="mt-server" type="url" inputmode="url" autocapitalize="off" spellcheck="false" placeholder="league.example.com" value="${esc(saved)}"></label>`}
            <label>Email<input id="mt-email" type="email" autocapitalize="off" autocomplete="username"></label>
            <label>Password<input id="mt-pw" type="password" autocomplete="current-password"></label>
            <div class="mt-err" id="mt-err"${message ? '' : ' hidden'}>${esc(message)}</div>
            <button class="mt-btn primary mt-go" id="mt-go">Sign in</button>
            <p class="mt-note">No account yet? Open the invite link from your commissioner first. Forgot your password? Your commissioner can make you a reset link.</p>
        </div>`;
    }
    // wires any sign-in form that uses the ids mt-server / mt-email / mt-pw / mt-err / mt-go
    function bindLogin(root, after) {
        const err = root.querySelector('#mt-err'), btn = root.querySelector('#mt-go');
        const failL = m => { err.textContent = m; err.hidden = false; btn.disabled = false; btn.textContent = 'Sign in'; };
        btn.addEventListener('click', async () => {
            err.hidden = true; btn.disabled = true; btn.textContent = 'Signing in...';
            const srv = root.querySelector('#mt-server');
            try { await login(srv ? srv.value : '', root.querySelector('#mt-email').value, root.querySelector('#mt-pw').value); after(); }
            catch (e) { failL(e.message); }
        });
        root.querySelector('#mt-pw').addEventListener('keydown', e => { if (e.key === 'Enter') btn.click(); });
    }

    // ------------------------------------------------------------------ ROSTER
    async function rosterView(team, panel, q) {
        const mine = isMine(team);
        const [trades, claims, waivers] = await Promise.all([
            mine ? cached(L(`/trades?team_id=${team.id}`)).catch(() => []) : [],
            mine ? cached(L(`/teams/${team.id}/waiver-claims`)).catch(() => []) : [],
            cached(L('/waivers')).catch(() => ({ order: [] }))]);
        const pms = await api(L('/messages')).catch(() => ({ unread: 0 }));
        const offers = trades.filter(t => t.status === 'proposed' && t.parties.some(p => p.team_id === team.id && p.response === 'pending')).length;
        const p = { team: mine ? '' : team.id };
        const row = chips([
            ['chat', 'Chat', href('roster', 'chat', p)],
            ['messages', 'Messages', href('roster', 'messages'), pms.unread || ''],
            ['achievements', 'Achievements', href('roster', 'achievements', p)],
            ['news', 'News', href('roster', 'news', p)],
            ['waivers', 'Waivers', href('roster', 'waivers', p), mine ? claims.length || '' : ''],
            ...(mine ? [['trades', 'Trade Offers', href('roster', 'trades'), offers || ''], ['team', 'Edit Team', href('roster', 'team')]] : [])
        ], panel === 'claims' ? 'waivers' : panel);
        if (panel) return row + await rosterPanel(panel, team, mine, q, waivers);
        const [roster, stats] = await Promise.all([api(L(`/teams/${team.id}/roster`)), api(L(`/teams/${team.id}/player-stats`)).catch(() => ({ players: {} }))]);
        const editable = mine && roster.can_edit;
        state.lineup = { team, roster, stats: stats.players || {}, editable, selected: null };
        const starters = roster.entries.filter(e => !['BE', 'IR'].includes(e.slot));
        const sum = f => starters.reduce((a, e) => a + (f(state.lineup.stats[e.player_id] || {}) || 0), 0);
        return row + `<div class="mt-weekbar"><b>Week ${roster.week}</b><span class="mt-score"><b>${one(sum(actual))}</b><small>proj ${one(sum(s => s.proj))}</small></span></div>
            ${editable ? '<p class="mt-hint">Tap a position to move a player; tap where he should go.</p>' : ''}
            <div id="mt-lineup">${lineupHtml()}</div>`;
    }
    function lineupHtml() {
        const { roster, stats, editable, selected } = state.lineup;
        const rows = lineupRows(roster);
        const dropOk = editable && inSeason();
        let html = `<div class="mt-lu-h"><span>Pos</span><span>Player</span><span class="num">Score</span></div>`;
        let lastGroup = 'Starters';
        rows.forEach((r, i) => {
            const group = r.slot === 'BE' ? 'Bench' : r.slot === 'IR' ? 'Injured Reserve' : 'Starters';
            if (group !== lastGroup) { html += `<div class="mt-lu-group">${group}</div>`; lastGroup = group; }
            const e = r.e, s = e ? stats[e.player_id] || {} : {};
            const target = selected != null && canMove(rows, selected, i);
            const cls = ['mt-lu-row', i === selected ? 'sel' : '', target ? 'target' : '', selected != null && !target && i !== selected ? 'dim' : '', e ? fieldState(e.position, s) : ''].filter(Boolean).join(' ');
            const pts = actual(s);
            html += `<div class="${cls}${e ? ' mt-tp' : ''}" data-row="${i}"${e ? shade(e.nfl_team) : ''}>${e ? wm(e.nfl_team) : ''}
                <button class="mt-slot${editable && (e ? !e.locked : selected != null) ? '' : ' ro'}" data-act="slot" data-row="${i}" ${editable ? '' : 'disabled'}>${esc(r.slot)}</button>
                ${e ? `<button class="mt-lu-player" data-act="player" data-row="${i}">${headshot(e.player_id, e.nfl_team)}
                        <span class="mt-lu-name"><span class="mt-lu-l1"><b>${esc(short(e.name))}</b>${injury(e.injury_status)}${e.locked ? ICON.lock : ''}</span>
                        <small>${esc(e.position)} · ${esc(gameLine(s))}</small></span></button>
                        ${dropOk && !e.locked ? `<button class="mt-qbtn danger" data-act="drop" data-row="${i}">Drop</button>` : ''}${scoreHtml(pts, s.proj)}`
                    : `<span class="mt-lu-empty">${target ? 'Move here' : 'Empty'}</span>${scoreHtml(null, null)}`}
            </div>`;
        });
        return html;
    }
    async function lineupTap(i) {
        const LU = state.lineup, rows = lineupRows(LU.roster), r = rows[i];
        if (!LU.editable) return;
        if (LU.selected == null) {
            if (!r.e) return;
            if (r.e.locked) { toast(`${r.e.name}'s game has started: he's locked in.`, true); return; }
            LU.selected = i;
        } else if (LU.selected === i) {
            LU.selected = null;
        } else if (!canMove(rows, LU.selected, i)) {
            LU.selected = r.e && !r.e.locked ? i : null;
        } else {
            const from = LU.selected;
            LU.selected = null;
            const box = document.getElementById('mt-lineup');
            box.classList.add('busy');
            try { await movePlayer(LU.team.id, LU.roster, from, i); toast('Lineup saved'); } catch (e) { fail(e); }
        }
        const box = document.getElementById('mt-lineup');
        if (box) { box.classList.remove('busy'); box.innerHTML = lineupHtml(); }
    }
    // ------------------------------------------------------------------ the site's player metrics (league.db + js/fpplus.js)
    // FP+ (points against projection, relative to the position that week), the boom / bust bands, position rank and
    // VORP: the same numbers the player pages show. Needs window.GT (league.db) and window.FPP; null without them.
    const METRICS = {};
    function seasonMetrics() {
        if (!window.GT || !GT.query || !window.FPP || !state.ctx) return Promise.resolve(null);
        const want = state.ctx.league.season;
        // never hold up a player card: the league's season, or before its first game (a draft) the latest season with
        // numbers; none at all gives no metrics, and a slow load gives up after 8 seconds
        const work = () => (async () => {
            const has = await GT.query('SELECT MAX(season) AS s FROM player_values WHERE season <= $s', { $s: want }).catch(() => []);
            const season = has.length ? has[0].s : null;
            if (!season) return null;
            // (no GT.load(): on a league with no games of its own it shows the empty-history page and never resolves)
            const rows = await GT.query(`SELECT w.week, w.player_id AS id, w.points AS pts, w.projected AS proj, v.pos, v.actual_pos_rank AS rank,
                    v.actual_vorp AS vorp, v.proj_pos_rank AS prank, v.actual_points AS total, v.games
                FROM player_week_points w JOIN player_values v ON v.season = w.season AND v.player_id = w.player_id
                WHERE w.season = $s AND w.points IS NOT NULL ORDER BY w.week`, { $s: season });
            const byPos = {}, byId = {};
            rows.forEach(r => { r.season = season; (byPos[r.pos] = byPos[r.pos] || []).push(r); (byId[r.id] = byId[r.id] || []).push(r); });
            const C = Object.fromEntries(Object.entries(byPos).map(([pos, list]) => [pos, FPP.classify(list)]));
            const cache = {};
            const get = id => {
                if (cache[id] !== undefined) return cache[id];
                const list = byId[id];
                if (!list) return (cache[id] = null);
                const c = C[list[0].pos], pts = list.map(r => r.pts);
                const avg = pts.reduce((a, v) => a + v, 0) / pts.length;
                const sd = pts.length > 1 ? Math.sqrt(pts.reduce((a, v) => a + (v - avg) ** 2, 0) / (pts.length - 1)) : 0;
                const last3 = list.slice(-3), mix = FPP.mix(list, c);
                return (cache[id] = { pos: list[0].pos, rank: list[0].rank, prank: list[0].prank, vorp: list[0].vorp, total: list[0].total,
                    fpp: FPP.period(list, c), boom: mix.side(1), bust: mix.side(-1), mix, avg, sd, posMean: c.mean, posSd: c.sd,
                    last3: last3.reduce((a, r) => a + r.pts, 0) / last3.length,
                    weeks: list.map(r => ({ week: r.week, pts: r.pts, proj: r.proj, ...(c.get(r) || {}) })) });
            };
            // the season's best at a position (or FLEX / every position), by points: the ranked pool for the player lists
            const ranked = pos => Object.values(byId).map(l => l[0]).filter(r => !pos || (pos === 'FLEX' ? ['RB', 'WR', 'TE'].includes(r.pos) : r.pos === pos))
                .sort((a, b) => (b.total || 0) - (a.total || 0)).map(r => r.id);
            return { get, ranked, season };
        })().catch(() => null);
        const key = `${want}|${window.LEAGUE_DB_URL || ''}`;            // a page can switch to its league's own file
        const w = METRICS[key] || (METRICS[key] = work().then(r => { if (!r) delete METRICS[key]; return r; }));     // the load itself is kept; only this wait gives up
        return Promise.race([w, new Promise(r => setTimeout(() => r(null), 8000))]);
    }
    const BAND_COL = { disaster: '#7f1d1d', hugebust: '#b91c1c', bigbust: '#e35d4f', bust: '#f3a79e', normal: '#9aa3ad',
                       boom: '#9fdcb2', bigboom: '#4caf73', hugeboom: '#1f8a4c', smash: '#14532d' };
    const bandOf = k => window.FPP ? FPP.BANDS.find(b => b.key === k) : null;
    const pct0 = v => v == null ? '-' : `${Math.round(v * 100)}%`;
    // charts in a sheet: playerCard queues echarts options against element ids; sheet() mounts them once it is on screen
    const CHARTS = [];
    const cssVar = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim() || '#888';
    function mountCharts(host) {
        if (!window.echarts) { CHARTS.length = 0; return; }
        CHARTS.splice(0).forEach(([id, opt]) => { const el = host.querySelector('#' + id); if (!el) return;
            const ch = echarts.init(el); ch.setOption({ animation: false, textStyle: { fontFamily: 'Inter, sans-serif' }, ...opt(cssVar) }); });
        if (window.PF) host.querySelectorAll('[data-pf]').forEach(el => PF[el.dataset.pf](el, el.dataset.id, { name: el.dataset.name, pos: el.dataset.pos, career: true }).catch(() => el.remove()));
    }
    let chartSeq = 0;

    // ------------------------------------------------------------------ player card: the player pages' numbers in a sheet
    // p: {player_id, name, position, nfl_team, injury_status}; s: his league stats (this week, average, season, projection).
    // The NFL numbers come from the site's player database (window.PS, the same files the player pages read); without it
    // the card still shows the league numbers.
    const DAY = 864e5;
    // a stat line ("17/28, 296 yd, 4 TD, 1 INT") one stat to a line, under its own heading
    const statParts = line => String(line || '').replace(/\s*\([\d.]+ pts\)\s*$/, '').split(/,\s*/).filter(Boolean);
    const statLines = (title, line) => { const parts = statParts(line);
        return parts.length ? `<div class="mt-statlines"><span>${esc(title)}</span>${parts.map(x => `<b>${esc(x)}</b>`).join('')}</div>` : ''; };
    // a player's week-by-week charts (points vs projection; FP+ in SD bands): echarts options as functions of the theme vars
    function weekCharts(m) {
        const W = m.weeks;
        const pts = v => ({ grid: { left: 34, right: 8, top: 10, bottom: 24 },
                tooltip: { trigger: 'axis', formatter: ps => { const w = W[ps[0].dataIndex], b = bandOf(w.cls); return `Week ${w.week}: ${one(w.pts)} pts${w.proj ? ` on ${one(w.proj)} proj` : ''}${w.fpp != null ? `<br>FP+ ${Math.round(w.fpp)}${b ? ` · ${b.label}` : ''}` : ''}`; } },
                xAxis: { type: 'category', data: W.map(w => `W${w.week}`), axisLabel: { color: v('--muted'), fontSize: 10 }, axisTick: { show: false }, axisLine: { lineStyle: { color: v('--line') } } },
                yAxis: { type: 'value', axisLabel: { color: v('--muted'), fontSize: 10 }, splitLine: { lineStyle: { color: v('--line') } } },
                series: [{ type: 'bar', barMaxWidth: 22, data: W.map(w => ({ value: w.pts, itemStyle: { color: w.cls ? BAND_COL[w.cls] : v('--muted') } })) },
                         { type: 'line', data: W.map(w => w.proj || null), symbol: 'circle', symbolSize: 5, lineStyle: { color: v('--ink'), width: 1.5, type: 'dashed' }, itemStyle: { color: v('--ink') } }] });
        const zW = W.filter(w => w.z != null), shadeA = (a, b, col, op) => [{ yAxis: a, itemStyle: { color: col, opacity: op } }, { yAxis: b }];
        const z = !zW.length ? null : v => ({ grid: { left: 34, right: 8, top: 10, bottom: 24 },
                tooltip: { trigger: 'axis', formatter: ps => { const w = zW[ps[0].dataIndex], b = bandOf(w.cls); return `Week ${w.week}: FP+ ${Math.round(w.fpp)} · ${w.z >= 0 ? '+' : ''}${w.z.toFixed(1)} SD${b ? ` · ${b.label}` : ''}`; } },
                xAxis: { type: 'category', data: zW.map(w => `W${w.week}`), axisLabel: { color: v('--muted'), fontSize: 10 }, axisTick: { show: false }, axisLine: { lineStyle: { color: v('--line') } } },
                yAxis: { type: 'value', min: -3.5, max: 3.5, interval: 1, axisLabel: { color: v('--muted'), fontSize: 10, formatter: x => x === 0 ? 'avg' : `${x > 0 ? '+' : ''}${x}` }, splitLine: { show: false } },
                series: [{ type: 'bar', barMaxWidth: 22, data: zW.map(w => ({ value: Math.max(-3.5, Math.min(3.5, w.z)), itemStyle: { color: BAND_COL[w.cls] } })),
                    markArea: { silent: true, data: [[-3.5, -3, .3], [-3, -2, .2], [-2, -1.25, .12], [-1.25, -0.5, .06]].flatMap(([a, b, op]) => [shadeA(a, b, '#c0392b', op), shadeA(-b, -a, '#1f8a4c', op)]) },
                    markLine: { silent: true, symbol: 'none', lineStyle: { color: v('--muted'), type: 'dashed' }, label: { show: false }, data: [{ yAxis: 0 }] } }] });
        return { pts, z };
    }
    // this week's score stat by stat: what he recorded and what each was worth under the league's rules (live mid-game)
    async function breakdownHtml(p, s) {
        if (!p.player_id || !s.game_state || s.game_state === 'pre' || !state.ctx) return '';
        const b = await api(L(`/players/${p.player_id}/week-points`)).catch(() => null);
        if (!b) return s.line ? statLines('This week', s.line) : '';
        const qty = (l) => l.label.endsWith('Yards') || Number.isInteger(l.qty) ? String(Math.round(l.qty)) : one(l.qty);
        const rows = b.lines.length ? b.lines.map(l => `<tr><td>${esc(l.label)}</td><td class="n">${esc(qty(l))}</td><td class="n ${l.points < 0 ? 'loss' : ''}"><b>${l.points > 0 ? '+' : ''}${one(l.points)}</b></td></tr>`).join('')
            : `<tr><td colspan="3" class="mt-bd-none">No scoring plays yet</td></tr>`;
        return `<h4 class="mt-pcard-h">Score breakdown <span>${s.game_state === 'post' ? 'final' : esc(s.game_detail || 'live')}</span></h4>
            <div class="mt-glog-wrap"><table class="mt-glog mt-bd"><thead><tr><th>Stat</th><th class="n">Qty</th><th class="n">Pts</th></tr></thead><tbody>${rows}</tbody>
            <tfoot><tr><td>Total</td><td></td><td class="n"><b>${one(b.points)}</b></td></tr></tfoot></table></div>`;
    }
    async function playerCard(p, s, wide = false) {
        s = s || {};
        const PSm = window.PS;
        const [pf, games] = PSm && p.player_id > 0 ? await Promise.all([PSm.player(p.player_id).catch(() => null), PSm.games().catch(() => null)]) : [null, null];
        const bio = (pf && pf.bio) || {};
        const age = bio.birth_date ? Math.floor((Date.now() - new Date(bio.birth_date)) / (365.25 * DAY)) : null;
        const ht = bio.height ? `${Math.floor(bio.height / 12)}'${bio.height % 12}"` : '';
        const facts = [p.position, p.nfl_team || 'FA', age ? `Age ${age}` : '', ht, bio.weight ? `${bio.weight} lb` : ''].filter(Boolean).join(' · ');
        const draft = bio.draft_year ? `Drafted ${bio.draft_year}${bio.draft_round ? `, round ${bio.draft_round}, pick ${bio.draft_pick}` : ''}` : bio.rookie_season ? `Undrafted, ${bio.rookie_season}` : '';
        const pts = actual(s);
        const tile = (l, v, sub = '', cls = '') => `<div class="mt-pt ${cls}"><span>${esc(l)}</span><b>${v}</b>${sub ? `<small>${sub}</small>` : ''}</div>`;
        let html = `<div class="mt-pcard-top mt-tp"${shade(p.nfl_team)}>${wm(p.nfl_team)}${headshot(p.player_id, p.nfl_team, 'mt-head mt-head-lg')}
            <div class="mt-pcard-id"><b>${esc(p.name)}${injury(p.injury_status)}</b><small>${esc(facts)}</small>${draft || bio.college ? `<small>${esc([draft, bio.college].filter(Boolean).join(' · '))}</small>` : ''}</div></div>
            ${s.draft ? '' : `<h4 class="mt-pcard-h">This week</h4>
            <div class="mt-pts">${tile('Score', pts == null ? '--' : one(pts), '', vsProj(pts, s.proj))}${tile('Projected', s.proj == null ? '-' : one(s.proj))}
                ${tile('Average', s.avg == null ? '-' : one(s.avg), s.games ? `${s.games} games` : '')}${tile('Season', s.season_pts == null ? '-' : one(s.season_pts), 'fantasy pts')}</div>
            ${await breakdownHtml(p, s)}
            ${s.line ? '' : s.last_line ? statLines(`Week ${s.last_week} · ${one(s.last_pts)} pts`, s.last_line) : ''}`}`;
        // the site's metrics: FP+, boom / bust, position rank, VORP, and the week-by-week charts
        const M = await seasonMetrics().catch(() => null);
        const m = M && p.player_id ? M.get(p.player_id) : null;
        if (m) {
            const fppCls = m.fpp == null ? '' : m.fpp >= 100 ? 'win' : 'loss';
            html += `<h4 class="mt-pcard-h">${M.season} profile <span>FP+ 100 = hit his projection as well as the average ${esc(m.pos)}</span></h4>
                <div class="mt-pts">${tile('FP+', m.fpp == null ? '-' : Math.round(m.fpp), `${esc(m.pos)} average 100`, fppCls)}${tile('Boom', pct0(m.boom), 'of projected weeks', 'win')}${tile('Bust', pct0(m.bust), 'of projected weeks', 'loss')}
                    ${tile('Pos rank', m.rank ? `${esc(m.pos)}${m.rank}` : '-', m.prank ? `projected ${esc(m.pos)}${m.prank}` : '')}${tile('VORP', m.vorp == null ? '-' : one(m.vorp), 'over replacement')}
                    ${tile('Last 3', one(m.last3), `season ${one(m.avg)} avg`)}${tile('Floor', one(Math.max(0, m.avg - m.sd)), 'avg - 1 SD')}${tile('Ceiling', one(m.avg + m.sd), 'avg + 1 SD')}</div>`;
            const idA = `mtc${++chartSeq}`, idB = `mtc${++chartSeq}`;
            html += `<h4 class="mt-pcard-h">Points by week <span>bars coloured by FP+ band; line = projection</span></h4><div class="mt-chart" id="${idA}"></div>
                <h4 class="mt-pcard-h">FP+ by week <span>standard deviations from the ${esc(m.pos)} average; shaded boom / bust bands</span></h4><div class="mt-chart" id="${idB}"></div>`;
            const wc = weekCharts(m);
            CHARTS.push([idA, wc.pts]);
            if (wc.z) CHARTS.push([idB, wc.z]);
        }
        if (pf && games) {
            const rows = pf.games.map(r => ({ r, g: games[r.g] })).filter(x => x.g && x.g.type !== 'PRE');
            const years = [...new Set(rows.map(x => x.g.season))].sort((a, b) => b - a);
            const yr = years[0];
            const cur = rows.filter(x => x.g.season === yr).sort((a, b) => (a.g.type === 'POST') - (b.g.type === 'POST') || a.g.week - b.g.week);
            const cols = PSm.cols(pf.pos);
            const show = wide ? cols : cols.slice(0, 3);
            const val = (r, k) => typeof k === 'function' ? k(r) : PSm.n(r, k);
            const sum = (list, k) => list.reduce((a, x) => a + (Number(val(x.r, k)) || 0), 0);
            const fp = list => list.reduce((a, x) => a + (x.r.fpts || 0), 0);
            const num = v => Number.isInteger(v) ? String(v) : one(v);
            if (cur.length) {
                const tot = fp(cur), best = cur.reduce((m, x) => (x.r.fpts || 0) > (m.r.fpts || 0) ? x : m, cur[0]);
                html += `<h4 class="mt-pcard-h">${yr} season</h4>
                    <div class="mt-pts">${tile('Games', cur.length)}${tile('Fantasy pts', one(tot))}${tile('Per game', one(tot / cur.length))}${tile('Best', one(best.r.fpts || 0), `${esc(PSm.typeLabel(best.g))} vs ${esc(PSm.side(best.r, best.g).opp)}`)}
                    ${cols.slice(0, wide ? 8 : 4).map(([h, k]) => tile(h, num(sum(cur, k)))).join('')}</div>
                    <h4 class="mt-pcard-h">Game log</h4>
                    <div class="mt-glog-wrap"><table class="mt-glog"><thead><tr><th>Wk</th><th>Opp</th><th>Result</th>${show.map(([h]) => `<th class="n">${esc(h)}</th>`).join('')}<th class="n">FP</th></tr></thead><tbody>
                    ${cur.slice().reverse().map(({ r, g }) => { const sd = PSm.side(r, g), res = sd.us == null ? '' : sd.us > sd.them ? 'W' : sd.us < sd.them ? 'L' : 'T';
                        return `<tr><td>${esc(PSm.typeLabel(g))}</td><td>${sd.home ? '' : '@'}${nflLogo(sd.opp, 'mt-glogo')}</td><td class="${res === 'W' ? 'win' : res === 'L' ? 'loss' : ''}">${res} ${sd.us ?? ''}-${sd.them ?? ''}</td>
                            ${show.map(([, k]) => `<td class="n">${num(val(r, k))}</td>`).join('')}<td class="n"><b>${one(r.fpts || 0)}</b></td></tr>`; }).join('')}</tbody></table></div>`;
            }
            const past = years.slice(1, 6);
            if (past.length) html += `<h4 class="mt-pcard-h">Earlier seasons</h4>
                <div class="mt-glog-wrap"><table class="mt-glog"><thead><tr><th>Season</th><th class="n">G</th>${show.slice(0, wide ? 5 : 2).map(([h]) => `<th class="n">${esc(h)}</th>`).join('')}<th class="n">FP</th><th class="n">FP/G</th></tr></thead><tbody>
                ${past.map(y => { const list = rows.filter(x => x.g.season === y && x.g.type === 'REG'), t = fp(list);
                    return `<tr><td>${y}</td><td class="n">${list.length}</td>${show.slice(0, wide ? 5 : 2).map(([, k]) => `<td class="n">${num(sum(list, k))}</td>`).join('')}<td class="n"><b>${one(t)}</b></td><td class="n">${list.length ? one(t / list.length) : '-'}</td></tr>`; }).join('')}
                </tbody></table></div>`;
        }
        const hist = p.player_id && state.ctx ? await api(L(`/players/${p.player_id}/seasons`)).then(r => r.seasons || []).catch(() => []) : [];
        if (hist.length) html += `<h4 class="mt-pcard-h">League scoring by season <span>regular season, this league's rules</span></h4>
            <div class="mt-glog-wrap"><table class="mt-glog"><thead><tr><th>Season</th><th class="n">G</th><th class="n">Pts</th><th class="n">Avg</th></tr></thead><tbody>
            ${hist.map(x => `<tr><td>${x.season}</td><td class="n">${x.games}</td><td class="n">${one(x.points)}</td><td class="n"><b>${one(x.avg)}</b></td></tr>`).join('')}</tbody></table></div>`;
        const full = cfg.playerPage ? cfg.playerPage(p.player_id) : '';
        // the player page's Vs the Field section (js/player-field.js), drawn once the sheet is open (phone; the desktop has its own modal)
        if (window.PF && p.player_id > 0) html += ['vsField'].map(k => `<section class="an-section mt-pf" data-pf="${k}" data-id="${p.player_id}" data-name="${esc(p.name)}" data-pos="${esc((pf && pf.pos) || p.position || '')}"></section>`).join('');
        if (full && pf) html += `<a class="mt-pcard-more" href="${esc(full)}">Full player page</a>`;
        return html;
    }
    // a player from the Players list: his card, with the same quick action as his row
    async function infoSheet(pid) {
        const pl = state.plist && state.plist.players[pid];
        if (!pl) return;
        sheet(pl.name, await playerCard(pl, state.plist.stats[pid]), [{ label: 'Close' }], null, cfg.wideSheets);
    }
    async function playerSheet(i) {
        const LU = state.lineup, rows = lineupRows(LU.roster), e = rows[i].e, s = LU.stats[e.player_id] || {};
        const mine = isMine(LU.team), pts = actual(s);
        const info = await playerCard(e, s);
        const buttons = [{ label: 'Close' }];
        if (mine && inSeason() && !e.locked) buttons.push({ label: 'Drop', kind: 'danger', run: async () => { confirmDrop(LU.team.id, e, refresh); } });
        if (!mine && state.ctx.myTeam) buttons.push({ label: 'Propose trade', kind: 'primary', run: async () => { go('players', 'trade', { with: LU.team.id, get: e.player_id }); } });
        sheet(e.name, info, buttons, null, cfg.wideSheets);
    }

    async function rosterPanel(panel, team, mine, q, waivers) {
        const back = mine ? {} : { team: team.id };
        switch (panel) {
            case 'chat': return panelHead('League Chat', 'roster', back) + chatHtml();
            case 'messages': {
                const withId = Number(q.get('with') || 0);
                if (!withId) {
                    const t = await api(L('/messages'));
                    return panelHead('Messages', 'roster', back) + (t.threads.length ? threadList(t, id => href('roster', 'messages', { with: id })) : empty('Nobody else is in the league yet'));
                }
                const t = await api(L('/messages'));
                const who = t.threads.find(x => x.user_id === withId);
                state.pmWith = who || null;
                return panelHead(who ? (who.team ? who.team.name : who.name) : 'Messages', 'roster', {}, 'messages') + chatHtml(withId, 'Message ' + (who ? who.name : ''));
            }
            case 'team': {
                if (!mine) return panelHead('Edit Team', 'roster', back) + '<p class="mt-p">You can only edit your own team.</p>';
                const t = state.ctx.byId[team.id] || team;
                return panelHead('Edit Team', 'roster') + `<form class="mt-teamedit" onsubmit="return false">
                    <div class="mt-te-logo">${teamLogo(t, 'mt-te-img')}<div class="mt-te-btns">
                        <button type="button" class="mt-btn primary" data-act="team-logo" data-team="${t.id}">Upload logo</button>
                        ${t.logo ? `<button type="button" class="mt-btn" data-act="team-logo-reset" data-team="${t.id}">Remove</button>` : ''}</div></div>
                    <label class="mt-field"><span>Team name</span><input data-tf="name" maxlength="40" value="${esc(t.name || '')}"></label>
                    <label class="mt-field"><span>Abbreviation</span><input data-tf="abbrev" maxlength="5" value="${esc(t.abbrev || '')}" autocapitalize="characters"></label>
                    <label class="mt-field"><span>Your name</span><input data-tf="owner_name" maxlength="40" value="${esc(t.owner_name || '')}"></label>
                    <button type="button" class="mt-btn primary wide" data-act="team-save" data-team="${t.id}">Save</button></form>`;
            }
            case 'achievements': {
                const a = await api(L(`/achievements?team_id=${team.id}`));
                const s = a.teams[0];
                const counts = s ? a.catalog.filter(k => s.by_key[k.key]).map(k => `<div class="mt-badge"><b>${s.by_key[k.key]}</b><span>${esc(k.title)}</span></div>`).join('') : '';
                return panelHead('Achievements', 'roster', back) + (a.earned.length
                    ? `<div class="mt-badges">${counts}</div>` + section('Earned', `<div class="mt-list">${a.earned.map(achRow).join('')}</div>`)
                    : empty('Nothing yet', 'Top scores, streaks, blowouts and more show up here as the weeks go final.'));
            }
            case 'news': {
                const n = await api(L(`/news?team_id=${team.id}`)).catch(e => ({ items: [], error: e.message }));
                return panelHead('Player News', 'roster', back) + (n.items.length ? `<div class="mt-list">${n.items.map(newsRow).join('')}</div>`
                    : empty('No recent news', n.error || 'Nothing in ESPN\'s latest NFL news mentions this roster.'));
            }
            case 'trades': return panelHead('Trade Offers', 'roster') + await tradesHtml(team);
            case 'claims':
            case 'waivers': {
                const myId = state.ctx.myTeam && state.ctx.myTeam.id;
                // one place for waivers: your pending claims, then the waiver order, then who is on waivers now
                return panelHead('Waivers', 'roster', back) + (mine ? await claimsHtml(team) : '') + section('Waiver order', `<div class="mt-list">${waivers.order.map(o => `<div class="mt-row${o.team_id === myId ? ' me' : ''}">
                        <span class="mt-rank">${o.priority ?? '–'}</span>${teamLogo(state.ctx.byId[o.team_id])}<span class="mt-row-main"><b>${esc(o.name)}</b><small>${esc(o.owner_name || '')}</small></span></div>`).join('')}</div>`,
                    `<small class="mt-muted">${esc(waiverRule())}</small>`)
                    + section('On waivers now', (waivers.players || []).length ? `<div class="mt-list">${waivers.players.map(p => `<div class="mt-row">${headshot(p.player_id, p.nfl_team)}<span class="mt-row-main"><b>${esc(p.name)}</b>
                        <small>${esc(p.position || '')} · ${esc(p.nfl_team || 'FA')} · clears ${esc(when(p.available_at))}</small></span>
                        ${myId && inSeason() ? `<button class="mt-qbtn primary" data-act="claim" data-pid="${p.player_id}" data-name="${esc(p.name)}">Claim</button>` : ''}</div>`).join('')}</div>` : empty('Nobody on waivers'));
            }
            default: return empty('Not found');
        }
    }
    const achRow = e => `<div class="mt-row">${teamLogo(e)}<span class="mt-row-main"><b>${esc(e.title)}</b><small>Week ${e.week} · ${esc(e.name)}${e.detail ? ' · ' + esc(e.detail) : ''}</small></span></div>`;
    const newsRow = a => `<a class="mt-news" ${a.link ? `href="${esc(a.link)}" target="_blank" rel="noopener"` : ''}>
        ${a.image ? `<img src="${esc(a.image)}" alt="" loading="lazy" onerror="this.remove()">` : ''}
        <span><b>${esc(a.headline)}</b>${a.description ? `<small>${esc(a.description)}</small>` : ''}
        <em>${esc(when(a.published))}${a.players && a.players.length ? ' · ' + a.players.map(p => esc(p.name) + (p.team_name ? ` (${esc(p.team_name)})` : '')).join(', ') : ''}</em></span></a>`;

    async function claimsHtml(team) {
        const [pending, won, failed] = await Promise.all(['pending', 'won', 'failed'].map(s => api(L(`/teams/${team.id}/waiver-claims?status=${s}`)).catch(() => [])));
        state.claims = { team, pending };
        const list = pending.length ? `<div class="mt-list">${pending.map((c, i) => `<div class="mt-row">
                <span class="mt-rank">${i + 1}</span><span class="mt-row-main"><b>Add ${esc(c.add_name)}</b><small>${c.drop_name ? `Drop ${esc(c.drop_name)}` : 'No drop'}</small></span>
                <span class="mt-row-btns"><button class="mt-qbtn" data-act="claim-up" data-i="${i}" ${i ? '' : 'disabled'}>Up</button>
                <button class="mt-qbtn" data-act="claim-down" data-i="${i}" ${i < pending.length - 1 ? '' : 'disabled'}>Down</button>
                <button class="mt-qbtn danger" data-act="claim-cancel" data-id="${c.id}">Cancel</button></span></div>`).join('')}</div>`
            : empty('No pending claims', 'Claim a player on waivers from the Players tab; claims run in waiver order.');
        const done = [...won.map(c => ({ ...c, ok: true })), ...failed].sort((a, b) => String(b.processed_at).localeCompare(String(a.processed_at))).slice(0, 15);
        return section('Pending', list, `<small class="mt-muted">${esc(waiverRule())}</small>`)
            + (done.length ? section('Results', `<div class="mt-list">${done.map(c => `<div class="mt-row"><span class="mt-row-main"><b>${c.ok ? 'Won' : 'Failed'}: ${esc(c.add_name)}</b>
                <small>${esc(when(c.processed_at))}${c.reason ? ' · ' + esc(c.reason) : ''}</small></span></div>`).join('')}</div>`) : '');
    }

    // ------------------------------------------------------------------ trades
    function tradeCard(t, myId) {
        const cols = t.parties.map(pt => `<div class="mt-tr-side"><div class="mt-tr-team"><b>${esc(teamName(pt.team_id))}</b><span class="mt-tr-resp ${esc(pt.response)}">${esc(pt.response)}</span></div>
            <small>Gets</small>${t.items.filter(i => i.to_team_id === pt.team_id).map(i => `<div class="mt-tr-item">${esc(i.name)} <em>${esc(i.position || '')} ${esc(i.nfl_team || '')}</em></div>`).join('') || '<div class="mt-tr-item">Nothing</div>'}
            ${t.drops.filter(d => d.team_id === pt.team_id).map(d => `<div class="mt-tr-item drop">Drops ${esc(d.name)}</div>`).join('')}</div>`).join('');
        const acts = tradeVerbs(t, myId).map(([verb, label, kind]) => `<button class="mt-qbtn ${kind}" data-act="trade" data-verb="${verb}" data-id="${t.id}">${label}</button>`);
        return `<div class="mt-trade"><div class="mt-trade-h"><span class="mt-pill">${esc(tradeStatus(t))}</span><small>${esc(when(t.proposed_at))}</small></div>
            <div class="mt-tr-sides">${cols}</div>${t.note ? `<p class="mt-p mt-quote">"${esc(t.note)}"</p>` : ''}${t.reason ? `<p class="mt-p mt-muted">${esc(t.reason)}</p>` : ''}
            ${acts.length ? `<div class="mt-trade-acts">${acts.join('')}</div>` : ''}</div>`;
    }
    async function tradesHtml(team) {
        const g = await tradeGroups(team);
        return `<div class="mt-actions"><a class="mt-btn primary" href="${href('players', 'trade')}">Propose a trade</a></div>`
            + section('Waiting on you', g.waiting.length ? g.waiting.map(t => tradeCard(t, team.id)).join('') : empty('No offers waiting'))
            + (g.sent.length ? section('Sent', g.sent.map(t => tradeCard(t, team.id)).join('')) : '')
            + section('League trades in review', g.review.length ? g.review.map(t => tradeCard(t, team.id)).join('') : empty('Nothing in review'))
            + (g.past.length ? section('History', g.past.map(t => tradeCard(t, team.id)).join('')) : '');
    }
    const TRADE_MAX_TEAMS = 6;      // the server's limit for one trade
    // the trade builder, 2 to 6 teams in one layout: a strip of the teams in the deal (tap one to see its roster),
    // that roster as player rows (tap a player to send him; with 3+ teams a sheet asks where), then what every team
    // gets and gives. The moves live in state.tb, so switching rosters or adding a team keeps them.
    async function tradeBuilder(q) {
        const c = state.ctx, mine = c.myTeam;
        if (!mine) return empty('You don\'t have a team', 'Only managers can propose trades.');
        const others = [...new Set(String(q.get('with') || '').split(',').map(Number).filter(x => x && x !== mine.id && c.byId[x]))].slice(0, TRADE_MAX_TEAMS - 1);
        const parties = [mine.id, ...others];
        const prev = state.tb && state.tb.me === mine.id ? state.tb : null;
        const tb = state.tb = { me: mine.id, parties, moves: new Map(), view: prev && parties.includes(prev.view) ? prev.view : (others[others.length - 1] || mine.id), rosters: {}, players: {} };
        if (prev) for (const [pid, m] of prev.moves) if (parties.includes(m.from) && parties.includes(m.to)) tb.moves.set(pid, m);
        const rosters = await Promise.all(parties.map(id => api(L(`/teams/${id}/roster`)).catch(() => ({ entries: [] }))));
        parties.forEach((id, i) => {
            tb.rosters[id] = rosters[i].entries.slice().sort((x, y) => SLOT_ORDER.indexOf(x.slot) - SLOT_ORDER.indexOf(y.slot));
            tb.rosters[id].forEach(e => { tb.players[e.player_id] = { ...e, team_id: id }; });
        });
        // "Propose trade" from a player: he comes to me, once
        const get = Number(q.get('get')) || 0;
        if (get && tb.players[get] && tb.players[get].team_id !== mine.id && !(prev && prev.got === get)) {
            tb.moves.set(get, { from: tb.players[get].team_id, to: mine.id }); tb.view = tb.players[get].team_id;
        }
        tb.got = get || (prev && prev.got) || 0;
        tb.note = prev ? prev.note || '' : '';
        const title = others.length > 1 ? `${parties.length}-Team Trade` : 'Propose a Trade';
        return panelHead(title, 'roster', {}, 'trades') + `<div id="mt-tb">${tbBody()}</div>`;
    }
    const tbAbbr = id => { const t = state.ctx.byId[id]; return t ? (t.abbrev || t.name) : ''; };
    function tbBody() {
        const tb = state.tb, c = state.ctx, me = tb.me, view = tb.view;
        const sends = id => [...tb.moves.values()].filter(m => m.from === id).length;
        const canAdd = tb.parties.length < TRADE_MAX_TEAMS && c.teams.some(t => !tb.parties.includes(t.id));
        const strip = `<div class="mt-tb-strip">${tb.parties.map(id => `<div class="mt-tb-tile${id === view ? ' on' : ''}">
                <button class="mt-tb-tbtn" data-act="tb-view" data-team="${id}">${teamLogo(c.byId[id])}<b>${esc(id === me ? 'You' : tbAbbr(id))}</b><small>${sends(id) ? `Sends ${sends(id)}` : 'Sends 0'}</small></button>
                ${id === me ? '' : `<button class="mt-tb-x" data-act="tb-remove" data-team="${id}" aria-label="Take ${esc(teamName(id))} out">${ICON.close || '×'}</button>`}</div>`).join('')}
            ${canAdd ? `<button class="mt-tb-tile add" data-act="tb-add"><span class="mt-tb-plus">+</span><b>Add team</b><small>${tb.parties.length}/${TRADE_MAX_TEAMS}</small></button>` : ''}</div>`;
        if (tb.parties.length < 2) return strip + empty('Pick a team to trade with', '');
        const roster = tb.rosters[view] || [];
        const rows = roster.length ? `<div class="mt-list">${roster.map(e => { const m = tb.moves.get(e.player_id);
                return `<button class="mt-tp mt-tb-row${m ? ' moved' : ''}" data-act="tb-pick" data-pid="${e.player_id}"${shade(e.nfl_team)}>${wm(e.nfl_team)}${headshot(e.player_id, e.nfl_team)}
                <span class="mt-lu-name"><span class="mt-lu-l1"><b>${esc(short(e.name))}</b>${injury(e.injury_status)}</span><small>${esc(e.position)} · ${esc(e.nfl_team || 'FA')} · ${esc(e.slot)}</small></span>
                <span class="mt-tb-dest">${m ? `To ${esc(m.to === me ? 'You' : tbAbbr(m.to))}` : 'Send'}</span></button>`; }).join('')}</div>`
            : empty('No players', '');
        const who = id => id === me ? 'You' : teamName(id);
        const summary = `<div class="mt-list mt-tb-sum">${tb.parties.map(id => {
                const gets = [...tb.moves].filter(([, m]) => m.to === id).map(([pid]) => tb.players[pid]);
                const gives = [...tb.moves].filter(([, m]) => m.from === id).map(([pid]) => tb.players[pid]);
                const names = (list, sign) => list.length ? list.map(p => `<span class="mt-tb-pl ${sign}">${esc(short(p.name))} <em>${esc(p.position)}</em></span>`).join('') : '<span class="mt-tb-pl none">Nothing</span>';
                return `<div class="mt-tb-party${gets.length || gives.length ? '' : ' idle'}"><div class="mt-tb-ph">${teamLogo(c.byId[id])}<b>${esc(who(id))}</b>${gets.length || gives.length ? '' : '<small>Not in the deal yet</small>'}</div>
                    <div class="mt-tb-ln"><span class="mt-tb-k">Gets</span>${names(gets, 'in')}</div><div class="mt-tb-ln"><span class="mt-tb-k">Gives</span>${names(gives, 'out')}</div></div>`; }).join('')}</div>`;
        const ready = tb.moves.size && tb.parties.every(id => [...tb.moves.values()].some(m => m.from === id || m.to === id));
        return strip + section(view === me ? 'Your roster' : `${teamName(view)} roster`, rows) + section('The deal', summary)
            + `<div class="mt-tb-foot"><label class="mt-field"><span>Note (optional)</span><input id="mt-tnote" maxlength="300" placeholder="Make your pitch" value="${esc(tb.note || '')}"></label>
            <button class="mt-btn primary mt-tb-send" data-act="trade-send"${ready ? '' : ' disabled'}>${tb.parties.length > 2 ? `Send ${tb.parties.length}-team offer` : 'Send offer'}</button></div>`;
    }
    function tbRedraw() {
        const box = state.root && state.root.querySelector('#mt-tb'); if (!box) return;
        const n = box.querySelector('#mt-tnote'); if (n) state.tb.note = n.value;
        box.innerHTML = tbBody();
    }
    function tbPick(pid) {
        const tb = state.tb, p = tb.players[pid]; if (!p) return;
        const cur = tb.moves.get(pid), dests = tb.parties.filter(id => id !== p.team_id);
        if (dests.length === 1) { if (cur) tb.moves.delete(pid); else tb.moves.set(pid, { from: p.team_id, to: dests[0] }); tbRedraw(); return; }
        const opts = dests.map(id => `<button class="mt-tb-opt${cur && cur.to === id ? ' on' : ''}" data-to="${id}">${teamLogo(state.ctx.byId[id])}<b>${esc(id === tb.me ? 'You' : teamName(id))}</b></button>`).join('')
            + (cur ? `<button class="mt-tb-opt keep" data-to="0"><b>Keep him on ${esc(p.team_id === tb.me ? 'your team' : tbAbbr(p.team_id))}</b></button>` : '');
        sheet(`Send ${p.name} to`, `<div class="mt-tb-opts">${opts}</div>`, [{ label: 'Cancel' }], (back, close) => {
            back.querySelectorAll('.mt-tb-opt').forEach(b => b.addEventListener('click', () => {
                const to = Number(b.dataset.to);
                if (to) tb.moves.set(pid, { from: p.team_id, to }); else tb.moves.delete(pid);
                close(); tbRedraw();
            }));
        });
    }
    function tbAdd() {
        const tb = state.tb, c = state.ctx, addable = c.teams.filter(t => !tb.parties.includes(t.id));
        sheet('Add a team to the trade', `<div class="mt-tb-opts">${addable.map(t => `<button class="mt-tb-opt" data-team="${t.id}">${teamLogo(t)}<b>${esc(t.name)}</b><small>${esc(t.owner_name || '')}</small></button>`).join('')}</div>`, [{ label: 'Cancel' }], (back, close) => {
            back.querySelectorAll('.mt-tb-opt').forEach(b => b.addEventListener('click', () => {
                const id = Number(b.dataset.team); tb.view = id; tbRedraw(); close();
                go('players', 'trade', { with: [...tb.parties.slice(1), id].join(',') });
            }));
        });
    }

    // ------------------------------------------------------------------ chat
    const chatHtml = (to = 0, placeholder = 'Message the league') => `<div class="mt-chat"><div class="mt-chat-log" id="mt-chat-log"${to ? ` data-thread="${to}"` : ''}><div class="mt-loading">Loading...</div></div>
        <div class="mt-chat-box" data-composer${to ? ` data-to="${to}"` : ''}>${attachBtn()}<div class="mt-att" data-att hidden></div><textarea data-chat-in id="mt-chat-in" rows="1" maxlength="${to ? 2000 : 1000}" placeholder="${esc(placeholder)}"></textarea><button class="mt-btn primary" data-act="chat-send">Send</button></div></div>`;
    const chatBubble = m => `<div class="mt-msg${m.mine ? ' mine' : ''}">${m.mine ? '' : teamLogo(m.team || { name: m.author })}
        <div class="mt-msg-b"><small>${esc(m.team ? m.team.name : m.author)} · ${esc(when(m.at))}</small>${mediaHtml(m.media)}${m.body ? `<p>${esc(m.body)}</p>` : ''}
        ${m.mine || isCommish() ? `<button class="mt-link" data-act="chat-del" data-id="${m.id}">Delete</button>` : ''}</div></div>`;
    // a private thread: the other member's team beside their messages
    const pmBubble = who => m => `<div class="mt-msg${m.mine ? ' mine' : ''}">${m.mine ? '' : teamLogo((who && who.team) || { name: who ? who.name : '' })}
        <div class="mt-msg-b"><small>${esc(m.mine ? 'You' : who ? (who.team ? who.team.name : who.name) : '')} · ${esc(when(m.at))}</small>${mediaHtml(m.media)}${m.body ? `<p>${esc(m.body)}</p>` : ''}</div></div>`;
    // the list of private threads (everyone else in the league)
    const threadList = (t, link) => `<div class="mt-list mt-threads">${t.threads.map(x => `<a class="mt-row mt-thread${x.unread ? ' unread' : ''}" href="${link(x.user_id)}">
        ${teamLogo(x.team || { name: x.name })}<span class="mt-thread-t"><b>${esc(x.team ? x.team.name : x.name)}</b><small>${esc(x.last ? (x.last.mine ? 'You: ' : '') + x.last.body : x.team ? x.name : 'Commissioner')}</small></span>
        <span class="mt-thread-r">${x.last ? `<small>${esc(when(x.last.at))}</small>` : ''}${x.unread ? `<em>${x.unread}</em>` : ''}</span></a>`).join('')}</div>`;

    // ------------------------------------------------------------------ MATCHUP (starters only: no bench)
    async function matchupView(team, q) {
        const lg = state.ctx.league;
        // the matchup is always this week's: other weeks live on League > Scoreboard
        const week = lg.current_week || 1;
        const data = await api(L(`/matchups?week=${week}`)).catch(() => ({ matchups: [] }));
        const games = data.matchups && data.matchups.length ? data.matchups : week > lg.regular_season_weeks ? await playoffGames(week) : [];
        if (!(data.matchups && data.matchups.length) && games.length) data.final = games.every(g => g.final);
        const focusId = Number(q.get('team')) || team.id;
        const show = q.get('m') === 'all' ? null : (games.find(m => m.home.team_id === focusId || m.away.team_id === focusId) || null);
        const pills = `<div class="mt-chips"><a class="mt-chip${show ? '' : ' on'}" href="${href('matchup', '', { week, m: 'all' })}">League Scores</a>
            ${games.map(m => `<a class="mt-chip${show && show.id === m.id ? ' on' : ''}" href="${href('matchup', '', { week, team: m.home.team_id })}">${esc(m.home.abbrev || '')} v ${esc(m.away.abbrev || '')}</a>`).join('')}</div>`;
        if (!show) return pills + (games.length ? scoreboardHtml(games) : empty('No games this week', week > lg.regular_season_weeks ? 'Playoff games are on the League tab\'s bracket.' : ''));
        const d = await matchupData(show, week, data.final);
        const side = (s, i) => `<div class="mt-mu-team${i ? ' right' : ''}"><span class="mt-mu-score">${s.score == null ? '--' : one(s.score)}</span><small>${d.prob ? `proj ${one(d.prob.proj[i])}` : ''}</small></div>`;
        const pct = Math.round(d.prob.p * 100);
        const head = `<div class="mt-mu-head">${side(show.home, 0)}${side(show.away, 1)}</div>
            <div class="mt-mu-names"><div>${teamLogo(state.ctx.byId[show.home.team_id] || show.home)}<b>${esc(show.home.name)}</b></div><div class="right"><b>${esc(show.away.name)}</b>${teamLogo(state.ctx.byId[show.away.team_id] || show.away)}</div></div>
            <div class="mt-wp"><span>${pct}%</span><i class="mt-wp-bar"><em style="width:${pct}%"></em></i><b>Win chance</b><i class="mt-wp-bar r"><em style="width:${100 - pct}%"></em></i><span>${100 - pct}%</span></div>`;
        if (!d.scored) return pills + head + `<div class="mt-notice">This week hasn't started yet. Lineups show here once it does.</div>`;
        if (!d.hs || !d.as) return pills + head + `<div class="mt-notice">${esc(data.live_error || 'Scores aren\'t available right now.')}</div>`;
        state.mu = { players: {}, stats: {} };
        const cell = (p, stats, right) => {
            if (!p) return `<div class="mt-mu-p${right ? ' right' : ''}"><span class="mt-mu-pn"><small>Empty</small></span><span class="mt-score"><b>--</b><small></small></span></div>`;
            const s = stats[p.player_id] || {}, started = s.game_state ? s.game_state !== 'pre' : true, f = fieldState(p.position, s);
            state.mu.players[p.player_id] = p; state.mu.stats[p.player_id] = s;
            return `<button class="mt-mu-p${right ? ' right' : ''}${f ? ' ' + f : ''}" data-act="mu-player" data-pid="${p.player_id}"><span class="mt-mu-pn"><b>${esc(short(p.name))}</b><small>${nflLogo(p.nfl_team)}${esc(gameLine(s))}</small></span>
                ${scoreHtml(started ? p.points : null, s.proj)}</button>`;
        };
        return pills + head + `<div class="mt-mu-rows">${d.rows.map(([slot, l, r]) => `<div class="mt-mu-row">${cell(l, d.hp, false)}<span class="mt-mu-slot">${esc(slot)}</span>${cell(r, d.ap, true)}</div>`).join('')}</div>`;
    }
    function scoreboardHtml(games) {
        const myId = state.ctx.myTeam && state.ctx.myTeam.id;
        return `<div class="mt-board">${games.map(m => {
            const done = m.home.score != null && m.away.score != null;
            const line = (s, won) => `<div class="mt-sb-line${won ? ' won' : ''}${s.team_id === myId ? ' me' : ''}">${teamLogo(s)}<span><b>${esc(s.name)}</b><small>${esc(s.owner_name || '')}</small></span><em>${s.score == null ? '--' : one(s.score)}</em></div>`;
            // only this week's games open the matchup (the matchup is always the current week)
            const open = Number(m.week) === state.ctx.league.current_week && m.home.team_id;
            return `<${open ? `a class="mt-sb" href="${href('matchup', '', { team: m.home.team_id })}"` : 'div class="mt-sb"'}>${line(m.home, done && m.home.score > m.away.score)}${line(m.away, done && m.away.score > m.home.score)}</${open ? 'a' : 'div'}>`;
        }).join('')}</div>`;
    }

    // ------------------------------------------------------------------ PLAYERS
    async function playersView(team, panel, q) {
        if (panel === 'trade') return tradeBuilder(q);
        const mine = state.ctx.myTeam;
        const pos = q.get('pos') || '', st = q.get('state') || 'available', text = q.get('q') || '', page = Number(q.get('page')) || 0;
        const { list, M } = await findPlayers({ pos, st, text, page });
        const states = [['available', 'Available'], ['free', 'Free Agents'], ['waivers', 'Waivers'], ['rostered', 'Rostered']];
        const filters = `<div class="mt-search"><input id="mt-q" type="search" placeholder="Search players" value="${esc(text)}" enterkeyhint="search"><button class="mt-btn" data-act="search">Search</button></div>
            ${chips([['', 'All', href('players', '', { state: st, q: text })], ...FILTERS.map(x => [x, x, href('players', '', { pos: x, state: st, q: text })])], pos)}
            <div class="mt-seg">${states.map(([k, l]) => `<a class="${k === st ? 'on' : ''}" href="${href('players', '', { pos, state: k, q: text })}">${l}</a>`).join('')}</div>`;
        const stats = await statsFor(list.map(pl => pl.player_id));
        state.plist = { players: Object.fromEntries(list.map(pl => [pl.player_id, pl])), stats };
        // ESPN's layout: the action at the left end, the player, then this week's score over his projection at the right end.
        // Under the name: his game, then the season numbers that matter for a pickup (FP+, boom rate, position rank, average)
        const rows = list.length ? `<div class="mt-list">${list.map(pl => { const s = stats[pl.player_id] || {}, m = M ? M.get(pl.player_id) : null;
                const facts = m ? [`FP+ ${m.fpp == null ? '-' : Math.round(m.fpp)}`, `Boom ${pct0(m.boom)}`, m.rank ? `${m.pos}${m.rank}` : '', `${one(m.avg)} avg`].filter(Boolean).join(' · ')
                    : [s.avg != null ? `${one(s.avg)} avg` : '', playerWhere(pl)].filter(Boolean).join(' · ');
                return `<div class="mt-tp mt-plrow ${fieldState(pl.position, s)}"${shade(pl.nfl_team)}>${wm(pl.nfl_team)}${playerIcon(pl, tradeHref)}<button class="mt-lu-player" data-act="pinfo" data-pid="${pl.player_id}">${headshot(pl.player_id, pl.nfl_team)}
                <span class="mt-lu-name"><span class="mt-lu-l1"><b>${esc(short(pl.name))}</b>${injury(pl.injury_status)}</span><small>${esc(pl.position || '')} · ${esc(gameLine(s) || pl.nfl_team || 'FA')}${pl.state === 'waivers' ? ' · waivers' : ''}</small>
                <small class="mt-facts">${esc(facts)}</small></span></button>${scoreHtml(actual(s), s.proj == null ? '-' : s.proj)}</div>`; }).join('')}</div>`
            : empty('No players match');
        const pager = `<div class="mt-pager">${page ? `<a class="mt-btn" href="${href('players', '', { pos, state: st, q: text, page: page - 1 })}">Previous</a>` : '<span></span>'}
            <span>${list.length ? `${page * 50 + 1}–${page * 50 + list.length}` : ''}</span>${list.length === 50 ? `<a class="mt-btn" href="${href('players', '', { pos, state: st, q: text, page: page + 1 })}">Next</a>` : '<span></span>'}</div>`;
        return filters + (inSeason() || !mine ? '' : `<div class="mt-notice">Adds, claims and trades open when the season starts.</div>`) + rows + pager;
    }

    // ------------------------------------------------------------------ DRAFT ROOM (phone; the desktop mounts js/members-draft.js)
    // Sleeper's phone layout: the clock bar, a ticker of picks, then Players / Queue / Board / Team. Polls every 2 seconds;
    // the server owns the clock and checks every pick.
    const DR_POS = [['', 'All'], ['QB', 'QB'], ['RB', 'RB'], ['WR', 'WR'], ['TE', 'TE'], ['FLEX', 'FLEX'], ['D/ST', 'D/ST'], ['K', 'K'], ['P', 'P'], ['HC', 'HC']];
    const DR_SLOTS = ['QB', 'RB', 'WR', 'TE', 'FLEX', 'D/ST', 'K', 'P', 'HC', 'BE'];
    const DR = { tab: 'players', pos: '', q: '', d: null, pool: [], skew: 0, team: null, sig: '' };
    const drMade = d => d.picks.filter(p => p.player).length;
    const drN = () => DR.d.order.length;
    const drLabel = p => `${p.round}.${String(((p.pick_no - 1) % drN()) + 1).padStart(2, '0')}`;
    const drTeam = tid => DR.d.order.find(o => o.team_id === tid) || state.ctx.byId[tid] || { name: '' };
    const drMine = tid => tid === DR.d.my_team_id;
    const drCanPick = () => { const d = DR.d; return d && d.status === 'live' && d.on_the_clock && (drMine(d.on_the_clock.team_id) || isCommish()); };
    const drF = v => v == null ? '-' : one(v);
    const drPosTag = pos => `<span class="mt-dr-pos pc-${esc(String(pos || '').replace('/', ''))}">${esc(pos || '')}</span>`;
    const drSig = d => [d.status, drMade(d), JSON.stringify(d.my_queue), JSON.stringify(d.order), d.rounds, d.on_the_clock && d.on_the_clock.pick_no, JSON.stringify(d.my_auto_pick)].join('|');
    const drClock = s => s == null ? '--:--' : `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
    function drLeft() {
        const d = DR.d;
        if (!d || !d.on_the_clock) return null;
        if (d.status === 'setup') return d.seconds_per_pick;
        if (d.status === 'live') return Math.max((new Date(d.on_the_clock.deadline).getTime() - (Date.now() + DR.skew)) / 1000, 0);
        return d.on_the_clock.seconds_left;
    }
    async function drLoadPool() {
        const base = { limit: 60, ...(DR.q ? { q: DR.q } : {}) };
        const get = pos => api(L(`/draft/players?${new URLSearchParams({ ...base, ...(pos ? { position: pos } : {}) })}`)).then(r => r.players);
        DR.pool = DR.pos === 'FLEX'
            ? (await Promise.all(ELIGIBLE.FLEX.map(get))).flat().sort((a, b) => (a.overall_rank || 1e9) - (b.overall_rank || 1e9) || a.name.localeCompare(b.name)).slice(0, 60)
            : await get(DR.pos);
    }
    async function draftView(q) {
        DR.tab = q.get('tab') || 'players';
        let d;
        try { d = await api(L('/draft')); }
        catch (e) {
            if (e.status !== 404) throw e;
            const mine = state.ctx.myTeam && state.ctx.league.status === 'predraft' ? await drLoadRank().then(() => true).catch(() => false) : false;
            return drNone() + (mine ? section('My rankings', `<div id="mt-drk">${drRankHtml()}</div>`) : '');
        }
        DR.d = d; DR.skew = new Date(d.server_time).getTime() - Date.now(); DR.sig = drSig(d);
        if (DR.team == null || !d.order.some(o => o.team_id === DR.team)) DR.team = d.my_team_id || (d.order[0] && d.order[0].team_id);
        await drLoadPool();
        if (DR.tab === 'rank' && d.my_team_id) await drLoadRank().catch(() => null);
        if (d.status !== 'complete') {
            state.timers.push(setInterval(drPoll, 2000));
            state.timers.push(setInterval(drTick, 250));
        }
        DR.centered = null;
        requestAnimationFrame(() => drCenter(true));                 // once the view is on screen
        return `<div id="mt-dr" class="mt-dr">${drHtml()}</div>`;
    }
    function drNone() {
        const lg = state.ctx.league;
        if (isCommish() && lg.status === 'predraft') {
            const rounds = (lg.roster_slots || []).filter(s => s.slot !== 'IR').reduce((a, s) => a + s.count, 0) || 15;
            return section('Set up the draft', `<div class="mt-dr-setup"><label>Rounds<input id="mt-dr-rounds" type="number" min="1" max="30" value="${rounds}"></label>
                <label>Seconds per pick<input id="mt-dr-secs" type="number" min="10" max="3600" value="90"></label>
                <button class="mt-btn primary" data-act="dr-create">Create draft</button></div>`);
        }
        if (lg.status === 'in_season' || lg.status === 'complete') return empty('The season is under way', 'This season\'s picks are in League, Draft Recap.');
        return empty('No draft yet', 'The commissioner hasn\'t set up the draft.');
    }
    function drHtml() {
        const d = DR.d, oc = d.on_the_clock, t = oc ? drTeam(oc.team_id) : null, mineOn = oc && drMine(oc.team_id) && d.status === 'live';
        const head = d.status === 'setup' ? (d.scheduled_at ? `Starts ${when(d.scheduled_at)}` : 'Waiting for the commissioner')
            : d.status === 'complete' ? 'The draft is complete' : d.status === 'paused' ? `Paused · ${t ? t.name : ''} is up` : mineOn ? 'You are on the clock' : `On the clock: ${t ? t.name : ''}`;
        const ctl = !isCommish() ? [] : [
            ...(d.status === 'setup' ? [['randomize', 'Randomize order', ''], ['start', 'Start draft', 'primary']] : []),
            ...(d.status === 'live' ? [['pause', 'Pause', '']] : []), ...(d.status === 'paused' ? [['resume', 'Resume', 'primary']] : []),
            ...(d.status === 'live' || d.status === 'paused' ? [['undo', 'Undo pick', 'danger']] : [])];
        const auto = d.my_auto_pick && d.status !== 'complete' ? `<small class="mt-dr-auto">Auto pick: <b>${esc(d.my_auto_pick.name)}</b> ${esc(d.my_auto_pick.position || '')}</small>` : '';
        const clock = `<div class="mt-dr-clock${mineOn ? ' mine' : ''}${d.status === 'paused' ? ' paused' : ''}">
            <div class="mt-dr-cl"><b>${oc ? `R${oc.round}` : d.status === 'complete' ? 'Final' : 'R1'}</b><small>${oc ? `Pick ${drLabel(oc)}` : `${d.rounds} rounds`}</small></div>
            <div class="mt-dr-cm"><small>${esc(head)}</small>${d.status !== 'complete' ? `<b id="mt-dr-time">${drClock(drLeft())}</b>` : ''}${auto}</div>
            <div class="mt-dr-cr">${oc ? teamLogo(t) : ''}</div></div>
            ${ctl.length ? `<div class="mt-dr-ctl">${ctl.map(([v, l, k]) => `<button class="mt-qbtn ${k}" data-act="dr-ctl" data-verb="${v}">${l}</button>`).join('')}</div>` : ''}`;
        // the ticker: every pick of the draft, scrolled by swiping; drCenter keeps the pick on the clock in view
        const made = d.picks.filter(p => p.player), last = made.length ? made[made.length - 1].pick_no : 0;
        const tick = d.picks.map(p => {
            const tm = drTeam(p.team_id), on = oc && p.pick_no === oc.pick_no;
            return `<div class="mt-dr-tk${p.player ? ' pc-' + esc(String(p.player.position).replace('/', '')) : ''}${on ? ' cur' : ''}${!oc && p.pick_no === last ? ' last' : ''}${drMine(p.team_id) ? ' me' : ''}">
                <small>${drLabel(p)}${p.player ? ` · ${esc(p.player.position || '')}` : ''}</small><b>${p.player ? esc(short(p.player.name)) : on ? 'On clock' : '&nbsp;'}</b><em>${esc(tm.name)}</em></div>`; }).join('');
        const qn = d.my_queue.length;
        const seg = `<div class="mt-seg mt-dr-seg">${[['players', 'Players'], ['rank', 'Rank'], ['queue', `Queue${qn ? ` (${qn})` : ''}`], ['board', 'Board'], ['team', 'Team']].map(([k, l]) =>
            `<a class="${k === DR.tab ? 'on' : ''}" href="${href('draft', '', { tab: k === 'players' ? '' : k })}">${l}</a>`).join('')}</div>`;
        const body = DR.tab === 'queue' ? drQueue() : DR.tab === 'board' ? drBoard() : DR.tab === 'team' ? drRoster() : DR.tab === 'rank' ? `<div id="mt-drk">${drRankHtml()}</div>` : drPlayers();
        return clock + `<div class="mt-dr-ticker">${tick}</div>` + seg + body;
    }
    // ---- my rankings: the manager's own pre-draft board (overall order; a position view only swaps that position's places)
    const RK = { list: null, custom: false, pos: '', timer: null };
    async function drLoadRank() { const r = await api(L('/draft/rankings')); RK.list = r.players; RK.custom = r.custom; }
    function drRankHtml() {
        if (!RK.list) return empty('Only managers have rankings');
        const view = RK.list.filter(p => !RK.pos || p.position === RK.pos);
        const chipsRow = `<div class="mt-chips">${[['', 'Overall'], ...DR_POS.slice(1).filter(([v]) => v !== 'FLEX')].map(([v, l]) => `<button class="mt-chip${v === RK.pos ? ' on' : ''}" data-act="dr-rkpos" data-pos="${v}">${l}</button>`).join('')}</div>`;
        const bar = `<div class="mt-dr-rkbar"><small>${RK.custom ? 'Your order · the auto-pick uses it after your queue' : 'League default · move anyone to start your own'}</small>${RK.custom ? '<button class="mt-qbtn danger" data-act="dr-rkreset">Reset</button>' : ''}</div>`;
        const rows = view.map((p, i) => `<div class="mt-row mt-dr-row${p.drafted ? ' gone' : ''}" data-act="dr-rkinfo" data-pid="${p.player_id}">
            <span class="mt-rank">${i + 1}</span>${headshot(p.player_id, p.nfl_team)}
            <span class="mt-row-main"><b>${esc(p.name)}</b><small>${drPosTag(p.position)} ${esc(p.nfl_team || 'FA')} · ${RK.pos ? `#${p.rank}` : `${esc(p.position)}${p.pos_rank}`}${p.pts_per_season != null ? ` · ${one(p.pts_per_season)}/szn` : ''}</small></span>
            <span class="mt-dr-mv"><button data-act="dr-rkmove" data-i="${i}" data-to="0" ${i ? '' : 'disabled'} aria-label="Move to the top">${ICON.top}</button>
                <button data-act="dr-rkmove" data-i="${i}" data-to="${i - 1}" ${i ? '' : 'disabled'} aria-label="Move up">${ICON.up}</button>
                <button data-act="dr-rkmove" data-i="${i}" data-to="${i + 1}" ${i < view.length - 1 ? '' : 'disabled'} aria-label="Move down">${ICON.down}</button></span></div>`).join('');
        return chipsRow + bar + (view.length ? `<div class="mt-list">${rows}</div>` : empty('Nobody at this position'));
    }
    function drRankRedraw() { const box = state.root && state.root.querySelector('#mt-drk'); if (box) box.innerHTML = drRankHtml(); }
    function drRankMove(from, to) {
        const view = RK.list.filter(p => !RK.pos || p.position === RK.pos);
        if (to < 0 || to >= view.length || from === to) return;
        const order = view.slice(); const [m] = order.splice(from, 1); order.splice(to, 0, m);
        if (!RK.pos) RK.list = order; else { let i = 0; RK.list = RK.list.map(p => p.position === RK.pos ? order[i++] : p); }
        const seen = {};
        RK.list.forEach((p, i) => { p.rank = i + 1; seen[p.position] = (seen[p.position] || 0) + 1; p.pos_rank = seen[p.position]; });
        RK.custom = true; drRankRedraw();
        clearTimeout(RK.timer);
        RK.timer = setTimeout(async () => {
            try { const r = await api(L('/draft/rankings'), { method: 'PUT', body: { player_ids: RK.list.map(p => p.player_id) } }); RK.list = r.players; drRankRedraw(); }
            catch (e) { fail(e); }
        }, 500);
    }
    function drPlayers() {
        const d = DR.d, inQ = new Set(d.my_queue.map(x => x.player_id)), can = drCanPick();
        const chipsRow = `<div class="mt-chips">${DR_POS.map(([v, l]) => `<button class="mt-chip${v === DR.pos ? ' on' : ''}" data-act="dr-pos" data-pos="${v}">${l}</button>`).join('')}</div>`;
        const search = `<div class="mt-dr-search"><input id="mt-dr-q" type="search" placeholder="Search players" value="${esc(DR.q)}" autocomplete="off"></div>`;
        const headRow = `<div class="mt-dr-hrow"><span class="mt-row-main">Player · career</span><span class="mt-dr-n">Pts/Szn</span><span class="mt-dr-n">Avg/G</span><span class="mt-dr-n g">G/Szn</span><span class="mt-dr-act"></span></div>`;
        const rows = DR.pool.map(p => `<div class="mt-row mt-dr-row${inQ.has(p.player_id) ? ' queued' : ''}" data-act="dr-info" data-pid="${p.player_id}">
            ${headshot(p.player_id, p.nfl_team)}
            <span class="mt-row-main"><b>${esc(p.name)}${injury(p.injury_status)}</b><small>${drPosTag(p.position)} ${esc(p.nfl_team || 'FA')}${p.overall_rank ? ` · #${p.overall_rank}` : ''}${p.pos_rank ? ` · ${esc(p.position)}${p.pos_rank}` : ''}</small></span>
            <span class="mt-dr-n">${drF(p.pts_per_season)}</span><span class="mt-dr-n">${drF(p.avg_per_game)}</span><span class="mt-dr-n g">${drF(p.games_per_season)}</span>
            <span class="mt-dr-act">${can ? `<button class="mt-qbtn primary" data-act="dr-pick" data-pid="${p.player_id}">Draft</button>`
                : d.my_team_id && d.status !== 'complete' ? `<button class="mt-dr-star${inQ.has(p.player_id) ? ' on' : ''}" data-act="dr-queue" data-pid="${p.player_id}" aria-label="${inQ.has(p.player_id) ? 'Remove from queue' : 'Add to queue'}">${ICON.star}</button>` : ''}</span></div>`).join('');
        return chipsRow + search + (DR.pool.length ? `<div class="mt-list mt-dr-list">${headRow}${rows}</div>` : empty('No players match'));
    }
    function drQueue() {
        const d = DR.d;
        if (!d.my_team_id) return empty('Only managers have a queue');
        if (!d.my_queue.length) return empty('Your queue is empty', 'Star players on the Players tab. When your clock runs out, the first one still available is picked for you.');
        const mineOn = drCanPick() && drMine(d.on_the_clock.team_id);
        return `<div class="mt-list">${d.my_queue.map((p, i) => `<div class="mt-row" data-act="dr-info" data-pid="${p.player_id}"><span class="mt-rank">${i + 1}</span>${headshot(p.player_id, p.nfl_team)}
            <span class="mt-row-main"><b>${esc(p.name)}</b><small>${drPosTag(p.position)} ${esc(p.nfl_team || 'FA')}</small></span>
            <span class="mt-row-btns">${mineOn ? `<button class="mt-qbtn primary" data-act="dr-pick" data-pid="${p.player_id}">Draft</button>` : ''}
                <button class="mt-qbtn" data-act="dr-qmove" data-i="${i}" data-dir="-1" ${i ? '' : 'disabled'}>Up</button>
                <button class="mt-qbtn danger" data-act="dr-queue" data-pid="${p.player_id}">Remove</button></span></div>`).join('')}</div>`;
    }
    function drBoard() {
        const d = DR.d, n = drN(), byNo = {};
        d.picks.forEach(p => { byNo[p.pick_no] = p; });
        let cells = d.order.map(o => `<div class="mt-dr-bh${drMine(o.team_id) ? ' me' : ''}">${esc(o.name)}</div>`).join('');
        for (let r = 1; r <= d.rounds; r++) for (let c = 0; c < n; c++) {
            const p = byNo[(r - 1) * n + (r % 2 ? c : n - 1 - c) + 1];
            const pl = p && p.player, on = p && d.on_the_clock && d.on_the_clock.pick_no === p.pick_no;
            cells += `<div class="mt-dr-cell${pl ? ' pc-' + esc(String(pl.position).replace('/', '')) : ''}${on ? ' cur' : ''}${p && drMine(p.team_id) ? ' me' : ''}"${pl ? ` data-act="dr-info" data-pid="${pl.player_id}"` : ''}>
                <small>${p ? drLabel(p) : ''}${pl ? ` ${esc(pl.position)}` : ''}</small><b>${pl ? esc(short(pl.name)) : ''}</b><em>${pl ? esc(pl.nfl_team || '') : ''}</em></div>`;
        }
        return `<div class="mt-dr-board"><div class="mt-dr-grid" style="grid-template-columns:repeat(${n},88px)">${cells}</div></div>`;
    }
    function drRoster() {
        const d = DR.d, pickOf = {};
        d.picks.forEach(p => { if (p.player) pickOf[p.player.player_id] = p; });
        const entries = (d.rosters[String(DR.team)] || []).filter(e => pickOf[e.player_id]);
        const sel = `<div class="mt-dr-search"><select id="mt-dr-team">${d.order.map(o => `<option value="${o.team_id}"${o.team_id === DR.team ? ' selected' : ''}>${esc(o.name)}${drMine(o.team_id) ? ' (you)' : ''}</option>`).join('')}</select></div>`;
        const rows = [];
        DR_SLOTS.forEach(slot => {
            const here = entries.filter(e => e.slot === slot).sort((a, b) => pickOf[a.player_id].pick_no - pickOf[b.player_id].pick_no);
            for (let i = 0; i < (d.slots[slot] || 0); i++) {
                const e = here[i], p = e && pickOf[e.player_id];
                rows.push(`<div class="mt-row"${p ? ` data-act="dr-info" data-pid="${p.player.player_id}"` : ''}><span class="mt-slot ro">${slot === 'BE' ? 'BN' : esc(slot)}</span>
                    ${p ? `${headshot(p.player.player_id, p.player.nfl_team)}<span class="mt-row-main"><b>${esc(p.player.name)}</b><small>${esc(p.player.position)} · ${esc(p.player.nfl_team || 'FA')}</small></span><span class="mt-dr-n">${drLabel(p)}</span>`
                        : '<span class="mt-row-main"><small>Empty</small></span>'}</div>`);
            }
        });
        const have = {};
        entries.forEach(e => { have[e.position] = (have[e.position] || 0) + 1; });
        const lims = Object.entries(d.position_limits || {}).map(([p, x]) => `<span class="mt-dr-lim${(have[p] || 0) >= x ? ' full' : ''}">${esc(p)} <b>${have[p] || 0}/${x}</b></span>`).join('');
        return sel + `<div class="mt-list">${rows.join('')}</div>` + (lims ? section('Position limits', `<div class="mt-dr-lims">${lims}</div>`) : '');
    }
    function drRedraw() {
        const box = state.root && state.root.querySelector('#mt-dr');
        if (!box) return;
        const focus = document.activeElement && document.activeElement.id === 'mt-dr-q';
        const scroll = [...box.querySelectorAll('.mt-dr-board,.mt-dr-ticker')].map(x => x.scrollLeft);
        box.innerHTML = drHtml();
        [...box.querySelectorAll('.mt-dr-board,.mt-dr-ticker')].forEach((x, i) => { if (scroll[i] != null) x.scrollLeft = scroll[i]; });
        if (focus) { const s = box.querySelector('#mt-dr-q'); s.focus(); s.setSelectionRange(s.value.length, s.value.length); }
        drCenter(false);
    }
    // the ticker opens on the pick on the clock (the last pick once the draft is over) and moves with it when a pick is
    // made; in between it stays wherever the manager swiped to
    function drCenter(force) {
        const bar = state.root && state.root.querySelector('#mt-dr .mt-dr-ticker');
        if (!bar) return;
        const tk = bar.querySelector('.mt-dr-tk.cur') || bar.querySelector('.mt-dr-tk.last');
        const at = DR.d && DR.d.on_the_clock ? DR.d.on_the_clock.pick_no : 'end';
        if (!tk || (!force && DR.centered === at)) return;
        DR.centered = at;
        bar.scrollLeft = Math.max(0, tk.offsetLeft - (bar.clientWidth - tk.offsetWidth) / 2);
    }
    async function drPoll() {
        try {
            const next = await api(L('/draft'));
            DR.skew = new Date(next.server_time).getTime() - Date.now();
            const sig = drSig(next), picked = !DR.d || drMade(next) !== drMade(DR.d);
            DR.d = next;
            if (sig !== DR.sig) { DR.sig = sig; if (picked) await drLoadPool(); drRedraw(); }
            if (next.status === 'complete') stopTimers();
        } catch (_) { /* a dropped poll: the next one catches up */ }
    }
    function drTick() {
        const el = state.root && state.root.querySelector('#mt-dr-time');
        if (!el || !DR.d) return;
        const s = drLeft();
        el.textContent = drClock(s);
        el.classList.toggle('low', DR.d.status === 'live' && s != null && s <= 10);
    }
    function drFind(pid) {
        const d = DR.d;
        return DR.pool.find(p => p.player_id === pid) || d.my_queue.find(p => p.player_id === pid)
            || (d.picks.find(p => p.player && p.player.player_id === pid) || {}).player || null;
    }
    async function drSetQueue(ids) {
        const r = await api(L(`/draft/teams/${DR.d.my_team_id}/queue`), { method: 'PUT', body: { player_ids: ids } });
        DR.d.my_queue = r.queue; DR.sig = drSig(DR.d); drRedraw();
    }
    const drToggle = pid => { const ids = DR.d.my_queue.map(x => x.player_id); return drSetQueue(ids.includes(pid) ? ids.filter(x => x !== pid) : ids.concat(pid)); };
    function drPick(p) {
        const oc = DR.d.on_the_clock, other = oc && !drMine(oc.team_id) ? ` for ${drTeam(oc.team_id).name}` : '';
        confirmSheet(`Draft ${p.name}?`, `${p.position || ''}${p.nfl_team ? ', ' + p.nfl_team : ''}${other}.`, 'Draft', async () => {
            await api(L('/draft/pick'), { method: 'POST', body: { player_id: p.player_id } });
            toast(`${p.name} drafted`); await drPoll();
        });
    }
    async function drInfo(pid) {
        const p = drFind(pid);
        if (!p) return;
        const d = DR.d, taken = d.picks.some(x => x.player && x.player.player_id === pid), buttons = [{ label: 'Close' }];
        if (!taken && d.status !== 'complete') {
            if (d.my_team_id) { const inQ = d.my_queue.some(x => x.player_id === pid);
                buttons.push({ label: inQ ? 'Unqueue' : 'Queue', run: async () => { await drToggle(pid); } }); }
            if (drCanPick()) buttons.push({ label: 'Draft', kind: 'primary', run: async () => { drPick(p); } });
        }
        sheet(p.name, await playerCard(p, { draft: true }), buttons, null, cfg.wideSheets);
    }
    // the draft room's own taps and typing (the room redraws itself, so these are delegated from the root)
    async function draftAction(el, act) {
        switch (act) {
            case 'dr-pos': DR.pos = el.dataset.pos; await drLoadPool(); drRedraw(); return true;
            case 'dr-info': drInfo(Number(el.dataset.pid)); return true;
            case 'dr-rkpos': RK.pos = el.dataset.pos; drRankRedraw(); return true;
            case 'dr-rkmove': drRankMove(Number(el.dataset.i), Number(el.dataset.to)); return true;
            case 'dr-rkinfo': { const p = RK.list.find(x => x.player_id === Number(el.dataset.pid)); if (p) sheet(p.name, await playerCard(p, { draft: true }), [{ label: 'Close' }], null, cfg.wideSheets); return true; }
            case 'dr-rkreset': confirmSheet('Reset your rankings?', 'Your board goes back to the league\'s default order.', 'Reset', async () => {
                const r = await api(L('/draft/rankings'), { method: 'DELETE' }); RK.list = r.players; RK.custom = false; drRankRedraw(); }, 'danger'); return true;
            case 'dr-pick': { const p = drFind(Number(el.dataset.pid)); if (p) drPick(p); return true; }
            case 'dr-queue': await drToggle(Number(el.dataset.pid)); return true;
            case 'dr-qmove': { const ids = DR.d.my_queue.map(x => x.player_id), i = Number(el.dataset.i), j = i + Number(el.dataset.dir);
                [ids[i], ids[j]] = [ids[j], ids[i]]; await drSetQueue(ids); return true; }
            case 'dr-ctl': {
                const verb = el.dataset.verb;
                const go2 = async () => { await api(L(`/draft/${verb}`), { method: 'POST', body: verb === 'randomize' ? {} : undefined }); await drPoll(); drRedraw(); };
                if (verb === 'undo') confirmSheet('Undo the last pick?', 'The clock restarts for that pick.', 'Undo pick', go2, 'danger');
                else { el.disabled = true; try { await go2(); } finally { el.disabled = false; } }
                return true;
            }
            case 'dr-create': {
                el.disabled = true;
                try { await api(L('/draft'), { method: 'POST', body: { rounds: Number(state.root.querySelector('#mt-dr-rounds').value), seconds_per_pick: Number(state.root.querySelector('#mt-dr-secs').value) } }); refresh(); }
                finally { el.disabled = false; }
                return true;
            }
        }
        return false;
    }
    let drTyping = null;
    function draftInput(e) {
        if (e.target.id === 'mt-dr-q') { clearTimeout(drTyping); drTyping = setTimeout(async () => { DR.q = e.target.value.trim(); await drLoadPool(); drRedraw(); }, 250); }
        if (e.target.id === 'mt-dr-team') { DR.team = Number(e.target.value); drRedraw(); }
    }

    // ------------------------------------------------------------------ LEAGUE
    async function leagueView(team, panel, q) {
        const row = chips([['settings', 'Settings', href('league', 'settings')], ['schedule', 'Schedule', href('league', 'schedule')], ['activity', 'Recent Activity', href('league', 'activity')],
            ['achievements', 'Achievements', href('league', 'achievements')], ['power', 'Power Rankings', href('league', 'power')], ['draft', 'Draft Recap', href('league', 'draft')], ['draftroom', 'Draft Room', href('draft')],
            ['board', 'Message Board', href('league', 'board')]], panel);
        if (panel) return row + await leaguePanel(panel, q);
        const view = q.get('show') || 'standings';
        const seg = `<div class="mt-seg">${[['standings', 'Standings'], ['scoreboard', 'Scoreboard'], ['bracket', 'Playoff Bracket']].map(([k, l]) => `<a class="${k === view ? 'on' : ''}" href="${href('league', '', { show: k })}">${l}</a>`).join('')}</div>`;
        if (view === 'scoreboard') {
            const wk = Number(q.get('week')) || state.ctx.league.current_week;
            const lg = state.ctx.league, last = lg.regular_season_weeks + 4;
            const d = await api(L(`/matchups?week=${wk}`)).catch(() => ({ matchups: [] }));
            // playoff weeks: every game of the week from the bracket picture (championship, Gulag and placement games)
            const games = d.matchups && d.matchups.length ? d.matchups : wk > lg.regular_season_weeks ? await playoffGames(wk) : [];
            const step = `<div class="mt-chips"><span class="mt-chip mt-wkchip"><a class="${wk <= 1 ? 'off' : ''}" href="${href('league', '', { show: 'scoreboard', week: wk - 1 })}" aria-label="Previous week">${ICON.back}</a>
                <b>${wk > lg.regular_season_weeks ? 'PO ' : ''}W${wk}</b><a class="next${wk >= last ? ' off' : ''}" href="${href('league', '', { show: 'scoreboard', week: wk + 1 })}" aria-label="Next week">${ICON.back}</a></span></div>`;
            return row + seg + step + (games.length ? scoreboardHtml(games) : empty('No games this week'));
        }
        if (view === 'bracket') return row + seg + await bracketHtml(q);
        return row + seg + await standingsHtml();
    }
    async function standingsHtml() {
        const s = await cached(L('/standings'));
        const myId = state.ctx.myTeam && state.ctx.myTeam.id;
        return s.divisions.map(d => section(d.name || 'Standings', `<div class="mt-st">
            <div class="mt-st-row head"><span>#</span><span>Team</span><span class="num">W-L</span><span class="num">PF</span><span class="num">PA</span></div>
            ${d.teams.map((t, i) => `<a class="mt-st-row${t.team_id === myId ? ' me' : ''}${playoffCut(d.teams, i, s.playoff_format) ? ' cut' : ''}" href="${href('roster', '', { team: t.team_id === myId ? '' : t.team_id })}">
                <span class="mt-rank">${t.rank}</span><span class="mt-st-name"><b>${esc(t.name)}</b><small>${esc(t.owner_name || '')}${t.streak ? ' · ' + esc(t.streak) : ''}${t.playoff && t.playoff.tag !== 'out' ? ' · ' + esc(t.playoff.label) : ''}</small></span>
                <span class="num">${record(t)}</span><span class="num">${one(t.points_for)}</span><span class="num">${one(t.points_against)}</span></a>`).join('')}
            </div>`,
            `<small class="mt-muted">Through week ${s.through_week}</small>`)).join('');
    }
    // League > Recent Activity: the league server's transactions; when it has none yet (a league moved onto the server
    // mid-season), this season's moves from the site's own data (league.db transaction_moves), newest first.
    // Rows: {at, label, text}. kind = the server's kind filter ('' = everything).
    async function activity(kind = '') {
        const rows = await api(L(`/transactions?limit=100${kind ? '&kind=' + encodeURIComponent(kind) : ''}`)).catch(() => []);
        if (rows.length || !window.GT || !GT.query) return rows.map(t => ({ at: t.at, label: txLabel(t.kind), text: describeTx(t) }));
        const want = !kind ? ['PICKUP', 'DROP', 'TRADE'] : kind.includes('trade') ? ['TRADE'] : kind.includes('add_drop') ? ['PICKUP', 'DROP'] : [];
        if (!want.length) return [];
        try {
            if (GT.load) await GT.load();
            const moves = await GT.query(`SELECT m.move_id AS id, m.kind, m.occurred_at AS at, o.display_name AS owner, c.display_name AS cp
                FROM transaction_moves m JOIN owners o ON o.owner_id = m.owner_id LEFT JOIN owners c ON c.owner_id = m.counterparty_owner_id
                WHERE m.season = $s AND m.kind IN (${want.map(k => `'${k}'`).join(',')}) ORDER BY m.occurred_at DESC LIMIT 100`, { $s: Number(state.ctx.league.season) });
            if (!moves.length) return [];
            const pl = await GT.query(`SELECT mp.move_id AS id, p.name, mp.direction AS dir FROM transaction_move_players mp JOIN players p ON p.player_id = mp.player_id
                WHERE mp.move_id IN (${moves.map(m => Number(m.id)).join(',')})`);
            const by = {};
            pl.forEach(r => (by[r.id] = by[r.id] || []).push(r));
            const names = (id, dir) => (by[id] || []).filter(r => r.dir === dir).map(r => r.name).join(', ');
            return moves.map(m => ({ at: m.at, label: m.kind === 'PICKUP' ? 'Add' : m.kind === 'DROP' ? 'Drop' : 'Trade',
                text: m.kind === 'PICKUP' ? `${m.owner} added ${names(m.id, 'IN') || 'a player'}` : m.kind === 'DROP' ? `${m.owner} dropped ${names(m.id, 'OUT') || 'a player'}`
                    : `${m.owner} traded ${names(m.id, 'OUT') || 'a player'}${m.cp ? ` to ${m.cp}` : ''}${names(m.id, 'IN') ? ` for ${names(m.id, 'IN')}` : ''}` }));
        } catch (_) { return []; }
    }
    // a playoff week's games in the /matchups shape, from the playoff picture (the league server schedules none)
    async function playoffGames(week) {
        const v = await serverBrackets();
        if (!v) return pictureGames(week);
        const t = s => s.team ? { team_id: s.team.team_id, name: s.team.name, owner_name: s.team.owner_name, abbrev: s.team.abbrev || (state.ctx.byId[s.team.team_id] || {}).abbrev || '', score: s.score }
                              : { team_id: null, name: s.label || 'TBD', owner_name: s.label || 'TBD', abbrev: 'TBD', score: null };
        return v.brackets.flatMap(b => b.rounds.flatMap(r => r.games
            .filter(g => (g.weeks || []).includes(week) && !['bye', 'void'].includes(g.status) && !g.a.bye && !g.b.bye)
            .map(g => ({ id: g.key, week, home: t(g.a), away: t(g.b), final: g.status === 'final', live: g.status === 'ready' && (g.a.score != null || g.b.score != null),
                         bracket: b.role === 'championship' ? r.name : `${b.name} · ${r.name}` }))));
    }
    // the same from the site's own playoff picture, for a server without brackets
    async function pictureGames(week) {
        const P = await playoffPicture().catch(() => null);
        if (!P) return [];
        const out = [];
        const t = (x) => x.team ? { team_id: x.team.team_id, name: x.team.name, owner_name: x.team.owner_name, abbrev: (state.ctx.byId[x.team.team_id] || {}).abbrev || '', score: x.score }
                                 : { team_id: null, name: x.label || 'TBD', owner_name: x.label || 'TBD', abbrev: 'TBD', score: null };
        const add = (id, g, bracket) => out.push({ id, week, home: t(g.a), away: t(g.b), final: g.done, live: g.live, bracket });
        [['champ', P.champ], ['gulag', P.gulag]].forEach(([k, B]) => B.rounds.forEach((list, i) => { if (B.weeks[i] !== week) return;
            list.forEach((g, j) => add(`${k}-${i}-${j}`, g, k === 'champ' ? B.names[i] : `Gulag ${B.names[i]}`)); }));
        P.place.forEach((p, i) => { if (p.week === week) p.games.forEach((g, j) => add(`place-${i}-${j}`, g, p.name)); });
        return out;
    }
    // League > Playoff Bracket: one bracket at a time (a tab each), drawn by BracketBoard from the server's brackets
    async function bracketHtml(q) {
        const v = window.BracketBoard ? await serverBrackets() : null;
        if (!v) return pictureHtml(q);
        const myId = state.ctx.myTeam && state.ctx.myTeam.id;
        const b = v.brackets.find(x => x.key === (q && q.get('br'))) || v.brackets.find(x => x.role === 'championship') || v.brackets[0];
        const seg = v.brackets.length > 1 ? `<div class="mt-seg mt-seg-br">${v.brackets.map(x => `<a class="${x === b ? 'on' : ''}" href="${href('league', '', { show: 'bracket', br: x.key })}">${esc(x.name)}</a>`).join('')}</div>` : '';
        const note = v.regular_season_final ? '' : `<small class="mt-muted">If the season ended today · ${esc(v.format_name || '')}</small>`;
        return seg + note + BracketBoard.html(b, { compact: true, me: myId, owner: true });
    }
    async function pictureHtml(q) {
        const P = await playoffPicture().catch(() => null);
        if (!P) return empty('No bracket yet', 'The playoff picture needs two divisions of eight.');
        const myId = state.ctx.myTeam && state.ctx.myTeam.id;
        const which = q && q.get('br') === 'gulag' ? 'gulag' : 'champ';
        // the app's bracket: one column per round, swipe sideways (as the season screens' brackets)
        const side = x => x.team
            ? `<div class="br-side${x.won ? ' won' : ''}${x.team.team_id === myId ? ' me' : ''}"><span class="br-seed">${esc(x.key)}</span>${teamLogo(state.ctx.byId[x.team.team_id] || x.team, 'br-logo')}
                <b>${esc(x.team.owner_name || x.team.name)}</b><span class="br-score">${x.score != null ? one(x.score) : `<small>${record(x.team)}</small>`}</span></div>`
            : `<div class="br-side tbd"><span class="br-seed">${esc(x.key)}</span><span></span><b>${esc(x.label)}</b><span class="br-score"></span></div>`;
        // every later game sits at the vertical midpoint of the two games that feed it (as the site's bracket board)
        const B = P[which], GH = 96, GAP = 22, HEAD = 34;
        const centers = [];
        B.rounds.forEach((list, r) => { centers[r] = list.map((_, i) => {
            if (!r) return HEAD + i * (GH + GAP) + GH / 2;
            const prev = centers[r - 1];
            if (prev.length === list.length * 2) return (prev[2 * i] + prev[2 * i + 1]) / 2;
            if (prev.length === list.length) return prev[i];
            return (prev[0] + prev[prev.length - 1]) / 2; }); });
        const height = Math.max(...centers.flat()) + GH / 2;
        const board = `<div class="br-scroll"><div class="br-track">${B.rounds.map((list, i) => `<div class="br-col mt-brcol" style="height:${height}px">
            <h4 class="br-h">${esc(B.names[i])} <small>Week ${B.weeks[i]}</small></h4>
            ${list.map((g, j) => `<div class="br-game" style="top:${centers[i][j] - GH / 2}px">${side(g.a)}${side(g.b)}</div>`).join('')}</div>`).join('')}</div></div>`;
        const seg = `<div class="mt-seg"><a class="${which === 'champ' ? 'on' : ''}" href="${href('league', '', { show: 'bracket' })}">Championship</a><a class="${which === 'gulag' ? 'on' : ''}" href="${href('league', '', { show: 'bracket', br: 'gulag' })}">Gulag</a></div>`;
        return seg + board;
    }

    async function leaguePanel(panel, q) {
        const c = state.ctx;
        switch (panel) {
            case 'settings': return panelHead('League Settings', 'league') + await settingsHtml();
            case 'schedule': {
                const s = await cached(L('/schedule'));
                const myId = c.myTeam && c.myTeam.id, only = q.get('mine') === '1';
                const weeks = {};
                s.matchups.forEach(m => (weeks[m.week] = weeks[m.week] || []).push(m));
                const tog = `<div class="mt-seg"><a class="${only ? '' : 'on'}" href="${href('league', 'schedule')}">Everyone</a><a class="${only ? 'on' : ''}" href="${href('league', 'schedule', { mine: 1 })}">My games</a></div>`;
                return panelHead('Schedule', 'league') + tog + Object.entries(weeks).map(([w, ms]) => {
                    const list = only ? ms.filter(m => m.home.team_id === myId || m.away.team_id === myId) : ms;
                    if (!list.length) return '';
                    return section(`Week ${w}${Number(w) > s.regular_season_weeks ? ' · Playoffs' : ''}`, `<div class="mt-list">${list.map(m => {
                        const done = m.home.score != null && m.away.score != null;
                        const open = Number(w) === c.league.current_week;
                        return `<${open ? 'a' : 'div'} class="mt-row mt-sched${m.home.team_id === myId || m.away.team_id === myId ? ' me' : ''}"${open ? ` href="${href('matchup', '', { team: m.home.team_id })}"` : ''}>
                            <span class="mt-sched-t"><b>${esc(m.home.name)}</b><em>${done ? one(m.home.score) : ''}</em></span>
                            <span class="mt-sched-t"><b>${esc(m.away.name)}</b><em>${done ? one(m.away.score) : ''}</em></span></${open ? 'a' : 'div'}>`;
                    }).join('')}</div>`);
                }).join('');
            }
            case 'activity': {
                const kinds = [['', 'Everything'], ['add_drop,waiver,commissioner', 'Adds & drops'], ['trade,trade_vetoed', 'Trades'], ['draft', 'Draft']];
                const k = q.get('kind') || '';
                const rows = await activity(k);
                return panelHead('Recent Activity', 'league') + `<div class="mt-seg">${kinds.map(([v, l]) => `<a class="${v === k ? 'on' : ''}" href="${href('league', 'activity', { kind: v })}">${l}</a>`).join('')}</div>`
                    + (rows.length ? `<div class="mt-list">${rows.map(t => `<div class="mt-row"><span class="mt-row-main"><b>${esc(t.text)}</b><small>${esc(t.label)} · ${esc(when(t.at))}</small></span></div>`).join('')}</div>` : empty('No activity yet'));
            }
            case 'achievements': {
                const a = await api(L('/achievements'));
                return panelHead('Achievements', 'league') + (a.earned.length
                    ? section('Leaders', `<div class="mt-list">${a.teams.map((t, i) => `<a class="mt-row" href="${href('roster', 'achievements', { team: t.team_id })}"><span class="mt-rank">${i + 1}</span>
                        <span class="mt-row-main"><b>${esc(t.name)}</b><small>${a.catalog.filter(k => t.by_key[k.key]).map(k => `${esc(k.title)} ×${t.by_key[k.key]}`).join(' · ')}</small></span><span class="mt-big">${t.total}</span></a>`).join('')}</div>`)
                    + section('Latest', `<div class="mt-list">${a.earned.slice(0, 40).map(achRow).join('')}</div>`)
                    : empty('Nothing yet', 'Achievements are handed out as each week goes final.'));
            }
            case 'power': {
                const p = await api(L('/power-rankings'));
                if (!p.through_week) return panelHead('Power Rankings', 'league') + empty('No games yet', 'Rankings start after week 1 is final.');
                return panelHead('Power Rankings', 'league') + `<div class="mt-list">${p.teams.map(t => `<div class="mt-row"><span class="mt-rank">${t.rank}</span><span class="mt-move ${t.change > 0 ? 'up' : t.change < 0 ? 'down' : ''}">${t.change > 0 ? '+' + t.change : t.change < 0 ? t.change : '–'}</span>
                        <span class="mt-row-main"><b>${esc(t.name)}</b><small>${esc(t.record)} · all-play ${esc(t.all_play)} · ${one(t.ppg)} ppg · last 3: ${one(t.last3)}</small>${t.notes.length ? `<small class="mt-note-line">${esc(t.notes.join(' · '))}</small>` : ''}</span><span class="mt-big">${one(t.power)}</span></div>`).join('')}</div>`;
            }
            case 'draft': {
                const d = await api(L('/draft-recap'));
                if (!d.available) return panelHead('Draft Recap', 'league') + empty('No draft to show', 'This season\'s draft shows here once it has happened.');
                const by = q.get('by') || 'round';
                const seg = `<div class="mt-seg"><a class="${by === 'round' ? 'on' : ''}" href="${href('league', 'draft')}">By round</a><a class="${by === 'team' ? 'on' : ''}" href="${href('league', 'draft', { by: 'team' })}">By team</a></div>`;
                const pick = p => `<div class="mt-row"><span class="mt-rank">${p.pick_no}</span>${headshot(p.player_id, p.nfl_team)}<span class="mt-row-main"><b>${esc(p.name)}</b>
                    <small>${esc(p.position || '')} · ${esc(p.nfl_team || '')} · ${esc(p.team.name || '')}</small></span><span class="mt-dv"><b>${one(p.points)}</b><em class="${p.value >= 0 ? 'pos' : 'neg'}">${p.value > 0 ? '+' : ''}${p.value}</em></span></div>`;
                const legend = '';
                if (by === 'team') {
                    const tid = Number(q.get('t')) || (c.myTeam && c.myTeam.id) || d.teams[0].team_id;
                    const t = d.teams.find(x => x.team_id === tid) || d.teams[0];
                    return panelHead('Draft Recap', 'league') + seg + chips(d.teams.map(x => [String(x.team_id), `${x.rank}. ${x.name}`, href('league', 'draft', { by: 'team', t: x.team_id })]), String(t.team_id)) + legend
                        + section(t.name, `<div class="mt-list">${d.picks.filter(p => p.team_id === t.team_id).map(pick).join('')}</div>`, `<small class="mt-muted">${one(t.points)} pts · value ${t.value > 0 ? '+' : ''}${t.value}</small>`);
                }
                const rounds = {};
                d.picks.forEach(p => (rounds[p.round] = rounds[p.round] || []).push(p));
                const rnd = rounds[q.get('round')] ? q.get('round') : Object.keys(rounds)[0];
                return panelHead('Draft Recap', 'league') + seg + chips(Object.keys(rounds).map(r => [r, `Round ${r}`, href('league', 'draft', { round: r })]), rnd) + legend
                    + section(`Round ${rnd}`, `<div class="mt-list">${rounds[rnd].map(pick).join('')}</div>`);
            }
            case 'board': {
                const pid = Number(q.get('post')) || 0;
                if (pid) {
                    const p = await api(L(`/board/${pid}`));
                    const del = (kind, id, mine) => mine || isCommish() ? `<button class="mt-link" data-act="${kind}" data-id="${id}">Delete</button>` : '';
                    return panelHead(p.title, 'league', {}, 'board')
                        + `<article class="mt-post"><div class="mt-post-by"><span><b>${esc(p.team ? p.team.name : p.author)}</b><small>${esc(when(p.at))}${p.pinned ? ' · Pinned' : ''}</small></span>
                            ${isCommish() ? `<button class="mt-link" data-act="pin" data-id="${p.id}" data-pinned="${p.pinned ? 0 : 1}">${p.pinned ? 'Unpin' : 'Pin'}</button>` : ''}${del('post-del', p.id, p.mine)}</div><p>${esc(p.body)}</p></article>`
                        + section(`${p.replies.length} repl${p.replies.length === 1 ? 'y' : 'ies'}`, p.replies.map(r => `<div class="mt-post"><div class="mt-post-by"><span><b>${esc(r.team ? r.team.name : r.author)}</b><small>${esc(when(r.at))}</small></span>${del('reply-del', r.id, r.mine)}</div><p>${esc(r.body)}</p></div>`).join(''))
                        + `<div class="mt-compose"><textarea data-reply rows="3" maxlength="2000" placeholder="Write a reply"></textarea><button class="mt-btn primary" data-act="reply" data-id="${p.id}">Reply</button></div>`;
                }
                const posts = await api(L('/board'));
                return panelHead('Message Board', 'league') + `<div class="mt-compose"><input id="mt-ptitle" maxlength="120" placeholder="Title"><textarea id="mt-pbody" rows="3" maxlength="5000" placeholder="Start a thread"></textarea><button class="mt-btn primary" data-act="post">Post</button></div>`
                    + (posts.length ? `<div class="mt-list">${posts.map(p => `<a class="mt-row" href="${href('league', 'board', { post: p.id })}"><span class="mt-row-main"><b>${p.pinned ? ICON.pin : ''}${esc(p.title)}</b>
                        <small>${esc(p.team ? p.team.name : p.author)} · ${esc(when(p.active_at))}</small><small class="mt-preview">${esc(p.preview)}</small></span><span class="mt-big">${p.replies}</span></a>`).join('')}</div>` : empty('No threads yet', 'Start one.'));
            }
            default: return empty('Not found');
        }
    }

    // League > Settings: what everyone sees, the commissioner's controls, and the account (sign out lives here)
    async function settingsHtml() {
        const c = state.ctx, d = await settingsData();
        const kv = pairs => `<div class="mt-kv wide">${pairs.map(([k, v]) => `<span>${esc(k)}</span><b>${esc(v)}</b>`).join('')}</div>`;
        let html = section('League', kv(d.league)) + section('Roster', kv(d.roster)) + section('Waivers & trades', kv(d.moves))
            + (Object.keys(d.groups).length ? section('Scoring', Object.entries(d.groups).map(([g, rs]) => `<h4 class="mt-h4">${esc(g)}</h4>${kv(rs)}`).join('')) : '');
        if (isCommish()) {
            const tx = d.tx;
            state.waiverOrder = (await api(L('/waivers'))).order.map(o => o.team_id);
            html += `<div class="mt-commish">Commissioner tools</div>`
                + section('Waivers & trades', `<form class="mt-form" onsubmit="return false">
                    <label class="mt-field"><span>Waiver period (hours)</span><input type="number" name="waiver_hours" min="0" max="168" value="${tx.waiver_hours}"></label>
                    <div class="mt-field"><span>Claims run on</span><div class="mt-days">${DAYS.map((dy, i) => `<label><input type="checkbox" name="day" value="${i}"${tx.waiver_process_days.includes(i) ? ' checked' : ''}>${dy}</label>`).join('')}</div></div>
                    <label class="mt-field"><span>Claims run at (hour, 0–23)</span><input type="number" name="waiver_process_hour" min="0" max="23" value="${tx.waiver_process_hour}"></label>
                    <label class="mt-field"><span>Trade review (hours)</span><input type="number" name="trade_review_hours" min="0" max="168" value="${tx.trade_review_hours}"></label>
                    <label class="mt-field"><span>Votes to veto</span><input type="number" name="trade_veto_votes" min="1" max="15" value="${tx.trade_veto_votes}"></label>
                    <label class="mt-field"><span>Trade deadline (blank = none)</span><input type="datetime-local" name="trade_deadline" value="${tx.trade_deadline ? toLocalInput(tx.trade_deadline) : ''}"></label>
                    <button class="mt-btn primary" data-act="save-tx">Save</button></form>`)
                + section('Tiebreak', `<div class="mt-form"><label class="mt-field"><span>Teams level on record are ordered by</span><select data-tiebreak>${Object.entries(TIEBREAKS).map(([k, v]) => `<option value="${k}"${k === c.league.tiebreak ? ' selected' : ''}>${esc(v)}</option>`).join('')}</select></label>
                    <button class="mt-btn primary" data-act="save-tiebreak">Save</button></div>`)
                + section('Waiver order', `<div class="mt-list" id="mt-worder">${waiverOrderRows()}</div><div class="mt-actions"><button class="mt-btn primary" data-act="save-worder">Save order</button></div>`)
                + section('Managers', `<div class="mt-list">${c.teams.map(t => `<div class="mt-row"><span class="mt-row-main"><b>${esc(t.name)}</b><small>${esc(t.owner_name || '')} · ${t.claimed ? 'Signed up' : 'No account yet'}</small></span>
                    ${t.is_yours ? '' : `<button class="mt-qbtn${t.claimed ? '' : ' primary'}" data-act="team-manage" data-team="${t.id}">Manage</button>`}</div>`).join('')}</div>`
                    + (c.league.teams_editable ? `<div class="mt-actions"><button class="mt-btn primary" data-act="team-add">Add team</button></div>` : ''))
                + section('More', `<a class="mt-btn" href="${esc(server())}/pages/members/commissioner.html" target="_blank" rel="noopener">Open the full commissioner tools</a>
                    <p class="mt-p mt-muted">Scoring rules, roster slots, the schedule, playoff brackets, the draft and season rollover are edited there.</p>`);
        }
        const leagues = c.leagues.length > 1 ? `<label class="mt-field"><span>League</span><select data-act="league">${c.leagues.map(l => `<option value="${l.league_id}"${l.league_id === c.leagueId ? ' selected' : ''}>${esc(l.league_name)} ${l.season}</option>`).join('')}</select></label>` : '';
        return html + section('Account', `<div class="mt-form">${leagues}<p class="mt-p">Signed in as ${esc(c.me.display_name)} (${esc(c.me.email)})</p><button class="mt-btn danger" data-act="signout">Sign out</button></div>`);
    }
    function waiverOrderRows() {
        return state.waiverOrder.map((id, i) => `<div class="mt-row"><span class="mt-rank">${i + 1}</span><span class="mt-row-main"><b>${esc(teamName(id))}</b></span>
            <span class="mt-row-btns"><button class="mt-qbtn" data-act="wo-up" data-i="${i}" ${i ? '' : 'disabled'}>Up</button><button class="mt-qbtn" data-act="wo-down" data-i="${i}" ${i < state.waiverOrder.length - 1 ? '' : 'disabled'}>Down</button></span></div>`).join('');
    }

    // ------------------------------------------------------------------ phone events
    async function onClick(e) {
        const el = e.target.closest('[data-act]');
        if (!el || !state.root.contains(el) || el.tagName === 'SELECT') return;
        const act = el.dataset.act;
        if (act.startsWith('dr-')) { try { await draftAction(el, act); } catch (err) { fail(err); } return; }
        if (await commonAction(el, state.root, refresh)) return;
        switch (act) {
            case 'slot': lineupTap(Number(el.dataset.row)); break;
            case 'pinfo': infoSheet(Number(el.dataset.pid)); break;
            case 'mu-player': { const pid = Number(el.dataset.pid), p = state.mu && state.mu.players[pid];
                if (p) sheet(p.name, await playerCard(p, state.mu.stats[pid]), [{ label: 'Close' }], null, cfg.wideSheets); break; }
            case 'player': if (state.lineup && state.lineup.selected != null) lineupTap(Number(el.dataset.row)); else playerSheet(Number(el.dataset.row)); break;
            case 'drop': { const LU = state.lineup; confirmDrop(LU.team.id, lineupRows(LU.roster)[Number(el.dataset.row)].e, refresh); break; }
            case 'search': go('players', '', { q: state.root.querySelector('#mt-q').value.trim(), pos: state.route.query.get('pos') || '', state: state.route.query.get('state') || '' }); break;
            case 'tb-view': state.tb.view = Number(el.dataset.team); tbRedraw(); break;
            case 'tb-pick': tbPick(Number(el.dataset.pid)); break;
            case 'tb-add': tbAdd(); break;
            case 'tb-remove': { const id = Number(el.dataset.team), tb = state.tb, n = state.root.querySelector('#mt-tnote'); if (n) tb.note = n.value;
                go('players', 'trade', { with: tb.parties.slice(1).filter(x => x !== id).join(',') }); break; }
            case 'trade-send': {
                const tb = state.tb;
                const items = [...tb.moves].map(([pid, m]) => ({ player_id: pid, from_team_id: m.from, to_team_id: m.to }));
                if (!items.length) { toast('Pick at least one player to move.', true); break; }
                const idle = tb.parties.filter(t => !items.some(i => i.from_team_id === t || i.to_team_id === t));
                if (idle.length) { toast(`${idle.map(teamName).join(', ')} ${idle.length > 1 ? 'aren\'t' : 'isn\'t'} in the trade yet.`, true); break; }
                el.disabled = true;
                try { await actions.proposeItems(items, state.root.querySelector('#mt-tnote').value.trim()); toast('Offer sent'); state.tb = null; invalidate(); go('roster', 'trades'); }
                catch (err) { fail(err); el.disabled = false; }
                break;
            }
            case 'post': {
                el.disabled = true;
                try { const p = await actions.post(state.root.querySelector('#mt-ptitle').value, state.root.querySelector('#mt-pbody').value); go('league', 'board', { post: p.id }); }
                catch (err) { fail(err); el.disabled = false; }
                break;
            }
            case 'post-del': confirmSheet('Delete this thread?', 'Its replies go with it.', 'Delete', async () => { await actions.postDelete(Number(el.dataset.id)); go('league', 'board'); }, 'danger'); break;
            case 'wo-up': case 'wo-down': {
                const i = Number(el.dataset.i), j = act === 'wo-up' ? i - 1 : i + 1, o = state.waiverOrder;
                [o[i], o[j]] = [o[j], o[i]];
                state.root.querySelector('#mt-worder').innerHTML = waiverOrderRows();
                break;
            }
            default: break;
        }
    }
    function onChange(e) {
        const el = e.target.closest('select[data-act]');
        if (!el) return;
        if (el.dataset.act === 'league') { setLeague(el.value); go('roster', '', {}, true); refresh(); }
    }
    function onKey(e) {
        if (e.key !== 'Enter') return;
        if (e.target.id === 'mt-q') { e.preventDefault(); state.root.querySelector('[data-act=search]').click(); }
        if (e.target.id === 'mt-chat-in' && !e.shiftKey) { e.preventDefault(); state.root.querySelector('[data-act=chat-send]').click(); }
    }

    // ------------------------------------------------------------------ phone render
    let renderToken = 0;
    // live scores: while an NFL game is on, the lineup and matchup redraw every 15 s (the server rescores every 15 s),
    // and once more when a game ends. Skipped while a sheet is open, a lineup move is half done, or the app is hidden.
    const LIVE_MS = 15000;
    // (shared: the desktop's My Team calls it with its own redraw)
    function liveLoop(redraw) {
        const lg = state.ctx && state.ctx.league;
        if (!lg || lg.status !== 'in_season') return;
        const tick = async () => {
            if (document.hidden || document.querySelector('.mt-sheet-back,.mtd-pm-back') || (state.lineup && state.lineup.selected != null)) return;
            const sb = await api(`/api/nfl/scoreboard?season=${lg.season}&week=${lg.current_week}`).catch(() => null);
            if (!sb) return;
            const games = sb.data || [], sig = games.map(g => `${g.id}:${g.status && g.status.state}`).join();
            const changed = state.liveSig != null && sig !== state.liveSig;
            state.liveSig = sig;
            if (changed || games.some(g => g.status && g.status.state === 'in')) redraw();
        };
        state.timers.push(setInterval(tick, LIVE_MS));
    }
    async function render(root, route, quiet = false) {
        stopTimers();
        state.root = root; state.route = route;
        root.classList.add('mt');
        if (!root.dataset.bound) {
            root.addEventListener('click', onClick);
            root.addEventListener('change', onChange);
            root.addEventListener('keydown', onKey);
            root.addEventListener('input', draftInput);
            root.dataset.bound = '1';
        }
        const mine = ++renderToken;
        if (!signedIn()) { root.innerHTML = loginView(); bindLogin(root, refresh); return; }
        if (!root.querySelector('.mt-top')) root.innerHTML = '<div class="mt-loading">Loading your league...</div>';
        else if (!quiet) { const b = root.querySelector('.mt-body'); if (b) b.classList.add('busy'); }
        try {
            const c = await context();
            const q = route.query || new URLSearchParams();
            const view = ['roster', 'matchup', 'players', 'draft', 'league'].includes(route.view) ? route.view : 'roster';
            const team = c.byId[Number(q.get('team'))] || c.myTeam || c.teams[0];
            if (!team) throw new ApiError(404, 'This league has no teams yet.');
            const [inner, standings] = await Promise.all([
                view === 'roster' ? rosterView(team, route.panel, q) : view === 'matchup' ? matchupView(team, q) : view === 'players' ? playersView(team, route.panel, q) : view === 'draft' ? draftView(q) : leagueView(team, route.panel, q),
                cached(L('/standings')).catch(() => null)]);
            if (mine !== renderToken) return;
            const st = standings && standings.divisions.flatMap(d => d.teams).find(t => t.team_id === team.id);
            root.innerHTML = shell(view, team, st, inner);
            fitText(root.querySelector('.mt-name'), 14);
            if (view === 'matchup' || (view === 'roster' && !route.panel) || (view === 'league' && !route.panel && q.get('show') === 'scoreboard')) liveLoop(() => render(state.root, state.route, true));
            if (route.panel === 'chat') { const log = root.querySelector('#mt-chat-log'); if (log) runChat(log, chatBubble, empty('No messages yet', 'Say something.')); }
            if (route.panel === 'messages') { const log = root.querySelector('#mt-chat-log[data-thread]'); if (log) runChat(log, pmBubble(state.pmWith), empty('No messages yet', 'Only the two of you see this thread.'), `/messages/${log.dataset.thread}`); }
        } catch (e) {
            if (mine !== renderToken) return;
            if (e.status === 401 || !signedIn()) { root.innerHTML = loginView('Your session ended: sign in again.'); bindLogin(root, refresh); return; }
            root.innerHTML = `<div class="mt-empty"><b>Can't load your league</b><p>${esc(e.message || e)}</p><button class="mt-btn" id="mt-retry">Try again</button> <button class="mt-btn" data-act="signout">Sign out</button></div>`;
            root.querySelector('#mt-retry').addEventListener('click', () => { state.ctx = null; invalidate(); refresh(); });
        }
    }
    function init(opts = {}) { Object.assign(cfg, opts); }

    window.FT = {
        init, render, refresh, signedIn, server, href, version: 2,
        core: {
            cfg, state, api, L, cached, invalidate, context, isCommish, isMine, inSeason, teamName, login, signOut, setLeague, signedIn, server, token, sameOrigin, ApiError, bindLogin,
            esc, one, short, injury, fieldState, injuryCode, nflLogo, nflSrc, headshot, headshotSrc, logoSrc, teamLogo, when, kickoff, record, ordinal, gameLine, actual, nflColor, nflResult, vsProj, statsFor, ICON, phi,
            SLOT_ORDER, POSITIONS, FILTERS, DAYS, TIEBREAKS, canSlot, lineupRows, canMove, movePlayer, moveTargets, rosterRoom,
            actions, addOrClaim, confirmDrop, waiverRule, txLabel, describeTx, winProb, projectedBracket, bracketData, bracketList, serverBrackets, playoffCut, matchupData,
            tradeGroups, tradeStatus, tradeVerbs, settingsData, settingsBody, toLocalInput, commonAction, playerAction, playerWhere, runChat, stopTimers, liveLoop,
            mediaHtml, attachBtn, pmBubble, uploadMedia,
            toast, fail, sheet, confirmSheet, activity, linkSheet, fitText, playerCard, playoffPicture, playoffGames, playerIcon, findPlayers, seasonMetrics, weekCharts, BAND_COL, cssVar, statParts
        }
    };
})();
