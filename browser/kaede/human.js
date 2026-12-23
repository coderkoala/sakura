import process from 'node:process';
import { revealed } from './secret.js';
import { assertAllowed, assertKeyAllowed } from './readonly.js';

/**
 * The one way automations touch a page: as a person would. There is no
 * "fast" mode. Every click, key, scroll, drag and selection goes through here.
 *
 * Pointer
 *   - It travels on a curved, jittered, eased path (a cubic Bézier bent off the
 *     straight line), never in a straight line from one point to the next.
 *   - It sometimes overshoots and corrects.
 *   - It lands somewhere inside the target, not at its exact centre, hesitates,
 *     then presses and holds before releasing.
 *   - The point is hit-tested first: if another element covers it (an overlay,
 *     a toast, a sticky header), the click waits for it to clear rather than
 *     landing on the wrong thing.
 *
 * Keys
 *   - Every character is its own keydown, a hold (dwell), then a keyup, with an
 *     uneven gap before the next key.
 *   - Capitals and shifted symbols press Shift around the key, so keydown and
 *     keyup handlers see what a real keyboard sends (key, code, shiftKey), not a
 *     value written into the field.
 *   - Chords (Control+K) press the modifiers in order and release them in reverse.
 *   - Characters a US keyboard has no key for (kanji, Devanagari) arrive as a
 *     committed composition, as an IME delivers them.
 *   - Optional typos with a Backspace correction (typoChance, off by default:
 *     a typo in an autocomplete field can pick a suggestion).
 *
 * Scrolling
 *   - Wheel steps of uneven size over the box that scrolls, not a jump to the element.
 *
 * Pace
 *   - A pause after each action (think), a longer one after a page loads (look).
 *   - `pace` scales every delay: 0.5 is a brisk person, 2 a slow one.
 *
 * What a person cannot do with a mouse and a keyboard is done the only way it
 * can be, and said so where it happens:
 *   - files from an OS file chooser (setInputFiles);
 *   - an option of a native <select>, whose list is drawn by the OS;
 *   - date, time, colour and range inputs, whose pickers are native.
 *   Each is still reached by moving to it and clicking it first.
 *
 * Playwright does not track where its mouse is; this module does, per page,
 * so every movement starts where the last one ended. Randomness comes from
 * Math.random unless a seed is given, so a run can be replayed exactly:
 * `humanize(page, { seed: 42 })`.
 *
 * @module automation/src/human
 */

const positions = new WeakMap();
const settings = new WeakMap();

const DEFAULTS = {
    /** Pointer speed in px per step; a step is one mouse.move. */
    stepPx: [10, 22],
    /** ms between pointer steps. */
    stepDelayMs: [4, 14],
    /** How far the curve may bend, as a fraction of the distance. */
    bend: 0.35,
    /** px of hand tremble added to every step. */
    jitterPx: 1.4,
    /** Chance of overshooting the target and coming back. */
    overshootChance: 0.25,
    /** ms between arriving and pressing; and between press and release. */
    hesitateMs: [60, 220],
    pressMs: [40, 120],
    /** ms a key is held down (dwell), and from one key's release to the next press (flight). */
    holdMs: [30, 110],
    keyDelayMs: [45, 160],
    /** ms between pressing Shift (or another modifier) and the key it modifies. */
    modifierLeadMs: [25, 80],
    /** The chance of a longer pause after a word, and how long. */
    wordPauseMs: [120, 380],
    wordPauseChance: 0.3,
    /** The chance per letter of hitting a neighbouring key and correcting it. */
    typoChance: 0,
    /** ms of reading after a page loads, and of thinking between actions. */
    lookMs: [350, 1100],
    thinkMs: [140, 520],
    /** px per wheel step. */
    wheelPx: [60, 200],
    /** Every delay is multiplied by this. */
    pace: 1,
    seed: null,
};

/**
 * Tune the human input for one page. Options are DEFAULTS' keys and merge into
 * what the page already has; a seed restarts its random sequence.
 *
 * @param {import('patchright').Page} page
 * @param {Partial<typeof DEFAULTS>} [options]
 */
