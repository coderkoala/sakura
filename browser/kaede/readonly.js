/**
 * Read-only runs: an automation flagged `readOnly` may look, search, list and
 * read, but never press a control that would change the site's data.
 *
 *     defineAutomation({
 *         name: 'carriers/icargo/bookings',
 *         readOnly: true,                                    // or { allow: ['Send me an email'], block: ['dispatch'] }
 *     }, async ({ flow }) => {
 *         await flow.click('List');                          // fine
 *         await flow.click('Save');                          // throws READ_ONLY before the pointer moves
 *     });
 *
 * What counts as a write
 *   A control is refused when a word of its label is a write verb: save,
 *   create, edit, update, modify, amend, change, delete, remove, add, new,
 *   insert, submit, confirm, book, approve, accept, reject, execute, issue,
 *   finalise, post, send, upload, import, assign, allocate, release,
 *   transfer, split, merge, void, generate, reserve, capture, reopen,
 *   activate, deactivate, enable, disable, lock, unlock, duplicate, clone,
 *   register, declare, offload, and their forms (saving, saved, edited,
 *   submitted …). "Cancel" and "Close" alone dismiss a dialog and are
 *   allowed; with a noun after them ("Cancel Booking", "Close Flight") they
 *   are writes. Nouns are not verbs: "Bookings", "List Bookings" pass.
 *
 * Where the label comes from
 *   The control's text (when it is short, as a button's is), its value,
 *   aria-label, aria-labelledby, title, the alt of an image inside it, and
 *   its id and name split into words ("btnSaveBooking" → btn save booking).
 *
 * Two fences
 *   1. In Node: every click the hand makes (human.humanClick, and through it
 *      flow.click, submit, fillForm, clickIfPresent) and every Enter or Space
 *      pressed on a control is checked first, and refused with an error
 *      whose code is READ_ONLY.
 *   2. In every page and frame: a capture-phase listener stops the click,
 *      the pointer press, Enter or Space on, and the form submission by, any
 *      such control, whoever caused it (raw `page.click`, a page script, the
 *      browser's implicit submission). Each one is reported, and a run that
 *      had one fails even if the automation carried on.
 *
 * `allow` takes exact labels (compared case- and space-insensitively) or
 * RegExps, for the few controls a read-only job must press anyway (a
 * sign-in's "Send me an email"). An entry may also be an object, for a
 * control a site uses everywhere for reads and writes alike (iCargo sends
 * List, Switch Role and Save through one hidden "platFormSubmit"):
 *   { label, frame }   allowed only inside a frame of that name (window.name)
 *   { label, action }  allowed only when the form it submits posts to a URL
 *                      matching `action` (a RegExp, or text it must contain)
 * Both may be given; then both must hold. `block` adds words. A refusal
 * reports the form's action, so the right `action` can be read off the log.
 *
 * It is a fence against mistakes, not a sandbox: a page script that writes on
 * a timer, or a keyboard shortcut the site binds to save, is not seen.
 *
 * @module automation/src/readonly
 */

const WRITE_VERBS = [
    'save[sd]?', 'saving',
    'create[sd]?', 'creating',
    'edit(s|ed|ing)?',
    'update[sd]?', 'updating',
    'modif(y|ies|ied|ying)',
    'amend(s|ed|ing)?',
    'change[sd]?', 'changing',
    'delete[sd]?', 'deleting',
    'remov(e|es|ed|ing)',
    'add(s|ed|ing)?',
    'new',
    'insert(s|ed|ing)?',
    'submit(s|ted|ting)?',
    'confirm(s|ed|ing)?',
    '(re)?book(s|ed)?',
    'approv(e|es|ed|ing)',
    'accept(s|ed|ing)?',
    'reject(s|ed|ing)?',
    'execut(e|es|ed|ing)',
    '(re)?issu(e|es|ed|ing)',
    'finali[sz](e|es|ed|ing)',
    'post(s|ed|ing)?',
    '(re)?send(s|ing)?', 'sent',
    'upload(s|ed|ing)?',
    'import(s|ed|ing)?',
    'assign(s|ed|ing)?',
    'allocat(e|es|ed|ing)', 'allot(s|ted|ting)?',
    'releas(e|es|ed|ing)',
    'transfer(s|red|ring)?',
    'split(s|ting)?',
    'merg(e|es|ed|ing)',
    'void(s|ed|ing)?',
    'generat(e|es|ed|ing)',
    'reserv(e|es|ed|ing)',
    'captur(e|es|ed|ing)',
    'reopen(s|ed|ing)?',
    'activat(e|es|ed|ing)', 'deactivat(e|es|ed|ing)',
    'enabl(e|es|ed|ing)', 'disabl(e|es|ed|ing)',
    'lock(s|ed|ing)?', 'unlock(s|ed|ing)?',
    'duplicat(e|es|ed|ing)', 'clon(e|es|ed|ing)',
    'register(s|ed|ing)?',
    'declar(e|es|ed|ing)',
    'offload(s|ed|ing)?',
];

