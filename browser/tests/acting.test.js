import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';
import { approve, every, inPage, it, open, page, ref, refuses } from './setup.js';

test('16. what was typed is read back, and lists are chosen from', async () => {
    const view = await open('form.test');
    const city = ref(view, 'City');
    const typed = await it.driver.answer({ op: 'type', ref: city, text: 'Lalitpur, Ward 3!', expect: await approve(city) });
    assert.equal(typed.holds, 'Lalitpur, Ward 3!');
    const size = ref(typed.view, 'Size');
    assert.equal((await it.driver.answer({ op: 'type', ref: size, text: 'large', expect: await approve(size) })).holds, 'Large');
    await refuses('no_choice', { op: 'type', ref: size, text: 'Huge', expect: await approve(size) });
    await refuses('no_field', { op: 'type', ref: ref(view, 'Go'), text: 'x', expect: await approve(ref(view, 'Go')) });
    await refuses('text', { op: 'type', ref: city, text: 'two\nlines', expect: await approve(city) });
});

test('12. every movement is a hand: a path, a press that lasts, single keys', async () => {
    const view = await open('form.test');
    const city = ref(view, 'City');
    await it.driver.answer({ op: 'type', ref: city, text: 'Hello', expect: await approve(city) });
    const events = await inPage(() => window.seen);
    const kinds = Object.groupBy(events, ([kind]) => kind);
    assert.ok(events.every(([, , , , trusted]) => trusted));
    assert.ok(kinds.pointermove.length >= 8, `${kinds.pointermove.length} steps`);
    assert.ok(new Set(kinds.pointermove.map(([, x, y]) => `${x},${y}`)).size > 6);
    assert.equal(kinds.pointerdown.length, 1);
    assert.ok(kinds.keydown.length >= 6 && kinds.keyup.length >= 6, 'a key for each letter, and Shift');
    for (const file of ['driver.js', 'page.js']) {
        const source = fs.readFileSync(path.join(import.meta.dirname, '..', file), 'utf8');
        assert.doesNotMatch(source, /\.(fill|click|dblclick|check|selectOption|setInputFiles|dispatchEvent|pressSequentially|tap)\(/, file);
    }
});

test('9. an approval holds for one control on one page', async () => {
    const view = await open('form.test');
    const go = ref(view, 'Go');
    const print = await approve(go);
    await inPage(() => { document.getElementById('b').textContent = 'Buy now'; });
    await assert.rejects(it.driver.answer({ op: 'click', ref: go, expect: print }), /changed|not on the page/);
    assert.equal(await page().locator('#b').innerText(), 'Buy now');
    const again = await it.driver.answer({ op: 'read' });
    await refuses('changed', { op: 'click', ref: ref(again.view, 'Buy now'), expect: print });
    await refuses('gone', { op: 'click', ref: 'e99999', expect: print });
    await refuses('gone', { op: 'click', ref: 'text=Go', expect: print });
    const pressed = await it.driver.answer({ op: 'click', ref: ref(again.view, 'Buy now'), expect: await approve(ref(again.view, 'Buy now')) });
    assert.equal(pressed.pressed, 'Buy now');
    assert.ok(ref(pressed.view, 'Pressed'));
});

test('9. ten buttons with one name: the row belongs to the approval', async () => {
    const view = await open('rows.test');
    const first = every(view).find((node) => node.name === 'Delete').ref;
    const known = await it.driver.answer({ op: 'describe', ref: first });
    assert.match(known.near, /^Old bill Delete$/);
    // A new message arrives, and the page uses the same button for it.
    await inPage(() => { document.querySelector('td').textContent = 'Letter from Asha'; });
    await refuses('changed', { op: 'click', ref: first, expect: known.print });
    assert.equal(await page().title(), 'Rows');
    // Even in the last moment, under the pointer.
    await inPage(() => { document.querySelector('button').onpointerover = () => { document.querySelector('td').textContent = 'Tax papers'; }; });
    await refuses('changed', { op: 'click', ref: first, expect: await approve(first) });
    assert.equal(await page().title(), 'Rows');
});

test('16. a control under something else is not pressed', async () => {
    const view = await open('cover.test');
    await refuses('not_reached', { op: 'click', ref: ref(view, 'Under'), expect: await approve(ref(view, 'Under')) });
    assert.equal(await page().title(), 'Cover');
});

test('6. frames have numbered controls too, and nothing is saved', async () => {
    const view = await open('frame.test');
    const city = ref(view, 'City');
    assert.match(city, /^f\d+e\d+$/);
    assert.equal((await it.driver.answer({ op: 'type', ref: city, text: 'Patan', expect: await approve(city) })).holds, 'Patan');
    assert.doesNotMatch(JSON.stringify(view), /hunter2/);
    await it.driver.answer({ op: 'open', address: 'https://load.test/' }).catch(() => {});
    const notes = [];
    for (let i = 0; i < 10 && notes.length === 0; i += 1) {
        notes.push(...(await it.driver.answer({ op: 'read' })).view.notes);
        await new Promise((done) => setTimeout(done, 100));
    }
    assert.match(notes.join(), /download was stopped \(x\.zip\)/);
});