export function humanize(page, options = {}) {
    const current = settings.get(page);
    const merged = { ...DEFAULTS, ...(current ?? {}), ...withoutBlanks(options) };

    if (!current || (options && options.seed !== undefined)) {
        merged.random = merged.seed === null || merged.seed === undefined ? Math.random : seeded(merged.seed);
    }

    settings.set(page, merged);
    return merged;
}

function withoutBlanks(options) {
    return Object.fromEntries(Object.entries(options ?? {}).filter(([, value]) => value !== undefined && !Number.isNaN(value)));
}

function config(page) {
    return settings.get(page) ?? humanize(page);
}

/** Where this module last left the pointer (a fresh page: a random spot near the top left). */
export function pointerOf(page) {
    if (!positions.has(page)) {
        const r = config(page).random;
        positions.set(page, { x: 40 + r() * 200, y: 40 + r() * 120 });
    }

    return positions.get(page);
}

/* ── Pace ─────────────────────────────────────────────────────────────── */

/** The pause between one action and the next. */
export function think(page) {
    const c = config(page);
    return pause(c, c.thinkMs);
}

/** The pause after a page loads, before anything on it is touched. */
export function look(page) {
    const c = config(page);
    return pause(c, c.lookMs);
}

/* ── Pointer ──────────────────────────────────────────────────────────── */

/**
 * Move the pointer to (x, y) along a human path.
 *
 * The path is a cubic Bézier from the current point to the target whose two
 * control points are pushed off the straight line by a random amount on either
 * side, sampled with an ease-in-out so the hand accelerates and then slows into
 * the target, with tremble on every step. One move in four (overshootChance)
 * carries on past the target and comes back in a second, shorter curve.
 *
 * @returns {Promise<{x: number, y: number}>}
 */
export async function humanMove(page, x, y, { overshoot } = {}) {
    const c = config(page);
    const from = pointerOf(page);
    const r = c.random;
    const goOver = overshoot ?? r() < c.overshootChance;

    if (goOver) {
        const distance = Math.hypot(x - from.x, y - from.y);
        const past = Math.min(40, distance * (0.04 + r() * 0.08));
        const angle = Math.atan2(y - from.y, x - from.x) + (r() - 0.5) * 0.6;
        await travel(page, from, { x: x + Math.cos(angle) * past, y: y + Math.sin(angle) * past }, c);
        await pause(c, [30, 120]);
        await travel(page, pointerOf(page), { x, y }, c, 0.5);
    } else {
        await travel(page, from, { x, y }, c);
    }

    return pointerOf(page);
}

async function travel(page, from, to, c, bendScale = 1) {
    const r = c.random;
    const dx = to.x - from.x;
    const dy = to.y - from.y;
    const distance = Math.hypot(dx, dy);

    if (distance < 1) {
        return;
    }

    // Perpendicular unit vector: the direction the curve bends in.
    const nx = -dy / distance;
    const ny = dx / distance;
    const bend = c.bend * bendScale * distance;
    const side = r() < 0.5 ? -1 : 1;
    const c1 = { x: from.x + dx * (0.2 + r() * 0.2) + nx * bend * side * (0.4 + r() * 0.6), y: from.y + dy * (0.2 + r() * 0.2) + ny * bend * side * (0.4 + r() * 0.6) };
    const c2 = { x: from.x + dx * (0.6 + r() * 0.2) + nx * bend * side * (r() - 0.3), y: from.y + dy * (0.6 + r() * 0.2) + ny * bend * side * (r() - 0.3) };
    const steps = Math.max(8, Math.round(distance / between(r, c.stepPx)));

    for (let i = 1; i <= steps; i += 1) {
        const t = easeInOut(i / steps);
        const point = bezier(from, c1, c2, to, t);
        const tremble = i === steps ? 0 : c.jitterPx;
        const x = point.x + (r() - 0.5) * 2 * tremble;
        const y = point.y + (r() - 0.5) * 2 * tremble;

        await page.mouse.move(x, y);
        positions.set(page, { x, y });
        await pause(c, c.stepDelayMs);
    }
}