/** A dismissal on its own; a write with a noun after it. */
const DISMISS_VERBS = ['cancel', 'close'];

/** What may follow a dismissal and still only dismiss. */
const DISMISS_OBJECTS = ['window', 'dialog', 'popup', 'pop', 'up', 'panel', 'tab', 'this', 'screen', 'menu', 'x', 'search', 'filter', 'btn', 'button', 'icon'];

/**
 * @typedef {object} ReadOnlyPolicy
 * @property {string} verbs            the write verbs, one regex source
 * @property {string[]} dismissVerbs
 * @property {string[]} dismissObjects
 * @property {string[]} allow          exact labels, normalised
 * @property {string[]} allowPatterns  regex sources (flags i)
 * @property {Array<{frame?: string, action?: string, label?: string, pattern?: string}>} frameAllow  allowed only in that frame and/or for that form action
 */

/**
 * The policy an automation asked for, or null when it is not read-only.
 *
 * @param {boolean|{allow?: Array<string|RegExp|{label: string|RegExp, frame?: string, action?: string|RegExp}>, block?: string[]}|null|undefined} flag
 * @returns {ReadOnlyPolicy|null}
 */
export function readOnlyPolicy(flag) {
    if (!flag) {
        return null;
    }

    const options = flag === true ? {} : flag;
    const extra = (options.block ?? []).map((word) => String(word).toLowerCase().replace(/[^a-z0-9]/g, '')).filter(Boolean);
    const allow = [];
    const allowPatterns = [];
    const frameAllow = [];

    for (const entry of options.allow ?? []) {
        if (entry && typeof entry === 'object' && !(entry instanceof RegExp)) {
            if (!entry.frame && !entry.action) {
                throw new Error('A readOnly.allow entry given as an object needs a frame or an action to scope it.');
            }
            frameAllow.push({
                ...(entry.frame ? { frame: normaliseLabel(entry.frame) } : {}),
                ...(entry.action ? { action: entry.action instanceof RegExp ? entry.action.source : String(entry.action).replace(/[.*+?^${}()|[\]\\]/g, '\\$&') } : {}),
                ...(entry.label instanceof RegExp ? { pattern: entry.label.source } : { label: normaliseLabel(entry.label) }),
                // Allowed only on a control the automation marked as the one it means to press (markIntended):
                // a stray key or a click that lands on it by accident stays refused.
                ...(entry.intended ? { intended: true } : {}),
            });
        } else if (entry instanceof RegExp) {
            allowPatterns.push(entry.source);
        } else {
            allow.push(normaliseLabel(entry));
        }
    }

    return {
        verbs: `^(?:${[...WRITE_VERBS, ...extra].join('|')})$`,
        dismissVerbs: DISMISS_VERBS,
        dismissObjects: DISMISS_OBJECTS,
        allow,
        allowPatterns,
        frameAllow,
        // Frames where EVERY request that is not a plain GET is refused unless an allow entry's action names it
        // (a capture screen while Save is probed or pressed: a save whose name says nothing is still caught).
        strictFrames: (options.strictFrames ?? []).map((name) => String(name).toLowerCase()),
    };
}

/**
 * The stricter of an automation's own flag and a run's: a run may make an
 * automation read-only, never the other way round.
 */
export function effectiveReadOnly(definitionFlag, runFlag) {
    return readOnlyPolicy(definitionFlag) ?? readOnlyPolicy(runFlag);
}

export function normaliseLabel(value) {
    return String(value ?? '').toLowerCase().replace(/\s+/g, ' ').trim();
}

/**
 * Whether a control with these labels is a write under a policy. Runs in Node
 * and, serialised, in the page: it must stay self-contained.
 *
 * @param {string[]} labels
 * @param {ReadOnlyPolicy} policy
 * @param {string} [frameName]  the window.name of the frame the control is in
 * @param {string} [action]     the URL the control's form posts to
 * @param {boolean} [intended]  the automation marked this control as the one it means to press
 * @returns {{blocked: boolean, word?: string, label?: string}}
 */
