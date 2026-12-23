/**
 * Reading a page and acting on it (SPEC-browser.md). A control is known by the reference that Patchright's page snapshot
 * gives it: it stays with one element as long as that keeps its role and name, and is gone when the element is.
 *
 * Everything here runs beside the page's own scripts, in a world that they cannot see.
 */
import { createHash } from 'node:crypto';
import { humanClick, humanKey, humanSelect, humanType, look } from './kaede/human.js';
import { classifyLabels, controlLabels, readOnlyPolicy } from './kaede/readonly.js';
import { looksSecret } from './kaede/secret.js';

export const REF = /^(?:f\d+)?e\d+$/;
const FIELD_ROLES = new Set(['textbox', 'searchbox', 'spinbutton', 'combobox']);
/** What has a number for the model (browser_page.py writes them down). Everything else on a page is only read. */
const CONTROL_ROLES = new Set([...FIELD_ROLES, 'link', 'button', 'menuitem', 'menuitemcheckbox', 'menuitemradio', 'tab', 'checkbox', 'radio', 'switch', 'option', 'slider', 'treeitem']);
const HIDDEN = '••••';
/** Words that change something and that kaede's list leaves out, because its sites have no such links. */
const COMMANDS = readOnlyPolicy({ block: ['logout', 'signout', 'logoff', 'unsubscribe', 'subscribe', 'pay', 'buy', 'purchase', 'donate', 'order', 'checkout',
    'follow', 'unfollow', 'vote', 'archive', 'revoke', 'withdraw', 'reset', 'empty', 'clear', 'leave', 'optout'] });
/** On a button these start something. On a link they lead to a page: "new" and "edit" are in half of all headlines, and an order is no plural, not in the past and not "saving". */
const SHOWS = /^(new|edit|\w+(s|ed|ing))$/i;
/** In the path of an address these are things and not orders: /book/12, /issue/7, /post/why-we-moved. A link that is called so, or `?do=book`, still counts. */
const THINGS = /^(book|post|issue|order|release|archive|transfer)$/i;
/** Pages and frames that ask whether the visitor is a person, and pages that refuse (after kaede's carriers/_tracking.js). */
const CHECK_TEXT = /unusual traffic|(verify|confirm|prove) (that )?you('| a)re (a )?(human|not a robot)|are you a robot|i('| a)m not a robot|pardon our interruption|checking your browser/i;
const REFUSED_TEXT = /access denied|you have been blocked|request unsuccessful|incapsula incident|incident number:\s*\d+\.[0-9a-f]+|reference\s*#\s*\d+\.[0-9a-f]+/i;
const CHECK_FRAME = /captcha|challenges?\.|turnstile|arkoselabs|\/challenge/i;
const CHECK_LENGTH = 1_500; // a page with more text than this is about something else
const CALM_MS = 350;

/** A refusal with a word that Sakura can act on. */
export function problem(code, message) {
    return Object.assign(new Error(message), { code });
}

/** What a promise gives within this time, or something else: a page that asks a question answers nothing until the user has. */
export function within(promise, ms, otherwise) {
    let timer;
    return Promise.race([
        promise.catch(() => otherwise),
        new Promise((done) => { timer = setTimeout(done, ms, otherwise); }),
    ]).finally(() => clearTimeout(timer));
}

/** Wait until the page has arrived and stopped changing, but not for long: some never stop. */
export async function settle(page, longest = 3_000) {
    await page.waitForLoadState('domcontentloaded', { timeout: 10_000 }).catch(() => {});
    await within(page.evaluate(([calm, most]) => new Promise((done) => {
        let timer = setTimeout(done, calm);
        new MutationObserver(() => {
            clearTimeout(timer);
            timer = setTimeout(done, calm);
        }).observe(document, { subtree: true, childList: true, characterData: true, attributes: true });
        setTimeout(done, most);
    }), [CALM_MS, longest]), longest + 500, null);
}

/** What a field is for, from the page. Whether that makes it a secret is decided by `isSecret`. */
function fieldFacts(element) {
    const field = element.matches('input, textarea, select') ? element : element.querySelector('input, textarea, select') ?? element;
    const words = [field.name, field.id, field.placeholder, field.getAttribute('aria-label'), field.title, ...[...(field.labels ?? [])].map((label) => label.innerText)];
    const single = field.maxLength === 1 ? field.parentElement?.parentElement?.querySelectorAll('input[maxlength="1"]').length ?? 0 : 0;
    return {
        type: String(field.type ?? '').toLowerCase(),
        autocomplete: String(field.getAttribute('autocomplete') ?? '').toLowerCase(),
        words: words.filter(Boolean).join(' '),
        masked: ['disc', 'circle', 'square'].includes(getComputedStyle(field).webkitTextSecurity),
        boxes: single, // one box for each digit of a code
    };
}