/**
 * A point inside an element to aim for: near its middle, never its exact centre,
 * kept clear of the edges. The element is wheel-scrolled into view first.
 *
 * @returns {Promise<{x: number, y: number}>}
 */
export async function aimAt(page, locator) {
    await humanScrollIntoView(page, locator);
    const box = await locator.boundingBox();

    if (!box) {
        throw new Error('The element has no box on screen to aim at (hidden or detached).');
    }

    const r = config(page).random;
    // A normal-ish spread around the centre: the mean of two uniforms.
    const spread = () => ((r() + r()) / 2 - 0.5) * 0.6;

    return {
        x: box.x + box.width / 2 + spread() * box.width,
        y: box.y + box.height / 2 + spread() * box.height,
    };
}

/** Travel to an element and hover it. */
export async function humanHover(page, locator) {
    const point = await aimAt(page, locator);
    await humanMove(page, point.x, point.y);
    return point;
}

/**
 * Whether a press at this point would reach the element, rather than whatever
 * covers it: the element itself, something inside it, or a label for it.
 * Elements inside an iframe are not hit-tested (their coordinates are the
 * frame's), and pass.
 *
 * @returns {Promise<{ok: boolean, covered?: string}>}
 */
export async function hitTest(locator, point) {
    return locator.evaluate((element, { x, y }) => {
        if (window !== window.top) {
            return { ok: true };
        }

        const hit = document.elementFromPoint(x, y);

        if (!hit) {
            return { ok: false, covered: 'nothing (off screen)' };
        }

        const labelled = hit.closest('label');
        const ok = hit === element || element.contains(hit) || hit.contains(element)
            || (labelled && (labelled.control === element || labelled.contains(element)))
            || (element.getRootNode() instanceof ShadowRoot && hit === element.getRootNode().host);

        if (ok) {
            return { ok: true };
        }

        const name = hit.tagName.toLowerCase() + (hit.id ? `#${hit.id}` : '') + (typeof hit.className === 'string' && hit.className.trim() ? `.${hit.className.trim().split(/\s+/).join('.')}` : '');
        return { ok: false, covered: name };
    }, point).catch(() => ({ ok: true }));
}

/**
 * Travel to an element, hesitate, press, hold, release.
 *
 * Before pressing, the point is hit-tested: while something else covers it
 * (an overlay fading out, a toast), the hand waits and aims again, up to
 * `timeout`; it never presses on what is in the way.
 *
 * On a read-only run (readonly.js) a control whose label is a write (Save,
 * Create, Edit …) is refused before the pointer moves.
 *
 * @param {{button?: 'left'|'right'|'middle', clickCount?: number, timeout?: number}} [options]
 */
export async function humanClick(page, locator, { button = 'left', clickCount = 1, timeout = 15_000 } = {}) {
    await locator.waitFor({ state: 'visible', timeout });
    await assertAllowed(page, locator);
    const c = config(page);
    const deadline = Date.now() + timeout;
    let point = await humanHover(page, locator);
    let hit = await hitTest(locator, point);

    while (!hit.ok) {
        if (Date.now() > deadline) {
            throw new Error(`Cannot click: ${hit.covered} covers it.`);
        }

        await pause(c, [150, 300]);
        point = await humanHover(page, locator);
        hit = await hitTest(locator, point);
    }

    await pause(c, c.hesitateMs);

    for (let i = 0; i < clickCount; i += 1) {
        await page.mouse.down({ button });
        await pause(c, c.pressMs);
        await page.mouse.up({ button });

        if (i < clickCount - 1) {
            await pause(c, [70, 140]);
        }
    }

    return point;
}

/** Press-drag-release from one element to another along a human path. */
export async function humanDrag(page, source, target) {
    const c = config(page);
    await humanHover(page, source);
    await pause(c, c.hesitateMs);
    await page.mouse.down();
    const point = await aimAt(page, target);
    await humanMove(page, point.x, point.y, { overshoot: false });
    await pause(c, c.hesitateMs);
    await page.mouse.up();
}

/* ── Keys ─────────────────────────────────────────────────────────────── */

