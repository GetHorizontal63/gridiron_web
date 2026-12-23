/* Members entry: first choose Sign in or Register. Sign in is email + password; Register asks for the join ID (invite code)
   and then creates the account and claims the team. An invite link (/join?token=...) skips straight to the register step. */
(function () {
    'use strict';
    const { h, mount, get, post, qs, run } = FFL;

    const app = document.getElementById('app');
    if (window.SITE) {
        SITE.hero({ title: qs('reset') ? 'Reset password' : 'Sign in', size: 'short', dots: false, image: 'background-5.png' });
        SITE.subHeader({ crumbs: [['Home', SITE.url('index.html')], [qs('reset') ? 'Reset password' : 'Sign in']] });
    }
    let token = qs('token') || '';
    let signedIn = null;

    function safeNext() {
        const n = qs('next') || '';
        return /^[a-z-]+\.html(\?[\w=&%.-]*)?$/.test(n) ? n : 'lineup.html';
    }

    function field(label, input) { return h('label', { class: 'field' }, label, input); }

    const card = h('div', { class: 'auth-card' });

    function show(title, sub, ...kids) {
        mount(card, h('h3', { class: 'hp-panel-title' }, title),
            h('div', { class: 'auth-body' },
                h('div', { class: 'auth-brand' }, h('img', { src: '../../assets/logos/gridiron.png', alt: 'Gridiron' })),
                sub ? h('div', { class: 'sub' }, sub) : null, kids));
    }

    function backTo(label, fn) {
        return h('button', { class: 'auth-back', type: 'button', onclick: fn }, label);
    }

    function failure(err, ex, btn) {
        err.textContent = ex.message;
        err.classList.remove('hidden');
        if (btn) btn.disabled = false;
    }

    // -- step 1: sign in or register ------------------------------------------------------------------------------------------

    function chooseStep() {
        show('Members', 'Gridiron Fantasy Football',
            h('div', { class: 'auth-choice' },
                h('button', { class: 'btn primary block', type: 'button', onclick: signInStep }, 'Sign in'),
                h('button', { class: 'btn block', type: 'button', onclick: () => registerStep() }, 'Register')));
    }

    // -- sign in ----------------------------------------------------------------------------------------------------------------

    function signInStep() {
        const email = h('input', { type: 'email', autocomplete: 'username', required: true });
        const pw = h('input', { type: 'password', autocomplete: 'current-password', required: true });
        const err = h('div', { class: 'banner bad hidden' });
        const btn = h('button', { class: 'btn primary block', type: 'submit' }, 'Sign in');
        const form = h('form', { class: 'stack', novalidate: true }, field('Email', email), field('Password', pw), err, btn);
        form.addEventListener('submit', async (e) => {
            e.preventDefault();
            err.classList.add('hidden');
            try {
                btn.disabled = true;
                await post('/api/auth/login', { email: email.value, password: pw.value });
                if (token) window.location.replace('login.html?token=' + encodeURIComponent(token));   // now signed in: claim the team
                else window.location.replace(safeNext());
            } catch (ex) { failure(err, ex, btn); }
        });
        show('Sign in', 'Welcome back', form, backTo('Back', chooseStep));
        email.focus();
    }

    // -- register: join ID first, then the account ----------------------------------------------------------------------------

    function registerStep(message) {
        const code = h('input', { type: 'text', placeholder: 'Paste your join ID', autocomplete: 'off', autocapitalize: 'off', spellcheck: false, required: true, value: token });
        const err = h('div', { class: 'banner bad' + (message ? '' : ' hidden') }, message || '');
        const btn = h('button', { class: 'btn primary block', type: 'submit' }, 'Continue');
        const form = h('form', { class: 'stack', novalidate: true }, field('Join ID', code), err, btn,
            h('p', { class: 'center small muted' }, 'Your commissioner sends you a join ID (or a link). Already have an account? ',
                h('a', { href: '#', onclick: (e) => { e.preventDefault(); signInStep(); } }, 'Sign in')));
        form.addEventListener('submit', async (e) => {
            e.preventDefault();
            err.classList.add('hidden');
            const v = code.value.trim().replace(/^.*token=/, '');
            if (!v) return failure(err, new Error('Enter your join ID.'), btn);
            try {
                btn.disabled = true;
                const preview = await get('/api/invites/' + encodeURIComponent(v));
                token = v;
                accountStep(preview);
            } catch (ex) {
                failure(err, ex.status === 404 ? new Error('That join ID is invalid, expired or already used. Ask the commissioner for a new one.') : ex, btn);
            }
        });
        show('Register', 'Enter your join ID', form, backTo('Back', chooseStep));
        code.focus();
    }

    function accountStep(preview) {
        if (signedIn) {
            const btn = h('button', { class: 'btn primary block', type: 'button' }, 'Claim ' + preview.team_name);
            btn.addEventListener('click', () => run(btn, async () => {
                await post('/api/invites/accept', { token });
                window.location.replace('lineup.html');
            }));
            show('Join', preview.league_name + ' ' + preview.season,
                h('div', { class: 'stack' }, h('p', {}, 'Signed in as ', h('b', {}, signedIn.display_name), '. Claim ', h('b', {}, preview.team_name), '?'), btn));
            return;
        }
        const email = h('input', { type: 'email', autocomplete: 'username', required: true });
        const name = h('input', { type: 'text', maxlength: 40, autocomplete: 'nickname', value: preview.owner_name || '', required: true });
        const pw = h('input', { type: 'password', autocomplete: 'new-password', minlength: 10, required: true });
        const err = h('div', { class: 'banner bad hidden' });
        const btn = h('button', { class: 'btn primary block', type: 'submit' }, 'Create account and claim team');
        const form = h('form', { class: 'stack', novalidate: true },
            h('div', { class: 'banner' }, 'You\'re joining ', h('b', {}, preview.league_name + ' ' + preview.season), ' as ', h('b', {}, preview.team_name),
                preview.role === 'commissioner' ? ' (commissioner)' : ''),
            field('Email', email), field('Your name', name), field('Password (10+ characters)', pw), err, btn);
        form.addEventListener('submit', async (e) => {
            e.preventDefault();
            err.classList.add('hidden');
            try {
                btn.disabled = true;
                await post('/api/auth/register', { invite_token: token, email: email.value, display_name: name.value, password: pw.value });
                window.location.replace('lineup.html');
            } catch (ex) { failure(err, ex, btn); }
        });
        show('Register', 'Create your account', form,
            h('p', { class: 'center small muted', style: { marginTop: '1rem' } }, 'Already have an account? ',
                h('a', { href: '#', onclick: (e) => { e.preventDefault(); signInStep(); } }, 'Sign in first')),
            backTo('Use a different join ID', () => { token = ''; registerStep(); }));
        email.focus();
    }

    // -- password reset (a one-time link from the commissioner) -----------------------------------------------------------------

    async function resetStep(resetToken) {
        let who;
        try { who = await get('/api/password-reset/' + encodeURIComponent(resetToken)); } catch (e) {
            show('Reset password', 'Link not valid', h('div', { class: 'banner bad' }, e.message), backTo('Go to sign in', chooseStep));
            return;
        }
        const pw = h('input', { type: 'password', autocomplete: 'new-password', minlength: 10, required: true });
        const again = h('input', { type: 'password', autocomplete: 'new-password', minlength: 10, required: true });
        const err = h('div', { class: 'banner bad hidden' });
        const btn = h('button', { class: 'btn primary block', type: 'submit' }, 'Set new password');
        const form = h('form', { class: 'stack', novalidate: true },
            h('div', { class: 'banner' }, 'Choose a new password for ', h('b', {}, who.display_name), ' (' + who.email + ').'),
            field('New password (10+ characters)', pw), field('Type it again', again), err, btn);
        form.addEventListener('submit', async (e) => {
            e.preventDefault();
            err.classList.add('hidden');
            if (pw.value !== again.value) return failure(err, new Error('The two passwords don\'t match.'), btn);
            try {
                btn.disabled = true;
                await post('/api/password-reset', { token: resetToken, password: pw.value });
                window.location.replace('lineup.html');
            } catch (ex) { failure(err, ex, btn); }
        });
        show('Reset password', 'Choose a new password', form);
        pw.focus();
    }

    async function main() {
        mount(app, card);
        if (qs('reset')) { await resetStep(qs('reset')); return; }
        try { signedIn = await get('/api/auth/me'); } catch (e) { /* not signed in */ }

        if (token) {                                    // an invite link: straight to the register step
            let preview = null;
            try { preview = await get('/api/invites/' + encodeURIComponent(token)); } catch (e) {
                if (e.status !== 404) {                 // the server didn't answer properly: the link may be fine
                    registerStep('Could not check this invite (' + (e.message || 'server error') + '). Wait a moment and reload the page.');
                    return;
                }
                token = '';
                registerStep('This invite link is invalid, expired or already used. Ask the commissioner for a new one.');
                return;
            }
            if (qs('signin') && !signedIn) { signInStep(); return; }
            accountStep(preview);
            return;
        }

        if (signedIn) { window.location.replace(safeNext()); return; }
        chooseStep();
    }

    main();
})();