export function classifyLabels(labels, policy, frameName = '', action = '', intended = false) {
    const verbs = new RegExp(policy.verbs, 'i');
    const clean = labels.map((label) => String(label ?? '').replace(/\s+/g, ' ').trim()).filter(Boolean);
    const frame = String(frameName ?? '').toLowerCase().trim();
    const inFrame = (policy.frameAllow ?? []).filter((entry) => (!entry.frame || (frame !== '' && entry.frame === frame))
        && (!entry.action || (String(action ?? '') !== '' && new RegExp(entry.action, 'i').test(String(action))))
        && (!entry.intended || intended === true));

    for (const label of clean) {
        const lower = label.toLowerCase();

        if (policy.allow.includes(lower) || policy.allowPatterns.some((source) => new RegExp(source, 'i').test(label))) {
            return { blocked: false };
        }

        if (inFrame.some((entry) => (entry.pattern ? new RegExp(entry.pattern, 'i').test(label) : entry.label === lower))) {
            return { blocked: false };
        }
    }

    for (const label of clean) {
        const words = label
            .replace(/([a-z])([A-Z])/g, '$1 $2')
            .replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2')
            .toLowerCase()
            .replace(/\bre-(?=[a-z])/g, 're')
            .split(/[^a-z0-9]+/)
            .filter(Boolean);

        for (let i = 0; i < words.length; i += 1) {
            if (verbs.test(words[i])) {
                return { blocked: true, word: words[i], label };
            }

            if (policy.dismissVerbs.includes(words[i])) {
                const rest = words.slice(i + 1).filter((word) => !policy.dismissObjects.includes(word));

                if (rest.length > 0) {
                    return { blocked: true, word: `${words[i]} ${rest[0]}`, label };
                }
            }
        }
    }

    return { blocked: false };
}

/**
 * The control an event lands on, and the labels it goes by. Runs in the page
 * (locator.evaluate and the guard script): it must stay self-contained.
 *
 * @param {Element} start
 * @returns {{control: boolean, labels: string[], tag: string}}
 */
export function controlLabels(start) {
    const SELECTOR = 'button, a[href], a[onclick], input[type=submit], input[type=button], input[type=image], input[type=reset], '
        + '[role=button], [role=menuitem], [role=link], [role=tab], [role=option], [onclick], [ng-click], [data-action]';
    const el = start && start.nodeType === 1 ? start.closest(SELECTOR) : null;

    if (!el) {
        return { control: false, labels: [], tag: start && start.tagName ? start.tagName.toLowerCase() : '', action: '' };
    }

    const labels = [];
    const add = (value) => {
        if (value !== null && value !== undefined && String(value).trim() !== '') {
            labels.push(String(value));
        }
    };
    const text = (el.innerText ?? el.textContent ?? '').replace(/\s+/g, ' ').trim();
    const buttonLike = el.matches('button, input, [role=button], [role=menuitem], [role=tab], a');

    // A row or a card with an onclick carries its data as text ("… Confirmed"); a button's text is short.
    if (text && (buttonLike ? text.split(' ').length <= 8 : text.split(' ').length <= 4)) {
        add(text);
    }

    if (el.tagName === 'INPUT') {
        add(el.value);
    }

    add(el.getAttribute('aria-label'));
    add(el.getAttribute('title'));
    add(el.getAttribute('alt'));
    add(el.id);
    add(el.getAttribute('name'));

    for (const id of (el.getAttribute('aria-labelledby') ?? '').split(/\s+/).filter(Boolean)) {
        add(el.ownerDocument.getElementById(id)?.textContent);
    }

    for (const img of el.querySelectorAll('img[alt], img[title]')) {
        add(img.getAttribute('alt'));
        add(img.getAttribute('title'));
    }

    const form = el.form ?? el.closest('form');
    const action = form ? String(el.getAttribute('formaction') ? el.formAction : form.action ?? '') : '';
    // Marked by the automation, for a moment, as the one control it means to press now (markIntended).
    const intended = Number(el.getAttribute('data-automation-intended') ?? 0) > Date.now();
    // Inside a question the portal put up (a modal or a dialog of any kind the portal draws).
    const inDialog = Boolean(el.closest('.ui-dialog, [role=dialog], [role=alertdialog], .modal'));

    return { control: true, labels, tag: el.tagName.toLowerCase(), action, intended, inDialog };
}