const SHIFTED = {
    '~': 'Backquote', '!': 'Digit1', '@': 'Digit2', '#': 'Digit3', '$': 'Digit4', '%': 'Digit5',
    '^': 'Digit6', '&': 'Digit7', '*': 'Digit8', '(': 'Digit9', ')': 'Digit0', '_': 'Minus',
    '+': 'Equal', '{': 'BracketLeft', '}': 'BracketRight', '|': 'Backslash', ':': 'Semicolon',
    '"': 'Quote', '<': 'Comma', '>': 'Period', '?': 'Slash',
};
const PLAIN = new Set('abcdefghijklmnopqrstuvwxyz0123456789`-=[]\\;\',./ '.split(''));
const NAMED = { '\n': 'Enter', '\r': 'Enter', '\t': 'Tab' };

/** Keys next to each letter on a QWERTY board, for typos. */
const NEIGHBOURS = {
    q: 'wa', w: 'qes', e: 'wrd', r: 'etf', t: 'ryg', y: 'tuh', u: 'yij', i: 'uok', o: 'ipl', p: 'o',
    a: 'qsz', s: 'awdz', d: 'sefx', f: 'drgc', g: 'fthv', h: 'gyjb', j: 'hukn', k: 'jilm', l: 'ko',
    z: 'asx', x: 'zsdc', c: 'xdfv', v: 'cfgb', b: 'vghn', n: 'bhjm', m: 'njk',
};

/**
 * How a US keyboard produces one character: the key to press and whether Shift
 * is held. `null` for a character no key produces (it is composed instead).
 *
 * @returns {{key: string, shift: boolean}|null}
 */
export function strokeFor(character) {
    if (NAMED[character]) {
        return { key: NAMED[character], shift: false };
    }
    if (/^[A-Z]$/.test(character)) {
        return { key: `Key${character}`, shift: true };
    }
    if (SHIFTED[character]) {
        return { key: SHIFTED[character], shift: true };
    }
    if (PLAIN.has(character)) {
        return { key: character === ' ' ? 'Space' : character, shift: false };
    }
    return null;
}

/** One physical key: down, held, up. */
async function stroke(page, key, c) {
    await page.keyboard.down(key);
    await pause(c, c.holdMs);
    await page.keyboard.up(key);
}

/** Type one character as a keyboard makes it. */
async function typeCharacter(page, character, c) {
    const how = strokeFor(character);

    if (!how) {
        // No key makes it: it arrives as a committed composition, the way an IME delivers it.
        await page.keyboard.insertText(character);
        return;
    }

    if (character === '\n' || character === '\r') {
        await assertKeyAllowed(page, 'Enter');
    }

    if (how.shift) {
        await page.keyboard.down('Shift');
        await pause(c, c.modifierLeadMs);
        await stroke(page, how.key, c);
        await pause(c, [10, 45]);
        await page.keyboard.up('Shift');
        return;
    }

    await stroke(page, how.key, c);
}

/**
 * Press keys as a hand does: "Enter", "Control+K", "Shift+Tab", "Meta+A".
 * Modifiers go down in order, the key is pressed and held, and the modifiers
 * come up in reverse.
 */
export async function humanKey(page, combo) {
    const c = config(page);
    const keys = String(combo).split('+').filter(Boolean);
    const last = keys.pop();
    // A letter in a chord is its physical key (Control+A sends key "a", as a keyboard does).
    const main = /^[a-z]$/i.test(last) ? `Key${last.toUpperCase()}` : last;
    const modifiers = keys.map((key) => (key === 'ControlOrMeta' ? (process.platform === 'darwin' ? 'Meta' : 'Control') : key));
    await assertKeyAllowed(page, combo);

    for (const modifier of modifiers) {
        await page.keyboard.down(modifier);
        await pause(c, c.modifierLeadMs);
    }

    await stroke(page, main, c);

    for (const modifier of modifiers.reverse()) {
        await pause(c, [10, 45]);
        await page.keyboard.up(modifier);
    }
}

/**
 * Put the caret in a field the way a person does: click it, unless it already
 * has the focus.
 */
