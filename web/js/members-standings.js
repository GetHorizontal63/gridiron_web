/* Standings: the two divisions side by side, then the overall table. */
(function () {
    'use strict';
    const { h, mount, get, panel } = FFL;
    const TIEBREAKS = {
        h2h_diff_pf: 'head-to-head among the tied teams, then point differential, then points for',
        h2h_pf_diff: 'head-to-head among the tied teams, then points for, then point differential',
        diff_pf: 'point differential, then points for',
    };

    FFL.boot({ active: 'standings', title: 'Standings' }, async (ctx, body) => {
        const s = await get(`/api/leagues/${ctx.leagueId}/standings`);
        const fmt = s.playoff_format || {};
        const all = [];
        for (const d of s.divisions) for (const t of d.teams) all.push(t);
        all.sort((a, b) => a.overall_rank - b.overall_rank);
        mount(body, h('div', { class: 'stack' },
            h('div', { class: 'banner' },
                (s.final ? 'Final regular-season standings.' : 'Through week ' + s.through_week + ' of ' + s.regular_season_weeks + '.'),
                s.playoff_format_name ? ' Playoffs: ' + s.playoff_format_name + '; the lines mark where each group ends.'
                    : ' Top ' + (fmt.championship_per_division || 0) + ' in each division go to the championship bracket; the next ' + (fmt.play_in_per_division || 0) + ' play in.',
                ' GB is games back of the last team in the tier above. Ties are broken by ', TIEBREAKS[s.tiebreak] || s.tiebreak, '.'),
            FFL.divisionPanels(s, ctx.teamId),
            panel('Overall', FFL.standingsTable(all, { mineId: ctx.teamId, overall: true }))));
    });
})();