/** Passwords, one-time codes and cards: the user's to fill in, and never shown. */
export function isSecret({ type, autocomplete, words, masked, boxes }) {
    return type === 'password' || masked || boxes >= 4
        || /\b(current-password|new-password|one-time-code|cc-[a-z-]+)\b/.test(autocomplete)
        || looksSecret(words) || /card ?(number|no\b)|\bcvc2?\b|\bcsc\b|security code|auth(entication|enticator)? code|\b(6|six)[- ]digit/i.test(words);
}

/** Whether a name or an address reads like an order to change something. A headline may contain such a word, a command starts with it. */
export function readsLikeCommand(text, things = SHOWS) {
    const words = String(text ?? '').trim().split(/[\s_+-]+/).filter(Boolean);
    // Not left out: "Cancel" alone only closes something, and "Cancel booking" does not.
    const said = (words.length <= 4 ? words : words.slice(0, 1)).map((word) => (SHOWS.test(word) || things.test(word) ? 'thing' : word)).join(' ');
    return classifyLabels([said], COMMANDS).blocked || /^(log|sign|opt)[ -]?(out|off)\b/i.test(words.join(' '));
}

/** Whether following this link only shows another page, as far as its name and address say. */
export function isPlainLink({ tag, href, labels, scripted, download, role }) {
    let url;
    try {
        url = new URL(href);
    } catch {
        return false;
    }
    if (tag !== 'a' || scripted || download || !['http:', 'https:'].includes(url.protocol) || (role && role !== 'link')) {
        return false;
    }
    const last = decodeURIComponent(url.pathname.replace(/%(?![0-9a-f]{2})/gi, '%25')).split('/').filter(Boolean).slice(-2).map((part) => part.replace(/\.\w{2,5}$/, ''));
    return ![...labels, ...url.searchParams.values()].some((text) => readsLikeCommand(text)) && !last.some((part) => readsLikeCommand(part, THINGS));
}

/** What a control is at this moment, from the page: its words, where it leads, and the row or question that it is in. */
function controlFacts(element) {
    const link = element.closest('a[href]');
    const form = element.form ?? element.closest('form');
    const row = element.closest('tr, li, article, dialog, [role=row], [role=listitem], [role=article], [role=dialog], [role=alertdialog]');
    const words = (text) => String(text ?? '').replace(/\s+/g, ' ').trim();
    return {
        said: [element.matches('input[type=submit], input[type=button], input[type=reset]') ? element.value : element.matches('input, textarea, select, [contenteditable]') ? '' : words(element.innerText),
            element.getAttribute('aria-label'), element.title].filter(Boolean).join(' | ').slice(0, 300),
        near: row && row !== element ? words(row.innerText).slice(0, 160) : '',
        tag: link ? 'a' : element.tagName.toLowerCase(),
        href: link?.href ?? '',
        download: Boolean(link?.hasAttribute('download')),
        scripted: Boolean((link ?? element).closest('[onclick], [data-action], [data-method], [ng-click]')),
        role: (link ?? element).getAttribute('role') ?? '',
        action: form ? `${form.method} ${form.action}` : '',
        frame: element.ownerDocument.defaultView === window.top ? '' : element.ownerDocument.location.href,
    };
}

/**
 * The control behind a number: what it is, where it leads, and a print of it all that an approval is bound to.
 *
 * A new snapshot is taken for it. Patchright keeps a number only while its element has the same role and name, so one that is still
 * there is still what the model has read. That holds for one document: the next one starts to count anew, in the page and in its frames.
 *
 * @param {{nodes: Map<string, object>, load: string}} read what `readPage` gave when the model read the page
 */
