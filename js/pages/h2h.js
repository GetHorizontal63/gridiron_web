/* Past Seasons: Head-to-Head Matrix. Every manager's all-time record against every other manager, across every season in
   league.db. Cross-season, like Historic League Moments: same tabs as All Seasons. Styled with the Trailing Form
   Head-to-Head Odds matrix (tf-matrix): row = the manager, column = the opponent, cell = the row manager's W-L, shaded
   by win share on the same win/loss ramp. Games: All, Regular season, or Playoffs (Championship and Gulag brackets
   and placement games). Current managers first, then former managers, each by all-time win share. */
(async function () {
    const { esc, url, param } = SITE;
    const content = document.getElementById('content');
    const b = await GT.load();
    const MODES = { all: 'All', reg: 'Regular', post: 'Playoffs' };
    const S = { games: MODES[param('games')] ? param('games') : 'all' };

    SITE.subHeader({
        crumbs: [['Past Seasons', url('pages/past-seasons/index.html')], ['Head-to-Head Matrix']],
        tabs: [{ label: 'All Seasons', href: url('pages/past-seasons/index.html') },
               { label: 'Head-to-Head Matrix', href: url('pages/past-seasons/h2h.html'), active: true },
               { label: 'Historic League Moments', href: url('pages/past-seasons/moments.html') }]
    });

    const games = await GT.query(`SELECT m.season, m.week, m.season_period AS period, a.display_name AS me, o.display_name AS opp,
                                         t.team_score AS pf, t.opponent_score AS pa
                                  FROM matchup_team_stats t JOIN matchups m ON m.game_id = t.game_id
                                  JOIN owners a ON a.owner_id = t.owner_id JOIN owners o ON o.owner_id = t.opponent_owner_id
                                  ORDER BY m.season, m.week`);
    const seasons = [...new Set(games.map(g => g.season))].sort((x, y) => x - y);
    const latest = seasons[seasons.length - 1];
    const current = new Set(games.filter(g => g.season === latest).map(g => g.me));

    SITE.hero({ title: 'Head-to-Head Matrix', size: 'short', dots: false, image: 'background-7.png',
                meta: [`Every manager against every manager · ${seasons[0]}-${latest}`] });

    const f1 = v => Number(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    const pct = (w, l) => w + l ? (w / (w + l)).toFixed(3).replace(/^0/, '') : '-';
    const mUrl = name => GT.managerHref(name);
    const who = (name, sub = '') => `<a class="team-cell" href="${mUrl(name)}"><img src="${GT.logo(name)}" alt=""><span><b>${esc(name)}</b>${sub ? `<span class="muted"> · ${sub}</span>` : ''}</span></a>`;

    function tally() {
        const keep = g => S.games === 'all' || (S.games === 'reg' ? g.period === 'Regular' : g.period !== 'Regular');
        const pair = {}, tot = {};
        for (const g of games.filter(keep)) {
            const k = `${g.me}|${g.opp}`, p = pair[k] || (pair[k] = { w: 0, l: 0, pf: 0, pa: 0, last: null });
            const t = tot[g.me] || (tot[g.me] = { w: 0, l: 0 });
            const won = g.pf > g.pa;
            p.w += won; p.l += !won; p.pf += g.pf; p.pa += g.pa; p.last = g;
            t.w += won; t.l += !won;
        }
        return { pair, tot };
    }

    function matrix() {
        const { pair, tot } = tally();
        const share = n => { const t = tot[n]; return t && t.w + t.l ? t.w / (t.w + t.l) : -1; };
        const order = (x, y) => share(y) - share(x) || x.localeCompare(y);
        const names = Object.keys(tot);
        const T = [...names.filter(n => current.has(n)).sort(order), ...names.filter(n => !current.has(n)).sort(order)];
        const n = T.length, w = (80 / n).toFixed(3);
        const cell = (a, c) => {
            if (a === c) return '<td class="tf-p tf-self"></td>';
            const p = pair[`${a}|${c}`];
            if (!p) return `<td class="tf-p tf-self" data-tip="${esc(`${a} and ${c} never met`)}"></td>`;
            const s = p.w / (p.w + p.l), k = Math.round(Math.abs(s - 0.5) * 2 * 70);
            const bg = s >= 0.5 ? `color-mix(in srgb, var(--win) ${k}%, var(--surface))` : `color-mix(in srgb, var(--loss) ${k}%, var(--surface))`;
            const L = p.last, lastTxt = `${L.season} ${GT.periodLabel(L.period, L.week)}: ${L.pf > L.pa ? 'W' : 'L'} ${f1(L.pf)}-${f1(L.pa)}`;
            const tip = `${a} vs ${c}: ${p.w}-${p.l} · PF ${f1(p.pf)} · PA ${f1(p.pa)} · Last: ${lastTxt}`;
            return `<td class="tf-p" style="background:${bg}" data-tip="${esc(tip)}">${p.w}-${p.l}</td>`;
        };
        const first = T.findIndex(x => !current.has(x));   // former managers start here, under their own label
        return `<div class="table-scroll"><table class="data-table tf-t tf-matrix h2h-matrix" style="min-width:${180 + n * 36}px">${SITE.cols('12%', ...T.map(() => `${w}%`), '8%')}<thead><tr><th>Row vs column</th>
            ${T.map(t => `<th class="tf-mh" data-tip="${esc(t)}"><img src="${GT.logo(t)}" alt="${esc(t)}"></th>`).join('')}<th class="num">All-time</th></tr></thead><tbody>
            ${T.map((a, i) => `${i === first && i > 0 ? `<tr class="h2h-group"><td colspan="${n + 2}">Former managers</td></tr>` : ''}<tr><td>${who(a)}</td>${T.map(c => cell(a, c)).join('')}
                <td class="num h2h-tot">${tot[a].w}-${tot[a].l}<small>${pct(tot[a].w, tot[a].l)}</small></td></tr>`).join('')}</tbody></table></div>
            <div class="tf-legend tf-scale"><span>Column manager leads</span>
                <span class="tf-ramp-wrap"><span class="tf-ramp"></span><span class="tf-ramp-ticks"><b>0%</b><b>50%</b><b>100%</b></span></span>
                <span>Row manager leads</span></div>`;
    }

    function render() {
        const scope = { all: 'every game, regular season and playoffs', reg: 'regular-season games only', post: 'playoff games only: Championship and Gulag brackets and placement games' }[S.games];
        content.innerHTML = `<div class="wrap page-pad">
            <div class="tf-top"><div class="tf-top-text"><div class="eyebrow">${seasons[0]}-${latest} · ${seasons.length} seasons</div><h2 class="section-title">Head-to-Head Matrix</h2>
                <p class="section-copy">Each row is a manager's all-time record against the manager in each column, ${scope}. Hover a cell for points and the last meeting.</p></div>
                <div class="tf-ctl"><label>Games<span class="seg seg-eq" id="h2h-games">${Object.entries(MODES).map(([k, v]) =>
                    `<button data-k="${k}" class="${S.games === k ? 'on' : ''}">${v}</button>`).join('')}</span></label></div></div>
            <div class="panel"><h3 class="panel-title">All-Time Head-to-Head</h3><p class="tf-sub">Current managers first, then former managers, each sorted by all-time win share. The deeper the colour, the more lopsided the series; grey cells never met.</p>${matrix()}</div>
        </div>`;
        content.querySelectorAll('#h2h-games button').forEach(btn => btn.onclick = () => {
            S.games = btn.dataset.k;
            const u = new URL(location.href); S.games === 'all' ? u.searchParams.delete('games') : u.searchParams.set('games', S.games);
            history.replaceState(null, '', u);
            render();
        });
    }
    render();
})();