/** The error a refused control raises. */
export class ReadOnlyViolation extends Error {
    constructor(verdict, where = 'click') {
        super(`Read-only run: refused to ${where} "${verdict.label}" (a write: "${verdict.word}"). Add it to readOnly.allow if it only reads.`);
        this.name = 'ReadOnlyViolation';
        this.code = 'READ_ONLY';
        this.verdict = verdict;
    }
}

const guarded = new WeakMap();

/** The policy guarding a page's context, if any (human.js asks before every click). */
export function policyOf(page) {
    const context = typeof page?.context === 'function' ? page.context() : null;
    return context ? guarded.get(context)?.policy ?? null : null;
}

/**
 * Refuse, in Node, a click on a write control. A no-op on a page that is not
 * read-only. The refusal is also reported, so a run that catches it still
 * fails.
 *
 * @param {import('patchright').Page} page
 * @param {import('patchright').Locator} locator
 * @param {string} [where]
 * @param {{ timeout?: number }} [options] how long to wait for the element (the default timeout if not given)
 */
export async function assertAllowed(page, locator, where = 'click', options = {}) {
    const context = typeof page?.context === 'function' ? page.context() : null;
    const state = context ? guarded.get(context) : null;

    if (!state) {
        return;
    }

    const wait = options.timeout ? { timeout: options.timeout } : undefined;
    const found = await locator.evaluate(controlLabels, undefined, wait).catch(() => null);

    if (!found?.control) {
        return;
    }

    const frameName = await locator.evaluate((el) => el.ownerDocument.defaultView?.name ?? '', undefined, wait).catch(() => '');
    const verdict = state.dialogLock && found.inDialog && !found.intended
        ? { blocked: true, word: 'unapproved answer', label: found.labels[0] ?? 'a control in a question' }
        : classifyLabels(found.labels, state.policy, frameName, found.action, found.intended);

    if (verdict.blocked) {
        state.onBlocked({ label: verdict.label, word: verdict.word, kind: `refused ${where}`, url: page.url(), frame: frameName, action: found.action });
        throw new ReadOnlyViolation(verdict, where);
    }
}

/** Whether pressing these keys activates the focused control (Enter, Space, NumpadEnter). */
export function activates(keys) {
    return /(^|\+)(Enter|NumpadEnter|Space| )$/.test(String(keys));
}

/**
 * Refuse, in Node, a key press that would activate the focused write control. Only on a
 * regularBrowser run (actions fence): the full fence already stops such a key in the page
 * (keydown, submit), so every other run is unchanged. Reads the focused element only; a press
 * with nothing focused, or with focus inside a frame, is not checked here.
 *
 * @param {import('patchright').Page} page
 * @param {string} keys "Enter", "Space", "Control+Enter"…
 */
export async function assertKeyAllowed(page, keys) {
    const context = typeof page?.context === 'function' ? page.context() : null;

    if (!context || guarded.get(context)?.fence !== 'actions' || !activates(keys)) {
        return;
    }

    const focused = page.locator(':focus');

    if (await focused.count().catch(() => 0) !== 1) {
        return;
    }

    await assertAllowed(page, focused, `press ${keys} on`, { timeout: 1_000 });
}

/** The path a page's fence reports a refusal to; intercepted by the context, never sent to the site. */
export const BEACON_PATH = '/__automation-readonly-blocked__';

const QUEUE_ATTRIBUTE = 'data-automation-readonly-queue';

/**
 * Fence a whole browser context: every page and frame in it, now and later.
 *
 * @param {import('patchright').BrowserContext} context
 * @param {ReadOnlyPolicy} policy
 * @param {(event: object) => void} onBlocked
 * @param {{fence?: 'full'|'actions'}} [options]  'actions': only Kaede's own clicks, keys and selects are
 *        checked, in Node, before they happen (assertAllowed: human.js, flow.js). No route, no init script,
 *        no beacon, nothing in the page: the session stays the ordinary browser it is (regularBrowser).
 */