export async function describe(page, ref, read) {
    const was = REF.test(ref) ? read.nodes.get(ref) : undefined;
    if (!was) {
        throw problem('gone', `there is no control ${ref} on the page as it was last read`);
    }
    const { nodes, load, at } = await snapshot(page);
    const node = nodes.get(ref);
    const wait = { timeout: 2_000 };
    const gone = () => {
        throw problem('changed', `${ref} has changed or is not on the page any more. Read the page again`);
    };
    if (load !== read.load || !node || node.role !== was.role || node.name !== was.name) {
        gone();
    }
    const locator = at(ref);
    const facts = await locator.evaluate(controlFacts, undefined, wait).catch(gone);
    const field = await locator.evaluate(fieldFacts, undefined, wait).catch(gone);
    const { labels } = await locator.evaluate(controlLabels, undefined, wait).catch(gone);
    const name = String(node.name ?? node.text ?? '').slice(0, 200);
    const here = page.url().split('#')[0];
    const identity = [here, node.role, name, field.type, facts];
    return {
        ref, name, role: node.role, page: page.url(), near: facts.near, leads_to: facts.href, disabled: Boolean(node.disabled),
        plain: isPlainLink({ ...facts, labels: [...labels, name] }),
        secret: isSecret(field),
        field: FIELD_ROLES.has(node.role) || field.type === 'textarea',
        list: field.type.startsWith('select'),
        print: createHash('sha256').update(JSON.stringify(identity)).digest('hex'),
        locator,
        /** Asked once more in the moment before the press. */
        still: async () => page.url().split('#')[0] === here && JSON.stringify(await locator.evaluate(controlFacts, undefined, wait).catch(() => null)) === JSON.stringify(facts),
    };
}

/**
 * The page's tree, and its nodes by their numbers.
 *
 * Patchright puts a mark before the numbers of a page once a link was followed, another one for each document: `e12`, then `f1e12`, `f7e12`.
 * A model writes `e12` all the same, so the mark is taken off here and kept as `load`. The frames inside a page keep theirs.
 */
async function snapshot(page) {
    const tree = await page.ariaSnapshotJSON({ mode: 'ai', timeout: 10_000 });
    const roots = Array.isArray(tree) ? tree : [tree];
    const own = [...walk({ children: roots }, false)].find((node) => node.ref)?.ref ?? 'e';
    const load = own.slice(0, own.lastIndexOf('e'));
    const nodes = new Map();
    for (const node of walk({ children: roots })) {
        if (node.ref) {
            node.ref = node.ref.startsWith(`${load}e`) ? node.ref.slice(load.length) : node.ref;
            nodes.set(node.ref, node);
        }
    }
    return { roots, nodes, load, at: (ref) => page.locator(`aria-ref=${ref.startsWith('f') ? ref : load + ref}`) };
}

function* walk(node, intoFrames = true) {
    if (node && typeof node === 'object') {
        yield node;
        for (const child of (intoFrames || node.role !== 'iframe') && node.children ? node.children : []) {
            yield* walk(child, intoFrames);
        }
    }
}

/** What somebody sees of a page, to compare it later: not the numbers, and not where the cursor stands. */
export async function impression(page) {
    const { roots } = await snapshot(page);
    const seen = [page.url(), await within(page.title(), 500, ''), roots];
    return createHash('sha256').update(JSON.stringify(seen, (key, value) => (['ref', 'active', 'cursor'].includes(key) ? undefined : value))).digest('hex');
}

/**
 * The page as text and numbered controls. Contents of secret fields never leave this function, a human check has no controls, and
 * neither does a page that refuses.
 */
