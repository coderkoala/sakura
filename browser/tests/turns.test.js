import assert from 'node:assert/strict';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import { test } from 'node:test';
import { approve, it, open, page, ref, refuses } from './setup.js';

test('15. the user has the last word: their keys, a pause, and their questions', async () => {
    let view = await open('form.test');
    const city = ref(view, 'City');
    const print = await approve(city);
    const typing = it.driver.answer({ op: 'type', ref: city, text: 'a long text that takes a while to type '.repeat(9), expect: print });
    const user = await it.driver.context.newCDPSession(page());
    while ((await page().locator('#c').inputValue()).length < 5) {
        await new Promise((done) => setTimeout(done, 10));
    }
    await user.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'z', text: 'z' });
    await assert.rejects(typing, (error) => error.code === 'your_turn');
    const left = await page().locator('#c').inputValue();
    await new Promise((done) => setTimeout(done, 300));
    assert.equal(await page().locator('#c').inputValue(), left, 'nothing was typed afterwards');

    await it.driver.answer({ op: 'pause' });
    for (const op of ['read', 'open', 'click', 'type', 'describe']) {
        await refuses('paused', { op, address: 'https://form.test/', ref: city, text: 'x', expect: print });
    }
    await it.driver.answer({ op: 'resume' });

    view = await open('ask.test');
    const asked = await it.driver.answer({ op: 'click', ref: ref(view, 'Delete all'), expect: await approve(ref(view, 'Delete all')) });
    assert.deepEqual([asked.view.stop, asked.view.question], ['question', 'Are you sure?']);
    await refuses('question', { op: 'open', address: 'https://form.test/' });
    assert.equal((await it.driver.answer({ op: 'read' })).view.stop, 'question');
    await it.driver.state.questions.values().next().value.dialog.accept(); // the user
    assert.equal((await it.driver.answer({ op: 'read' })).view.title, 'yes');
});

test('3 and 6. the socket is the owner\'s, and knows a fixed list of requests', async () => {
    const ask = (line) => new Promise((done) => {
        const socket = net.connect(it.driver.address, () => socket.write(line));
        let reply = '';
        socket.on('data', (data) => { reply += data; }).on('end', () => done(JSON.parse(reply)));
    });
    assert.equal(fs.statSync(it.driver.address).mode & 0o777, 0o600);
    assert.equal(fs.statSync(path.join(it.folder, 'profile')).mode & 0o777, 0o700);
    assert.equal((await ask('{"op":"status"}\n')).ok, true);
    for (const line of ['{"op":"evaluate","code":"1"}\n', '{"op":"constructor"}\n', '{"op":"__proto__"}\n', 'nonsense\n']) {
        assert.equal((await ask(line)).ok, false, line);
    }
    // Whoever asked has gone: the typing ends with them.
    const view = await open('form.test');
    const city = ref(view, 'City');
    const socket = net.connect(it.driver.address);
    socket.write(`${JSON.stringify({ op: 'type', ref: city, text: 'x'.repeat(200), expect: await approve(city) })}\n`);
    await new Promise((done) => setTimeout(done, 500));
    socket.destroy();
    await new Promise((done) => setTimeout(done, 200));
    const left = await page().locator('#c').inputValue();
    await new Promise((done) => setTimeout(done, 300));
    assert.ok(left.length < 200);
    assert.equal(await page().locator('#c').inputValue(), left);
});

test('4. sign-ins come in, and only numbers come back', async () => {
    const reply = await it.driver.answer({ op: 'cookies', cookies: [
        { name: 'session', value: 'made-up-value', domain: '.form.test', path: '/', secure: true, httpOnly: true, expires: Date.now() / 1000 + 3600 },
        { name: 'bad', value: 'x', domain: 'form.test' },
        { name: 'dropped', value: 'x', domain: '.form.test', path: '/', secure: false, sameSite: 'None' }, // accepted, and then not there
    ] });
    assert.deepEqual(reply, { kept: 1, left_out: 2 });
    assert.equal((await it.driver.context.cookies('https://form.test/')).length, 1);
    assert.doesNotMatch(JSON.stringify(await it.driver.answer({ op: 'status' })), /made-up-value|session/);
});