export async function humanFocus(page, locator) {
    const focused = await locator.evaluate((element) => element === document.activeElement || element.contains(document.activeElement)).catch(() => false);

    if (!focused) {
        await humanClick(page, locator);
    }
}

/** Empty a field: click into it, select everything, Backspace. */
export async function humanClear(page, locator) {
    await humanFocus(page, locator);
    const empty = await locator.evaluate((element) => (element.isContentEditable ? element.innerText : element.value ?? '') === '').catch(() => false);

    if (!empty) {
        const c = config(page);
        await humanKey(page, 'ControlOrMeta+A');
        await pause(c, [40, 140]);
        await humanKey(page, 'Backspace');
    }
}

/**
 * Click into a field and type, key by key, with an uneven rhythm: per-key
 * holds and gaps, longer pauses after some words, Shift for capitals and
 * symbols, and (typoChance) the odd wrong key put right with Backspace.
 * `text` may be a Secret (secret.js): its value is typed, never shown.
 *
 * @param {{clear?: boolean, click?: boolean}} [options]
 */
export async function humanType(page, locator, text, { clear = false, click = true } = {}) {
    const c = config(page);

    if (clear) {
        await humanClear(page, locator);
    } else if (click) {
        await humanFocus(page, locator);
    }

    for (const character of revealed(text)) {
        const lower = character.toLowerCase();

        if (c.typoChance > 0 && NEIGHBOURS[lower] && c.random() < c.typoChance) {
            const options = NEIGHBOURS[lower];
            const wrong = options[Math.floor(c.random() * options.length)];
            await typeCharacter(page, character === lower ? wrong : wrong.toUpperCase(), c);
            await pause(c, [120, 340]);
            await stroke(page, 'Backspace', c);
            await pause(c, c.keyDelayMs);
        }

        await typeCharacter(page, character, c);
        await pause(c, c.keyDelayMs);

        if (character === ' ' && c.random() < c.wordPauseChance) {
            await pause(c, c.wordPauseMs);
        }
    }
}

/* ── Choosing ─────────────────────────────────────────────────────────── */

/**
 * Tick or untick a checkbox, radio or switch by clicking it (or its label,
 * when the input itself is hidden behind a styled one), only if it is not
 * already as wanted.
 *
 * @returns {Promise<boolean>} its state afterwards
 */
export async function humanToggle(page, locator, wanted) {
    const isChecked = () => locator.isChecked();

    if ((await isChecked()) === Boolean(wanted)) {
        return Boolean(wanted);
    }

    const visible = await locator.isVisible();
    const target = visible ? locator : locator.locator('xpath=ancestor::label[1]').or(page.locator(`label[for="${await locator.getAttribute('id')}"]`)).first();
    await humanClick(page, target);

    return isChecked();
}

/**
 * Choose an option of a native <select>: move to it and click it as a person
 * does; the option itself is set programmatically, since the open list is drawn
 * by the operating system and has no page coordinates.
 */
export async function humanSelect(page, locator, option) {
    await humanClick(page, locator);
    await pause(config(page), [180, 520]);
    const picked = await locator.selectOption({ label: String(option) }).catch(() => locator.selectOption(String(option)));
    await humanKey(page, 'Escape').catch(() => {});
    return picked;
}

/* ── Scrolling ────────────────────────────────────────────────────────── */

/** Scroll by `deltaY` px in uneven wheel steps at wherever the pointer is. */
export async function humanScroll(page, deltaY, { deltaX = 0 } = {}) {
    const c = config(page);
    const r = c.random;
    const total = Math.abs(deltaY);
    const sign = Math.sign(deltaY) || 1;
    let done = 0;

    while (done < total) {
        const step = Math.min(total - done, between(r, c.wheelPx));
        await page.mouse.wheel(deltaX / Math.max(1, total / step), sign * step);
        done += step;
        await pause(c, [16, 70]);
    }
}

/**
 * The point to wheel at so that this element moves: over its nearest
 * scrollable ancestor (a grid body, a modal, a side panel) when it has one,
 * else over the middle of the window.
 *
 * @returns {Promise<{x: number, y: number}>}
 */