export async function guardContext(context, policy, onBlocked, { fence = 'full' } = {}) {
    const seen = new Set();
    const deliver = (event) => {
        if (!event || typeof event !== 'object' || seen.has(event.id)) {
            return;
        }
        seen.add(event.id);
        const { id: _id, ...rest } = event;
        onBlocked(rest);
    };
    const state = {
        policy,
        onBlocked,
        deliver,
        strictFrames: [...(policy.strictFrames ?? [])],
        strictAllow: [],
        // How many more requests the strict allowance lets through (setStrictFrames, grantStrict), and the ones it did.
        strictBudget: 0,
        strictPassed: [],
        // Paths refused whatever the mode until lifted (denyPaths): a save's own path while a capture is typing.
        deny: [],
        // While on, a control inside a question the portal put up is pressed only when marked (lockDialogs).
        dialogLock: false,
        fence: fence === 'actions' ? 'actions' : 'full',
    };
    guarded.set(context, state);

    if (state.fence === 'actions') {
        return;
    }

    /*
     * How a refusal gets out of the page. Not an exposed binding: under
     * patchright a page's world cannot reach one, and the automation's world
     * gets a raw binding that accepts the call and delivers nothing (seen
     * 2026-10-12). So every refusal is queued on the DOM, which both worlds
     * share, and also beaconed to BEACON_PATH on the page's own origin, which
     * this route answers before it leaves the browser (immediate, and it
     * survives the page navigating away). The queues are drained while the run
     * goes and once more at its end (flushBlocked); ids keep one refusal from
     * counting twice.
     */
    await context.route((url) => url.pathname === BEACON_PATH, async (route) => {
        try {
            deliver(JSON.parse(route.request().postData() ?? 'null'));
        } catch (_) {
            // A malformed report is not a refusal.
        }
        await route.fulfill({ status: 204, body: '' }).catch(() => {});
    });

    /*
     * The third fence, at the network: a request whose path names a write
     * (".../captureawb.save.do") is aborted before it leaves the browser,
     * whatever sent it. The two fences above stop clicks and form
     * submissions; a script that saves by XHR or fetch passes both, and this
     * is what stops it. Pages, XHR and fetch only (a script file called
     * save.js is not a write). An allow entry with an `action` (and a
     * `frame`, when given) lets its request through. Every other request is
     * handed on with fallback(), so other routes (patchright's own) still run.
     */
    await context.route((url) => state.strictFrames.length > 0 || state.deny.length > 0 || classifyRequestPath(url.pathname, policy).blocked, async (route) => {
        const request = route.request();
        const frameName = (() => {
            try {
                return request.frame().name();
            } catch (_) {
                return '';
            }
        })();
        const pathname = new URL(request.url()).pathname;
        const reading = ['GET', 'HEAD'].includes(request.method());
        const refuse = async (word) => {
            deliver({ id: `request-${request.url()}-${Date.now()}`, label: pathname.split('/').pop(), word, kind: `request ${request.method()}`, url: request.url(), frame: frameName, action: request.url() });
            await route.abort('blockedbyclient').catch(() => {});
        };

        // A path denied for now (a save's own, while a capture types) leaves by no method but a read, from no frame.
        if (!reading && pathname !== BEACON_PATH && state.deny.some((entry) => entry.test(pathname))) {
            await refuse('denied while typing');
            return;
        }

        // A plain GET of a static file is a read whatever it is called ("importmap.json" is no import).
        const staticRead = reading && /\.(json|m?js|css|map)$/i.test(pathname);
        const named = staticRead ? { blocked: false } : classifyRequestPath(pathname, policy);
        // Strict means every request that is not a plain GET, whatever kind (a beacon, a form, a ping): only what is
        // named for this run, and only as many times as it was granted, or a List the policy allows.
        const inStrictFrame = (state.strictFrames.includes('*') || state.strictFrames.includes(frameName.toLowerCase()))
            && !reading && pathname !== BEACON_PATH;

        if (inStrictFrame) {
            if (state.strictBudget > 0 && state.strictAllow.some((entry) => entry.test(pathname))) {
                state.strictBudget -= 1;
                state.strictPassed.push({ method: request.method(), path: pathname, frame: frameName, at: new Date().toISOString() });
                await route.fallback().catch(() => {});
                return;
            }

            if (requestAllowed(request.url(), frameName, policy)) {
                await route.fallback().catch(() => {});
                return;
            }

            await refuse(state.strictAllow.some((entry) => entry.test(pathname)) ? 'strict: already sent once' : (named.word ?? 'strict'));
            return;
        }

        if (!['document', 'xhr', 'fetch'].includes(request.resourceType()) || !named.blocked || requestAllowed(request.url(), frameName, policy)) {
            await route.fallback().catch(() => {});
            return;
        }

        await refuse(named.word);
    });

    const script = guardScript(policy);

    // The page's own world, before its scripts run. Under patchright it is injected into each HTML response
    // through a route, so a page made with setContent never gets it.
    await context.addInitScript({ content: script });

    // The automation's world too (patchright's isolated world; under plain Playwright the same world, where the
    // second run only re-checks its listeners). Its listeners see the page's events, so it blocks where the
    // init script is missing. Put back on every navigation and every new frame.
    const arm = (frame) => frame.evaluate(script)
        .then(() => (state.dialogLock ? frame.evaluate(setDialogLock, true) : null))
        .catch(() => {});
    const armAll = (page) => Promise.all(page.frames().map((frame) => Promise.race([arm(frame), new Promise((done) => setTimeout(done, 3_000))])));
    const watch = (page) => {
        // setContent and goto return only once the guard is armed again: a document they replace starts
        // unguarded in the automation's world, and the next click could beat the events below to it.
        for (const method of ['setContent', 'goto']) {
            const original = page[method].bind(page);
            page[method] = async (...args) => {
                const result = await original(...args);
                await armAll(page);
                return result;
            };
        }
        page.frames().forEach(arm);
        page.on('framenavigated', arm);
        page.on('frameattached', arm);
        page.on('domcontentloaded', () => page.frames().forEach(arm));
        page.on('load', () => page.frames().forEach(arm));
    };

    context.pages().forEach(watch);
    context.on('page', watch);

    let polling = false;
    const poll = setInterval(() => {
        if (polling) {
            return;
        }
        polling = true;
        flushBlocked(context).catch(() => {}).finally(() => { polling = false; });
    }, 1_000);
    poll.unref?.();
    context.on('close', () => clearInterval(poll));

    // Pages already open (a session opens its first before the fence goes up) get it now.
    for (const page of context.pages()) {
        await armAll(page);
    }
}

