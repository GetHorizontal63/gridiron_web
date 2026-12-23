/* First-run setup: make the admin account, name the league, then start a new league or import one from ESPN.
   The server only allows the first step while the install has no accounts. */
(function () {
    'use strict';
    const { h, mount, get, post, run } = FFL;
    const DEFAULT_NAME = 'Gridiron Fantasy Football';
    const app = document.getElementById('app');
    const now = new Date();
    const season = now.getMonth() >= 2 ? now.getFullYear() : now.getFullYear() - 1;

    SITE.hero({ title: 'Set up your league', size: 'short', dots: false, meta: ['A few minutes, once'] });
    SITE.subHeader({ crumbs: [['Home', SITE.url('index.html')], ['Setup']] });

    const steps = (on) => h('div', { class: 'setup-steps' }, ['1 · Your account', '2 · Your league', '3 · Invite managers'].map((s, i) => h('span', { class: i === on ? 'on' : '' }, s)));
    const card = (title, ...kids) => h('section', { class: 'hp-panel' }, h('h3', { class: 'hp-panel-title' }, h('span', {}, title)), h('div', { class: 'hp-panel-body stack' }, kids));
    const field = (label, input) => h('label', { class: 'field' }, label, input);

    function accountStep() {
        const site = h('input', { type: 'text', maxlength: 80, value: DEFAULT_NAME });
        const name = h('input', { type: 'text', maxlength: 40, autocomplete: 'nickname' });
        const email = h('input', { type: 'email', autocomplete: 'username' });
        const pw = h('input', { type: 'password', autocomplete: 'new-password' });
        const pw2 = h('input', { type: 'password', autocomplete: 'new-password' });
        mount(app, h('div', { class: 'setup' }, steps(0), card('Your account',
            h('p', { class: 'small' }, 'You\'ll be the site admin and your league\'s commissioner. Everything stays on this server.'),
            field('League name (shown on every page; you can change it later)', site),
            h('div', { class: 'form-grid' }, field('Your name', name), field('Email (your sign-in)', email)),
            h('div', { class: 'form-grid' }, field('Password (10+ characters)', pw), field('Password again', pw2)),
            h('div', {}, h('button', { class: 'btn primary', type: 'button', onclick: (e) => run(e.target, async () => {
                if (pw.value !== pw2.value) throw new Error('The passwords don\'t match.');
                await post('/api/setup/admin', { email: email.value.trim(), display_name: name.value.trim(), password: pw.value, site_name: site.value.trim() || DEFAULT_NAME });
                leagueStep(site.value.trim() || DEFAULT_NAME);
            }) }, 'Create account')))));
    }

    function leagueStep(siteName) {
        const choice = h('div', { class: 'setup-choice' },
            h('button', { type: 'button', onclick: () => newLeague(siteName) }, h('b', {}, 'Start a new league'), h('span', {}, 'Pick the number of teams and divisions, invite your managers, then draft here.')),
            h('button', { type: 'button', onclick: () => fromEspn(siteName) }, h('b', {}, 'Import from ESPN'), h('span', {}, 'Bring your league\'s past seasons (results, rosters, drafts, records), then play this season here.')));
        mount(app, h('div', { class: 'setup' }, steps(1), card('Your league', choice)));
    }

    // opts.admin: the site admin (may choose public); opts.pub: the box's starting state
    function newLeague(siteName, opts = { admin: !!siteName, pub: true }) {
        const num = (v, min, max) => h('input', { type: 'number', min, max, value: v });
        const name = h('input', { type: 'text', maxlength: 60, value: siteName, placeholder: 'League name' });
        const yr = num(season, 2020, season + 1), teams = num(10, 2, 32), divs = num(2, 1, 8), weeks = num(14, 1, 18), po = num(2, 0, 16);
        // the site admin decides whether this league's seasons show on the site's public pages (a test league shouldn't)
        const pub = h('input', { type: 'checkbox', checked: opts.pub !== false });
        const pubRow = opts.admin ? h('label', { class: 'field inline' }, pub, ' Show this league on the site\'s public pages (history, stats, record book). Untick for a test league.') : '';
        mount(app, h('div', { class: 'setup' }, steps(1), card('A new league',
            field('League name', name),
            h('div', { class: 'form-grid' }, field('Season', yr), field('Teams', teams), field('Divisions', divs)),
            h('div', { class: 'form-grid' }, field('Regular season weeks', weeks), field('Playoff teams per division', po)),
            pubRow,
            h('p', { class: 'small muted' }, 'You get team 1. Scoring, lineup slots, waivers and trade rules start at common settings; change them in Manage League before the draft.'),
            h('div', { class: 'row' }, siteName ? h('button', { class: 'btn', type: 'button', onclick: () => leagueStep(siteName) }, 'Back') : '',
                h('button', { class: 'btn primary', type: 'button', onclick: (e) => run(e.target, async () => {
                    const r = await post('/api/setup/league', { name: name.value.trim() || siteName || 'Test League', season: Number(yr.value), teams: Number(teams.value),
                        divisions: Number(divs.value), regular_weeks: Number(weeks.value), playoff_per_division: Number(po.value), ...(opts.admin ? { public: pub.checked } : {}) });
                    done(r, 'draft');
                }) }, 'Create league')))));
    }

    function fromEspn(siteName) {
        const box = h('div', {});
        mount(app, h('div', { class: 'setup' }, steps(1), card('Import from ESPN', box,
            h('div', {}, h('button', { class: 'btn', type: 'button', onclick: () => leagueStep(siteName) }, 'Back')))));
        FFL.importPanel(box, { leagueName: siteName, allowAgain: true, onLeague: (r) => done(r, r.mode === 'predraft' ? 'draft' : 'lineup') });
    }

    function done(r, page) {
        mount(app, h('div', { class: 'setup' }, steps(2), card('Invite your managers',
            h('div', { class: 'banner good' }, 'Your league is ready and you are its commissioner.'),
            FFL.inviteList(r.invites),
            h('p', { class: 'small muted' }, 'Next: check the settings in Manage League (scoring, lineup slots, waivers, trades, the league logo), then ' +
                (page === 'draft' ? 'set up the draft in the Draft Room.' : 'set your lineup in My Team.')),
            h('div', { class: 'row' }, h('a', { class: 'btn', href: SITE.url('pages/members/commissioner.html') + '?league=' + r.league_id }, 'Manage League'),
                h('a', { class: 'btn primary', href: SITE.url('pages/members/' + page + '.html') + '?league=' + r.league_id }, page === 'draft' ? 'Draft Room' : 'My Team')))));
    }

    // a host link (/host?token=...): sign up (or sign in) and start your own league on this install
    async function hostStep(token) {
        let preview;
        try { preview = await get('/api/host-invites/' + encodeURIComponent(token)); }
        catch (e) { mount(app, h('div', { class: 'setup' }, card('Start a league', h('div', { class: 'banner bad' }, 'This host link is invalid, used or expired. Ask the site admin for a new one.')))); return; }
        let me = null;
        try { me = await get('/api/auth/me'); } catch (e) { /* not signed in */ }
        if (me) {
            mount(app, h('div', { class: 'setup' }, steps(0), card('Start a league on ' + preview.site_name,
                h('p', { class: 'small' }, 'You\'re signed in as ' + me.display_name + '. Use this link to start a league with this account.'),
                h('div', {}, h('button', { class: 'btn primary', type: 'button', onclick: (e) => run(e.target, async () => {
                    await post('/api/host-invites/accept', { token }); newLeague('');
                }) }, 'Continue')))));
            return;
        }
        const name = h('input', { type: 'text', maxlength: 40, autocomplete: 'nickname' });
        const email = h('input', { type: 'email', autocomplete: 'username' });
        const pw = h('input', { type: 'password', autocomplete: 'new-password' });
        const pw2 = h('input', { type: 'password', autocomplete: 'new-password' });
        mount(app, h('div', { class: 'setup' }, steps(0), card('Start a league on ' + preview.site_name,
            h('p', { class: 'small' }, 'Make your account. You\'ll be your league\'s commissioner; it is private to the managers you invite.'),
            h('div', { class: 'form-grid' }, field('Your name', name), field('Email (your sign-in)', email)),
            h('div', { class: 'form-grid' }, field('Password (10+ characters)', pw), field('Password again', pw2)),
            h('div', { class: 'row' }, h('a', { class: 'btn', href: SITE.url('pages/members/login.html') }, 'I have an account'),
                h('button', { class: 'btn primary', type: 'button', onclick: (e) => run(e.target, async () => {
                    if (pw.value !== pw2.value) throw new Error('The passwords don\'t match.');
                    await post('/api/host-invites/register', { token, email: email.value.trim(), display_name: name.value.trim(), password: pw.value });
                    newLeague('');
                }) }, 'Create account')))));
    }

    (async () => {
        const host = new URLSearchParams(location.search).get('host');
        if (host) { await hostStep(host); return; }
        const st = await get('/api/setup');
        if (st.needs_setup) { accountStep(); return; }
        let me = null;
        try { me = await get('/api/auth/me'); } catch (e) { /* not signed in */ }
        if (me && me.is_admin && !(me.leagues || []).length) { leagueStep(DEFAULT_NAME); return; }
        if (me && me.is_admin && new URLSearchParams(location.search).has('new')) { newLeague('', { admin: true, pub: false }); return; }   // Manage League > Hosting > Start another league
        if (me && me.can_create_league && !me.is_admin) { newLeague(''); return; }
        window.location.replace(SITE.url(me ? 'pages/members/lineup.html' : 'index.html'));
    })().catch((e) => mount(app, h('div', { class: 'banner bad' }, e.message)));
})();