async function wheelPointFor(page, locator) {
    const viewport = page.viewportSize() ?? { width: 1280, height: 800 };
    const box = await locator.evaluate((element) => {
        for (let node = element.parentElement; node && node !== document.body; node = node.parentElement) {
            const style = getComputedStyle(node);
            if (/(auto|scroll|overlay)/.test(style.overflowY + style.overflowX) && (node.scrollHeight > node.clientHeight || node.scrollWidth > node.clientWidth)) {
                const rect = node.getBoundingClientRect();
                return { x: rect.x, y: rect.y, width: rect.width, height: rect.height };
            }
        }
        return null;
    }).catch(() => null);

    const r = config(page).random;

    if (box && box.width > 20 && box.height > 20) {
        const x = Math.min(viewport.width - 5, Math.max(5, box.x + box.width * (0.3 + r() * 0.4)));
        const y = Math.min(viewport.height - 5, Math.max(5, box.y + box.height * (0.3 + r() * 0.4)));
        return { x, y };
    }

    return { x: viewport.width * (0.35 + r() * 0.3), y: viewport.height * (0.4 + r() * 0.2) };
}

/**
 * Wheel an element into view: the pointer moves over what scrolls and the
 * wheel turns in uneven steps until the element is on screen. If the wheel
 * cannot move it (a container that ignores wheel events), it is scrolled into
 * view directly so the run can go on.
 */
export async function humanScrollIntoView(page, locator, { maxSteps = 40 } = {}) {
    const viewport = page.viewportSize() ?? { width: 1280, height: 800 };
    const c = config(page);
    let last = null;

    for (let i = 0; i < maxSteps; i += 1) {
        const box = await locator.boundingBox();

        if (!box) {
            return;
        }

        const above = box.y < 0;
        const below = box.y + Math.min(box.height, viewport.height * 0.5) > viewport.height;
        const left = box.x < 0;
        const right = box.x + Math.min(box.width, viewport.width * 0.5) > viewport.width;

        if (!above && !below && !left && !right) {
            return;
        }

        if (last && Math.abs(last.y - box.y) < 1 && Math.abs(last.x - box.x) < 1) {
            await locator.scrollIntoViewIfNeeded();
            return;
        }

        last = box;
        const point = await wheelPointFor(page, locator);
        const at = pointerOf(page);

        if (Math.hypot(at.x - point.x, at.y - point.y) > 120) {
            await humanMove(page, point.x, point.y, { overshoot: false });
        }

        const deltaY = above || below ? clamp(box.y - viewport.height * (0.3 + c.random() * 0.2), -900, 900) : 0;
        const deltaX = left || right ? clamp(box.x - viewport.width * 0.3, -900, 900) : 0;

        if (deltaY) {
            await humanScroll(page, deltaY);
        }
        if (deltaX) {
            await page.mouse.wheel(deltaX, 0);
        }
        await pause(c, [60, 160]);
    }

    await locator.scrollIntoViewIfNeeded();
}

/* ── Maths ────────────────────────────────────────────────────────────── */

function bezier(p0, p1, p2, p3, t) {
    const u = 1 - t;
    return {
        x: u * u * u * p0.x + 3 * u * u * t * p1.x + 3 * u * t * t * p2.x + t * t * t * p3.x,
        y: u * u * u * p0.y + 3 * u * u * t * p1.y + 3 * u * t * t * p2.y + t * t * t * p3.y,
    };
}

function easeInOut(t) {
    return t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2;
}

function between(r, [low, high]) {
    return low + r() * (high - low);
}

function clamp(value, low, high) {
    return Math.min(high, Math.max(low, value));
}

function pause(c, range) {
    return new Promise((done) => setTimeout(done, between(c.random, range) * (c.pace ?? 1)));
}

/** mulberry32: a small, good-enough seeded generator. */
function seeded(seed) {
    let a = Number(seed) >>> 0;

    return () => {
        a = (a + 0x6D2B79F5) >>> 0;
        let t = a;
        t = Math.imul(t ^ (t >>> 15), t | 1);
        t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
}

export { bezier as _bezier, easeInOut as _easeInOut };
