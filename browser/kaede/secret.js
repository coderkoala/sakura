import { inspect } from 'node:util';

/**
 * A value that must never be printed: a password, a one-time code, a token.
 *
 * Wherever an automation's values travel (step names, the run log, result.json,
 * the callbacks Laravel receives, error messages), a Secret shows as ••••.
 * Only `reveal()` gives the value, and the Flow calls it at the last moment,
 * when it types the characters into the page.
 *
 *     const login = await credentials.get('carrier-portal');
 *     await flow.fill('Password', login.password);   // the step reads: fill Password = ••••
 *
 * @module automation/src/secret
 */

const VALUE = Symbol('secret value');
const MASK = '••••';

export class Secret {
    /** @param {string} value */
    constructor(value) {
        Object.defineProperty(this, VALUE, { value: String(value ?? ''), enumerable: false });
    }

    /** The value itself. Call it only where it goes into the page or a request. */
    reveal() {
        return this[VALUE];
    }

    get length() {
        return this[VALUE].length;
    }

    toString() {
        return MASK;
    }

    toJSON() {
        return MASK;
    }

    [Symbol.toPrimitive]() {
        return MASK;
    }

    [inspect.custom]() {
        return `Secret(${MASK})`;
    }
}

export function isSecret(value) {
    return value instanceof Secret;
}

/**
 * Whether a Secret has been typed into a page since the last reset. A
 * Playwright trace's DOM snapshots (and a HAR's request bodies) hold every
 * field's value as typed, so the run discards them once this is true
 * (automation.js, wrapUp): a failed sign-in must not leave its password in
 * trace.zip.
 */
let typedIntoPage = false;

export function secretsTyped() {
    return typedIntoPage;
}

export function resetSecretsTyped() {
    typedIntoPage = false;
}

/** The value to type: a Secret's value, anything else as a string. */
export function revealed(value) {
    if (isSecret(value)) {
        typedIntoPage = true;
        return value.reveal();
    }

    return String(value ?? '');
}

/**
 * How a value may appear in a log line: masked when it is a Secret, or when the
 * field it goes into is named like a secret (password, passcode, PIN, OTP,
 * token, 2FA code).
 */
export function shown(value, target) {
    if (isSecret(value) || looksSecret(target)) {
        return MASK;
    }

    return JSON.stringify(String(value ?? ''));
}

export function looksSecret(target) {
    const text = typeof target === 'string' ? target : '';
    return /pass(word|code|phrase)?|secret|token|\bpin\b|\botp\b|2fa|one[- ]time|verification code|\bcvv\b/i.test(text);
}

export { MASK };