/**
 * From now on, in these frames, refuse every request that is not a plain GET
 * unless an allow entry's action names it. A capture turns this on just
 * before it presses Save (and never turns it off): the save, whatever its
 * action is called, is the one request let through, and only when the
 * profile names it.
 *
 * `allow` is this run's own exceptions inside those frames (a capture's
 * save action, for the carrier it runs against and only in save mode), so
 * what one profile may send is never let through for another.
 *
 * `'*'` makes every frame strict: a Save whose request leaves from the top
 * window or another frame is held to the same rule.
 *
 * @param {import('patchright').BrowserContext} context
 * @param {string[]} frames  frame names, or '*'
 * @param {{allow?: RegExp[]}} [options]
 */
export function setStrictFrames(context, frames, { allow = [], budget = 0 } = {}) {
    const state = fenceOf(context, 'setStrictFrames');

    state.strictFrames = frames.map((name) => String(name).toLowerCase());
    state.strictAllow = allow.filter((entry) => entry instanceof RegExp);
    state.strictBudget = Math.max(0, Math.floor(Number(budget) || 0));
}

/**
 * Let the strict allowance through `count` more times: after the automation itself pressed something that sends it
 * again (an approved answer to a question Save asked). Never more than it was given: a save re-sent by the page on its
 * own finds the allowance spent and is refused.
 */
export function grantStrict(context, count = 1) {
    const state = fenceOf(context, 'grantStrict');

    state.strictBudget += Math.max(0, Math.floor(Number(count) || 0));
}

/** End the strict allowance: nothing more is let through, whatever was granted. */
export function closeStrict(context) {
    fenceOf(context, 'closeStrict').strictBudget = 0;
}

/** What the strict allowance let through so far, in order: the transcript of the one write a run may make. */
export function strictPassed(context) {
    return [...(guarded.get(context)?.strictPassed ?? [])];
}

/**
 * Refuse these paths by any method but a read, from any frame, until called again with []. A capture denies its
 * save's own path while it types, so a key or a click that lands on Save by accident sends nothing.
 *
 * @param {import('patchright').BrowserContext} context
 * @param {RegExp[]} paths
 */
export function denyPaths(context, paths) {
    fenceOf(context, 'denyPaths').deny = paths.filter((entry) => entry instanceof RegExp);
}

/**
 * While on, a control inside a question the portal put up (a dialog or modal) is pressed only when the automation
 * marked it (markIntended): a click that lands on Yes because the question appeared under the pointer, or a key
 * pressed while the focus sat on one of its buttons, is refused in the page and in Node.
 */
export async function lockDialogs(context, on = true) {
    const state = fenceOf(context, 'lockDialogs');

    state.dialogLock = Boolean(on);
    await Promise.all(context.pages().flatMap((page) => page.frames().map((frame) => frame.evaluate(setDialogLock, state.dialogLock).catch(() => {}))));
}

