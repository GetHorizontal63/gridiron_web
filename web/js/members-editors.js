/* Small form pieces the commissioner editors share: an "entrant source" picker and a weeks list input. */
(function () {
    'use strict';
    const { h } = FFL;

    /** Parse "15" / "17, 18" / "17-18" into a strictly increasing list of weeks; throws Error with a readable message. */
    function parseWeeks(text, label) {
        const out = [];
        for (const part of String(text).split(',').map((s) => s.trim()).filter(Boolean)) {
            const m = /^(\d+)\s*[-–]\s*(\d+)$/.exec(part);
            if (m) { for (let w = +m[1]; w <= +m[2]; w++) out.push(w); }
            else if (/^\d+$/.test(part)) out.push(+part);
            else throw new Error((label || 'Weeks') + ': "' + part + '" isn\'t a week number');
        }
        if (!out.length) throw new Error((label || 'Weeks') + ': enter at least one week');
        for (let i = 1; i < out.length; i++) if (out[i] <= out[i - 1]) throw new Error((label || 'Weeks') + ': weeks must be in increasing order');
        if (out.some((w) => w < 1 || w > 22)) throw new Error((label || 'Weeks') + ': weeks must be between 1 and 22');
        return out;
    }

    function weeksText(weeks) { return (weeks || []).join(', '); }

    function weeksInput(weeks, attrs) {
        return h('input', Object.assign({ type: 'text', size: 8, value: weeksText(weeks), placeholder: 'e.g. 15 or 17, 18' }, attrs || {}));
    }

    const SOURCE_KINDS = [
        ['team', 'A specific team'], ['division_rank', 'Division rank'], ['overall_rank', 'Overall rank'],
        ['winner', 'Winner of a game'], ['loser', 'Loser of a game'], ['bye', 'Bye'],
    ];

    /**
     * A control for one entrant slot. `env` = {teams: [{id, name}], divisions: [{id, name}], games: [{key, label}]}.
     * Returns {el, get()} where get() gives the source object the API expects.
     */
    function sourceEditor(initial, env) {
        initial = initial || { kind: 'overall_rank', rank: 1 };
        const kind = h('select', { 'aria-label': 'Entrant type' }, SOURCE_KINDS.map(([v, l]) => h('option', { value: v, selected: v === initial.kind }, l)));
        const team = h('select', { 'aria-label': 'Team' }, env.teams.map((t) => h('option', { value: t.id, selected: t.id === initial.team_id }, t.name)));
        const div = h('select', { 'aria-label': 'Division' }, env.divisions.map((d) => h('option', { value: d.id, selected: d.id === initial.division_id }, d.name)));
        const rank = h('input', { type: 'number', min: 1, max: 32, value: initial.rank || 1, 'aria-label': 'Rank', style: { width: '4.5rem' } });
        const game = h('select', { 'aria-label': 'Game' }, env.games.map((g) => h('option', { value: g.key, selected: g.key === initial.game }, g.label)));
        const wrap = h('span', { class: 'row gap-sm' }, kind);
        const parts = { team: [team], division_rank: [div, h('span', { class: 'muted small' }, 'rank'), rank], overall_rank: [h('span', { class: 'muted small' }, 'rank'), rank],
            winner: [game], loser: [game], bye: [] };
        const dyn = h('span', { class: 'row gap-sm' });
        wrap.appendChild(dyn);
        function refresh() { FFL.mount(dyn, parts[kind.value]); }
        kind.addEventListener('change', refresh);
        refresh();
        return {
            el: wrap,
            get() {
                switch (kind.value) {
                    case 'team': return { kind: 'team', team_id: Number(team.value) };
                    case 'division_rank': return { kind: 'division_rank', division_id: Number(div.value), rank: Number(rank.value) };
                    case 'overall_rank': return { kind: 'overall_rank', rank: Number(rank.value) };
                    case 'winner': return { kind: 'winner', game: game.value };
                    case 'loser': return { kind: 'loser', game: game.value };
                    default: return { kind: 'bye' };
                }
            },
        };
    }

    /** An ordered, editable list of entrant sources (seed order, best first). Returns {el, get(), set(list)}. */
    function entrantList(initial, env, opts) {
        opts = opts || {};
        const box = h('div', { class: 'stack gap-sm' });
        let rows = [];
        function draw() {
            FFL.mount(box, rows.map((r, i) => h('div', { class: 'row' },
                h('span', { class: 'pill blue nowrap', style: { minWidth: '3.4rem', textAlign: 'center' } }, opts.pairs ? (i % 2 ? 'B' : 'A') : 'Seed ' + (i + 1)),
                r.ed.el,
                h('button', { class: 'btn tiny', type: 'button', title: 'Move up', disabled: i === 0, onclick: () => move(i, -1) }, '↑'),
                h('button', { class: 'btn tiny', type: 'button', title: 'Move down', disabled: i === rows.length - 1, onclick: () => move(i, 1) }, '↓'),
                h('button', { class: 'btn tiny danger', type: 'button', title: 'Remove', onclick: () => { rows.splice(i, 1); draw(); changed(); } }, '✕'))));
        }
        function move(i, d) { const j = i + d; if (j < 0 || j >= rows.length) return; [rows[i], rows[j]] = [rows[j], rows[i]]; draw(); changed(); }
        function changed() { if (opts.onChange) opts.onChange(rows.length); }
        function add(src) { rows.push({ ed: sourceEditor(src, env) }); }
        (initial || []).forEach(add);
        draw();
        const addBtn = h('button', { class: 'btn small', type: 'button', onclick: () => { add({ kind: 'overall_rank', rank: rows.length + 1 }); draw(); changed(); } }, '+ Add entrant');
        return {
            el: h('div', { class: 'stack gap-sm' }, box, addBtn),
            get: () => rows.map((r) => r.ed.get()),
            size: () => rows.length,
        };
    }

    FFL.editors = { parseWeeks, weeksText, weeksInput, sourceEditor, entrantList, SOURCE_KINDS };
})();
