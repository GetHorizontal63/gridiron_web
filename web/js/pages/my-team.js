/* My Team, desktop: manage your team in the league from the website. Its own layout, built from the site's parts (the
   hero, the sub-header tabs, panels, data tables, segmented toggles, buttons, key/value lists, the matchup halves
   and the bracket); the league logic (sign in, lineup moves, adds, drops, claims, trades, the projected bracket) comes
   from FT.core in js/fantasy.js, shared with the phone apps.

   Routes on the hash: #/roster, #/roster/claims, #/matchup?week=5, #/players?pos=RB, #/league/board?post=3 ...
   <body data-league-server="...">: empty on the static site (the sign-in form asks for the server and remembers it),
   "same-origin" when the league server serves this page itself (it shares the server's sign-in cookie). */
(function () {
    const C = FT.core, esc = C.esc, one = C.one;
    const SERVER = document.body.dataset.leagueServer || '';
    FT.init({ prefix: '#/', playerPage: id => `../pages/players/stats.html?id=${id}`, fixedServer: SERVER === 'same-origin' ? 'same-origin' : null, defaultServer: SERVER === 'same-origin' ? '' : SERVER });
    const root = document.getElementById('mtd-root');
    const S = C.state;
    // on the field right now (his offense has the ball; a D/ST: the other team has it), in ink; inside the 20, in the site red
    const fieldCls = (pos, s) => ({ onfield: 'mtd-onfield', redzone: 'mtd-redzone' })[C.fieldState(pos, s)] || '';
    const VIEWS = [['roster', 'Roster'], ['matchup', 'Matchup'], ['players', 'Players'], ['draft', 'Draft'], ['league', 'League']];
    // the desktop menu (the same as members-app.js leagueTabs on the league server's own site): Draft only around draft time
    const TAB_LABEL = { roster: 'My Team', matchup: 'Matchup', players: 'Free Agency', draft: 'Draft', league: 'League', trades: 'Trades' };
    const draftTime = () => { const s = S.ctx && S.ctx.league && S.ctx.league.status; return s === 'predraft' || s === 'drafting'; };
    const menuTabs = view => {
        const tradesOn = view === 'roster' && /^#\/roster\/trade/.test(location.hash);
        return [['roster', 'My Team', href('roster')], ['matchup', 'Matchup', href('matchup')], ['players', 'Free Agency', href('players')],
            ...(draftTime() || view === 'draft' ? [['draft', 'Draft', href('draft')]] : []), ['league', 'League', href('league')], ['trades', 'Trades', href('roster', 'trades')]]
            .map(([k, l, u]) => ({ label: l, href: u, active: k === 'trades' ? tradesOn : k === view && !(k === 'roster' && tradesOn) }));
    };

    // ------------------------------------------------------------------ small building blocks (site classes)
    const href = (view, sub = '', params = {}) => {
        const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)).toString();
        return `#/${view}${sub ? '/' + sub : ''}${q ? '?' + q : ''}`;
    };
    const panel = (title, body, right = '', cls = '') => `<section class="panel ${cls}"><div class="panel-head"><h2 class="panel-title">${esc(title)}</h2>${right ? `<div class="mtd-head-r">${right}</div>` : ''}</div>${body}</section>`;
    const seg = (items, active, cls = '') => `<div class="seg mtd-seg ${cls}">${items.map(([key, label, link, badge]) =>
        `<button type="button" data-go="${esc(link)}" class="${key === active ? 'on' : ''}">${esc(label)}${badge ? `<em>${esc(badge)}</em>` : ''}</button>`).join('')}</div>`;
    const note = text => `<p class="mtd-note">${esc(text)}</p>`;
    const empty = (title, text = '') => `<div class="mtd-empty"><b>${esc(title)}</b>${text ? `<p>${esc(text)}</p>` : ''}</div>`;
    const kv = pairs => `<ul class="kv">${pairs.map(([k, v]) => `<li><span>${esc(k)}</span><b>${esc(v)}</b></li>`).join('')}</ul>`;
    const cols = (...w) => `<colgroup>${w.map(x => `<col style="width:${x}">`).join('')}</colgroup>`;
    const score = (actual, proj) => `<span class="mtd-score"><b>${actual == null ? '--' : one(actual)}</b><small>${proj == null ? '' : one(proj)}</small></span>`;
    const btn = (label, act, data = '', kind = 'outline') => `<button type="button" class="btn btn-${kind} mtd-btn" data-act="${act}" ${data}>${esc(label)}</button>`;
    const QB = { btn: 'btn btn-outline mtd-btn', primary: 'mtd-primary', danger: 'mtd-danger' };
    const tradeHref = (withId, pid) => href('roster', 'trade', { with: withId, get: pid });
    const teamCell = (t, sub = '') => `<span class="mtd-team">${C.teamLogo(t, 'mtd-logo')}<span><b>${esc(t.name)}</b>${sub ? `<small>${esc(sub)}</small>` : ''}</span></span>`;
    const playerCell = p => `<span class="mtd-pl">${C.headshot(p.player_id, p.nfl_team, 'mtd-head')}<span><b>${esc(p.name)}${C.injury(p.injury_status, 'mtd-inj')}</b><small>${esc(p.position || '')} · ${esc(p.nfl_team || 'FA')}</small></span></span>`;

    // ------------------------------------------------------------------ page frame: hero + sub-header tabs
    function frame(view, team, st) {
        const mine = C.isMine(team);
        // with the Members pages beside the views the tab row needs the whole bar: no crumbs then
        // on the league server's own site: the league menu every league page shares (members-app.js), same order and place
        // the menu: My Team, Matchup, Free Agency, (Draft, around draft time), League, Trades
        SITE.subHeader(SERVER === 'same-origin' && window.FFL && FFL.leagueTabs
            ? { crumbs: [], tabs: FFL.leagueTabs(view, { leagueId: S.ctx && S.ctx.leagueId, isCommish: C.isCommish(), league: S.ctx && S.ctx.league }) }
            : { crumbs: [['My Team', '#/roster'], [(TAB_LABEL[view] || view)]], tabs: menuTabs(view) });
        // the matchup names its own hero ("GABE VS MARIO", like the game center); every other view shows the team
        const h = S.nextHero || { key: 'team' + team.id + ':' + team.name + ':' + team.owner_name, title: team.name, meta: [esc(team.owner_name || ''),
            st ? `${esc(C.record(st))} · ${esc(C.ordinal(st.rank))} in ${esc(st.division || 'the league')}` : '',
            st ? `${one(st.points_for)} points for · ${one(st.points_against)} against` : ''].filter(Boolean) };
        S.nextHero = null;
        if (S.heroFor !== h.key) {
            SITE.hero({ title: h.title, size: 'short', dots: false, image: h.image || 'background-12.png', meta: h.meta });
            S.heroFor = h.key;
        }
    }
    function signOutLink() {
        // the static site has no account menu: Sign out goes in the util bar after Search, in the bar's own type
        // (the league server's own pages add theirs from site.js)
        if (SERVER === 'same-origin') return;
        const util = document.querySelector('.util-right');
        const have = document.getElementById('mtd-signout');
        if (!util || !C.signedIn()) { if (have) have.remove(); return; }
        if (have) return;
        util.insertAdjacentHTML('beforeend', '<button class="util-acct" type="button" id="mtd-signout">Sign out</button>');
        document.getElementById('mtd-signout').addEventListener('click', () =>
            C.confirmSheet('Sign out?', 'You\'ll need your email and password to sign back in.', 'Sign out', async () => { await C.signOut(); route(); }));
    }

    // ------------------------------------------------------------------ sign in
    function loginView(message = '') {
        SITE.subHeader({ crumbs: [['My Team']], tabs: [] });
        if (S.heroFor !== 'login') SITE.hero({ title: 'My Team', size: 'short', dots: false, image: 'background-12.png', meta: ['Lineups, adds and drops, waiver claims, trades and league chat'] });
        S.heroFor = 'login';
        const saved = C.server().replace(/^https?:\/\//, '');
        root.innerHTML = `<section class="panel mtd-login"><div class="panel-head"><h2 class="panel-title">Sign in</h2></div>
            <p class="mtd-lede">Sign in with your league account. You manage your own team; the commissioner also gets the league settings.</p>
            ${SERVER ? '' : `<label class="mtd-field"><span>League server</span><input id="mt-server" type="url" autocapitalize="off" spellcheck="false" placeholder="league.example.com" value="${esc(saved)}"></label>`}
            <label class="mtd-field"><span>Email</span><input id="mt-email" type="email" autocomplete="username"></label>
            <label class="mtd-field"><span>Password</span><input id="mt-pw" type="password" autocomplete="current-password"></label>
            <div class="mtd-err" id="mt-err"${message ? '' : ' hidden'}>${esc(message)}</div>
            <button class="btn btn-accent mtd-go" id="mt-go" type="button">Sign in</button>
            <p class="mtd-note">No account yet? Open the invite link from your commissioner first. Forgot your password? Your commissioner can make you a reset link.</p></section>`;
        // on the league server's own site the header (My Team, Manage League, Sign out) reads the session cookie at load
        C.bindLogin(root, SERVER === 'same-origin' ? () => location.reload() : route);
        signOutLink();
    }

    // ================================================================== ROSTER
    async function rosterView(team, sub, q) {
        const mine = C.isMine(team);
        const [trades, claims, waivers] = await Promise.all([
            mine ? C.cached(C.L(`/trades?team_id=${team.id}`)).catch(() => []) : [],
            mine ? C.cached(C.L(`/teams/${team.id}/waiver-claims`)).catch(() => []) : [],
            C.cached(C.L('/waivers')).catch(() => ({ order: [] }))]);
        const offers = trades.filter(t => t.status === 'proposed' && t.parties.some(p => p.team_id === team.id && p.response === 'pending')).length;
        const p = { team: mine ? '' : team.id };
        const pmUnread = S.ctx.myTeam || C.isCommish() ? (await C.api(C.L('/messages')).catch(() => ({ unread: 0 }))).unread : 0;
        const bar = seg([['', 'Lineup', href('roster', '', p)], ['chat', 'Chat', href('roster', 'chat', p)], ['messages', 'Messages', href('roster', 'messages'), pmUnread || ''],
            ['achievements', 'Achievements', href('roster', 'achievements', p)],
            ['news', 'News', href('roster', 'news', p)],
            ['waivers', 'Waivers', href('roster', 'waivers', p), mine ? claims.length || '' : ''],
            ...(mine ? [['trades', 'Trade Offers', href('roster', 'trades'), offers || ''], ['team', 'Edit Team', href('roster', 'team')]] : [])], sub === 'claims' ? 'waivers' : sub === 'trade' ? 'trades' : sub || '', 'mtd-full');
        const viewing = mine || !S.ctx.myTeam ? '' : `<div class="mtd-viewing"><span>Viewing ${esc(team.owner_name || team.name)}'s team</span><a class="btn btn-outline mtd-btn" href="${href('roster')}">Back to my team</a></div>`;
        const head = `<div class="mtd-bar">${bar}</div>${viewing}`;
        if (sub === 'trade') return head + tradesHost({ with: q.get('with') || '', new: 1 });
        if (sub === 'messages') return head + await messagesView(q);
        if (sub) return head + await rosterSub(sub, team, mine, waivers);
        const lg = S.ctx.league;
        const [roster, stats, week] = await Promise.all([C.api(C.L(`/teams/${team.id}/roster`)), C.api(C.L(`/teams/${team.id}/player-stats`)).catch(() => ({ players: {} })),
                                                        C.api(C.L(`/matchups?week=${lg.current_week}`)).catch(() => ({ matchups: [] }))]);
        S.lineup = { team, roster, stats: stats.players || {}, editable: mine && roster.can_edit, selected: null, M: await C.seasonMetrics().catch(() => null) };
        const game = (week.matchups || []).find(m => m.home.team_id === team.id || m.away.team_id === team.id);
        const top = game ? scoreBand(game, roster.week, week.final, `<a class="card-link" href="${href('matchup', '', { team: team.id === (S.ctx.myTeam || {}).id ? '' : team.id })}">Open the matchup</a>`) : '';
        return head + top + `<div id="mtd-lineup">${lineupPanel()}</div>`;
    }
    // ------------------------------------------------------------------ game-center parts, shared by roster, matchup and players
    const nflImg = t => t ? `<img class="gc-nfl" src="https://a.espncdn.com/i/teamlogos/nfl/500/${esc(String(t).toLowerCase() === 'was' ? 'wsh' : String(t).toLowerCase())}.png" alt="${esc(t)}" onerror="this.src='https://a.espncdn.com/i/teamlogos/leagues/500/nfl.png';this.onerror=null">` : '';
    const resCell = s => { const r = C.nflResult(s); return r.text ? `<span class="${r.cls}">${r.text}</span>` : `<span class="mtd-muted">${s && s.bye ? 'BYE' : s && s.game_state === 'pre' ? esc(C.kickoff(s.kickoff)) : '-'}</span>`; };
    const f1 = v => v == null || v === '' ? '-' : one(v);
    // the site's season numbers for a player (FP+, boom / bust share, position rank), as table cells
    const metricCells = (M, pid) => { const m = M && M.get(pid);
        if (!m) return '<td class="num">-</td><td class="num">-</td><td class="num">-</td><td class="num">-</td>';
        return `<td class="num ${m.fpp == null ? '' : m.fpp >= 100 ? 'win' : 'loss'}">${m.fpp == null ? '-' : Math.round(m.fpp)}</td><td class="num">${m.boom == null ? '-' : Math.round(m.boom * 100) + '%'}</td>
            <td class="num">${m.bust == null ? '-' : Math.round(m.bust * 100) + '%'}</td><td class="num">${m.rank ? esc(m.pos) + m.rank : '-'}</td>`; };
    // season totals from the site's numbers: points, games, value over replacement, last three games
    const extraCells = (M, pid) => { const m = M && M.get(pid);
        if (!m) return '<td class="num">-</td><td class="num">-</td><td class="num">-</td><td class="num">-</td>';
        return `<td class="num">${f1(m.total)}</td><td class="num">${m.weeks ? m.weeks.length : '-'}</td><td class="num">${f1(m.vorp)}</td><td class="num">${f1(m.last3)}</td>`; };
    const fpCell = (a, p) => `<td class="num strong ${C.vsProj(a, p)}">${a == null ? '--' : one(a)}</td>`;
    // the game center's grey scoreboard band: logo, manager, team name, the two scores
    function scoreBand(m, week, final, extra = '', prob = null) {
        const done = !!final && m.home.score != null && m.away.score != null;
        const live = !done && m.home.score != null;
        const hw = done && m.home.score > m.away.score, aw = done && m.away.score > m.home.score;
        const side = (t, right) => { const logo = C.logoSrc(S.ctx.byId[t.team_id]), o = S.ctx.byId[t.team_id] || t;
            const lg = `<div class="sb-logo">${logo ? `<img src="${esc(logo)}" alt="" onerror="this.style.visibility='hidden'">` : ''}</div>`;
            const nm = `<div class="sb-name">${esc(o.owner_name || t.owner_name || t.name)}<small>${esc(t.name)}</small></div>`;
            return `<div class="sb-team${right ? ' right' : ''}">${right ? nm + lg : lg + nm}</div>`; };
        const facts = [`Week ${week}${week > S.ctx.league.regular_season_weeks ? ' · Playoffs' : ''}`,
            prob ? `Projected ${one(prob.proj[0])} - ${one(prob.proj[1])}` : '', prob ? `Win chance ${Math.round(prob.p * 100)}% - ${100 - Math.round(prob.p * 100)}%` : ''].filter(Boolean);
        return `<section class="game-band mtd-band"><div class="band-label"><span class="pill ${live ? 'pill-accent' : 'pill-dark'}">${done ? 'Final' : live ? 'Live' : 'Upcoming'}</span>${facts.map(esc).join(' · ')}${extra ? `<span class="mtd-band-r">${extra}</span>` : ''}</div>
            <div class="scoreboard"> ${side(m.home, false)}
                <div class="sb-scores"><div class="sb-score ${hw ? 'won' : ''}">${m.home.score == null ? '--' : one(m.home.score)}</div><span class="sb-at">VS</span><div class="sb-score ${aw ? 'won' : ''}">${m.away.score == null ? '--' : one(m.away.score)}</div></div>
                ${side(m.away, true)}</div></section>`;
    }
    // the lineup, in the game center's box-score columns: slot | player | pos | NFL | opp | result | avg | proj | FP (score last, flush right)
    function lineupPanel() {
        const { roster, stats, editable, selected } = S.lineup;
        const rows = C.lineupRows(roster), dropOk = editable && C.inSeason();
        const starters = roster.entries.filter(e => !['BE', 'IR'].includes(e.slot));
        const sum = f => starters.reduce((a, e) => a + (f(stats[e.player_id] || {}) || 0), 0);
        let body = '', group = 'Starters';
        rows.forEach((r, i) => {
            const g = r.slot === 'BE' ? 'Bench' : r.slot === 'IR' ? 'Injured Reserve' : 'Starters';
            if (g !== group) {
                if (group === 'Starters') body += totalRow(sum(s => s.proj), sum(C.actual));
                body += `<tr class="group"><td colspan="14">${g}</td></tr>`; group = g;
            }
            const e = r.e, s = e ? stats[e.player_id] || {} : {};
            const target = selected != null && C.canMove(rows, selected, i);
            const cls = [i === selected ? 'mtd-sel' : '', target ? 'mtd-target' : '', selected != null && !target && i !== selected ? 'mtd-dim' : '', e ? fieldCls(e.position, s) : ''].filter(Boolean).join(' ');
            const movable = editable && (e ? !e.locked : selected != null);
            const slotBtn = `<button type="button" class="mtd-slot${movable ? '' : ' ro'}" data-act="slot" data-row="${i}"${editable ? '' : ' disabled'} title="${movable ? 'Move this player' : e && e.locked ? 'Locked: his game has started' : ''}">${esc(r.slot)}</button>`;
            body += e ? `<tr class="${cls}">
                    <td class="gc-slot">${slotBtn}</td>
                    <td class="gc-player"><span class="mtd-pc">${C.headshot(e.player_id, e.nfl_team, 'mtd-head')}<button type="button" class="mtd-nm" data-act="player" data-row="${i}">${esc(e.name)}</button>${C.injury(e.injury_status, 'mtd-inj')}${e.locked ? C.ICON.lock : ''}</span></td>
                    <td>${esc(e.position)}</td><td>${nflImg(e.nfl_team)}</td><td>${s.bye ? '<span class="mtd-muted">BYE</span>' : nflImg(s.opp_team)}</td><td>${resCell(s)}</td>
                    ${metricCells(S.lineup.M, e.player_id)}<td class="num">${f1(s.avg)}</td><td class="num">${f1(s.proj)}</td>${fpCell(C.actual(s), s.proj)}
                    <td class="mtd-actcell">${dropOk && !e.locked ? btn('Drop', 'drop', `data-row="${i}"`, 'outline mtd-danger') : ''}</td></tr>`
                : `<tr class="${cls}"><td class="gc-slot">${slotBtn}</td><td class="gc-player mtd-emptyslot">${target ? 'Move here' : 'Empty'}</td><td>-</td><td></td><td></td><td>-</td><td class="num">-</td><td class="num">-</td><td class="num">-</td><td class="num">-</td><td class="num">-</td><td class="num">-</td><td class="num">--</td><td></td></tr>`;
        });
        if (group === 'Starters') body += totalRow(sum(s => s.proj), sum(C.actual));
        const allLocked = roster.entries.length && roster.entries.every(e => e.locked);
        const help = !editable ? '' : allLocked ? note(`Every NFL game in week ${roster.week} has kicked off, so the whole lineup is locked until the league moves on to week ${roster.week + 1}.`)
            : note('Click a position to pick a player up, then click where he goes. A lock means his game has started.');
        return `<section class="panel"><div class="panel-head"><h2 class="panel-title">Week ${roster.week} Lineup</h2></div>
            <div class="table-scroll"><table class="data-table gc-box mtd-lu">${cols('64px', 'auto', '50px', '46px', '46px', '120px', '58px', '62px', '62px', '64px', '58px', '58px', '66px', '86px')}
            <thead><tr><th class="gc-slot">Slot</th><th>Player</th><th>Pos</th><th>NFL</th><th>Opp</th><th>Game</th><th class="num" title="Season FP+: points against projection, relative to the position (100 = average)">FP+</th>
                <th class="num" title="Share of projected weeks in a boom band">Boom</th><th class="num" title="Share of projected weeks in a bust band">Bust</th><th class="num">Rank</th><th class="num">Avg</th><th class="num">Proj</th><th class="num">FP</th><th></th></tr></thead>
            <tbody>${body}</tbody></table></div>${help}</section>`;
    }
    const totalRow = (proj, fp) => `<tr class="gc-total"><td class="gc-slot">Totals</td><td colspan="10"></td><td class="num">${one(proj)}</td><td class="num ${C.vsProj(fp, proj)}">${one(fp)}</td><td></td></tr>`;
    async function lineupTap(i) {
        const LU = S.lineup, rows = C.lineupRows(LU.roster), r = rows[i];
        if (!LU.editable) return;
        if (LU.selected == null) {
            if (!r.e) return;
            if (r.e.locked) { C.toast(`${r.e.name}'s game has started: he's locked in.`, true); return; }
            LU.selected = i;
        } else if (LU.selected === i) LU.selected = null;
        else if (!C.canMove(rows, LU.selected, i)) LU.selected = r.e && !r.e.locked ? i : null;
        else {
            const from = LU.selected;
            LU.selected = null;
            await moveTo(from, i);
            return;
        }
        document.getElementById('mtd-lineup').innerHTML = lineupPanel();
    }
    async function moveTo(from, to) {
        const box = document.getElementById('mtd-lineup');
        box.classList.add('mtd-busy');
        try { await C.movePlayer(S.lineup.team.id, S.lineup.roster, from, to); C.toast('Lineup saved'); } catch (e) { C.fail(e); }
        box.classList.remove('mtd-busy');
        box.innerHTML = lineupPanel();
    }
    // ------------------------------------------------------------------ desktop player modal: the site's player page
    // parts (photo hero, card row, dashboard tiles, data tables), never the phone card
    async function playerModal(p, s, buttons = []) {
        s = s || {};
        const esc = C.esc, one = C.one, PSm = window.PS, id = p.player_id;
        const [pf, games, M, hist] = await Promise.all([PSm && id > 0 ? PSm.player(id).catch(() => null) : null, PSm && id > 0 ? PSm.games().catch(() => null) : null, C.seasonMetrics().catch(() => null),
            id ? C.api(C.L(`/players/${id}/seasons`)).then(r => r.seasons || []).catch(() => []) : []]);
        const m = M && id ? M.get(id) : null;
        const bio = (pf && pf.bio) || {};
        const age = bio.birth_date ? Math.floor((Date.now() - new Date(bio.birth_date)) / (365.25 * 864e5)) : null;
        const ht = bio.height ? `${Math.floor(bio.height / 12)}'${bio.height % 12}"` : '';
        const pos = (pf && pf.pos) || p.position || '';
        const rows = pf && games ? pf.games.map(r => ({ r, g: games[r.g] })).filter(x => x.g && x.g.type !== 'PRE') : [];
        const years = [...new Set(rows.map(x => x.g.season))].sort((a, b) => b - a);
        const yr = years[0];
        const cur = rows.filter(x => x.g.season === yr).sort((a, b) => (a.g.type === 'POST') - (b.g.type === 'POST') || a.g.week - b.g.week);
        const cols = PSm && pf ? PSm.cols(pf.pos) : [];
        const val = (r, k) => typeof k === 'function' ? k(r) : PSm.n(r, k);
        const num = v => Number.isInteger(v) ? String(v) : one(v);
        const sum = (list, k) => list.reduce((a, x) => a + (Number(val(x.r, k)) || 0), 0);
        const fp = list => list.reduce((a, x) => a + (x.r.fpts || 0), 0);
        const kv = (l, v, cls = '') => `<li><span>${esc(l)}</span><b class="${cls}">${v}</b></li>`;
        const pts = C.actual(s);
        const line = C.statParts(s.line || s.last_line);
        const meta = [[pos, p.nfl_team || 'FA', age ? `Age ${age}` : '', ht, bio.weight ? `${bio.weight} lb` : ''].filter(Boolean).join(' · '),
            [bio.draft_year ? `Drafted ${bio.draft_year}${bio.draft_round ? ` Rd ${bio.draft_round}, #${bio.draft_pick}` : ''}` : bio.rookie_season ? `Undrafted · ${bio.rookie_season}` : '', bio.college].filter(Boolean).join(' · '),
            cur.length ? `${yr}: ${one(fp(cur))} fantasy pts in ${cur.length} games` : ''].filter(Boolean);
        const full = id > 0 && pf ? SITE.url(`pages/players/stats.html?id=${encodeURIComponent(id)}`) : '';
        const tools = `${buttons.map((b, i) => `<button class="btn ${b.kind === 'danger' ? 'btn-danger' : b.kind === 'primary' ? 'btn-accent' : 'btn-white'}" data-i="${i}">${esc(b.label)}</button>`).join('')}
            ${full ? `<a class="btn btn-ghost" href="${esc(full)}">Full player page</a>` : ''}<button class="mtd-pm-x" aria-label="Close">×</button>`;
        const portrait = pos !== 'D/ST' && id > 0 ? `https://a.espncdn.com/i/headshots/nfl/players/full/${encodeURIComponent(id)}.png` : '';
        const bg = SITE.url(`assets/images/hero.svg`);
        const recent = rows.slice(-6).reverse();
        const best = cur.length ? cur.reduce((b, x) => (x.r.fpts || 0) > (b.r.fpts || 0) ? x : b, cur[0]) : null;
        const hasWeek = pts != null || s.proj != null || s.avg != null || s.season_pts != null || line.length;
        const cards = [
            !hasWeek ? '' : `<div class="card"><div class="card-head"><span class="card-title">This Week</span></div><div class="card-body"><ul class="kv">
                ${kv('Score', pts == null ? '--' : one(pts), C.vsProj(pts, s.proj))}${kv('Projected', s.proj == null ? '-' : one(s.proj))}
                ${kv('Average', s.avg == null ? '-' : one(s.avg))}${kv('Season', s.season_pts == null ? '-' : one(s.season_pts))}</ul>
                ${line.length ? `<div class="mtd-pm-line"><span>${s.line ? 'This week' : `Week ${s.last_week} · ${one(s.last_pts)} pts`}</span>${line.map(x => `<b>${esc(x)}</b>`).join('')}</div>` : ''}</div></div>`,
            m ? `<div class="card"><div class="card-head"><span class="card-title">${M.season} Profile</span></div><div class="card-body"><ul class="kv">
                ${kv('FP+', m.fpp == null ? '-' : Math.round(m.fpp), m.fpp == null ? '' : m.fpp >= 100 ? 'win' : 'loss')}${kv('Boom / Bust', `${m.boom == null ? '-' : Math.round(m.boom * 100) + '%'} / ${m.bust == null ? '-' : Math.round(m.bust * 100) + '%'}`)}
                ${kv('Pos rank', m.rank ? `${esc(m.pos)}${m.rank}${m.prank ? ` (proj ${esc(m.pos)}${m.prank})` : ''}` : '-')}${kv('VORP', m.vorp == null ? '-' : one(m.vorp))}
                ${kv('Last 3', one(m.last3))}${kv('Floor / Ceiling', `${one(Math.max(0, m.avg - m.sd))} / ${one(m.avg + m.sd)}`)}</ul></div></div>` : '',
            recent.length ? `<div class="card"><div class="card-head"><span class="card-title">Recent Games</span></div><div class="card-body"><ul class="mini-list">
                ${recent.map(({ r, g }) => { const sd = PSm.side(r, g); return `<li><img src="${PSm.nflLogo(sd.opp)}" alt=""><span>${sd.home ? 'vs' : '@'} ${esc(sd.opp)}</span><span class="when">${esc(PSm.typeLabel(g))}</span><span class="res">${one(r.fpts || 0)}</span></li>`; }).join('')}</ul></div></div>` : '',
            cur.length ? `<div class="card"><div class="card-head"><span class="card-title">${yr} Season</span></div><div class="card-body"><ul class="kv">
                ${kv('Games', cur.length)}${kv('Fantasy pts', one(fp(cur)))}${kv('Per game', one(fp(cur) / cur.length))}${best ? kv('Best', `${one(best.r.fpts || 0)} vs ${esc(PSm.side(best.r, best.g).opp)}`) : ''}
                ${cols.slice(0, 3).map(([h, k]) => kv(h, num(sum(cur, k)))).join('')}</ul></div></div>` : ''].filter(Boolean);
        const idA = 'mtd-pm-a', idB = 'mtd-pm-b';
        const wc = m ? C.weekCharts(m) : null;
        const charts = wc ? `<div class="db-grid mtd-pm-grid">
            <section class="db-tile s6"><header><h3>Points by Week</h3><p>Bars coloured by FP+ band; dashed line = projection</p></header><div class="db-chart mtd-pm-chart" id="${idA}"></div></section>
            <section class="db-tile s6"><header><h3>FP+ by Week</h3><p>Standard deviations from the ${esc(m.pos)} average; shaded boom / bust bands</p></header><div class="db-chart mtd-pm-chart" id="${idB}"></div></section></div>` : '';
        const w = cols.length ? (52 / cols.length).toFixed(2) + '%' : '0%';
        const glog = cur.length ? `<div class="panel"><div class="panel-head"><h3 class="panel-title">${yr} Game Log</h3><span class="muted">Regular season + playoffs</span></div>
            <div class="table-scroll"><table class="data-table">${SITE.cols('8%', '12%', '12%', ...cols.map(() => w), '16%')}<thead><tr><th>Week</th><th>Opp</th><th>Result</th>${cols.map(([h]) => `<th class="num">${esc(h)}</th>`).join('')}<th class="num">Fantasy Pts</th></tr></thead><tbody>
            ${cur.slice().reverse().map(({ r, g }) => { const sd = PSm.side(r, g), res = sd.us == null ? '' : sd.us > sd.them ? 'W' : sd.us < sd.them ? 'L' : 'T';
                return `<tr><td>${esc(PSm.typeLabel(g))}</td><td><span class="team-cell"><img src="${PSm.nflLogo(sd.opp)}" alt=""><span>${sd.home ? 'vs' : '@'} ${esc(sd.opp)}</span></span></td><td class="${res === 'W' ? 'win' : res === 'L' ? 'loss' : ''}">${res} ${sd.us ?? ''}-${sd.them ?? ''}</td>
                ${cols.map(([, k]) => `<td class="num">${num(val(r, k))}</td>`).join('')}<td class="num"><b>${one(r.fpts || 0)}</b></td></tr>`; }).join('')}</tbody></table></div></div>` : '';
        const seasons = years.length ? `<div class="panel"><div class="panel-head"><h3 class="panel-title">Season by Season</h3><span class="muted">Regular season + playoffs</span></div>
            <div class="table-scroll"><table class="data-table">${SITE.cols('10%', '8%', ...cols.map(() => w), '15%', '15%')}<thead><tr><th>Season</th><th class="num">G</th>${cols.map(([h]) => `<th class="num">${esc(h)}</th>`).join('')}<th class="num">Fantasy Pts</th><th class="num">Per Game</th></tr></thead><tbody>
            ${years.map(y => { const list = rows.filter(x => x.g.season === y), t = fp(list);
                return `<tr><td><b>${y}</b></td><td class="num">${list.length}</td>${cols.map(([, k]) => `<td class="num">${num(sum(list, k))}</td>`).join('')}<td class="num"><b>${one(t)}</b></td><td class="num">${list.length ? one(t / list.length) : '-'}</td></tr>`; }).join('')}</tbody></table></div></div>` : '';
        // every regular season since 2011, scored with this league's rules (the server's stat history)
        const top = hist.length ? Math.max(...hist.map(x => x.avg)) : 0;
        const league = hist.length ? `<div class="panel"><div class="panel-head"><h3 class="panel-title">League Scoring by Season</h3><span class="muted">Regular season, ${hist[hist.length - 1].season} to ${hist[0].season}</span></div>
            <div class="table-scroll"><table class="data-table mtd-pm-hist">${SITE.cols('12%', '10%', '16%', '16%', '46%')}<thead><tr><th>Season</th><th class="num">G</th><th class="num">Pts</th><th class="num">Avg</th><th>Per game</th></tr></thead><tbody>
            ${hist.map(x => `<tr><td><b>${x.season}</b></td><td class="num">${x.games}</td><td class="num">${one(x.points)}</td><td class="num"><b>${one(x.avg)}</b></td>
                <td><span class="mtd-pm-bar"><i style="width:${top > 0 ? Math.max(0, x.avg) / top * 100 : 0}%"></i></span></td></tr>`).join('')}</tbody></table></div></div>` : '';
        const field = window.PF && id > 0 ? `<section class="an-section" id="mtd-pm-vs"></section><section class="an-section" id="mtd-pm-field"></section>` : '';

        const back = document.createElement('div');
        back.className = 'mtd-pm-back';
        back.innerHTML = `<div class="mtd-pm" role="dialog" aria-modal="true" aria-label="${esc(p.name)}">
            <section class="hero compact mtd-pm-hero${portrait ? ' has-portrait' : ''}" style="background-image:url('${bg}')"><div class="wrap"><div class="hero-tools mtd-pm-tools">${tools}</div>
                ${p.nfl_team ? `<div class="hero-logo"><img src="${C.nflSrc ? C.nflSrc(p.nfl_team) : ''}" alt=""></div>` : ''}
                <h1 class="hero-title"><span>${esc(p.name)}</span></h1><div class="hero-meta">${meta.map(x => `<div>${esc(x)}</div>`).join('')}</div></div>
                ${portrait ? `<img class="hero-portrait" src="${portrait}" alt="" onerror="this.remove()">` : ''}</section>
            <div class="mtd-pm-body">${cards.length ? `<div class="card-row mtd-pm-cards" style="grid-template-columns:repeat(${cards.length},minmax(0,1fr))">${cards.join('')}</div>` : ''}
                ${charts}${league}${glog}${seasons}${field}</div></div>`;
        const close = () => { back.remove(); document.removeEventListener('keydown', onKey); window.removeEventListener('hashchange', close); };
        const onKey = e => { if (e.key === 'Escape') close(); };
        document.addEventListener('keydown', onKey);
        window.addEventListener('hashchange', close);
        back.addEventListener('click', e => { if (e.target === back || e.target.closest('.mtd-pm-x')) close(); });
        back.querySelectorAll('.mtd-pm-tools button[data-i]').forEach(btn => btn.addEventListener('click', async () => {
            const b = buttons[Number(btn.dataset.i)];
            close();
            if (b.run) try { await b.run(); } catch (e) { C.fail(e); }
        }));
        document.body.appendChild(back);
        C.fitText(back.querySelector('.hero-title'), 24);
        if (wc && window.echarts) {
            const opt = f => ({ animation: false, textStyle: { fontFamily: 'Inter, sans-serif' }, ...f(C.cssVar) });
            echarts.init(back.querySelector('#' + idA)).setOption(opt(wc.pts));
            if (wc.z) echarts.init(back.querySelector('#' + idB)).setOption(opt(wc.z)); else back.querySelector('#' + idB).closest('.db-tile').remove();
        }
        if (field) {
            const info = { name: p.name, pos, career: true };       // the card: career numbers, no season picker
            PF.vsField(back.querySelector('#mtd-pm-vs'), id, info).catch(() => back.querySelector('#mtd-pm-vs').remove());
            PF.againstField(back.querySelector('#mtd-pm-field'), id, info).catch(() => back.querySelector('#mtd-pm-field').remove());
        }
        return close;
    }
    async function playerSheet(i) {
        const LU = S.lineup, rows = C.lineupRows(LU.roster), e = rows[i].e, s = LU.stats[e.player_id] || {};
        const mine = C.isMine(LU.team);
        const buttons = [];   // moves happen on the lineup itself (the slot buttons), not in the modal
        if (mine && C.inSeason() && !e.locked) buttons.push({ label: 'Drop', kind: 'danger', run: async () => { C.confirmDrop(LU.team.id, e, route); } });
        if (!mine && S.ctx.myTeam) buttons.push({ label: 'Propose trade', kind: 'primary', run: async () => { location.hash = tradeHref(LU.team.id, e.player_id); } });
        playerModal(e, s, buttons);
    }
    async function infoSheet(pid) {
        const pl = S.plist && S.plist.players[pid];
        if (pl) playerModal(pl, S.plist.stats[pid]);
    }

    // private messages: every other member of the league on the left, the open thread on the right
    async function messagesView(q) {
        const t = await C.api(C.L('/messages'));
        if (!t.threads.length) return panel('Messages', empty('Nobody else is in the league yet', 'Threads show up here once managers join.'));
        const withId = Number(q.get('with') || 0) || (t.threads[0] && t.threads[0].user_id);
        const who = t.threads.find(x => x.user_id === withId) || t.threads[0];
        S.pmWith = who;
        const list = t.threads.map(x => `<a class="mtd-thread${x.user_id === who.user_id ? ' on' : ''}${x.unread ? ' unread' : ''}" href="${href('roster', 'messages', { with: x.user_id })}">
            ${C.teamLogo(x.team || { name: x.name }, 'mtd-logo')}<span class="mtd-thread-t"><b>${esc(x.team ? x.team.name : x.name)}</b><small>${esc(x.last ? (x.last.mine ? 'You: ' : '') + x.last.body : x.team ? x.name : 'Commissioner')}</small></span>
            ${x.unread ? `<em>${x.unread}</em>` : ''}</a>`).join('');
        return `<div class="mtd-dm">${panel('Messages', `<div class="mtd-threads">${list}</div>`)}
            ${panel(who.team ? who.team.name : who.name, `<div class="mtd-chat"><div class="mtd-chat-log" id="mtd-chat-log" data-thread="${who.user_id}"><p class="mtd-note">Loading...</p></div>
                <div class="mtd-chat-box" data-composer data-to="${who.user_id}">${C.attachBtn()}<div class="mt-att" data-att hidden></div><textarea data-chat-in rows="2" maxlength="2000" placeholder="Message ${esc(who.name)}"></textarea>${btn('Send', 'chat-send', '', 'accent')}</div></div>`)}</div>`;
    }

    async function rosterSub(sub, team, mine, waivers) {
        switch (sub) {
            case 'team': {
                if (!mine) return panel('Edit Team', empty('Not your team', 'You can only edit your own team.'));
                const t = S.ctx.byId[team.id] || team;
                return `<form class="mtd-te" onsubmit="return false">` + panel('Logo', `<div class="mtd-te-logo">${C.teamLogo(t, 'mtd-te-img')}<div class="mtd-te-side">
                        <p class="mtd-note">PNG, JPEG or WebP, up to 2 MB. Square works best.</p>
                        <div class="mtd-te-btns">${btn('Upload logo', 'team-logo', `data-team="${t.id}"`, 'accent')}${t.logo ? btn('Remove', 'team-logo-reset', `data-team="${t.id}"`) : ''}</div></div></div>`)
                    + panel('Team', `<div class="mtd-te-grid">
                        <label class="mtd-field"><span>Team name</span><input data-tf="name" maxlength="40" value="${esc(t.name || '')}"></label>
                        <label class="mtd-field"><span>Abbreviation</span><input data-tf="abbrev" maxlength="5" value="${esc(t.abbrev || '')}"></label>
                        <label class="mtd-field"><span>Your name</span><input data-tf="owner_name" maxlength="40" value="${esc(t.owner_name || '')}"></label></div>
                        <div class="mtd-te-save">${btn('Save', 'team-save', `data-team="${t.id}"`, 'accent')}</div>`) + `</form>`;
            }
            case 'chat': return panel('League chat', `<div class="mtd-chat"><div class="mtd-chat-log" id="mtd-chat-log"><p class="mtd-note">Loading chat...</p></div>
                <div class="mtd-chat-box" data-composer>${C.attachBtn()}<div class="mt-att" data-att hidden></div><textarea data-chat-in rows="2" maxlength="1000" placeholder="Message the league"></textarea>${btn('Send', 'chat-send', '', 'accent')}</div></div>`);
            case 'achievements': {
                const a = await C.api(C.L(`/achievements?team_id=${team.id}`));
                const s = a.teams[0];
                if (!a.earned.length || !s) return panel('Achievements', empty('Nothing yet', 'Top scores, streaks, blowouts and more show up here as the weeks go final.'));
                return `<div class="stat-tiles mtd-tiles">${a.catalog.filter(k => s.by_key[k.key]).map(k => `<div class="stat-tile"><div class="v">${s.by_key[k.key]}</div><div class="l">${esc(k.title)}</div></div>`).join('')}</div>`
                    + panel('Earned', achTable(a.earned, false));
            }
            case 'news': {
                const n = await C.api(C.L(`/news?team_id=${team.id}`)).catch(e => ({ items: [], error: e.message }));
                return panel('Player news', n.items.length ? `<div class="mtd-news">${n.items.map(newsItem).join('')}</div>` : empty('No recent news', n.error || 'Nothing in ESPN\'s latest NFL news mentions this roster.'));
            }
            case 'trades': return tradesHost({});
            case 'claims':
            case 'waivers': {
                const myId = S.ctx.myTeam && S.ctx.myTeam.id;
                // one place for waivers: your claims beside the waiver order, then who is on waivers now
                return `<div class="mtd-cols even">` + (mine ? `<div>${await claimsView(team)}</div>` : '') + panel('Waiver priority', `<table class="data-table mtd-table">${cols('56px', 'auto')}<thead><tr><th>#</th><th>Team</th></tr></thead><tbody>
                    ${waivers.order.map(o => `<tr class="${o.team_id === myId ? 'me' : ''}"><td>${o.priority ?? '–'}</td><td>${teamCell(S.ctx.byId[o.team_id] || o, o.owner_name)}</td></tr>`).join('')}</tbody></table>`) + '</div>'
                    + panel('On waivers now', (waivers.players || []).length ? `<table class="data-table mtd-table">${cols('auto', '30%', '96px')}<thead><tr><th>Player</th><th>Clears</th><th></th></tr></thead><tbody>
                        ${waivers.players.map(pl => `<tr><td>${playerCell(pl)}</td><td>${esc(C.when(pl.available_at))}</td><td class="num">${myId && C.inSeason() ? btn('Claim', 'claim', `data-pid="${pl.player_id}" data-name="${esc(pl.name)}"`, 'accent') : ''}</td></tr>`).join('')}</tbody></table>`
                        : empty('Nobody on waivers'));
            }
            default: return empty('Not found');
        }
    }
    const newsItem = a => `<a class="mtd-news-i" ${a.link ? `href="${esc(a.link)}" target="_blank" rel="noopener"` : ''}>${a.image ? `<img src="${esc(a.image)}" alt="" loading="lazy" onerror="this.remove()">` : ''}
        <span><b>${esc(a.headline)}</b>${a.description ? `<small>${esc(a.description)}</small>` : ''}<em>${esc(C.when(a.published))}${a.players && a.players.length ? ' · ' + a.players.map(p => esc(p.name)).join(', ') : ''}</em></span></a>`;
    const achTable = (rows, withTeam = true) => `<table class="data-table mtd-table">${withTeam ? cols('70px', '28%', '26%', 'auto') : cols('70px', '30%', 'auto')}
        <thead><tr><th>Week</th>${withTeam ? '<th>Team</th>' : ''}<th>Achievement</th><th>Detail</th></tr></thead><tbody>
        ${rows.map(e => `<tr><td>${e.week}</td>${withTeam ? `<td>${esc(e.name)}</td>` : ''}<td><b>${esc(e.title)}</b></td><td>${esc(e.detail || '')}</td></tr>`).join('')}</tbody></table>`;

    async function claimsView(team) {
        const [pending, won, failed] = await Promise.all(['pending', 'won', 'failed'].map(s => C.api(C.L(`/teams/${team.id}/waiver-claims?status=${s}`)).catch(() => [])));
        S.claims = { team, pending };
        const done = [...won.map(c => ({ ...c, ok: true })), ...failed].sort((a, b) => String(b.processed_at).localeCompare(String(a.processed_at))).slice(0, 15);
        return panel('Pending claims', (pending.length ? `<table class="data-table mtd-table">${cols('64px', 'auto', '30%', '240px')}<thead><tr><th>Order</th><th>Add</th><th>Drop</th><th></th></tr></thead><tbody>
                ${pending.map((c, i) => `<tr><td>${i + 1}</td><td><b>${esc(c.add_name)}</b></td><td>${esc(c.drop_name || 'Nobody')}</td>
                <td class="num"><span class="mtd-btns end">${btn('Up', 'claim-up', `data-i="${i}"${i ? '' : ' disabled'}`)}${btn('Down', 'claim-down', `data-i="${i}"${i < pending.length - 1 ? '' : ' disabled'}`)}${btn('Cancel', 'claim-cancel', `data-id="${c.id}"`, 'outline mtd-danger')}</span></td></tr>`).join('')}</tbody></table>`
                : empty('No pending claims')))
            + (done.length ? panel('Results', `<table class="data-table mtd-table">${cols('90px', 'auto', '22%', '30%')}<thead><tr><th>Result</th><th>Player</th><th>When</th><th>Why</th></tr></thead><tbody>
                ${done.map(c => `<tr><td><b class="${c.ok ? 'mtd-win' : 'mtd-loss'}">${c.ok ? 'Won' : 'Failed'}</b></td><td>${esc(c.add_name)}</td><td>${esc(C.when(c.processed_at))}</td><td>${esc(c.reason || '')}</td></tr>`).join('')}</tbody></table>`) : '');
    }

    // ------------------------------------------------------------------ trades
    function tradeCard(t, myId) {
        const sides = t.parties.map(pt => `<div class="mtd-tr-side"><div class="mtd-tr-team"><b>${esc(C.teamName(pt.team_id))}</b><span class="pill pill-line">${esc(pt.response)}</span></div>
            <ul class="kv">${t.items.filter(i => i.to_team_id === pt.team_id).map(i => `<li><span>Gets ${esc(i.name)}</span><b>${esc(i.position || '')} ${esc(i.nfl_team || '')}</b></li>`).join('') || '<li><span>Gets nothing</span></li>'}
            ${t.drops.filter(d => d.team_id === pt.team_id).map(d => `<li class="mtd-loss"><span>Drops ${esc(d.name)}</span></li>`).join('')}</ul></div>`).join('');
        const acts = C.tradeVerbs(t, myId).map(([verb, label, kind]) => btn(label, 'trade', `data-verb="${verb}" data-id="${t.id}"`, kind === 'primary' ? 'accent' : kind === 'danger' ? 'outline mtd-danger' : 'outline'));
        return `<div class="mtd-trade"><div class="mtd-trade-h"><span class="pill pill-dark">${esc(C.tradeStatus(t))}</span><small>${esc(C.when(t.proposed_at))}</small></div>
            <div class="mtd-tr-sides">${sides}</div>${t.note ? `<p class="mtd-note">"${esc(t.note)}"</p>` : ''}${acts.length ? `<div class="mtd-btns">${acts.join('')}</div>` : ''}</div>`;
    }
    // Trades: the league's own trade page (js/members-trades.js: offers between any number of teams, drag-and-drop builder,
    // trade analysis, answers, review votes, the commissioner's approve / veto), mounted here instead of a second builder
    // the draft room's own page: a bar with Back (to the team) and the league's name, then the room
    const draftHost = () => `<div class="mtd-dpbar"><a class="mtd-dpback" href="${href('roster')}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 5l-7 7 7 7" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>Back</a>
        <b>Draft Room</b><div class="mtd-dpright"><span>${C.esc(S.ctx && S.ctx.league ? S.ctx.league.name : '')}</span>
        <button type="button" class="mtd-dpgear" aria-label="Draft settings" aria-expanded="false" title="Draft settings"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3" fill="none" stroke="currentColor" stroke-width="2"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg></button></div></div>
        <div class="gx mtd-gx mtd-draft"><div id="mtd-ffl-draft"><div class="hp-loading">Loading the draft room...</div></div></div>`;
    async function mountDraft(el) {
        if (!window.FFL || !window.FFL_DRAFT) { el.innerHTML = empty('The draft room isn\'t available here'); return; }
        const c = S.ctx;
        FFL.configure({ base: C.sameOrigin() ? '' : C.server(), token: C.sameOrigin() ? '' : C.token(),
                        ctx: { me: c.me, league: c.league, leagueId: c.leagueId, teamId: c.myTeam ? c.myTeam.id : null, isCommish: C.isCommish() } });
        el.innerHTML = '';
        const at = token;
        try { const stop = await FFL_DRAFT.room(FFL.ctx, el, { onPlayer: (p, actions) => playerModal(p, {}, actions), settingsButton: document.querySelector('.mtd-dpgear') }); if (at === token) S.draftStop = stop; else stop(); }
        catch (e) { el.innerHTML = empty('Couldn\'t load the draft room', e.message || String(e)); }
    }
    const tradesHost = o => `<div class="gx mtd-gx"><div id="head-tabs"></div><div id="mtd-ffl-trades" data-with="${esc(o.with || '')}" data-new="${o.new ? 1 : ''}"><div class="hp-loading">Loading trades...</div></div></div>`;
    async function mountTrades(el) {
        if (!window.FFL || !window.FFL_TRADES) { el.innerHTML = empty('Trades aren\'t available here'); return; }
        const c = S.ctx;
        FFL.configure({ base: C.sameOrigin() ? '' : C.server(), token: C.sameOrigin() ? '' : C.token(),
                        ctx: { me: c.me, league: c.league, leagueId: c.leagueId, teamId: c.myTeam ? c.myTeam.id : null, isCommish: C.isCommish() } });
        try { await FFL_TRADES.render(FFL.ctx, el, { with: el.dataset.with || null, new: el.dataset.new || null }); }
        catch (e) { el.innerHTML = empty('Couldn\'t load trades', e.message || String(e)); }
    }
    async function tradesView(team) {
        const g = await C.tradeGroups(team);
        const list = ts => ts.map(t => tradeCard(t, team.id)).join('');
        return panel('Waiting on you', g.waiting.length ? list(g.waiting) : empty('No offers waiting'), `<a class="btn btn-accent mtd-btn" href="${href('roster', 'trade')}">Propose a trade</a>`)
            + (g.sent.length ? panel('Sent', list(g.sent)) : '')
            + panel('League trades in review', g.review.length ? list(g.review) : empty('Nothing in review'))
            + (g.past.length ? panel('History', list(g.past)) : '');
    }
    async function tradeBuilder(q) {
        const c = S.ctx, mine = c.myTeam;
        if (!mine) return panel('Propose a trade', empty('You don\'t have a team', 'Only managers can propose trades.'));
        const withId = Number(q.get('with')) || 0;
        const pick = `<label class="mtd-field inline"><span>Trade with</span><select class="select" data-act="trade-with"><option value="">Pick a team</option>${c.teams.filter(t => t.id !== mine.id).map(t => `<option value="${t.id}"${t.id === withId ? ' selected' : ''}>${esc(t.name)}</option>`).join('')}</select></label>`;
        if (!withId) return panel('Propose a trade', pick);
        const [a, b] = await Promise.all([C.api(C.L(`/teams/${mine.id}/roster`)), C.api(C.L(`/teams/${withId}/roster`))]);
        const get = Number(q.get('get')) || 0;
        const list = (r, name, pre, title) => `<div><h3 class="mtd-h3">${esc(title)}</h3><table class="data-table mtd-table">${cols('44px', 'auto', '70px')}<tbody>
            ${r.entries.slice().sort((x, y) => C.SLOT_ORDER.indexOf(x.slot) - C.SLOT_ORDER.indexOf(y.slot)).map(e => `<tr><td><input type="checkbox" class="mtd-check" name="${name}" value="${e.player_id}"${e.player_id === pre ? ' checked' : ''}></td>
                <td>${playerCell(e)}</td><td>${esc(e.slot)}</td></tr>`).join('')}</tbody></table></div>`;
        return panel('Propose a trade', pick + `<div class="mtd-cols even">${list(a, 'give', 0, 'You give')}${list(b, 'get', get, `You get from ${C.teamName(withId)}`)}</div>
            <label class="mtd-field"><span>Note (optional)</span><input id="mtd-tnote" maxlength="300" placeholder="Make your pitch"></label>
            <div class="mtd-btns">${btn('Send offer', 'trade-send', `data-with="${withId}"`, 'accent')}</div>`);
    }

    // ================================================================== MATCHUP (starters only)
    async function matchupView(team, q) {
        const lg = S.ctx.league;
        // the matchup is always this week's: other weeks live on the scoreboard
        const week = lg.current_week || 1;
        const data = await C.api(C.L(`/matchups?week=${week}`)).catch(() => ({ matchups: [] }));
        // playoff weeks come from the bracket picture when the server has no games for them (as on the phone)
        const games = data.matchups && data.matchups.length ? data.matchups : week > lg.regular_season_weeks ? await C.playoffGames(week) : [];
        if (!(data.matchups && data.matchups.length) && games.length) data.final = games.every(g => g.final);
        const focusId = Number(q.get('team')) || team.id;
        // All games: this season's schedule, any week, live for the current one (Scores or Win probability)
        const allGames = href('matchup', '', { m: 'all' });
        const show = q.get('m') === 'all' ? null : (games.find(m => m.home.team_id === focusId || m.away.team_id === focusId) || null);
        const pick = seg([['all', 'All games', allGames], ...games.map(m => [String(m.id), `${m.home.abbrev || ''} v ${m.away.abbrev || ''}`, href('matchup', '', { team: m.home.team_id })])], show ? String(show.id) : 'all', 'mtd-full');
        const bar = `<div class="mtd-bar">${pick}</div>`;
        if (!show) return bar + await scheduleView(q);
        const d = await C.matchupData(show, week, data.final);
        const own = t => (S.ctx.byId[t.team_id] || {}).owner_name || t.owner_name || t.name;
        S.nextHero = { key: `mu${show.id}`, title: `${own(show.home)} vs ${own(show.away)}`, image: 'background-10.png',
                       meta: [`${esc(S.ctx.league.season)} · Week ${week}`, `${esc(show.home.name)} vs ${esc(show.away.name)}`] };
        const band = scoreBand(show, week, data.final, '', d.prob);
        if (!d.scored) return bar + band + panel('Team Rosters', note('This week hasn\'t started yet. Starters show here once it does.'));
        if (!d.hs || !d.as) return bar + band + panel('Team Rosters', note(data.live_error || 'Scores aren\'t available right now.'));
        // a starter's points, once his game has kicked off
        const pts = (p, stats) => { const s = stats[p.player_id] || {}; return s.game_state && s.game_state === 'pre' ? null : p.points; };
        // Top Performers: the six best starters in this matchup, as on the game center
        const all = [...d.hs.starters.map(p => ({ p, s: d.hp[p.player_id] || {}, by: own(show.home), v: pts(p, d.hp) })),
                     ...d.as.starters.map(p => ({ p, s: d.ap[p.player_id] || {}, by: own(show.away), v: pts(p, d.ap) }))].filter(x => x.v != null);
        const top = all.sort((a, b) => b.v - a.v).slice(0, 6);
        const shot = p => p.player_id > 0 ? C.headshotSrc(p.player_id) : `https://a.espncdn.com/i/teamlogos/nfl/500/${esc(String(p.nfl_team || 'nfl').toLowerCase())}.png`;
        const perf = top.length ? `<section class="fp-section mtd-fp"><div class="fp-intro"><div class="eyebrow">Week ${week}</div><h2 class="section-title">Top<br>Performers</h2>
                <p class="section-copy">The six best starters in this matchup so far.</p></div>
            <div class="fp-grid">${top.map(x => `<div class="fp-row"><span class="fp-shot"><img src="${shot(x.p)}" alt="" onerror="this.src='https://a.espncdn.com/i/teamlogos/leagues/500/nfl.png';this.onerror=null"></span>
                <span class="fp-who"><b>${esc(x.p.name)}</b><small>${esc(x.p.position || '')} · ${esc(x.by)}</small><em class="fp-line">${esc(x.s.line || C.gameLine(x.s))}</em></span>
                <span class="fp-num">${one(x.v)}</span></div>`).join('')}</div></section>` : '';
        // Team Rosters: the game center's mirrored box score, starters only
        const cells = (p, stats, side) => {
            const s = p ? stats[p.player_id] || {} : {}, v = p ? pts(p, stats) : null, f = p ? fieldCls(p.position, s) : '';
            const list = [`<td class="gc-player">${p ? esc(p.name) : '-'}</td>`, `<td>${p ? esc(p.position || '') : '-'}</td>`, `<td>${p ? nflImg(p.nfl_team) : ''}</td>`,
                          `<td>${p && !s.bye ? nflImg(s.opp_team) : ''}</td>`, `<td>${p ? resCell(s) : '-'}</td>`, `<td class="num">${p ? f1(s.proj) : '-'}</td>`,
                          `<td class="num strong ${p ? C.vsProj(v, s.proj) : ''}">${p ? (v == null ? '--' : one(v)) : '-'}</td>`];
            // the highlight runs across his half of the row, its bar on the outside edge
            const marked = f ? list.map((td, i) => td.replace(/^<td( class="([^"]*)")?/, (m0, _a, c) => `<td class="${[c, f, i === 0 ? `mtd-fedge mtd-f${side}` : ''].filter(Boolean).join(' ')}"`)) : list;
            return side === 'home' ? marked.join('') : marked.reverse().join('');
        };
        const slotCells = (slot, won = '') => `<td class="gc-arw">${won === 'home' ? C.ICON.left || '&#9664;' : ''}</td><td class="gc-slot">${esc(slot)}</td><td class="gc-arw">${won === 'away' ? C.ICON.right || '&#9654;' : ''}</td>`;
        let rows = '', hp = 0, hf = 0, ap = 0, af = 0;
        d.rows.forEach(([slot, l, r]) => {
            const lv = l ? pts(l, d.hp) : null, rv = r ? pts(r, d.ap) : null;
            const won = lv == null || rv == null || lv === rv ? '' : lv > rv ? 'home' : 'away';
            hp += l ? (d.hp[l.player_id] || {}).proj || 0 : 0; hf += lv || 0; ap += r ? (d.ap[r.player_id] || {}).proj || 0 : 0; af += rv || 0;
            rows += `<tr>${cells(l, d.hp, 'home')}${slotCells(slot, won)}${cells(r, d.ap, 'away')}</tr>`;
        });
        rows += `<tr class="gc-total"><td colspan="5"></td><td class="num">${one(hp)}</td><td class="num ${C.vsProj(hf, hp)}">${one(hf)}</td>${slotCells('Totals')}
            <td class="num ${C.vsProj(af, ap)}">${one(af)}</td><td class="num">${one(ap)}</td><td colspan="5"></td></tr>`;
        const logo = t => { const src = C.logoSrc(S.ctx.byId[t.team_id]); return src ? `<img src="${esc(src)}" alt="" onerror="this.remove()">` : ''; };
        const head = `<thead><tr><th>Player</th><th>Pos</th><th>NFL</th><th>Opp</th><th>Result</th><th class="num">Proj</th><th class="num">FP</th>
            <th class="gc-arw"></th><th class="gc-slot">Pos</th><th class="gc-arw"></th><th class="num">FP</th><th class="num">Proj</th><th>Result</th><th>Opp</th><th>NFL</th><th>Pos</th><th class="r">Player</th></tr></thead>`;
        const box = `<section class="panel"><h3 class="panel-title" style="margin-bottom:14px">Team Rosters</h3>
            <div class="gc-teams"><a href="${href('roster', '', { team: show.home.team_id === (S.ctx.myTeam || {}).id ? '' : show.home.team_id })}">${logo(show.home)}${esc(own(show.home))}</a><span>Starters</span>
                <a class="r" href="${href('roster', '', { team: show.away.team_id === (S.ctx.myTeam || {}).id ? '' : show.away.team_id })}">${esc(own(show.away))}${logo(show.away)}</a></div>
            <div class="table-scroll"><table class="data-table gc-box" style="min-width:1050px">${cols('14%', '4%', '3.5%', '3.5%', '9.5%', '5%', '5.5%', '2.5%', '5%', '2.5%', '5.5%', '5%', '9.5%', '3.5%', '3.5%', '4%', '14%')}
            ${head}<tbody>${rows}</tbody></table></div></section>`;
        // Roster: Summary (Top Performers + the mirrored box score) or Detailed (every player on both rosters as a card:
        // portrait, slot, stat line, fantasy points; starters then bench)
        const rv = q.get('rv') === 'detailed' ? 'detailed' : 'summary';
        const keep = { team: q.get('team') || '' };
        const toggle = `<div class="mtd-rtoggle"><span class="mtd-rtoggle-l">Roster</span>${seg([['summary', 'Summary', href('matchup', '', keep)], ['detailed', 'Detailed', href('matchup', '', { ...keep, rv: 'detailed' })]], rv)}</div>`;
        const around = games.length > 1 ? panel('Around the league', matchGrid(games.filter(m => m.id !== show.id))) : '';
        if (rv === 'summary') return bar + band + toggle + perf + box + around;
        const card = (p, stats) => { const st = stats[p.player_id] || {}, v = pts(p, stats);
            return `<div class="fp-row mtd-det-row ${fieldCls(p.position, st)}"><span class="fp-shot"><img src="${shot(p)}" alt="" onerror="this.src='https://a.espncdn.com/i/teamlogos/leagues/500/nfl.png';this.onerror=null"></span>
                <span class="fp-who"><b>${esc(p.name)}</b><small>${esc(p.slot)} · ${esc(p.position || '')} · ${esc(p.nfl_team || 'FA')}</small><em class="fp-line">${esc(st.line || C.gameLine(st) || '')}</em></span>
                <span class="fp-num ${C.vsProj(v, st.proj)}">${v == null ? '--' : one(v)}<small>${st.proj == null ? '' : `proj ${one(st.proj)}`}</small></span></div>`; };
        const column = (t, sc, stats) => `<div class="mtd-det-col"><div class="mtd-det-h">${logo(t)}<b>${esc(t.name)}</b><span>${one(sc.total)}</span></div>
            <div class="mtd-det-g">Starters</div>${sc.starters.map(p => card(p, stats)).join('')}
            ${(sc.bench || []).length ? `<div class="mtd-det-g">Bench</div><div class="mtd-det-bench">${sc.bench.map(p => card(p, stats)).join('')}</div>` : ''}</div>`;
        const det = `<section class="panel mtd-det">${column(show.home, d.hs, d.hp)}${column(show.away, d.as, d.ap)}</section>`;
        return bar + band + toggle + det + around;
    }
    // ------------------------------------------------------------------ the season's schedule (Matchup > All games)
    // From the league server only: week summary tiles, then a card per game with each
    // side's record going in, top starter, projection and weekly rank. Win probability: each game's chance over time,
    // rebuilt from its scoring plays (the matchup timeline) and every starter's projection and kickoff.
    const colorCache = {};
    function logoColor(src) {
        if (!src) return Promise.resolve(null);
        return colorCache[src] || (colorCache[src] = new Promise(res => {
            const img = new Image(); img.crossOrigin = 'anonymous';
            img.onload = () => { try {
                const cv = document.createElement('canvas'); cv.width = cv.height = 48;
                const cx = cv.getContext('2d', { willReadFrequently: true }); cx.drawImage(img, 0, 0, 48, 48);
                const d = cx.getImageData(0, 0, 48, 48).data, bins = Array.from({ length: 24 }, () => ({ w: 0, r: 0, g: 0, b: 0 }));
                for (let i = 0; i < d.length; i += 4) {
                    if (d[i + 3] < 200) continue;
                    const r = d[i] / 255, g = d[i + 1] / 255, c = d[i + 2] / 255, mx = Math.max(r, g, c), mn = Math.min(r, g, c), l = (mx + mn) / 2;
                    const sat = mx === mn ? 0 : (mx - mn) / (1 - Math.abs(2 * l - 1));
                    if (sat < 0.28 || l < 0.12 || l > 0.88) continue;
                    let h = mx === r ? ((g - c) / (mx - mn)) % 6 : mx === g ? (c - r) / (mx - mn) + 2 : (r - g) / (mx - mn) + 4;
                    h = ((h * 60) + 360) % 360;
                    const wt = h >= 12 && h <= 45 && l > 0.45 ? sat * 0.25 : sat;
                    const bin = bins[Math.floor(h / 15) % 24]; bin.w += wt; bin.r += d[i] * wt; bin.g += d[i + 1] * wt; bin.b += d[i + 2] * wt;
                }
                const best = bins.reduce((m, x) => x.w > m.w ? x : m, bins[0]);
                res(best.w <= 35 ? null : '#' + [best.r, best.g, best.b].map(v => Math.round(v / best.w).toString(16).padStart(2, '0')).join(''));
            } catch (_) { res(null); } };
            img.onerror = () => res(null);
            img.src = src;
        }));
    }
    // Win probability on game time: the week's windows (TNF, 1300, 1630, SNF, MNF ...) one after another, 60 game
    // minutes each. At x, each starter has the share of his projection his game still has to play (his window's
    // progress at x, never past where his game really is), on top of the points his side has at x.
    function wpModel(tl) {
        const B = tl.block || 60, games = Object.fromEntries((tl.games || []).map(g => [g.id, g]));
        const reach = g => g.window == null ? 0 : g.window * B + (g.state === 'pre' ? 0 : g.minute);
        const now = Math.max(0, ...(tl.games || []).filter(g => g.state !== 'pre').map(reach));
        const side = s => {
            const ev = (s.events || []).filter(e => e.x != null).sort((x, y) => x.x - y.x);
            let run = 0; const steps = ev.map(e => [e.x, run = Math.round((run + (e.delta || 0)) * 100) / 100]);
            return { steps, starters: (s.starters || []).map(p => ({ proj: p.proj || 0, g: games[p.game_id] })) };
        };
        const H = side(tl.sides.home), A = side(tl.sides.away);
        const at = (S, x) => {
            let score = 0; for (const [sx, v] of S.steps) { if (sx <= x) score = v; else break; }
            let mean = score, v = 9;
            for (const p of S.starters) {
                if (!p.g || p.g.window == null) continue;                        // bye or no game: nothing left to come
                const played = Math.min(Math.max(0, x - p.g.window * B), p.g.state === 'post' ? B : p.g.state === 'pre' ? 0 : p.g.minute);
                const left = 1 - Math.min(B, Math.max(0, played)) / B;
                mean += left * p.proj; v += left * 64;
            }
            return { mean, v };
        };
        const wp = x => { const h = at(H, x), a = at(A, x); return Math.round(C.phi((h.mean - a.mean) / Math.sqrt(h.v + a.v)) * 1000) / 10; };
        return { B, now, wp, steps: [...H.steps, ...A.steps].map(s => s[0]), end: (tl.windows || []).length * B };
    }
    function wpSeries(tl, final, result) {
        if (!tl || !(tl.windows || []).length) return null;
        const M = wpModel(tl), last = final ? M.end : M.now;
        const xs = new Set([0, last]);
        for (let x = 0; x < last; x += 3) xs.add(x);
        M.steps.forEach(x => { if (x <= last) xs.add(x); });
        const pts = [...xs].sort((a, b) => a - b).map(x => [x, M.wp(x)]);
        if (final && result != null) pts[pts.length - 1] = [M.end, result * 100];
        return { ...M, pts };
    }

    async function scheduleView(q) {
        const c = S.ctx, lg = c.league, myId = c.myTeam && c.myTeam.id;
        const lastWeek = Math.max(lg.regular_season_weeks || 1, lg.current_week || 1);
        const week = Math.min(Number(q.get('week')) || lg.current_week || 1, lastWeek);
        const mode = q.get('view') === 'wp' ? 'wp' : 'scores';
        const [data, sched] = await Promise.all([
            C.api(C.L(`/matchups?week=${week}`)).catch(() => ({ matchups: [] })),
            C.cached(C.L('/schedule')).catch(() => ({ matchups: [] }))]);
        const games = data.matchups && data.matchups.length ? data.matchups : week > lg.regular_season_weeks ? await C.playoffGames(week) : [];
        const started = week <= (lg.current_week || 0);
        const final = !!data.final;
        // each game's timeline (scoring plays, starters, projections, kickoffs) and each team's starters' points
        const real = games.filter(g => Number.isInteger(g.id));
        const [tls, scores] = await Promise.all([
            // the first timeline records the week's plays if the server hasn't yet; the rest then read them together
            (async () => { if (!started || !real.length) return real.map(() => null);
                const tl = g => C.api(C.L(`/matchups/${g.id}/timeline`)).catch(() => null);
                const first = await tl(real[0]); return [first, ...await Promise.all(real.slice(1).map(tl))]; })(),
            Promise.all(real.flatMap(g => [g.home.team_id, g.away.team_id]).map(id => started ? C.api(C.L(`/teams/${id}/score?week=${week}`)).catch(() => null) : null))]);
        const tlOf = Object.fromEntries(real.map((g, i) => [g.id, tls[i]]));
        const scoreOf = Object.fromEntries(real.flatMap(g => [g.home.team_id, g.away.team_id]).map((id, i) => [id, scores[i]]));
        // record going into the week (regular season games already decided)
        const recOf = id => { let w = 0, l = 0, t = 0;
            for (const m of sched.matchups || []) { if (m.week >= week || m.phase && m.phase !== 'regular' || m.home.score == null || m.away.score == null) continue;
                const me = m.home.team_id === id ? m.home : m.away.team_id === id ? m.away : null; if (!me) continue;
                const them = me === m.home ? m.away : m.home; if (me.score > them.score) w++; else if (me.score < them.score) l++; else t++; }
            return t ? `${w}-${l}-${t}` : `${w}-${l}`; };
        const all = games.flatMap(g => [g.home, g.away]).filter(s => s.score != null);
        const rankOf = id => { const me = all.find(s => s.team_id === id); return me ? 1 + all.filter(s => s.score > me.score).length : null; };
        const projOf = (g, side) => { const tl = tlOf[g.id]; const st = tl && tl.sides[side] ? tl.sides[side].starters : [];
            const v = st.reduce((a, p) => a + (p.proj || 0), 0); return st.some(p => p.proj != null) ? v : null; };
        const logo = t => { const src = C.logoSrc(c.byId[t.team_id] || t); return src ? `<img src="${esc(src)}" alt="" onerror="this.style.visibility='hidden'">` : '<span class="mtd-nologo"></span>'; };
        const teamsThisWeek = games.length * 2;
        const teamRow = (g, side, won) => {
            const t = g[side], sc = scoreOf[t.team_id], top = sc && sc.starters ? sc.starters.slice().sort((a, b) => b.points - a.points)[0] : null;
            const pr = projOf(g, side), rk = rankOf(t.team_id);
            return `<div class="sc-team${won ? ' won' : ''}${t.team_id === myId ? ' mtd-me' : ''}">${logo(t)}
                <div class="sc-who"><a class="mgr-link" href="${href('roster', '', { team: t.team_id === myId ? '' : t.team_id })}">${esc(t.name)}</a><small>${esc(t.owner_name || (c.byId[t.team_id] || {}).owner_name || '')} · ${recOf(t.team_id)}</small></div>
                <div class="sc-top">${top && top.points ? `<b>${esc(top.name)}</b><small>${esc(top.position || '')} · ${one(top.points)} pts</small>` : '<small>-</small>'}</div>
                <div class="sc-proj"><b>${pr == null ? '-' : one(pr)}</b><small>Proj</small></div>
                <div class="sc-rank"><b>${rk ? `#${rk}` : '-'}</b><small>of ${teamsThisWeek}</small></div>
                <div class="sc-score">${t.score == null ? '-' : one(t.score)}</div></div>`;
        };
        const state = g => { const done = final && g.home.score != null && g.away.score != null;
            return { done, live: !done && started && week === lg.current_week, hw: done && g.home.score > g.away.score, aw: done && g.away.score > g.home.score }; };
        const head = (g, st) => { const h = projOf(g, 'home'), a = projOf(g, 'away');
            const upset = st.done && h != null && a != null && ((h >= a && st.aw) || (a > h && st.hw));
            return `<div class="sc-head"><span class="pill ${st.done ? 'pill-dark' : 'pill-accent'}">${st.done ? 'Final' : st.live ? 'Live' : 'Upcoming'}</span>
                <span>${esc(g.division || (week > lg.regular_season_weeks ? 'Playoffs' : `Week ${week}`))}</span>${st.done ? `<span>Margin ${one(Math.abs(g.home.score - g.away.score))}</span>` : ''}
                ${upset ? '<span class="sc-upset">Upset</span>' : ''}${week === lg.current_week && g.home.team_id ? `<a class="sc-open" href="${href('matchup', '', { team: g.home.team_id })}">Open matchup →</a>` : ''}</div>`; };
        // the header: week title, then the Scores / Win probability toggle left of the season and week pickers
        const seasons = [Number(lg.season)];                  // the league server's own season
        const tools = `<div class="section-tools mtd-sched-tools">${seg([['scores', 'Scores', href('matchup', '', { m: 'all', week })], ['wp', 'Win probability', href('matchup', '', { m: 'all', week, view: 'wp' })]], mode)}
            <select class="select" data-act="sched-season">${seasons.map(y => `<option value="${y}"${y === Number(lg.season) ? ' selected' : ''}>${y} season</option>`).join('')}</select>
            <select class="select" data-act="sched-week" data-view="${mode === 'wp' ? 'wp' : ''}">${Array.from({ length: lastWeek }, (_, i) => i + 1).map(w => `<option value="${w}"${w === week ? ' selected' : ''}>Week ${w}</option>`).join('')}</select></div>`;
        const top = `<div class="panel-head mtd-sched-head"><div><div class="eyebrow">${esc(lg.season)} ${week > lg.regular_season_weeks ? 'playoffs' : 'regular season'}${week === lg.current_week ? ' · this week' : ''}</div>
            <h2 class="section-title">Week ${week}</h2></div>${tools}</div>`;
        if (!games.length) return top + empty('No games this week');
        if (mode === 'scores') {
            const sc = games.filter(g => g.home.score != null).flatMap(g => [{ n: g.home.name, v: g.home.score }, { n: g.away.name, v: g.away.score }]);
            const hi = sc.reduce((m, x) => !m || x.v > m.v ? x : m, null), lo = sc.reduce((m, x) => !m || x.v < m.v ? x : m, null);
            const close = games.filter(g => g.home.score != null && g.away.score != null).reduce((m, g) => !m || Math.abs(g.home.score - g.away.score) < Math.abs(m.home.score - m.away.score) ? g : m, null);
            const avg = sc.length ? sc.reduce((t, x) => t + x.v, 0) / sc.length : null;
            const tile = (v, l, s2 = '') => `<div class="stat-tile"><div class="v">${v}</div><div class="l">${l}</div>${s2 ? `<div class="s">${esc(s2)}</div>` : ''}</div>`;
            const tiles = sc.length ? `<div class="stat-tiles tiles-4">${tile(one(hi.v), 'High score', hi.n)}${tile(one(lo.v), 'Low score', lo.n)}${tile(one(avg), final ? 'League average' : 'League average so far', `${sc.length} teams`)}
                ${close ? tile(one(Math.abs(close.home.score - close.away.score)), 'Closest game', `${close.home.abbrev || close.home.name} v ${close.away.abbrev || close.away.name}`) : ''}</div>` : '';
            return top + tiles + `<div class="sc-grid">${games.map(g => { const st = state(g); return `<div class="sc-card">${head(g, st)}${teamRow(g, 'home', st.hw)}${teamRow(g, 'away', st.aw)}</div>`; }).join('')}</div>`;
        }
        // win probability: one chart per game, home's chance on game time (logo colours: home above 50%, away below)
        const charts = [];
        const cards = games.map((g, i) => {
            const st = state(g), tl = tlOf[g.id];
            const res = st.done ? (st.hw ? 1 : st.aw ? 0 : 0.5) : null;
            const ser = tl ? wpSeries(tl, st.done, res) : null;
            const nowP = ser ? ser.pts[ser.pts.length - 1][1] : null;
            const side = (t, p, right) => `<div class="mtd-wp-side${right ? ' right' : ''}${t.team_id === myId ? ' mtd-me' : ''}">${logo(t)}<span class="mtd-wp-nm"><b>${esc(t.name)}</b><small>${esc(t.owner_name || '')} · ${recOf(t.team_id)}</small></span>
                <span class="mtd-wp-pct">${p == null ? '-' : `${Math.round(p)}%`}</span><span class="mtd-wp-sc">${t.score == null ? '-' : one(t.score)}</span></div>`;
            const id = `mtd-wp-${i}`;
            if (ser) charts.push({ id, g, ser, tl });
            return `<div class="sc-card mtd-wp-card">${head(g, st)}<div class="mtd-wp-teams">${side(g.home, nowP, false)}${side(g.away, nowP == null ? null : 100 - nowP, true)}</div>
                ${ser ? `<div class="mtd-wp-chart" id="${id}"></div>` : `<div class="mtd-wp-pre">${started ? 'Game data unavailable right now' : 'Upcoming'}</div>`}</div>`;
        });
        S.afterRender = host => { if (!window.echarts) return;
            const v = k => getComputedStyle(document.documentElement).getPropertyValue(k).trim();
            charts.forEach(async ({ id, g, ser, tl }) => {
                const el = host.querySelector('#' + id); if (!el) return;
                const [hc, ac] = await Promise.all([g.home, g.away].map(t => logoColor(C.logoSrc(c.byId[t.team_id] || t))));
                const home = hc || v('--ink'), away = ac && ac !== hc ? ac : v('--muted');
                const B = ser.B, W = tl.windows;
                const where = x => { const w = Math.min(W.length - 1, Math.floor(x / B)), m = x - w * B, q = Math.min(4, Math.floor(m / 15) + 1);
                    const left = Math.max(0, q * 15 - m), mm = Math.floor(left), ss = Math.round((left - mm) * 60);
                    return `${W[w].label} · Q${q} ${mm}:${String(ss === 60 ? 0 : ss).padStart(2, '0')}`; };
                // each window a band with its name on top; quarters along the axis
                const bands = W.map((w, i) => [{ xAxis: i * B, name: w.label, itemStyle: { color: i % 2 ? 'rgba(127,127,127,.07)' : 'rgba(0,0,0,0)' } }, { xAxis: (i + 1) * B }]);
                echarts.init(el).setOption({ animation: false, grid: { left: 40, right: 12, top: 22, bottom: 24 },
                    tooltip: { trigger: 'axis', formatter: ps => { const [x, p] = ps[ps.length - 1].value; return `${esc(where(x))}<br>${esc(g.home.abbrev || g.home.name)} ${one(p)}% · ${esc(g.away.abbrev || g.away.name)} ${one(100 - p)}%`; } },
                    xAxis: { type: 'value', min: 0, max: ser.end, interval: 15, axisLabel: { color: v('--muted'), fontSize: 9, formatter: x => x >= ser.end ? '' : `Q${Math.floor((x % B) / 15) + 1}` },
                             axisTick: { show: false }, axisLine: { lineStyle: { color: v('--line') } }, splitLine: { show: true, interval: 0, lineStyle: { color: v('--line'), opacity: .5 } } },
                    yAxis: { type: 'value', min: 0, max: 100, interval: 25, axisLabel: { color: v('--muted'), fontSize: 10, formatter: x => `${x}%` }, splitLine: { lineStyle: { color: v('--line') } } },
                    series: [{ type: 'line', data: ser.pts.map(([x, p]) => [x, Math.max(p, 50)]), showSymbol: false, silent: true, lineStyle: { width: 0 }, areaStyle: { origin: 50, color: home, opacity: 0.3 }, tooltip: { show: false },
                               markArea: { silent: true, label: { show: true, position: 'insideTop', color: v('--muted'), fontSize: 10, fontWeight: 700, offset: [0, -18] }, data: bands } },
                             { type: 'line', data: ser.pts.map(([x, p]) => [x, Math.min(p, 50)]), showSymbol: false, silent: true, lineStyle: { width: 0 }, areaStyle: { origin: 50, color: away, opacity: 0.3 }, tooltip: { show: false } },
                             { type: 'line', data: ser.pts, showSymbol: ser.pts.length < 3, symbolSize: 6, lineStyle: { width: 2, color: v('--ink') }, itemStyle: { color: v('--ink') }, z: 3 }] });
            });
        };
        return top + `<div class="sc-grid mtd-wp-grid">${cards.join('')}</div>`;
    }

    function matchGrid(games) {
        const myId = S.ctx.myTeam && S.ctx.myTeam.id;
        return `<div class="mtd-matches">${games.map(m => {
            const done = m.home.score != null && m.away.score != null;
            const line = (s, won) => { const logo = C.logoSrc(S.ctx.byId[s.team_id]);
                return `<div class="${won ? 'w' : ''}${s.team_id === myId ? ' mtd-me' : ''}">${logo ? `<img src="${esc(logo)}" alt="" onerror="this.style.visibility='hidden'">` : '<span></span>'}
                <span class="mtd-mname">${esc(s.name)}</span><span class="s">${s.score == null ? '--' : one(s.score)}</span></div>`; };
            return `<div class="match">${line(m.home, done && m.home.score > m.away.score)}${line(m.away, done && m.away.score > m.home.score)}
                ${Number(m.week) === S.ctx.league.current_week && m.home.team_id ? `<a class="match-open" href="${href('matchup', '', { team: m.home.team_id })}">Open matchup</a>` : ''}</div>`;
        }).join('')}</div>`;
    }

    // ================================================================== PLAYERS
    async function playersView(team, q) {
        const pos = q.get('pos') || '', st = ['available', 'free', 'rostered'].includes(q.get('state')) ? q.get('state') : 'available', text = q.get('q') || '', page = Number(q.get('page')) || 0;
        // ranked by this season's points when the site's numbers are on hand (best of the pool first), else A-Z
        const { list, M } = await C.findPlayers({ pos, st, text, page });
        const keep = { pos, state: st, q: text };
        const bar = `<div class="find-bar mtd-find"><div class="search-box"><input id="mtd-q" type="search" placeholder="Search players" value="${esc(text)}"></div>${btn('Search', 'search', '', 'black')}</div>
            <div class="mtd-bar mtd-split">${seg([['', 'All', href('players', '', { ...keep, pos: '' })], ...C.FILTERS.map(x => [x, x, href('players', '', { ...keep, pos: x })])], pos)}
            ${seg([['available', 'Available'], ['free', 'Free agents'], ['rostered', 'Rostered']].map(([k, l]) => [k, l, href('players', '', { ...keep, state: k })]), st)}</div>`;
        const myId = S.ctx.myTeam && S.ctx.myTeam.id;
        const stats = await C.statsFor(list.map(pl => pl.player_id));
        S.plist = { players: Object.fromEntries(list.map(pl => [pl.player_id, pl])), stats };
        // the lineup's columns plus the site's season numbers; the quick action (Add, Claim, Drop, Trade) at the right end
        const rows = list.map(pl => { const s = stats[pl.player_id] || {};
            return `<tr class="${[pl.team_id && pl.team_id === myId ? 'me' : '', fieldCls(pl.position, s)].filter(Boolean).join(' ')}"><td class="gc-player"><span class="mtd-pc">${C.headshot(pl.player_id, pl.nfl_team, 'mtd-head')}<button type="button" class="mtd-nm" data-act="pinfo" data-pid="${pl.player_id}">${esc(pl.name)}</button>${C.injury(pl.injury_status, 'mtd-inj')}</span></td>
            <td>${esc(pl.position || '')}</td><td>${nflImg(pl.nfl_team)}</td><td>${s.bye ? '<span class="mtd-muted">BYE</span>' : nflImg(s.opp_team)}</td><td>${resCell(s)}</td>
            ${metricCells(M, pl.player_id)}${extraCells(M, pl.player_id)}<td class="num">${f1(s.avg)}</td><td class="num">${f1(s.proj)}</td>${fpCell(C.actual(s), s.proj)}
            <td class="mtd-actcell">${C.playerAction(pl, QB, tradeHref)}</td></tr>`; }).join('');
        const pager = `<div class="pager-nav mtd-pager">${page ? `<button type="button" data-go="${href('players', '', { ...keep, page: page - 1 })}">Previous</button>` : ''}
            <span>${list.length ? `${page * 50 + 1}–${page * 50 + list.length}${M && !text ? ' · ranked by season points' : ''}` : ''}</span>${list.length === 50 ? `<button type="button" data-go="${href('players', '', { ...keep, page: page + 1 })}">Next</button>` : ''}</div>`;
        return panel('Players', bar + (C.inSeason() || !S.ctx.myTeam ? '' : note('Adds, claims and trades open when the season starts.'))
            + (list.length ? `<div class="table-scroll"><table class="data-table gc-box mtd-lu mtd-plist">${cols('auto', '46px', '42px', '42px', '108px', '50px', '54px', '50px', '60px', '56px', '42px', '56px', '50px', '50px', '50px', '54px', '78px')}
                <thead><tr><th>Player</th><th>Pos</th><th>NFL</th><th>Opp</th><th>Game</th><th class="num">FP+</th><th class="num">Boom</th><th class="num">Bust</th><th class="num">Rank</th>
                <th class="num" title="Season fantasy points">Pts</th><th class="num" title="Games played">GP</th><th class="num" title="Value over a replacement player">VORP</th><th class="num" title="Average of his last three games">L3</th>
                <th class="num">Avg</th><th class="num">Proj</th><th class="num">FP</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>` : empty('No players match'))
            + pager);
    }

    // ================================================================== LEAGUE
    // the site's own Current Season pages (standings, week scoreboard, bracket and, on the full site, draft, moves and scoring):
    // the League tab links to them instead of drawing its own copies. The self-hosted site carries the first three only.
    const SITE_PAGES = document.body.dataset.leagueServer === 'same-origin'
        ? ['standings', 'schedule', 'playoff-bracket'] : ['standings', 'schedule', 'playoff-bracket', 'draft', 'transactions', 'scoring'];
    const sitePage = (name, extra = {}) => {
        if (!SITE_PAGES.includes(name)) return '';
        const u = new URLSearchParams({ season: S.ctx.league.season, ...extra });
        return `past-seasons/${name}.html?${u}`;
    };
    async function leagueView(team, sub, q) {
        // the league server's own site: League's chips are the league pages (Scoreboard, Standings, Schedule, Playoffs,
        // Activity; members-app.js leagueChips) and this page's own Achievements ... Settings
        if (SERVER === 'same-origin' && window.FFL && FFL.leagueChips) {
            if (!sub) { location.replace(FFL.leagueChips('', { leagueId: S.ctx.leagueId })[0].href); return ''; }
            const chips = FFL.leagueChips(sub, { leagueId: S.ctx.leagueId, isCommish: C.isCommish() });
            return `<div class="mtd-bar">${seg(chips.map(c => [c.key, c.label, c.href]), sub, 'mtd-full')}</div>` + await leagueSub(sub, q);
        }
        const wk = S.ctx.league.current_week;
        const ext = (page, label, extra) => sitePage(page) ? [`x-${page}`, label, sitePage(page, extra)] : null;
        // Scoreboard, Standings, Schedule, Playoffs and Activity first (the order of the league server's own League chips)
        const items = [ext('schedule', 'Scoreboard', wk ? { week: wk } : {}) || ['scoreboard', 'Scoreboard', href('league', 'scoreboard')],
            ext('standings', 'Standings') || ['standings', 'Standings', href('league', 'standings')],
            ['', 'Schedule', href('league')],
            ext('playoff-bracket', 'Playoffs') || ['bracket', 'Playoffs', href('league', 'bracket')],
            ext('transactions', 'Activity') || ['activity', 'Activity', href('league', 'activity')],
            ['achievements', 'Achievements', href('league', 'achievements')], ['power', 'Power Rankings', href('league', 'power')],
            ext('draft', 'Draft Recap') || ['draft', 'Draft Recap', href('league', 'draft')], ['board', 'Message Board', href('league', 'board')], ['settings', 'Settings', href('league', 'settings')]];
        if (SERVER === 'same-origin' && C.isCommish()) items[items.length - 1] = ['x-settings', 'Settings', `members/commissioner.html?league=${S.ctx.leagueId}`];
        return `<div class="mtd-bar">${seg(items, sub || '', 'mtd-full')}</div>` + await leagueSub(sub || 'schedule', q);
    }
    async function leagueSub(sub, q) {
        const c = S.ctx, myId = c.myTeam && c.myTeam.id;
        switch (sub) {
            case 'standings': {
                const s = await C.cached(C.L('/standings'));
                return `<div class="mtd-cols even">${s.divisions.map(d => panel(d.name || 'Standings', `<table class="data-table mtd-table">${cols('40px', 'auto', '66px', '70px', '70px', '52px')}
                    <thead><tr><th>#</th><th>Team</th><th class="num">W-L</th><th class="num">PF</th><th class="num">PA</th><th class="num">Strk</th></tr></thead><tbody>
                    ${d.teams.map((t, i) => `<tr class="mtd-link${t.team_id === myId ? ' me' : ''}${C.playoffCut(d.teams, i, s.playoff_format) ? ' pj-cut' : ''}" title="${esc(t.playoff ? t.playoff.label : '')}" data-href="${href('roster', '', { team: t.team_id === myId ? '' : t.team_id })}">
                        <td>${t.rank}</td><td>${teamCell({ ...t, logo: (c.byId[t.team_id] || {}).logo }, t.owner_name)}</td><td class="num">${C.record(t)}</td><td class="num">${one(t.points_for)}</td><td class="num">${one(t.points_against)}</td><td class="num">${esc(t.streak || '')}</td></tr>`).join('')}
                    </tbody></table>`,
                    `<span class="mtd-muted">Through week ${s.through_week}</span>`)).join('')}</div>`;
            }
            case 'scoreboard': {
                const wk = Number(q.get('week')) || c.league.current_week;
                const d = await C.api(C.L(`/matchups?week=${wk}`)).catch(() => ({ matchups: [] }));
                return panel(`Week ${wk} scoreboard`, d.matchups.length ? matchGrid(d.matchups) : empty('No games this week'),
                    seg([['p', 'Previous', href('league', 'scoreboard', { week: Math.max(1, wk - 1) })], ['n', 'Next', href('league', 'scoreboard', { week: wk + 1 })]], ''));
            }
            case 'bracket': {
                const d = await C.bracketData();
                // every bracket of the league's playoff format, stacked, drawn by BracketBoard (desktop sizes)
                if (d.real && window.BracketBoard) return panel('Playoff brackets', BracketBoard.all(d.real, { me: myId, owner: true }));
                const side = s => { const id = s.team && (s.team.id || s.team.team_id), logo = id ? C.logoSrc(c.byId[id]) : '';
                    return `<div class="${s.won ? 'w' : ''}${id && id === myId ? ' mtd-me' : ''}">${logo ? `<img src="${esc(logo)}" alt="" onerror="this.style.visibility='hidden'">` : '<span></span>'}
                    <span class="mtd-mname">${s.team ? `${esc(s.team.name)}${s.label ? `<small>${esc(s.label)}</small>` : ''}` : `<i>${esc(s.label)}</i>`}</span><span class="s">${s.score == null ? '' : one(s.score)}</span></div>`; };
                const out = C.bracketList(d).map(br => panel(br.name, `<div class="bracket">${br.rounds.map(r => `<div class="round"><h4>${esc(r.name)}${r.week ? ` · Week ${esc(r.week)}` : ''}</h4>
                    ${r.games.map(g => `<div class="match">${side(g.a)}${side(g.b)}</div>`).join('')}</div>`).join('')}</div>`,
                    d.projected ? '<span class="pill pill-accent">If the season ended today</span>' : '')).join('');
                const cons = d.local && d.local.consolation.length ? panel('Consolation', `<table class="data-table mtd-table">${cols('auto', '30%', '80px')}<tbody>
                    ${d.local.consolation.map(t => `<tr class="${t.team_id === myId ? 'me' : ''}"><td>${esc(t.name)}</td><td>${esc(t.division || '')} #${t.rank}</td><td class="num">${C.record(t)}</td></tr>`).join('')}</tbody></table>
                    ${d.local.playinLosers ? note('Play-in losers join the consolation bracket.') : ''}`) : '';
                return (d.projected ? note(`Projected from the standings${d.through ? ` through week ${d.through}` : ''}: the real bracket takes over when the playoffs start.`) : '') + out + cons;
            }
            case 'schedule': {
                const s = await C.cached(C.L('/schedule'));
                const only = q.get('mine') === '1';
                const weeks = {};
                s.matchups.forEach(m => (weeks[m.week] = weeks[m.week] || []).push(m));
                const tog = seg([['0', 'Everyone', href('league', 'schedule')], ['1', 'My games', href('league', 'schedule', { mine: 1 })]], only ? '1' : '0');
                const rows = Object.entries(weeks).flatMap(([w, ms]) => (only ? ms.filter(m => m.home.team_id === myId || m.away.team_id === myId) : ms).map(m => [w, m]));
                return panel('Schedule', `<table class="data-table mtd-table">${cols('76px', 'auto', '74px', '74px', 'auto')}<thead><tr><th>Week</th><th>Home</th><th class="num">Score</th><th>Score</th><th class="mtd-r">Away</th></tr></thead><tbody>
                    ${rows.map(([w, m]) => { const done = m.home.score != null && m.away.score != null;
                        return `<tr class="${Number(w) === S.ctx.league.current_week ? 'mtd-link' : ''}${m.home.team_id === myId || m.away.team_id === myId ? ' me' : ''}"${Number(w) === S.ctx.league.current_week ? ` data-href="${href('matchup', '', { team: m.home.team_id })}"` : ''}><td>${w}${Number(w) > s.regular_season_weeks ? ' <small class="mtd-muted">PO</small>' : ''}</td>
                        <td>${esc(m.home.name)}</td><td class="num">${done ? one(m.home.score) : ''}</td><td>${done ? one(m.away.score) : ''}</td><td class="mtd-r">${esc(m.away.name)}</td></tr>`; }).join('')}</tbody></table>`, tog);
            }
            case 'activity': {
                const kinds = [['', 'Everything'], ['add_drop,waiver,commissioner', 'Adds & drops'], ['trade,trade_vetoed', 'Trades'], ['draft', 'Draft']];
                const k = q.get('kind') || '';
                const rows = await C.activity(k);
                return panel('Recent activity', rows.length ? `<table class="data-table mtd-table">${cols('150px', '96px', 'auto')}<thead><tr><th>When</th><th>Type</th><th>What</th></tr></thead><tbody>
                    ${rows.map(t => `<tr><td>${esc(C.when(t.at))}</td><td><span class="pill pill-line">${esc(t.label)}</span></td><td>${esc(t.text)}</td></tr>`).join('')}</tbody></table>` : empty('No activity yet'),
                    seg(kinds.map(([v, l]) => [v, l, href('league', 'activity', { kind: v })]), k));
            }
            case 'achievements': {
                const a = await C.api(C.L('/achievements'));
                if (!a.earned.length) return panel('Achievements', empty('Nothing yet', 'Achievements are handed out as each week goes final.'));
                return `<div class="mtd-cols">` + panel('Latest', achTable(a.earned.slice(0, 40))) + `<aside>` + panel('Leaders', `<table class="data-table mtd-table">${cols('40px', 'auto', '56px')}<tbody>
                    ${a.teams.map((t, i) => `<tr class="mtd-link${t.team_id === myId ? ' me' : ''}" data-href="${href('roster', 'achievements', { team: t.team_id })}"><td>${i + 1}</td><td><b>${esc(t.name)}</b><small class="mtd-sub">${a.catalog.filter(x => t.by_key[x.key]).map(x => `${esc(x.title)} ×${t.by_key[x.key]}`).join(' · ')}</small></td><td class="num"><b>${t.total}</b></td></tr>`).join('')}
                    </tbody></table>`, '', 'mtd-side') + `</aside></div>`;
            }
            case 'power': {
                const p = await C.api(C.L('/power-rankings'));
                if (!p.through_week) return panel('Power rankings', empty('No games yet', 'Rankings start after week 1 is final.'));
                return panel('Power rankings', `<table class="data-table mtd-table">${cols('44px', '54px', 'auto', '70px', '80px', '64px', '64px', '70px')}
                    <thead><tr><th>#</th><th>Move</th><th>Team</th><th class="num">Record</th><th class="num">All-play</th><th class="num">PPG</th><th class="num">Last 3</th><th class="num">Power</th></tr></thead><tbody>
                    ${p.teams.map(t => `<tr class="${t.team_id === myId ? 'me' : ''}"><td>${t.rank}</td><td class="${t.change > 0 ? 'mtd-win' : t.change < 0 ? 'mtd-loss' : 'mtd-muted'}">${t.change > 0 ? '+' + t.change : t.change < 0 ? t.change : '–'}</td>
                        <td><b>${esc(t.name)}</b>${t.notes.length ? `<small class="mtd-sub">${esc(t.notes.join(' · '))}</small>` : ''}</td><td class="num">${esc(t.record)}</td><td class="num">${esc(t.all_play)}</td><td class="num">${one(t.ppg)}</td><td class="num">${one(t.last3)}</td><td class="num"><b>${one(t.power)}</b></td></tr>`).join('')}
                    </tbody></table>`, `<span class="mtd-muted">Through week ${p.through_week}</span>`);
            }
            case 'draft': {
                const d = await C.api(C.L('/draft-recap'));
                if (!d.available) return panel('Draft recap', empty('No draft to show', 'This season\'s draft shows here once it has happened.'));
                const by = q.get('by') || 'round';
                const table = picks => `<table class="data-table mtd-table">${cols('56px', 'auto', '22%', '70px', '70px')}<thead><tr><th>Pick</th><th>Player</th><th>Team</th><th class="num">Points</th><th class="num">Value</th></tr></thead><tbody>
                    ${picks.map(p => `<tr class="${p.team_id === myId ? 'me' : ''}"><td>${p.pick_no}</td><td>${playerCell(p)}</td><td>${esc(p.team.name || '')}</td><td class="num">${one(p.points)}</td><td class="num ${p.value >= 0 ? 'mtd-win' : 'mtd-loss'}">${p.value > 0 ? '+' : ''}${p.value}</td></tr>`).join('')}</tbody></table>`;
                const mode = seg([['round', 'By round', href('league', 'draft')], ['team', 'By team', href('league', 'draft', { by: 'team' })]], by);
                const legend = '';
                if (by === 'team') {
                    const tid = Number(q.get('t')) || myId || d.teams[0].team_id;
                    const t = d.teams.find(x => x.team_id === tid) || d.teams[0];
                    const pickT = `<select class="select" data-act="draft-team">${d.teams.map(x => `<option value="${x.team_id}"${x.team_id === t.team_id ? ' selected' : ''}>${x.rank}. ${esc(x.name)}</option>`).join('')}</select>`;
                    return panel(`Draft recap · ${t.name}`, `<div class="mtd-bar">${pickT}<span class="mtd-muted">${one(t.points)} points · value ${t.value > 0 ? '+' : ''}${t.value}</span></div>` + table(d.picks.filter(p => p.team_id === t.team_id)) + legend, mode);
                }
                const rounds = {};
                d.picks.forEach(p => (rounds[p.round] = rounds[p.round] || []).push(p));
                const rnd = rounds[q.get('round')] ? q.get('round') : Object.keys(rounds)[0];
                return panel(`Draft recap · Round ${rnd}`, `<div class="mtd-bar">${seg(Object.keys(rounds).map(r => [r, r, href('league', 'draft', { round: r })]), rnd, 'mtd-rounds')}</div>` + table(rounds[rnd]) + legend, mode);
            }
            case 'board': return boardView(q);
            case 'settings': return settingsView();
            default: return empty('Not found');
        }
    }

    async function boardView(q) {
        const pid = Number(q.get('post')) || 0;
        const del = (kind, id, mine) => mine || C.isCommish() ? btn('Delete', kind, `data-id="${id}"`, 'outline mtd-danger') : '';
        if (pid) {
            const p = await C.api(C.L(`/board/${pid}`));
            return panel(p.title, `<div class="mtd-post"><div class="mtd-post-by"><span><b>${esc(p.team ? p.team.name : p.author)}</b><small>${esc(C.when(p.at))}${p.pinned ? ' · Pinned' : ''}</small></span>
                    <span class="mtd-btns">${C.isCommish() ? btn(p.pinned ? 'Unpin' : 'Pin', 'pin', `data-id="${p.id}" data-pinned="${p.pinned ? 0 : 1}"`) : ''}${del('post-del', p.id, p.mine)}</span></div><p>${esc(p.body)}</p></div>
                ${p.replies.map(r => `<div class="mtd-post reply"><div class="mtd-post-by"><span><b>${esc(r.team ? r.team.name : r.author)}</b><small>${esc(C.when(r.at))}</small></span><span class="mtd-btns">${del('reply-del', r.id, r.mine)}</span></div><p>${esc(r.body)}</p></div>`).join('')}
                <label class="mtd-field"><span>Reply</span><textarea data-reply rows="3" maxlength="2000"></textarea></label><div class="mtd-btns">${btn('Post reply', 'reply', `data-id="${p.id}"`, 'accent')}</div>`,
                `<a class="btn btn-outline mtd-btn" href="${href('league', 'board')}">All threads</a>`);
        }
        const posts = await C.api(C.L('/board'));
        return `<div class="mtd-cols">` + panel('Message board', posts.length ? `<table class="data-table mtd-table">${cols('auto', '24%', '140px', '70px')}<thead><tr><th>Thread</th><th>Started by</th><th>Last activity</th><th class="num">Replies</th></tr></thead><tbody>
                ${posts.map(p => `<tr class="mtd-link" data-href="${href('league', 'board', { post: p.id })}"><td><b>${p.pinned ? C.ICON.pin : ''}${esc(p.title)}</b><small class="mtd-sub">${esc(p.preview)}</small></td><td>${esc(p.team ? p.team.name : p.author)}</td><td>${esc(C.when(p.active_at))}</td><td class="num">${p.replies}</td></tr>`).join('')}</tbody></table>`
                : empty('No threads yet', 'Start one.'))
            + `<aside>` + panel('New thread', `<label class="mtd-field"><span>Title</span><input id="mtd-ptitle" maxlength="120"></label><label class="mtd-field"><span>Message</span><textarea id="mtd-pbody" rows="6" maxlength="5000"></textarea></label>
                <div class="mtd-btns">${btn('Post', 'post', '', 'accent')}</div>`, '', 'mtd-side') + `</aside></div>`;
    }

    async function settingsView() {
        const c = S.ctx, d = await C.settingsData();
        let html = `<div class="mtd-cols thirds">` + panel('League', kv(d.league)) + panel('Roster', kv(d.roster)) + panel('Waivers and trades', kv(d.moves)) + `</div>`;
        if (Object.keys(d.groups).length) html += panel('Scoring', (sitePage('scoring') ? `<p class="mtd-note">The full scoring rules, with every season's changes, are on the <a href="${esc(sitePage('scoring'))}">Scoring Rules</a> page.</p>` : '') + `<div class="mtd-scoring">${Object.entries(d.groups).map(([g, rs]) => `<div><h3 class="mtd-h3">${esc(g)}</h3>${kv(rs)}</div>`).join('')}</div>`);
        if (C.isCommish()) {
            const tx = d.tx;
            S.waiverOrder = (await C.api(C.L('/waivers'))).order.map(o => o.team_id);
            html += `<h2 class="mtd-commish">Commissioner tools</h2><div class="mtd-cols even">`
                + panel('Waivers and trades', `<form class="mtd-form" onsubmit="return false">
                    <label class="mtd-field"><span>Waiver period (hours)</span><input type="number" name="waiver_hours" min="0" max="168" value="${tx.waiver_hours}"></label>
                    <div class="mtd-field"><span>Claims run on</span><div class="mtd-days">${C.DAYS.map((dy, i) => `<label><input type="checkbox" name="day" value="${i}"${tx.waiver_process_days.includes(i) ? ' checked' : ''}>${dy}</label>`).join('')}</div></div>
                    <label class="mtd-field"><span>Claims run at (hour, 0–23)</span><input type="number" name="waiver_process_hour" min="0" max="23" value="${tx.waiver_process_hour}"></label>
                    <label class="mtd-field"><span>Trade review (hours)</span><input type="number" name="trade_review_hours" min="0" max="168" value="${tx.trade_review_hours}"></label>
                    <label class="mtd-field"><span>Votes to veto</span><input type="number" name="trade_veto_votes" min="1" max="15" value="${tx.trade_veto_votes}"></label>
                    <label class="mtd-field"><span>Trade deadline (blank = none)</span><input type="datetime-local" name="trade_deadline" value="${tx.trade_deadline ? C.toLocalInput(tx.trade_deadline) : ''}"></label>
                    <div class="mtd-btns">${btn('Save', 'save-tx', '', 'accent')}</div></form>`)
                + `<div>` + panel('Tiebreak', `<label class="mtd-field"><span>Teams level on record are ordered by</span><select class="select" data-tiebreak>${Object.entries(C.TIEBREAKS).map(([k, v]) => `<option value="${k}"${k === c.league.tiebreak ? ' selected' : ''}>${esc(v)}</option>`).join('')}</select></label>
                    <div class="mtd-btns">${btn('Save', 'save-tiebreak', '', 'accent')}</div>`)
                + panel('Waiver order', `<div id="mtd-worder">${waiverOrderTable()}</div><div class="mtd-btns">${btn('Save order', 'save-worder', '', 'accent')}</div>`) + `</div></div>`
                + panel('Managers', `<table class="data-table mtd-table">${cols('auto', '26%', '22%', '150px')}<thead><tr><th>Team</th><th>Manager</th><th>Account</th><th></th></tr></thead><tbody>
                    ${c.teams.map(t => `<tr><td><b>${esc(t.name)}</b></td><td>${esc(t.owner_name || '')}</td><td>${t.claimed ? 'Signed up' : 'No account yet'}</td>
                    <td class="num">${t.claimed ? (t.is_yours ? '' : btn('Reset link', 'reset-link', `data-team="${t.id}"`)) : btn('Invite link', 'invite', `data-team="${t.id}"`, 'accent')}</td></tr>`).join('')}</tbody></table>`,
                    `<a class="btn btn-outline mtd-btn" href="${esc(C.server())}/pages/members/commissioner.html" target="_blank" rel="noopener">Full commissioner tools</a>`)
                + note('Scoring rules, roster slots, the schedule, playoff brackets, the draft and season rollover are edited in the full commissioner tools.');
        }
        const leagues = c.leagues.length > 1 ? `<label class="mtd-field inline"><span>League</span><select class="select" data-act="league">${c.leagues.map(l => `<option value="${l.league_id}"${l.league_id === c.leagueId ? ' selected' : ''}>${esc(l.league_name)} ${l.season}</option>`).join('')}</select></label>` : '';
        return html + panel('Account', `${leagues}<p class="mtd-lede">Signed in as ${esc(c.me.display_name)} (${esc(c.me.email)}).</p><div class="mtd-btns">${btn('Sign out', 'signout')}</div>`);
    }
    const waiverOrderTable = () => `<table class="data-table mtd-table">${cols('48px', 'auto', '150px')}<tbody>${S.waiverOrder.map((id, i) => `<tr><td>${i + 1}</td><td>${esc(C.teamName(id))}</td>
        <td class="num"><span class="mtd-btns end">${btn('Up', 'wo-up', `data-i="${i}"${i ? '' : ' disabled'}`)}${btn('Down', 'wo-down', `data-i="${i}"${i < S.waiverOrder.length - 1 ? '' : ' disabled'}`)}</span></td></tr>`).join('')}</tbody></table>`;

    // ================================================================== events
    root.addEventListener('click', async e => {
        const go = e.target.closest('[data-go]');
        if (go && root.contains(go)) { const to = go.dataset.go; if (to.startsWith('#')) location.hash = to; else location.href = to; return; }
        const el = e.target.closest('[data-act]');
        if (!el || !root.contains(el) || el.tagName === 'SELECT') return;
        if (await C.commonAction(el, root, route)) return;
        const act = el.dataset.act;
        switch (act) {
            case 'slot': lineupTap(Number(el.dataset.row)); break;
            case 'pinfo': infoSheet(Number(el.dataset.pid)); break;
            case 'player': if (S.lineup && S.lineup.selected != null) lineupTap(Number(el.dataset.row)); else playerSheet(Number(el.dataset.row)); break;
            case 'drop': C.confirmDrop(S.lineup.team.id, C.lineupRows(S.lineup.roster)[Number(el.dataset.row)].e, route); break;
            case 'search': { const q = cur.query; location.hash = href('players', '', { q: root.querySelector('#mtd-q').value.trim(), pos: q.get('pos') || '', state: q.get('state') || '' }); break; }
            case 'trade-send': {
                const give = [...root.querySelectorAll('input[name=give]:checked')].map(x => Number(x.value));
                const get = [...root.querySelectorAll('input[name=get]:checked')].map(x => Number(x.value));
                if (!give.length && !get.length) { C.toast('Pick at least one player.', true); break; }
                el.disabled = true;
                try { await C.actions.propose(Number(el.dataset.with), give, get, root.querySelector('#mtd-tnote').value.trim()); C.toast('Offer sent'); C.invalidate(); location.hash = href('roster', 'trades'); }
                catch (err) { C.fail(err); el.disabled = false; }
                break;
            }
            case 'post': {
                el.disabled = true;
                try { const p = await C.actions.post(root.querySelector('#mtd-ptitle').value, root.querySelector('#mtd-pbody').value); location.hash = href('league', 'board', { post: p.id }); }
                catch (err) { C.fail(err); el.disabled = false; }
                break;
            }
            case 'post-del': C.confirmSheet('Delete this thread?', 'Its replies go with it.', 'Delete', async () => { await C.actions.postDelete(Number(el.dataset.id)); location.hash = href('league', 'board'); }, 'danger'); break;
            case 'wo-up': case 'wo-down': {
                const i = Number(el.dataset.i), j = act === 'wo-up' ? i - 1 : i + 1, o = S.waiverOrder;
                [o[i], o[j]] = [o[j], o[i]];
                root.querySelector('#mtd-worder').innerHTML = waiverOrderTable();
                break;
            }
            default: break;
        }
    });
    root.addEventListener('change', e => {
        const el = e.target.closest('select[data-act]');
        if (!el) return;
        if (el.dataset.act === 'league') { C.setLeague(el.value); location.hash = '#/roster'; route(); }
        else if (el.dataset.act === 'trade-with') location.hash = href('roster', 'trade', { with: el.value });
        else if (el.dataset.act === 'sched-week') location.hash = href('matchup', '', { m: 'all', week: el.value, view: el.dataset.view });
        else if (el.dataset.act === 'draft-team') location.hash = href('league', 'draft', { by: 'team', t: el.value });
    });
    root.addEventListener('keydown', e => {
        if (e.key !== 'Enter') return;
        if (e.target.id === 'mtd-q') { e.preventDefault(); root.querySelector('[data-act=search]').click(); }
        if (e.target.matches('[data-chat-in]') && !e.shiftKey) { e.preventDefault(); root.querySelector('[data-act=chat-send]').click(); }
    });

    // ================================================================== routing
    let cur = { view: 'roster', sub: '', query: new URLSearchParams() };
    let token = 0;
    function parse() {
        const raw = location.hash.replace(/^#\/?/, '');
        const [path, qs = ''] = raw.split('?');
        const [view = 'roster', sub = ''] = path.split('/');
        return { view: VIEWS.some(v => v[0] === view) ? view : 'roster', sub, query: new URLSearchParams(qs) };
    }
    const chatBubble = m => `<div class="mtd-msg${m.mine ? ' mine' : ''}"><div class="mtd-msg-by"><b>${esc(m.team ? m.team.name : m.author)}</b><small>${esc(C.when(m.at))}</small>
        ${m.mine || C.isCommish() ? `<button type="button" class="mtd-x" data-act="chat-del" data-id="${m.id}">Delete</button>` : ''}</div>${C.mediaHtml(m.media)}${m.body ? `<p>${esc(m.body)}</p>` : ''}</div>`;
    const pmBubble = who => m => `<div class="mtd-msg${m.mine ? ' mine' : ''}"><div class="mtd-msg-by"><b>${esc(m.mine ? 'You' : who ? (who.team ? who.team.name : who.name) : '')}</b><small>${esc(C.when(m.at))}</small></div>
        ${C.mediaHtml(m.media)}${m.body ? `<p>${esc(m.body)}</p>` : ''}</div>`;
    async function route(quiet = false) {
        C.stopTimers();
        if (S.draftStop) { S.draftStop(); S.draftStop = null; }
        cur = parse();
        // the draft room is a page of its own: the site's header, menus, banner and footer step aside (my-team.css)
        document.body.classList.toggle('mtd-draftpage', cur.view === 'draft');
        const mine = ++token;
        if (!C.signedIn()) { loginView(); return; }
        if (!quiet) root.classList.add('mtd-busy');
        try {
            const c = await C.context();
            // on the league server's own site the player modal reads the server's player files (this league's scoring)
            if (SERVER === 'same-origin') {
                window.PLAYER_STATS_URL = `/api/leagues/${c.leagueId}/player_stats`;
                // and this league's own league.db: its history plus every player's weekly points, values and roles
                if (!window.LEAGUE_DB_FALLBACK) window.LEAGUE_DB_FALLBACK = window.LEAGUE_DB_URL;
                window.LEAGUE_DB_URL = `/api/leagues/${c.leagueId}/history/league.db`;
                try { localStorage.setItem('ffl.league', String(c.leagueId)); } catch (_) { /* private mode */ }
            }
            const q = cur.query;
            const team = c.byId[Number(q.get('team'))] || c.myTeam || c.teams[0];
            if (!team) throw new C.ApiError(404, 'This league has no teams yet.');
            const [html, standings] = await Promise.all([
                cur.view === 'roster' ? rosterView(team, cur.sub, q) : cur.view === 'matchup' ? matchupView(team, q) : cur.view === 'players' ? playersView(team, q) : cur.view === 'draft' ? draftHost() : leagueView(team, cur.sub, q),
                C.cached(C.L('/standings')).catch(() => null)]);
            if (mine !== token) return;
            const st = standings && standings.divisions.flatMap(d => d.teams).find(t => t.team_id === team.id);
            frame(cur.view, team, st);
            root.innerHTML = html;
            const after = S.afterRender; S.afterRender = null;
            if (after) after(root);
            signOutLink();
            // live scores: the lineup and the matchup redraw every 15 s while a game is on
            if (cur.view === 'matchup' || (cur.view === 'roster' && !cur.sub) || (cur.view === 'league' && cur.sub === 'scoreboard')) C.liveLoop(() => route(true));
            const tr = root.querySelector('#mtd-ffl-trades');
            if (tr) mountTrades(tr);
            const dr = root.querySelector('#mtd-ffl-draft');
            if (dr) mountDraft(dr);
            const log = root.querySelector('#mtd-chat-log');
            if (log && log.dataset.thread) C.runChat(log, pmBubble(S.pmWith), '<p class="mtd-note" data-empty>No messages yet. Only the two of you see this thread.</p>', `/messages/${log.dataset.thread}`);
            else if (log) C.runChat(log, chatBubble, '<p class="mtd-note" data-empty>No messages yet. Say something.</p>');
        } catch (e) {
            if (mine !== token) return;
            if (e.status === 401 || !C.signedIn()) { loginView('Your session ended: sign in again.'); return; }
            root.innerHTML = panel('Can\'t load your league', `<p class="mtd-lede">${esc(e.message || e)}</p><div class="mtd-btns">${btn('Try again', 'retry', '', 'accent')}${btn('Sign out', 'signout')}</div>`);
            root.querySelector('[data-act=retry]').addEventListener('click', () => { S.ctx = null; C.invalidate(); route(); });
        } finally { if (mine === token) root.classList.remove('mtd-busy'); }
    }

    window.addEventListener('hashchange', () => route());
    route();
})();
