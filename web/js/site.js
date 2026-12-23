/* Shakuro Style site shell: utility bar, header, hamburger drawer (site map), sub header, footer.
   Every page sets <html data-root="../"> (path back to the project root) and
   <body data-section="managers" data-page="overview">, then loads this file first. */
(function () {
    const ROOT = document.documentElement.dataset.root || '';
    window.LEAGUE_DB_URL = ROOT + 'data/league.db';           // read by league-db.js
    // a signed-in member reads their league's own history (its imported seasons and its seasons here); the
    // server-wide file is the fallback (signed out, or not a member)
    const activeLeague = (() => { try { return window.localStorage.getItem('ffl.league'); } catch (e) { return null; } })();
    if (activeLeague && /^\d+$/.test(activeLeague)) {
        window.LEAGUE_DB_FALLBACK = window.LEAGUE_DB_URL;
        window.LEAGUE_DB_URL = ROOT + 'api/leagues/' + activeLeague + '/history/league.db';
        window.LEAGUE_NAMES_URL = ROOT + 'api/leagues/' + activeLeague + '/history/team_names.json';
    }

    // Site map (Gear removed; Teams -> Managers)
    const SITE_MAP = [
        { key: 'managers', label: 'Managers', href: 'pages/managers/index.html', children: [
            { key: 'overview', label: 'Overview', href: 'pages/managers/overview.html', needs: 'm' },
            { key: 'schedule', label: 'Schedule & Results', href: 'pages/managers/schedule.html', needs: 'm' },
            { key: 'roster-history', label: 'Roster History', href: 'pages/managers/roster-history.html', needs: 'm' },
            { key: 'stats-history', label: 'Manager Stats History', href: 'pages/managers/stats-history.html', needs: 'm' },
        ] },
        { key: 'players', label: 'Players', href: 'pages/players/index.html', children: [
            { key: 'stats', label: 'Stats', href: 'pages/players/stats.html', needs: 'id' },
            { key: 'highlights', label: 'Highlights', href: 'pages/players/highlights.html', needs: 'id' },
            { key: 'achievements', label: 'Achievements', href: 'pages/players/achievements.html', needs: 'id' },
            { key: 'game-history', label: 'Game History', href: 'pages/players/game-history.html', needs: 'id' }
        ] },
        { key: 'recordbook', label: 'Recordbook', href: 'pages/recordbook/league-records.html', children: [
            { key: 'league-records', label: 'League Records', href: 'pages/recordbook/league-records.html' },
            { key: 'single-game', label: 'Single Game', href: 'pages/recordbook/single-game.html' },
            { key: 'single-season', label: 'Single Season', href: 'pages/recordbook/single-season.html' },
            { key: 'record-vs-playoffs', label: 'Record vs. Playoffs', href: 'pages/recordbook/record-vs-playoffs.html' },
            { key: 'scorigami', label: 'Scorigami', href: 'pages/recordbook/scorigami.html' }
        ] },
        // the earlier Stories pages: no longer in the menus, kept so existing links still work
        { key: 'stories', label: 'Stories', href: 'pages/stories/news.html', hidden: true, children: [
            { key: 'news', label: 'News', href: 'pages/stories/news.html' },
            { key: 'features', label: 'Features', href: 'pages/stories/features.html' },
            { key: 'highlights', label: 'Highlights', href: 'pages/stories/highlights.html' },
            { key: 'film-room', label: 'Film Room', href: 'pages/stories/film-room.html' }
        ] },
        { key: 'competitions', label: 'Past Seasons', href: 'pages/past-seasons/index.html', children: [
            { key: 'index', label: 'All Seasons', href: 'pages/past-seasons/index.html' },
            { key: 'overview', label: 'Overview', href: 'pages/past-seasons/overview.html' },
            { key: 'schedule', label: 'Schedule', href: 'pages/past-seasons/schedule.html' },
            { key: 'standings', label: 'Standings', href: 'pages/past-seasons/standings.html' },
            { key: 'playoff-bracket', label: 'Playoff Bracket', href: 'pages/past-seasons/playoff-bracket.html' },
            { key: 'managers', label: 'Managers', href: 'pages/past-seasons/managers.html' }
        ] }
    ];
    const NAV = [{ key: 'feed', label: 'Stats', href: 'pages/stats.html' }, ...SITE_MAP.filter(g => !g.hidden).map(({ key, label, href }) => ({ key, label, href }))];

    const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const url = path => ROOT + path;
    const param = name => new URLSearchParams(location.search).get(name);
    const body = document.body;
    const section = body.dataset.section || '';
    const page = body.dataset.page || '';

    const brand = (dark) => `<a class="brand" href="${url('index.html')}" aria-label="Gridiron home">
        <img src="${url('assets/logos/gridiron.png')}" alt="">
        <span class="brand-text">Gridiron<small>Fantasy Football</small></span></a>`;

    function renderHeader() {
        const now = new Date();
        const day = now.toLocaleDateString('en-US', { weekday: 'long', month: 'short', day: 'numeric' });
        const time = now.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' });
        const html = `
        <div class="util-bar"><div class="wrap">
            <div class="util-left"><span id="util-clock">${esc(day)}, <b>${esc(time)}</b></span><span id="util-season">Season <b>-</b></span></div>
            <div class="util-right">
                <button class="theme-toggle" id="theme-toggle" type="button" aria-label="Switch light or dark mode">
                    <svg class="sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>
                    <svg class="moon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>
                    <span id="theme-label"></span></button>
                
                <a href="${url('pages/search.html')}">Search</a>
            </div>
        </div></div>
        <header class="site-header"><div class="wrap">
            ${brand()}
            <nav class="main-nav" aria-label="Main">
                ${NAV.map(n => `<a href="${url(n.href)}" class="${n.key === section ? 'active' : ''}">${esc(n.label)}</a>`).join('')}
            </nav>
            <div class="header-actions">
                <button class="burger" id="burger" aria-label="Open menu" aria-expanded="false"><span></span></button>
            </div>
        </div></header>
        <div class="drawer-backdrop" id="drawer-backdrop"></div>
        <aside class="drawer" id="drawer" aria-label="Site map">
            <div class="drawer-head">${brand(true)}<button class="drawer-close" id="drawer-close" aria-label="Close menu">×</button></div>
            <div class="drawer-top">
                <a href="${url('index.html')}">Home</a><a href="${url('pages/search.html')}">Search</a><a href="${url('pages/stats.html')}">Stats</a>
            </div>
            ${SITE_MAP.filter(g => !g.hidden).map(g => `<div class="drawer-group">
                <a href="${url(g.href)}">${esc(g.label)}</a>
                <ul>${g.children.map(c => `<li><a href="${url(childHref(c))}" class="${g.key === section && c.key === page ? 'active' : ''}">${esc(c.label)}</a></li>`).join('')}</ul>
            </div>`).join('')}
        </aside>`;
        const holder = document.getElementById('site-header');
        if (holder) holder.outerHTML = html;
        setInterval(tickClock, 10000);
        const open = v => { body.classList.toggle('drawer-open', v); document.getElementById('burger').setAttribute('aria-expanded', String(v)); };
        document.getElementById('burger').addEventListener('click', () => open(true));
        document.getElementById('drawer-close').addEventListener('click', () => open(false));
        document.getElementById('drawer-backdrop').addEventListener('click', () => open(false));
        document.addEventListener('keydown', e => { if (e.key === 'Escape') open(false); });
        // light / dark: the choice is remembered; until then the system setting decides (applied early in <head>)
        const label = () => { document.getElementById('theme-label').textContent = document.documentElement.dataset.theme === 'dark' ? 'Light mode' : 'Dark mode'; };
        label();
        document.getElementById('theme-toggle').addEventListener('click', () => {
            const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
            document.documentElement.dataset.theme = next;
            try { localStorage.setItem('gt-theme', next); } catch (_) { /* private mode: still switches for this page */ }
            label();
            window.dispatchEvent(new CustomEvent('themechange', { detail: next }));
        });
    }

    function tickClock() {
        const el = document.getElementById('util-clock');
        if (!el) return;
        const now = new Date();
        el.innerHTML = `${esc(now.toLocaleDateString('en-US', { weekday: 'long', month: 'short', day: 'numeric' }))}, <b>${esc(now.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }))}</b>`;
    }

    // Child pages that need a manager / player keep the current one (or go to the section index)
    function childHref(c) {
        if (!c.needs) return c.href;
        const value = param(c.needs) || (c.needs === 'm' ? localStorage.getItem('gt-last-manager') : localStorage.getItem('gt-last-player'));
        if (!value) return c.href.replace(/[^/]+\.html$/, 'index.html');
        return `${c.href}?${c.needs}=${encodeURIComponent(value)}`;
    }

    function renderFooter() {
        const holder = document.getElementById('site-footer');
        if (!holder) return;
        holder.outerHTML = `<footer class="site-footer"><div class="wrap">
            <span class="brand-text">Gridiron<small>Fantasy Football</small></span>
            <nav>${NAV.map(n => `<a href="${url(n.href)}">${esc(n.label)}</a>`).join('')}</nav>
        </div></footer>`;
    }

    /* Sub header: crumbs [[label, href], ...], tabs [{label, href, active}], action {label, id} */
    function subHeader({ crumbs = [], tabs = [], action = null }) {
        const holder = document.getElementById('sub-header');
        if (!holder) return;
        holder.innerHTML = `<div class="sub-header"><div class="wrap">
            <div class="crumbs">${crumbs.map(([label, href], i) =>
                (i ? '<span class="sep">/</span>' : '') +
                (href ? `<a href="${href}">${esc(label)}</a>` : `<span class="here">${esc(label)}</span>`)).join('')}</div>
            <nav class="sub-tabs">${tabs.map(t => `<a href="${t.href}" class="${t.active ? 'active' : ''}">${esc(t.label)}</a>`).join('')}</nav>
            ${action ? `<button class="btn btn-accent" id="${action.id}">${esc(action.label)}</button>` : ''}
        </div></div>`;
    }

    // Section tabs straight from the site map (adds ?m= / ?id= where the page needs one)
    function sectionTabs(sectionKey, activeKey, id) {
        const group = SITE_MAP.find(g => g.key === sectionKey);
        return group.children.filter(c => !c.menuOnly).map(c => ({
            label: c.label,
            href: url(c.href) + (c.needs && id ? `?${c.needs}=${encodeURIComponent(id)}` : ''),
            active: c.key === activeKey
        }));
    }

    function hero({ title, logo = '', meta = [], image = 'background-5.png', size = '', dots = true, portrait = '', tools = '' }) {
        const holder = document.getElementById('hero');
        if (!holder) return;
        holder.className = `hero ${size}${portrait ? ' has-portrait' : ''}`;
        holder.style.backgroundImage = `url('${url('assets/images/hero.svg')}')`;
        holder.innerHTML = `<div class="wrap">${tools ? `<div class="hero-tools">${tools}</div>` : ''}
            ${logo ? `<div class="hero-logo"><img src="${logo}" alt=""></div>` : ''}
            <h1 class="hero-title"><span>${esc(title)}</span></h1>
            ${meta.length ? `<div class="hero-meta">${meta.map(m => `<div>${m}</div>`).join('')}</div>` : ''}
        </div>${portrait ? `<img class="hero-portrait" src="${portrait}" alt="" onerror="this.remove()">` : ''}${dots ? '<div class="hero-dots"><span class="on"></span><span></span><span></span><span></span><span></span></div>' : ''}`;
        fitHeroTitle();
    }

    // Keep the hero title on one line: shrink the text to fit, but keep the title box at its
    // full-size height so the spacing (and the hero's height) never changes with the name length.
    function fitHeroTitle() {
        const h1 = document.querySelector('#hero .hero-title');
        if (!h1) return;
        const span = h1.firstElementChild;
        span.style.fontSize = '';
        const full = parseFloat(getComputedStyle(h1).fontSize);
        h1.style.height = `${Math.round(full * 0.95)}px`;
        let size = full;
        while (span.scrollWidth > h1.clientWidth && size > 18) {
            size -= 1;
            span.style.fontSize = `${size}px`;
        }
    }
    window.addEventListener('resize', fitHeroTitle);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(fitHeroTitle);   // re-measure once the display font loads

    function setSeason(season) {
        const el = document.getElementById('util-season');
        if (el) el.innerHTML = `Season <b>${esc(season)}</b>`;
    }

    // <colgroup> with fixed widths, e.g. cols('34%', '8%', ...): tables never size columns to their content
    const cols = (...widths) => `<colgroup>${widths.map(w => `<col style="width:${w}">`).join('')}</colgroup>`;

    // rows/cards with data-href open that page; links inside them (e.g. a manager name) keep their own target
    document.addEventListener('click', e => {
        const row = e.target.closest('[data-href]');
        if (!row || e.target.closest('a, button, select, input')) return;
        if (e.ctrlKey || e.metaKey) window.open(row.dataset.href, '_blank'); else location.href = row.dataset.href;
    });

    /* League management (Gridiron server): ask the server who is signed in. Signed in: "My Team" and, for a
       commissioner, "Manage League" go to the front of the main menu and the drawer, and the util bar gets Sign out.
       Not signed in: a Sign in link. On a plain static copy of the site there is no /api, so nothing is added. */
    async function account() {
        let res;
        try { res = await fetch('/api/auth/me', { credentials: 'same-origin', headers: { Accept: 'application/json' } }); } catch (_) { return; }
        const util = document.querySelector('.util-right');
        if (res.status === 401) {
            if (util) util.insertAdjacentHTML('beforeend', `<a class="util-acct" href="${url('pages/members/login.html')}">Sign in</a>`);
            return;
        }
        if (!res.ok || !(res.headers.get('content-type') || '').includes('json')) return;
        const me = await res.json();
        const commish = (me.leagues || []).some(l => l.role === 'commissioner');
        const links = [{ page: 'my-team', label: 'My Team', href: 'pages/my-team.html' }];
        if (commish) links.push({ page: 'commissioner', label: 'Manage League', href: 'pages/members/commissioner.html' });
        const link = l => `<a href="${url(l.href)}" class="${section === 'members' && page === l.page ? 'active' : ''}">${esc(l.label)}</a>`;
        // desktop: My Team in the main menu, Manage League in the top bar between Search and Sign out (commissioners and the
        // site admin); the phone drawer keeps both
        const nav = document.querySelector('.main-nav');
        if (nav) nav.insertAdjacentHTML('afterbegin', link(links[0]));
        const top = document.querySelector('.drawer-top');
        if (top) top.insertAdjacentHTML('beforeend', links.map(link).join(''));
        if (util && (commish || me.is_admin)) {
            util.insertAdjacentHTML('beforeend', `<a class="util-manage${section === 'members' && page === 'commissioner' ? ' active' : ''}" href="${url('pages/members/commissioner.html')}">Manage League</a>`);
        }
        if (util) {
            util.insertAdjacentHTML('beforeend', `<button class="util-acct" type="button" id="util-signout" title="Signed in as ${esc(me.display_name)}">Sign out</button>`);
            document.getElementById('util-signout').addEventListener('click', async () => {
                try { await fetch('/api/auth/logout', { method: 'POST', credentials: 'same-origin' }); } catch (_) { /* signed out locally anyway */ }
                location.href = url('index.html');
            });
        }
        bell();   // last in the util bar: right of Sign out
    }

    /* The notification bell (Gridiron server, signed in). Polls the unread count every 10 seconds while the page is
       visible; the list loads when opened. Unread items are highlighted until opened or marked read. */
    function bell() {
        // lives at the right end of the top utility bar, after Search and Sign out
        const util = document.querySelector('.util-right');
        if (!util || document.getElementById('nb')) return;
        const box = document.createElement('div');
        box.className = 'nb';
        box.id = 'nb';
        box.innerHTML = `<button class="nb-btn" type="button" aria-label="Notifications" aria-expanded="false">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/></svg>
                <span class="nb-badge" hidden></span></button>
            <div class="nb-panel" hidden>
                <div class="nb-head"><b>Notifications</b><button class="nb-all" type="button">Mark all read</button></div>
                <div class="nb-list"><div class="nb-empty">Loading...</div></div>
            </div>`;
        util.appendChild(box);
        const btn = box.querySelector('.nb-btn'), badge = box.querySelector('.nb-badge'), panel = box.querySelector('.nb-panel'), list = box.querySelector('.nb-list');
        const baseTitle = document.title;
        let latest = null, unread = 0;

        const ago = iso => {
            const s = (Date.now() - new Date(iso).getTime()) / 1000;
            if (s < 60) return 'just now';
            if (s < 3600) return Math.floor(s / 60) + 'm ago';
            if (s < 86400) return Math.floor(s / 3600) + 'h ago';
            return new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
        };
        const api = (path, body) => fetch(path, body ? { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
            : { credentials: 'same-origin' }).then(r => (r.ok ? r.json() : Promise.reject(r.status)));

        function setCount(n) {
            unread = n;
            badge.hidden = !n;
            badge.textContent = n > 99 ? '99+' : String(n);
            btn.classList.toggle('has', n > 0);
            document.title = (n ? `(${n}) ` : '') + baseTitle.replace(/^\(\d+\+?\) /, '');
        }

        async function loadList() {
            const d = await api('/api/notifications');
            setCount(d.unread);
            latest = d.latest_id;
            list.innerHTML = d.items.length ? d.items.map(n => `
                <a class="nb-item${n.read ? '' : ' unread'}" href="${esc(n.link || '#')}" data-id="${n.id}">
                    <span class="nb-dot" aria-hidden="true"></span>
                    <span class="nb-text"><b>${esc(n.title)}</b>${n.body ? `<span>${esc(n.body)}</span>` : ''}
                        <small>${esc(ago(n.created_at))}${n.league_name ? ' · ' + esc(n.league_name) : ''}${n.read ? '' : ' · new'}</small></span>
                </a>`).join('') : '<div class="nb-empty">Nothing yet. Trade offers, answers and waiver results show up here.</div>';
        }

        async function poll() {
            if (document.hidden) return;
            try {
                const s = await api('/api/notifications/summary');
                const fresh = latest !== null && s.latest_id > latest;
                if (fresh) { btn.classList.remove('ping'); void btn.offsetWidth; btn.classList.add('ping'); }
                setCount(s.unread);
                if (!panel.hidden && s.latest_id !== latest) await loadList();
                else latest = latest === null ? s.latest_id : latest;
                if (fresh && panel.hidden) latest = s.latest_id;
            } catch (_) { /* offline or signed out: try again next time */ }
        }

        const open = v => { panel.hidden = !v; btn.setAttribute('aria-expanded', String(v)); if (v) loadList().catch(() => {}); };
        btn.addEventListener('click', e => { e.stopPropagation(); open(panel.hidden); });
        document.addEventListener('click', e => { if (!box.contains(e.target)) open(false); });
        document.addEventListener('keydown', e => { if (e.key === 'Escape') open(false); });
        box.querySelector('.nb-all').addEventListener('click', async () => { try { setCount((await api('/api/notifications/read', { all: true })).unread); await loadList(); } catch (_) {} });
        list.addEventListener('click', async e => {
            const a = e.target.closest('.nb-item');
            if (!a) return;
            e.preventDefault();
            try { await api('/api/notifications/read', { ids: [Number(a.dataset.id)] }); } catch (_) { /* still go */ }
            const href = a.getAttribute('href');
            if (href && href !== '#') location.href = href; else loadList().catch(() => {});
        });
        document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });
        poll();
        setInterval(poll, 10000);
    }

    /* The league's name and logo, from the server (a static copy of the site keeps what's in the page). A brand-new
       install has no accounts yet: every page goes to setup. */
    async function branding() {
        let site;
        try {
            const r = await fetch('/api/site', { credentials: 'same-origin' });
            if (!r.ok || !(r.headers.get('content-type') || '').includes('json')) return;
            site = await r.json();
        } catch (_) { return; }
        if (site.needs_setup && page !== 'setup') { location.replace(url('pages/setup.html')); return; }
        if (site.custom_logo) document.querySelectorAll('.brand img').forEach(img => { img.src = site.logo_url; });
        if (!site.name_set) return;
        const m = site.name.match(/^(.*?)\s+(Fantasy Football League|Fantasy Football|Fantasy League|FFL)$/i);
        const big = m ? m[1] : site.name, small = m ? m[2] : '';
        document.querySelectorAll('.brand-text').forEach(el => {
            el.innerHTML = `${esc(big)}<small>${esc(small || 'Fantasy Football')}</small>`;
        });
        document.querySelectorAll('.brand').forEach(el => el.setAttribute('aria-label', `${site.name} home`));
        const known = /(Gridiron|Gridiron|Gridiron)$/;
        if (known.test(document.title)) document.title = document.title.replace(known, site.name);
    }

    renderHeader();
    renderFooter();
    branding();
    account();
    const color = name => getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim();   // theme colour, e.g. color('accent')
    window.SITE = { ROOT, url, esc, param, subHeader, sectionTabs, hero, setSeason, cols, color, SITE_MAP };
})();