/**
 * Mark a control, for a few seconds, as the one the automation means to press now: a fence entry with `intended`
 * lets it through, and a locked question's button needs it. Returns the unmarking, for a finally.
 *
 * @param {import('patchright').Locator} locator
 * @param {number} [forMs]
 * @returns {Promise<() => Promise<void>>}
 */
export async function markIntended(locator, forMs = 5_000) {
    // A regularBrowser run has no in-page guard to read the mark: leave the page as the site served it.
    const context = typeof locator.page === 'function' ? locator.page()?.context?.() : null;

    if (context && guarded.get(context)?.fence === 'actions') {
        return async () => {};
    }

    await locator.evaluate((el, ms) => {
        const SELECTOR = 'button, a[href], a[onclick], input[type=submit], input[type=button], input[type=image], input[type=reset], '
            + '[role=button], [role=menuitem], [role=link], [role=tab], [role=option], [onclick], [ng-click], [data-action]';
        (el.closest(SELECTOR) ?? el).setAttribute('data-automation-intended', String(Date.now() + ms));
    }, forMs);

    return () => locator.evaluate((el) => {
        for (const marked of el.ownerDocument.querySelectorAll('[data-automation-intended]')) {
            marked.removeAttribute('data-automation-intended');
        }
    }).catch(() => {});
}

/** Runs in a frame: the question lock's flag, on the frame's own root, which both worlds and the guard read. */
function setDialogLock(on) {
    const root = document.documentElement;

    if (root) {
        root.toggleAttribute('data-automation-dialog-lock', on);
    }
}

function fenceOf(context, name) {
    const state = guarded.get(context);

    if (!state) {
        throw new Error(`${name}: this context has no read-only fence.`);
    }

    // Nothing in the page enforces strict frames, denied paths or locked questions on this fence.
    if (state.fence === 'actions') {
        throw new Error(`${name}: this run's fence checks Kaede's own actions only (regularBrowser); it has no network fence to set.`);
    }

    return state;
}

/**
 * Whether a request path names a write: its segments (split on "/" and ".",
 * and at camel case) read through the same verbs as a control's label.
 * ".../operations.shipment.captureawb.save.do" → "save"; "listBooking.do",
 * "listmessageinbox.do", "/idp/idx/challenge/answer" → none.
 *
 * @returns {{blocked: boolean, word?: string}}
 */
export function classifyRequestPath(pathname, policy) {
    const words = String(pathname ?? '')
        .replace(/\.(do|jsp|action|json|html?)$/i, '')
        .split(/[/.\-_]+/)
        .filter(Boolean)
        .flatMap((part) => part.replace(/([a-z])([A-Z])/g, '$1 $2').split(' '))
        .map((word) => word.toLowerCase());
    const verbs = new RegExp(policy.verbs, 'i');
    const word = words.find((candidate) => verbs.test(candidate) || GLUED_WRITE.test(candidate));

    return word ? { blocked: true, word } : { blocked: false };
}

/**
 * A write verb at the start of a glued word ("executeawb", "saveawb",
 * "sendfhl"), as iCargo names its actions. Not "capture" or "book": those
 * are iCargo module names on read actions too ("capturehawb.listhawbdetails",
 * "bookingdetails").
 */
const GLUED_WRITE = /^(save|update|delete|remove|create|insert|submit|confirm|approve|reject|cancel|execute|finali[sz]e|upload|import|assign|release|transfer|void|generate|reserve|send|resend|detach|attach|split|merge|reopen|accept(?!ance))[a-z]+$/i;

/** Whether an allow entry with an action (and a frame, when it names one) lets this request through. */
export function requestAllowed(url, frameName, policy) {
    const frame = String(frameName ?? '').toLowerCase();

    // The path alone: a query string must never be what makes a write look like an allowed action.
    const path = (() => {
        try {
            return new URL(url).pathname;
        } catch {
            return String(url ?? '').split('?')[0];
        }
    })();

    // An `intended` entry is about a press the automation marked; a request carries no mark, so such an entry never
    // lets one through (an iCargo capture's Save submit, allowed at the click only during its own press, had opened
    // Save's request in a probe save: found by its stand-in test, 2026-10-14).
    return (policy.frameAllow ?? []).some((entry) => !entry.intended
        && entry.action
        && new RegExp(entry.action, 'i').test(path)
        && (!entry.frame || entry.frame === frame));
}

/**
 * Collect the refusals pages have queued on the DOM. Run every second while
 * a guarded run goes, and once more before it decides whether it was
 * blocked.
 *
 * @param {import('patchright').BrowserContext} context
 */