export async function readPage(page) {
    await settle(page);
    const { roots, nodes, load, at } = await snapshot(page);
    const fields = roots.flatMap((root) => [...walk(root)]).filter((node) => FIELD_ROLES.has(node.role));
    await Promise.all(fields.map(async (node) => {
        const facts = node.ref ? await at(node.ref).evaluate(fieldFacts, undefined, { timeout: 2_000 }).catch(() => null) : null;
        if (!facts || isSecret(facts)) { // when in doubt, it is one
            node.secret = true;
            node.filled = Boolean(node.text || node.children?.length);
            delete node.text;
            delete node.children;
            if (node.filled) {
                node.text = HIDDEN;
            }
        }
    }));
    let checks = 0;
    await Promise.all([...nodes.values()].filter((node) => node.role === 'iframe').map(async (node) => {
        const source = await at(node.ref).evaluate((frame) => `${frame.src} ${frame.title}`, undefined, { timeout: 2_000 }).catch(() => '');
        if (CHECK_FRAME.test(source)) {
            for (const inner of walk({ children: node.children })) {
                nodes.delete(inner.ref);
            }
            checks += 1;
            node.children = [];
            node.role = 'check';
        }
    }));
    for (const [ref, node] of nodes) {
        if (node.url) {
            try {
                node.url = new URL(node.url, page.url()).href;
            } catch {
                delete node.url;
            }
        }
        if (!CONTROL_ROLES.has(node.role)) { // a guessed number must not press what the model was not shown, such as a human check
            nodes.delete(ref);
            delete node.ref;
        }
    }
    const text = await page.evaluate((most) => (document.body?.innerText ?? '').slice(0, most), CHECK_LENGTH + 1).catch(() => '');
    const said = `${await page.title().catch(() => '')}\n${text}`;
    const short = text.length <= CHECK_LENGTH;
    const stop = short && CHECK_TEXT.test(said) ? 'check' : short && REFUSED_TEXT.test(said) ? 'refused' : checks > 0 && text.trim().length < 200 ? 'check' : '';
    if (stop) {
        nodes.clear();
    }
    const view = { url: page.url(), title: said.split('\n', 1)[0].slice(0, 200), stop, checks, tree: stop ? [text.slice(0, 400)] : roots };
    return { view: { ...view, hash: createHash('sha256').update(JSON.stringify(view)).digest('hex') }, nodes, load };
}

/** kaede's hand assumes a window of 1280 by 800 when it is not told the size. This tells it the real one. */
async function measure(page) {
    const size = await page.evaluate(() => ({ width: window.innerWidth, height: window.innerHeight })).catch(() => null);
    page.viewportSize = () => size;
}

/** Press a control, as a hand does. It is refused when it is not the one that was approved any more. */
export async function press(page, control, expect) {
    same(page, control, expect);
    await measure(page);
    await humanClick(page, control.locator, { timeout: 6_000 }).catch(explain(control));
    await look(page);
}

/** Type into a field or choose from a list, key by key, and read back what it holds then. */
export async function type(page, control, text, expect) {
    same(page, control, expect);
    if (control.secret) {
        throw problem('secret', `${control.ref} is for a password, a code or a card: only the user fills that in, in the window`);
    }
    if (!control.field) {
        throw problem('no_field', `${control.ref} is not a field to type into`);
    }
    await measure(page);
    const list = await control.locator.evaluate((element) => (element.tagName === 'SELECT' ? [...element.options].map((option) => option.label) : null));
    if (list) {
        const wanted = list.find((label) => label === text) ?? list.find((label) => label.trim().toLowerCase() === text.trim().toLowerCase());
        if (wanted === undefined) {
            throw problem('no_choice', `${control.ref} has no choice ${JSON.stringify(text)}. It has: ${list.map((label) => label.trim()).filter(Boolean).slice(0, 30).join(', ')}`);
        }
        await humanSelect(page, control.locator, wanted).catch(explain(control));
    } else {
        await humanType(page, control.locator, text, { clear: true }).catch(explain(control));
    }
    const holds = await control.locator.evaluate((element) => (element.tagName === 'SELECT' ? element.selectedOptions[0]?.label : element.value ?? element.innerText) ?? '')
        .catch(() => null);
    if (holds === null || holds.replace(/\s+/g, ' ').trim().toLowerCase() !== text.replace(/\s+/g, ' ').trim().toLowerCase()) {
        throw problem('not_taken', `the field ${JSON.stringify(control.name)} now holds ${JSON.stringify(String(holds ?? 'nothing').slice(0, 200))} and not what was typed. Nothing was sent`);
    }
    await look(page);
    return holds;
}

/** Send what was typed. */
export async function enter(page) {
    await humanKey(page, 'Enter');
    await look(page);
}

function same(page, control, expect) {
    if (control.print !== expect) {
        throw problem('changed', `${control.ref} is not the control that was approved any more. Nothing was pressed or typed`);
    }
    if (control.disabled) {
        throw problem('disabled', `${control.ref} ${JSON.stringify(control.name)} cannot be used now`);
    }
    page.sakuraAims = control;
}

function explain(control) {
    return (error) => {
        if (error.code) {
            throw error;
        }
        const covered = /Cannot click: (.+) covers it/.exec(error.message);
        throw problem('not_reached', covered ? `${control.ref} was not pressed: something covers it (${covered[1].slice(0, 80)})` : `${control.ref} could not be reached: ${error.message.split('\n')[0].slice(0, 160)}`);
    };
}
