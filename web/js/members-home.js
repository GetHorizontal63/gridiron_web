/* Members home. Top row: your team at a glance, this week's matchup, and what needs doing. Then both divisions side by
   side, then the week's scoreboard and recent activity. */
(function () {
    'use strict';
    const { h, mount, get, panel, fmtNum, fmtTime, emptyBox, pageUrl, statusPill, describeTx } = FFL;

    FFL.boot({ active: 'index', title: 'Home' }, async (ctx, body) => {
        const L = ctx.league, id = ctx.leagueId, mine = ctx.teamId;
        const [teams, standings, mu, trades, tx, claims] = await Promise.all([
            FFL.loadTeams(), get(`/api/leagues/${id}/standings`), get(`/api/leagues/${id}/matchups`),
            get(`/api/leagues/${id}/trades`), get(`/api/leagues/${id}/transactions?limit=10`),
            mine ? get(`/api/leagues/${id}/teams/${mine}/waiver-claims`).catch(() => []) : Promise.resolve([]),
        ]);
        const tmap = FFL.teamMap(teams);
        const all = [];
        for (const d of standings.divisions) for (const t of d.teams) all.push(t);
        const me = all.find((t) => t.team_id === mine);
        const myGame = mu.matchups.find((m) => m.home.team_id === mine || m.away.team_id === mine);

        // -- 1. my team ------------------------------------------------------------------------------------------------

        function tile(label, value, sub) {
            return h('div', { class: 'hp-tile' }, h('span', { class: 'hp-label' }, label), h('span', { class: 'hp-big' }, value), h('span', { class: 'hp-sub' }, sub || ' '));
        }

        function myTeamPanel() {
            if (!me) return panel('My team', emptyBox('You don\'t have a team in this league.'));
            const t = tmap[mine] || me;
            const record = me.wins + '-' + me.losses + (me.ties ? '-' + me.ties : '');
            return h('section', { class: 'hp-panel home-team' },
                h('h3', { class: 'hp-panel-title' }, h('span', {}, 'My team'), h('small', {}, h('a', { class: 'btn small', href: pageUrl('lineup.html') }, 'Set lineup'))),
                h('div', { class: 'home-id' }, t.logo ? h('img', { src: '/' + t.logo, alt: '' }) : null,
                    h('div', {}, h('div', { class: 'home-team-name' }, me.name), h('div', { class: 'muted small' }, me.division + ' · ' + (me.owner_name || '')))),
                h('div', { class: 'hp-tiles' },
                    tile('Record', record, '#' + me.rank + ' in ' + me.division),
                    tile('Overall', '#' + me.overall_rank, 'of ' + all.length),
                    tile('Points for', fmtNum(me.points_for, 1), fmtNum(me.points_for / Math.max(me.wins + me.losses + me.ties, 1), 1) + ' / game'),
                    tile('Points against', fmtNum(me.points_against, 1)),
                    tile('Differential', (me.diff >= 0 ? '+' : '') + fmtNum(me.diff, 1)),
                    tile('Streak', me.streak || '–')));
        }

        // -- 2. this week's matchup ----------------------------------------------------------------------------------------

        function matchupPanel() {
            const title = 'Week ' + mu.week + ' matchup';
            if (!myGame) return panel(title, emptyBox(L.status === 'in_season' ? 'No game for your team this week.' : 'The season hasn\'t started.'));
            const a = myGame.home, b = myGame.away;
            const you = a.team_id === mine ? a : b, opp = a.team_id === mine ? b : a;
            const state = mu.final ? 'FINAL' : myGame.live ? 'LIVE' : 'UPCOMING';
            const side = (s, mineSide) => h('div', { class: 'vs-side' + (mineSide ? ' you' : '') }, s.logo ? h('img', { src: '/' + s.logo, alt: '' }) : null,
                h('div', { class: 'vs-name' }, s.name), h('div', { class: 'muted small' }, s.owner_name));
            const lead = you.score - opp.score;
            return h('section', { class: 'hp-panel' },
                h('h3', { class: 'hp-panel-title' }, h('span', {}, title), h('small', {}, h('a', { class: 'btn small', href: pageUrl('matchups.html') }, 'Scoreboard'))),
                h('div', { class: 'vs-card' }, side(you, true),
                    h('div', { class: 'vs-mid' }, h('div', { class: 'vs-score' }, fmtNum(you.score, 2), h('span', { class: 'muted' }, ' – '), fmtNum(opp.score, 2)),
                        h('div', { class: 'pill ' + (mu.final ? '' : myGame.live ? 'good' : 'blue') }, state),
                        !mu.final && myGame.live && (you.score || opp.score) ? h('div', { class: 'small ' + (lead >= 0 ? 'good' : 'bad') }, (lead >= 0 ? 'Leading by ' : 'Trailing by ') + fmtNum(Math.abs(lead), 2)) : null),
                    side(opp, false)));
        }

        // -- 3. what needs doing -------------------------------------------------------------------------------------------------

        function todoPanel() {
            const items = [];
            if (L.status === 'predraft' || L.status === 'drafting') items.push([L.status === 'drafting' ? 'The draft is live' : 'Draft not started yet', 'Open the draft room', 'draft.html', L.status === 'drafting']);
            for (const t of trades) {
                if (t.status === 'proposed' && t.recipient.team_id === mine) items.push(['Trade offer from ' + t.proposer.name, 'Review it', 'trades.html', true]);
                if (t.status === 'accepted' && ctx.isCommish) items.push(['Trade in review: ' + t.proposer.name + ' / ' + t.recipient.name, 'Approve or veto', 'trades.html', false]);
            }
            if (claims.length) items.push([claims.length + ' waiver claim' + (claims.length === 1 ? '' : 's') + ' pending', 'View claims', 'players.html', false]);
            if (!items.length) items.push(['You\'re all caught up', null, null, false]);
            const rows = items.map(([text, cta, page, urgent]) => h('li', { class: 'todo' + (urgent ? ' urgent' : '') },
                h('span', {}, text), cta ? h('a', { class: 'btn tiny', href: pageUrl(page) }, cta) : null));
            const quick = h('div', { class: 'row gap-sm', style: { marginTop: '.8rem' } },
                h('a', { class: 'btn small', href: pageUrl('players.html') }, 'Find players'), h('a', { class: 'btn small', href: pageUrl('trades.html') }, 'Trades'),
                h('a', { class: 'btn small', href: pageUrl('standings.html') }, 'Standings'), h('a', { class: 'btn small', href: pageUrl('schedule.html') }, 'Schedule'));
            const league = h('div', { class: 'row gap-sm', style: { marginBottom: '.4rem' } }, statusPill(L.status), h('span', { class: 'muted small' }, L.name + ' ' + L.season + ' · Week ' + L.current_week));
            return panel('To do', h('div', {}, league, h('ul', { class: 'todo-list' }, rows), quick));
        }

        // -- 4. bottom row -------------------------------------------------------------------------------------------------------

        function scoreboardPanel() {
            const rows = mu.matchups.map((m) => {
                const isMine = m.home.team_id === mine || m.away.team_id === mine;
                const win = (x, y) => (mu.final && x > y ? ' win' : '');
                return h('li', { class: 'mini-game' + (isMine ? ' mine' : '') },
                    h('span', { class: 'mg-team' + win(m.home.score, m.away.score) }, m.home.name), h('span', { class: 'mg-score' }, fmtNum(m.home.score, 1)),
                    h('span', { class: 'mg-vs' }, '–'),
                    h('span', { class: 'mg-score' }, fmtNum(m.away.score, 1)), h('span', { class: 'mg-team right' + win(m.away.score, m.home.score) }, m.away.name));
            });
            return panel('Week ' + mu.week + ' scoreboard', rows.length ? h('ul', { class: 'mini-games' }, rows) : emptyBox('No games this week.'),
                [h('a', { class: 'btn small', href: pageUrl('matchups.html') }, 'All scores')]);
        }

        function activityPanel() {
            return panel('Recent activity', tx.length
                ? h('ul', { class: 'activity-list' }, tx.map((t) => h('li', {}, h('div', {}, describeTx(t, tmap)), h('div', { class: 'small muted' }, fmtTime(t.at)))))
                : emptyBox('No transactions yet.'), [h('a', { class: 'btn small', href: pageUrl('transactions.html') }, 'All activity')]);
        }

        mount(body, h('div', { class: 'stack' },
            h('div', { class: 'home-top' }, myTeamPanel(), matchupPanel(), todoPanel()),
            FFL.divisionPanels(standings, mine),
            h('div', { class: 'grid cols-2' }, scoreboardPanel(), activityPanel())));
    });
})();
