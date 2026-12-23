/**
 * The window that Sakura and its owner share (SPEC-browser.md): one Chromium with a profile of its own, always visible, that
 * takes requests in lines of JSON on a socket which only the owner can open. It knows the requests in `OPERATIONS` and
 * nothing else: no script, no selector and no file can be passed in.
 */
import { AsyncLocalStorage } from 'node:async_hooks';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import { chromium } from 'patchright';
import { startFence } from './fence.js';
import { humanize, look } from './kaede/human.js';
import { REF, describe, enter, impression, press, problem, readPage, settle, type, within } from './page.js';

const OPEN_MS = 20_000;
const IDLE_MS = 1_500; // how long the user has to be still before Sakura moves
const PATIENCE_MS = 15_000; // and how long Sakura waits for that
const LINE_LIMIT = 8 * 1024 * 1024;
const MAX_TEXT = 400;
const ANSWER_MS = 6_000; // how long a site may take to answer a press
const BEGIN_MS = 300; // what a page asks for this soon after a press belongs to the press
const NOTICE_MS = 1_500; // how long a change may take to be seen, when nothing is asked of the site
const REMEMBERED = 200; // presses
/** For the owner while Sakura is paused, and for looking after the window. Everything else is for the model's turn. */
const ALWAYS = new Set(['status', 'pause', 'resume', 'show', 'cookies', 'close']);
/** Whose request a movement belongs to. Once a request's turn is over, nothing left of it can press another key. */
const turns = new AsyncLocalStorage();

/** Counts what a person does in a page. Lives in a world that the page's scripts cannot see. */
function watchHands() {
    const watch = globalThis.__hands ??= { presses: 0, last: 0, sakura: false, listening: false };
    if (!watch.listening) {
        watch.listening = true;
        const seen = (event) => {
            if (event.type === 'visibilitychange' ? document.visibilityState !== 'visible' : !event.isTrusted) {
                return;
            }
            watch.presses += event.type === 'keydown' || event.type === 'pointerdown' ? 1 : 0;
            if (!watch.sakura) {
                watch.last = Date.now();
            }
        };
        for (const kind of ['pointerdown', 'pointermove', 'keydown', 'wheel', 'visibilitychange']) {
            window.addEventListener(kind, seen, { capture: true, passive: true });
        }
    }
    return { presses: watch.presses, last: watch.last };
}

const pause = (ms) => new Promise((done) => setTimeout(done, ms));

/**
 * @param {{folder: string, headless?: boolean, channel?: string, pace?: number, resolve?: Function, isPublic?: Function, route?: Function, context?: object}} options
 *        Everything but `folder` and `channel` is for tests: `main.js` never sets it.
 */