export async function flushBlocked(context) {
    const state = guarded.get(context);

    // An actions-only fence put nothing in the page, so nothing is queued there.
    if (!state || state.fence === 'actions') {
        return;
    }

    for (const page of context.pages()) {
        for (const frame of page.frames()) {
            // Time-boxed: a frame that never finishes loading (iCargo's 504 download panel) never answers.
            const reading = frame.evaluate((attribute) => {
                const root = document.documentElement;
                const items = JSON.parse(root?.getAttribute(attribute) || '[]');
                root?.removeAttribute(attribute);
                return items;
            }, QUEUE_ATTRIBUTE).catch(() => []);
            const queued = await Promise.race([reading, new Promise((done) => setTimeout(() => done([]), 1_500))]);

            queued.forEach((event) => state.deliver(event));
        }
    }
}

/**
 * The in-page fence, as a script for either world. Blocks a write control's
 * click, press, Enter/Space and submission, and reports each refusal by
 * queueing it on the DOM and beaconing it (guardContext).
 */
function guardScript(policy) {
    return `(() => {
            // Run again (a new document in the same window): check the listeners now rather than at the next tick.
            if (window.__automationReadOnly) { try { window.__automationReadOnlyEnsure(); } catch (_) {} return; }
            window.__automationReadOnly = true;
            const policy = ${JSON.stringify(policy)};
            const controlLabels = ${controlLabels.toString()};
            const classifyLabels = ${classifyLabels.toString()};
            const QUEUE = ${JSON.stringify(QUEUE_ATTRIBUTE)};
            const BEACON = ${JSON.stringify(BEACON_PATH)};
            const LOCK = 'data-automation-dialog-lock';
            const locked = () => {
                try { if (document.documentElement && document.documentElement.hasAttribute(LOCK)) { return true; } } catch (_) {}
                try { return Boolean(window.top && window.top.document.documentElement.hasAttribute(LOCK)); } catch (_) { return false; }
            };
            const verdictFor = (target) => {
                const found = controlLabels(target);
                if (!found.control) { return { blocked: false }; }
                // A question's buttons, while questions are locked: only the one the automation marked.
                if (found.inDialog && !found.intended && locked()) {
                    return { blocked: true, word: 'unapproved answer', label: found.labels[0] || 'a control in a question', action: found.action };
                }
                return { ...classifyLabels(found.labels, policy, window.name, found.action, found.intended), action: found.action };
            };
            const report = (event) => {
                event.id = Math.random().toString(36).slice(2) + Date.now().toString(36);
                const root = document.documentElement;
                if (root) {
                    let items = [];
                    try { items = JSON.parse(root.getAttribute(QUEUE) || '[]'); } catch (_) {}
                    items.push(event);
                    root.setAttribute(QUEUE, JSON.stringify(items));
                }
                if (/^https?:$/.test(location.protocol)) {
                    try { navigator.sendBeacon(location.origin + BEACON, JSON.stringify(event)); } catch (_) {}
                }
            };
            const stop = (event, verdict, kind) => {
                event.preventDefault();
                event.stopImmediatePropagation();
                report({ label: verdict.label, word: verdict.word, kind, url: location.href, frame: window.name, action: verdict.action || '' });
            };
            let answered = false;
            const install = () => {
                window.addEventListener('automation-readonly-ping', () => { answered = true; }, true);
                for (const type of ['pointerdown', 'mousedown', 'mouseup', 'click', 'dblclick', 'auxclick', 'touchstart']) {
                    window.addEventListener(type, (event) => {
                        const verdict = verdictFor(event.target);
                        if (verdict.blocked) { stop(event, verdict, type); }
                    }, true);
                }
                window.addEventListener('keydown', (event) => {
                    if (event.key !== 'Enter' && event.key !== ' ') { return; }
                    const verdict = verdictFor(event.target);
                    if (verdict.blocked) { stop(event, verdict, 'keydown ' + event.key); }
                }, true);
                window.addEventListener('submit', (event) => {
                    const verdict = event.submitter ? verdictFor(event.submitter) : { blocked: false };
                    if (verdict.blocked) { stop(event, verdict, 'submit'); }
                }, true);
            };
            // document.open() (document.write pages, setContent) erases a window's listeners: put them back.
            const ensure = () => {
                answered = false;
                window.dispatchEvent(new Event('automation-readonly-ping'));
                if (!answered) { install(); }
            };
            window.__automationReadOnlyEnsure = ensure;
            install();
            new MutationObserver(ensure).observe(document, { childList: true });
            setInterval(ensure, 250);
        })();`;
}
