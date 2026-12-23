import assert from 'node:assert/strict';
import { test } from 'node:test';
import { approve, every, it, open, page, ref, refuses } from './setup.js';

test('6. a number is the same kind of number after a link was followed, and means nothing on another page', async () => {
    let view = await open('links.test');
    view = (await it.driver.answer({ op: 'click', ref: ref(view, 'Read on'), expect: await approve(ref(view, 'Read on')) })).view;
    assert.equal(view.title, 'A');
    const numbers = every(view).filter((node) => node.ref).map((node) => node.ref);
    assert.ok(numbers.length === 2 && numbers.every((number) => /^e\d+$/.test(number)), numbers.join());
    const again = ref(view, 'Do it');
    const pressed = await it.driver.answer({ op: 'click', ref: again, expect: await approve(again) });
    assert.ok(ref(pressed.view, 'Done'), 'the number reaches the control');

    view = (await it.driver.answer({ op: 'read' })).view;
    const old = ref(view, 'Back');
    await page().reload();
    await refuses('changed', { op: 'describe', ref: old }); // that number is another control's now, or may be
    assert.ok((await it.driver.answer({ op: 'read' })).view.title);
    // A frame keeps its mark when it shows something else, so there the name decides.
    view = await open('inner.test');
    const keep = ref(view, 'Keep');
    assert.match(keep, /^f\d+e\d+$/);
    await page().frames()[1].goto('https://inner.test/two.html');
    await refuses('changed', { op: 'describe', ref: keep });
    assert.equal(ref((await it.driver.answer({ op: 'read' })).view, 'Throw away'), keep, 'the test would show nothing otherwise');
});

test('6. a guessed number reaches nothing that was not shown', async () => {
    const view = await open('embed.test');
    const shown = every(view).filter((node) => node.ref).map((node) => node.ref);
    assert.equal(shown.length, 1); // the button. Not the frame of the human check
    for (const mark of ['', 'f1', 'f2', 'f3', 'f4', 'f5', 'f6', 'f7', 'f8', 'f9']) {
        for (let number = 1; number < 25; number += 1) {
            if (!shown.includes(`${mark}e${number}`)) {
                await refuses('gone', { op: 'describe', ref: `${mark}e${number}` });
            }
        }
    }
});

test('9. a second press is known as one, also after the page was loaded again', async () => {
    let view = await open('quiet.test');
    const about = async (name, text) => it.driver.answer({ op: 'describe', ref: ref(view, name), ...(text ? { text } : {}) });
    const before = Math.floor(Date.now() / 1000);
    assert.deepEqual([(await about('Send')).pressed_before, (await about('Send')).pressed_at], [0, 0]);
    let reply = await it.driver.answer({ op: 'click', ref: ref(view, 'Send'), expect: (await about('Send')).print });
    assert.equal(reply.changed, false, 'the page shows nothing of it');
    const second = await about('Send');
    assert.equal(second.pressed_before, 1);
    assert.ok(second.pressed_at >= before && second.pressed_at <= Date.now() / 1000 + 1);
    assert.equal((await about('Renew')).pressed_before, 0);

    reply = await it.driver.answer({ op: 'click', ref: ref(view, 'Renew'), expect: (await about('Renew')).print });
    ({ view } = await it.driver.answer({ op: 'open', address: 'https://quiet.test/' }));
    assert.equal((await about('Renew')).pressed_before, 1, 'another document, the same button');

    const say = ref(view, 'Say');
    reply = await it.driver.answer({ op: 'type', ref: say, text: 'see you at six', enter: true, expect: (await about('Say')).print });
    assert.deepEqual([reply.holds, reply.changed], ['see you at six', false]);
    assert.deepEqual([(await about('Say', 'see you at six')).pressed_before, (await about('Say', 'see you at seven')).pressed_before, (await about('Say')).pressed_before], [1, 0, 0]);
    reply = await it.driver.answer({ op: 'type', ref: say, text: 'see you at seven', expect: (await about('Say')).print });
    assert.ok(!('changed' in reply), 'nothing was sent');
    await refuses('changed', { op: 'click', ref: ref(view, 'Send'), expect: 'x' });
    assert.equal((await about('Send')).pressed_before, 1, 'what was refused is not a press');
});

test('16. a slow site is waited for, so that nobody presses twice', async () => {
    const view = await open('slow.test');
    const asked = await it.driver.answer({ op: 'click', ref: ref(view, 'Ask'), expect: await approve(ref(view, 'Ask')) });
    assert.equal(asked.changed, true);
    assert.match(JSON.stringify(asked.view.tree), /renewed/);
    const late = await it.driver.answer({ op: 'click', ref: ref(view, 'Late'), expect: await approve(ref(view, 'Late')) });
    assert.deepEqual([late.view.title, late.changed], ['Late', true]);
});

test('16. what was pressed is never reported as failed, even when the page cannot be read afterwards', async () => {
    const view = await open('quiet.test');
    const send = ref(view, 'Send');
    const { print: expect, pressed_before: before } = await it.driver.answer({ op: 'describe', ref: send });
    const [window, snapshot, up] = [page(), page().ariaSnapshotJSON, page().mouse.up];
    window.mouse.up = async (...args) => {
        await up.apply(window.mouse, args);
        window.ariaSnapshotJSON = async () => { throw new Error('the page has crashed'); };
    };
    const reply = await it.driver.answer({ op: 'click', ref: send, expect });
    assert.deepEqual([reply.pressed, reply.view.stop, reply.view.tree], ['Send', 'unread', []]);
    await refuses('changed', { op: 'describe', ref: send }); // it has to be read first
    Object.assign(window, { ariaSnapshotJSON: snapshot });
    window.mouse.up = up;
    const again = await it.driver.answer({ op: 'read' });
    assert.equal((await it.driver.answer({ op: 'describe', ref: ref(again.view, 'Send') })).pressed_before, before + 1);
});