export async function startDriver({ folder, headless = false, channel = 'chromium', pace = 1, resolve, isPublic, route, context: extra = {} }) {
    const fence = await startFence({ resolve, isPublic, route });
    const profile = path.join(folder, 'profile');
    fs.mkdirSync(profile, { recursive: true, mode: 0o700 });
    fs.chmodSync(profile, 0o700);
    const context = await chromium.launchPersistentContext(profile, {
        headless, channel, chromiumSandbox: true, viewport: null, acceptDownloads: false,
        proxy: { server: `http://127.0.0.1:${fence.port}` },
        args: ['--window-size=1280,900', '--force-webrtc-ip-handling-policy=disable_non_proxied_udp'],
        ...extra,
    }).catch((error) => {
        fence.close();
        throw error;
    });
    context.setDefaultTimeout(10_000);
    context.setDefaultNavigationTimeout(OPEN_MS);

    const state = { paused: false, view: null, notes: [], used: new Map(), questions: new Map(), asked: new Map(), presses: [] };

    /* ── Which page, and whose turn ─────────────────────────────────────── */

    const hands = async (page) => {
        const seen = await Promise.all(page.frames().map((frame) => within(frame.evaluate(watchHands), 500, null)));
        return seen.filter(Boolean).reduce((sum, one) => ({ presses: sum.presses + one.presses, last: Math.max(sum.last, one.last) }), { presses: 0, last: 0 });
    };
    const adopt = (page) => {
        state.used.set(page, Date.now());
        humanize(page, { pace });
        guardHand(page);
        page.on('dialog', (dialog) => { // left open: the user answers it in the window
            state.questions.set(page, { text: dialog.message().slice(0, 300), kind: dialog.type(), dialog });
        });
        page.on('download', (download) => {
            state.notes.push(`a download was stopped (${download.suggestedFilename().slice(0, 80)}): this window saves no files`);
            download.cancel().catch(() => {});
        });
        page.on('domcontentloaded', () => hands(page).catch(() => {}));
        const asked = new Map(); // what the page's scripts wait for from their site, and since when
        state.asked.set(page, asked);
        page.on('request', (request) => ['xhr', 'fetch'].includes(request.resourceType()) && asked.set(request, Date.now()));
        page.on('requestfinished', (request) => asked.delete(request));
        page.on('requestfailed', (request) => asked.delete(request));
        page.on('close', () => {
            state.used.delete(page);
            state.questions.delete(page);
            state.asked.delete(page);
        });
        hands(page).catch(() => {});
    };

    /** Before each key and press of Sakura's: stop if the user has started, or has asked for it. */
    function guardHand(page) {
        let expected = null;
        const check = async () => {
            if (turns.getStore()?.over || state.paused) {
                throw problem('stopped', 'stopped before it was finished. What was typed so far is still in the field');
            }
            const { presses } = await hands(page);
            if (expected !== null && presses > expected) {
                expected = null;
                throw problem('your_turn', 'the user started to use the window, so Sakura stopped. What was typed so far is still in the field');
            }
            expected = presses + 1;
        };
        for (const [device, names] of [[page.mouse, ['down']], [page.keyboard, ['down', 'insertText']]]) {
            for (const name of names) {
                const plain = device[name].bind(device);
                device[name] = async (...args) => {
                    await check();
                    if (device === page.mouse && !await page.sakuraAims?.still()) {
                        throw problem('changed', 'the control changed while the pointer was on its way. Nothing was pressed');
                    }
                    if (name === 'insertText') {
                        expected -= 1; // arrives without a key
                    }
                    return plain(...args);
                };
            }
        }
        page.sakuraBegins = () => {
            expected = null;
            page.sakuraAims = null;
        };
    }

    /** The page that the window shows: the one used last, by either of the two. */
    const current = async () => {
        const pages = context.pages();
        if (pages.length === 0) {
            return context.newPage();
        }
        const times = await Promise.all(pages.map(async (page) => Math.max(state.used.get(page) ?? 0, (await hands(page)).last)));
        return pages[times.indexOf(Math.max(...times))];
    };

    /** The question that a page has put up, if the user has not answered it yet. */
    const question = async (page) => {
        const asked = state.questions.get(page);
        if (asked && await within(page.evaluate(() => true), 400, false)) {
            state.questions.delete(page);
            return null;
        }
        return asked ?? null;
    };

    const myTurn = async (page) => {
        const patience = Date.now() + PATIENCE_MS;
        while (Date.now() - (await hands(page)).last < IDLE_MS) {
            if (Date.now() > patience) {
                throw problem('your_turn', 'the user is using the window. Ask them to say when it is free');
            }
            await pause(250);
        }
        page.sakuraBegins();
        const mark = (on) => Promise.all(page.frames().map((frame) => within(frame.evaluate((value) => {
            if (globalThis.__hands) {
                globalThis.__hands.sakura = value;
            }
        }, on), 500, null)));
        await mark(true);
        return () => {
            state.used.set(page, Date.now());
            return mark(false);
        };
    };

    /* ── Requests ───────────────────────────────────────────────────────── */

    const see = async (page) => {
        const asked = await question(page);
        const about = { tabs: context.pages().length, notes: state.notes.splice(0), refused: fence.refused.splice(0) };
        if (asked) {
            return { url: page.url(), title: '', stop: 'question', question: asked.text, checks: 0, tree: [], hash: '', ...about };
        }
        const { view, nodes, load } = await readPage(page);
        state.view = { page, nodes, load, hash: view.hash };
        return { ...view, ...about };
    };
    const control = async (page, ref) => {
        if (!state.view || state.view.page !== page) {
            throw problem('changed', 'the window shows another page than the one that was read');
        }
        return describe(page, String(ref), state.view);
    };
    /** The earlier presses of a control, or for a text the times that it was sent from there: of the same element, or of one like it after the page was loaded anew. */
    const earlier = (page, known, text) => state.presses.filter((one) => one.text === text
        && (one.print === known.print || (one.page === page && one.load === state.view.load && one.ref === known.ref)));

    /**
     * Wait for the site's answer to a press, as somebody does who sees it working. What the page asks for later is its own business. Another
     * page needs nothing here: Patchright answers no question about a page while the next one is on its way.
     */
    const answered = async (page, since, pressed) => {
        for (let quiet = 0; quiet < 2 && !page.isClosed() && !state.questions.has(page);) {
            await pause(100);
            const waits = Date.now() - pressed < ANSWER_MS && [...state.asked.get(page)?.values() ?? []].some((at) => at >= since && at <= pressed + BEGIN_MS);
            quiet = waits ? 0 : quiet + 1;
        }
    };
    /**
     * Press something, and give back what tells afterwards whether anything on the page is different: that takes a while on a slow site, and
     * the window is the user's again by then. "No" is only said when both looks worked.
     */
    const noticing = async (page, known, text, work) => {
        const [before, tabs, since] = [await impression(page).catch(() => null), context.pages().length, Date.now()];
        const made = { page, ref: known.ref, load: state.view.load, print: known.print, text, at: Math.round(since / 1000) };
        state.presses = [...state.presses, made].slice(-REMEMBERED); // before it is done: a question of the page keeps `work` from ending
        await work().catch((error) => {
            state.presses = state.presses.filter((one) => one !== made);
            throw error;
        });
        const pressed = Date.now();
        return async () => {
            do {
                await answered(page, since, pressed);
                if (page.isClosed() || context.pages().length !== tabs || state.questions.has(page)) {
                    return true;
                }
                await settle(page);
                const now = await impression(page).catch(() => null);
                if (!before || !now || now !== before) {
                    return true;
                }
            } while (Date.now() - pressed < NOTICE_MS);
            return false;
        };
    };
    /** Do something with the page while it is Sakura's turn, and look at it afterwards. */
    const act = async (work) => {
        const page = await current();
        const asked = await question(page);
        if (asked) {
            throw problem('question', `the page asks ${JSON.stringify(asked.text)}. Only the user answers that, in the window`);
        }
        const done = await myTurn(page);
        const before = new Set(context.pages());
        const turn = turns.getStore() ?? { over: false };
        let asking;
        let result;
        try {
            // A press can make the page ask something, and then nothing answers until the user does.
            result = await Promise.race([
                turns.run(turn, () => work(page)),
                new Promise((asked) => { asking = setInterval(() => (state.questions.has(page) || page.isClosed()) && asked({}), 100); }),
            ]);
        } finally {
            turn.over = true;
            clearInterval(asking);
            await done();
        }
        const { notice, ...did } = result;
        const seen = notice ? { changed: await notice() } : {};
        const opened = context.pages().filter((one) => !before.has(one)).at(-1);
        if (opened) {
            state.used.set(opened, Date.now() + 1);
        }
        const view = await see(await current()).catch((error) => {
            if (!did.print) {
                throw error;
            }
            state.view = null; // it was pressed or typed all the same, and "failed" would invite a second time
            return { url: page.url(), title: '', stop: 'unread', checks: 0, tree: [], hash: '', tabs: context.pages().length, notes: [], refused: [] };
        });
        return { ...did, ...seen, view };
    };

    const OPERATIONS = {
        status: async () => {
            const page = await current();
            return { url: page.url(), title: await within(page.title(), 500, ''), tabs: context.pages().length, paused: state.paused, hash: state.view?.hash ?? '', version: context.browser()?.version() ?? '' };
        },
        pause: async () => {
            state.paused = true;
            return { paused: true };
        },
        resume: async () => {
            state.paused = false;
            return { paused: false };
        },
        /** For the owner's own `sakura browser open`: bring the window up. */
        show: async () => {
            await (await current()).bringToFront();
            return OPERATIONS.status();
        },
        open: ({ address }) => act(async (page) => {
            const url = new URL(String(address));
            if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) {
                throw problem('address', 'only http and https addresses are opened');
            }
            await page.goto(url.href, { waitUntil: 'domcontentloaded' }).catch((error) => {
                const why = fence.refused.at(-1) ?? error.message.split('\n')[0].replace(/^page\.goto: /, '').slice(0, 200);
                fence.refused.length = 0;
                throw problem('not_opened', `${url.hostname} was not opened: ${why}`);
            });
            await look(page);
            return {};
        }),
        read: async () => ({ view: await see(await current()) }),
        /** With a `text`, how often that was sent from this field. Without one, how often the control was pressed. */
        describe: async ({ ref, text = null }) => {
            const page = await current();
            const { locator: _locator, ...known } = await control(page, ref);
            const before = earlier(page, known, text);
            return { ...known, pressed_before: before.length, pressed_at: before.at(-1)?.at ?? 0 };
        },
        click: ({ ref, expect }) => act(async (page) => {
            const known = await control(page, ref);
            const notice = await noticing(page, known, null, () => press(page, known, String(expect)));
            return { pressed: known.name, print: known.print, notice };
        }),
        type: ({ ref, text, enter: sends, expect }) => act(async (page) => {
            if (typeof text !== 'string' || text.length > MAX_TEXT || /[\u0000-\u001f\u007f]/.test(text)) {
                throw problem('text', `only plain text up to ${MAX_TEXT} characters is typed`);
            }
            const known = await control(page, ref);
            const holds = await type(page, known, text, String(expect));
            const notice = sends === true ? await noticing(page, known, text, () => enter(page)) : undefined;
            return { typed_into: known.name, holds, print: known.print, notice };
        }),
        /** Sign-ins that the owner carries over. Only the numbers come back, counted by what is there: Chromium drops some without a word. */
        cookies: async ({ cookies }) => {
            const wanted = Array.isArray(cookies) ? cookies : [];
            await context.addCookies(wanted).catch(async () => {
                for (const cookie of wanted) {
                    await context.addCookies([cookie]).catch(() => {});
                }
            });
            const which = ({ name, domain, path: at }) => `${name}\n${domain}\n${at}`;
            const there = new Set((await context.cookies()).map(which));
            const kept = wanted.filter((cookie) => there.has(which(cookie))).length;
            return { kept, left_out: wanted.length - kept };
        },
        close: async () => {
            setTimeout(() => context.close().catch(() => {}), 50);
            return { closing: true };
        },
    };

    /* ── The socket ─────────────────────────────────────────────────────── */

    let queue = Promise.resolve();
    const answer = async ({ op, ...request }) => {
        if (!Object.hasOwn(OPERATIONS, op)) {
            throw problem('unknown', `there is no request ${JSON.stringify(op)}`);
        }
        if (request.ref !== undefined && !REF.test(String(request.ref))) {
            throw problem('gone', 'a control is named by its number on the page, such as e12');
        }
        if (ALWAYS.has(op)) {
            return OPERATIONS[op](request);
        }
        const run = () => {
            if (state.paused) {
                throw problem('paused', 'Sakura is paused in this window. The user can type: sakura browser resume');
            }
            if (turns.getStore()?.over) {
                throw problem('stopped', 'stopped before it began');
            }
            return OPERATIONS[op](request);
        };
        const mine = queue.then(run);
        queue = mine.catch(() => {});
        return mine;
    };
    const server = net.createServer((socket) => {
        const turn = { over: false };
        let waiting = '';
        let busy = false;
        socket.setEncoding('utf8');
        socket.on('error', () => socket.destroy());
        socket.on('close', () => {
            turn.over = true; // whoever asked has gone: stop at the next key
        });
        socket.on('data', async (chunk) => {
            waiting += chunk;
            if (waiting.length > LINE_LIMIT) {
                socket.destroy();
            }
            const end = waiting.indexOf('\n');
            if (end < 0 || busy) {
                return;
            }
            busy = true;
            let reply;
            try {
                reply = { ok: true, ...await turns.run(turn, () => answer(JSON.parse(waiting.slice(0, end)))) };
            } catch (error) {
                reply = { ok: false, code: error.code ?? 'failed', error: String(error.message).split('\n')[0].slice(0, 400) };
            }
            busy = false;
            socket.end(`${JSON.stringify(reply)}\n`);
        });
    });
    const address = path.join(folder, 'driver.sock');
    const closed = new Promise((done) => {
        context.on('close', () => {
            server.close();
            fence.close();
            fs.rmSync(address, { force: true });
            done();
        });
    });
    context.pages().forEach(adopt);
    context.on('page', adopt);
    await new Promise((done, failed) => server.once('error', failed).listen(address, done));
    fs.chmodSync(address, 0o600);

    return { address, closed, context, state, answer, close: () => context.close() };
}
