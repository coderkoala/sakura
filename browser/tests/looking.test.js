import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import { test } from 'node:test';
import { isPublicAddress, startFence } from '../fence.js';
import { isPlainLink, readsLikeCommand } from '../page.js';
import { approve, every, inPage, it, open, page, ref, refuses } from './setup.js';

test('10. secrets are never in a view, and never typed', async () => {
    const view = await open('form.test');
    assert.doesNotMatch(JSON.stringify(view), /hunter2|918273|4111/);
    for (const name of ['Password', 'Code sent to you', 'Card number']) {
        const field = ref(view, name);
        const known = await it.driver.answer({ op: 'describe', ref: field });
        assert.equal(known.secret, true, name);
        assert.doesNotMatch(JSON.stringify(known), /hunter2|918273|4111/);
        await refuses('secret', { op: 'type', ref: field, text: 'x', expect: known.print });
    }
    assert.equal(await page().locator('#p').inputValue(), 'hunter2');
});

test('8. which links only look', async () => {
    const view = await open('links.test');
    const plain = async (name) => (await it.driver.answer({ op: 'describe', ref: ref(view, name) })).plain;
    assert.deepEqual(await Promise.all(['Read on', 'Government to release new budget on Friday', 'In a new tab', 'Moved'].map(plain)), [true, true, true, true]);
    assert.deepEqual(await Promise.all(['Newsletter', 'Old one', 'Sign out', 'With a script', 'Report'].map(plain)), [false, false, false, false, false]);
    for (const said of ['Delete', 'Unsubscribe from our newsletter', 'log out', 'Sign out', 'Place order', 'opt-out', 'confirm_booking']) {
        assert.ok(readsLikeCommand(said), said);
    }
    for (const said of ['Opening hours', 'Kirtipur wins the league', 'Karnali Blues', '2', 'a1.html', '']) {
        assert.ok(!readsLikeCommand(said), said);
    }
    assert.equal(isPlainLink({ tag: 'a', href: 'javascript:alert(1)', labels: ['Read'] }), false);
    const next = await it.driver.answer({ op: 'click', ref: ref(view, 'In a new tab'), expect: await approve(ref(view, 'In a new tab')) });
    assert.equal(next.view.title, 'A');
    assert.equal(next.view.tabs, 2);
    await page().close();
});

test('13. this computer and its networks are out of reach, by any way', async () => {
    const seen = it.sites.asked.length;
    await refuses('not_opened', { op: 'open', address: 'https://x.home.test/' });
    const view = await open('links.test');
    const router = await it.driver.answer({ op: 'click', ref: ref(view, 'Router'), expect: await approve(ref(view, 'Router')) });
    assert.match(router.view.refused.join(), /x\.home\.test is on this computer or its own network/);
    await refuses('not_opened', { op: 'open', address: 'https://links.test/away' });
    const fetched = await open('fetch.test');
    assert.match(JSON.stringify(fetched.tree), /not reached/);
    assert.ok(!it.sites.asked.slice(seen).some((line) => line.includes('home.test')));
    for (const address of ['file:///etc/passwd', 'javascript:1', 'chrome://settings', 'https://me:pw@form.test/', 'data:text/html,x']) {
        await refuses('address', { op: 'open', address });
    }
});

test('13. the proxy itself, for whoever asks', async () => {
    const no = ['127.0.0.1', '10.1.2.3', '192.168.1.1', '172.31.0.1', '169.254.169.254', '100.100.1.1', '0.0.0.0', '224.0.0.1', '::1', '::', 'fe80::1', 'fd00::1', '::ffff:127.0.0.1', '64:ff9b::7f00:1', '64:ff9b::1', '2002:7f00:1::', '2001:db8::1', 'x', ''];
    const yes = ['8.8.8.8', '172.32.0.1', '100.128.0.1', '2606:4700::1111', '64:ff9b::808:808'];
    assert.deepEqual([no.filter(isPublicAddress), yes.filter((address) => !isPublicAddress(address))], [[], []]);
    const fence = await startFence();
    const says = (line) => new Promise((done) => {
        const socket = net.connect(fence.port, '127.0.0.1', () => socket.write(`${line}\r\nHost: x\r\n\r\n`));
        socket.once('data', (data) => { done(String(data).split('\r\n')[0]); socket.destroy(); });
    });
    try {
        for (const line of ['CONNECT 127.0.0.1:8080 HTTP/1.1', 'CONNECT localhost:443 HTTP/1.1', 'CONNECT [::1]:443 HTTP/1.1', 'CONNECT 0x7f000001:80 HTTP/1.1', 'GET http://127.0.0.1:8888/ HTTP/1.1', 'GET http://2130706433/ HTTP/1.1']) {
            assert.match(await says(line), / 403 /, line);
        }
        assert.match(await says('GET /etc/passwd HTTP/1.1'), / 400 /);
    } finally {
        fence.close();
    }
});

test('11. a human check has no controls, and a page that refuses is left alone', async () => {
    const check = await open('check.test');
    assert.deepEqual([check.stop, every(check).filter((node) => node.ref)], ['check', []]);
    await refuses('gone', { op: 'describe', ref: 'e5' });
    const refused = await open('refuse.test');
    assert.deepEqual([refused.stop, every(refused).filter((node) => node.ref)], ['refused', []]);
    const embedded = await open('embed.test');
    assert.deepEqual([embedded.stop, embedded.checks], ['', 1]);
    assert.ok(ref(embedded, 'Next'));
    assert.doesNotMatch(JSON.stringify(embedded.tree), /I am human/);
    const article = await open('about.test');
    assert.equal(article.stop, '');
    assert.ok(ref(article, 'More'));
});

test('the page cannot see that Sakura is watching for the user', async () => {
    await open('form.test');
    assert.equal(await inPage(() => typeof globalThis.__hands), 'undefined');
    assert.equal(await inPage(() => navigator.webdriver), false);
});

test('kaede\'s files are the ones that ORIGIN.md names', () => {
    const origin = path.join(import.meta.dirname, '..', 'kaede');
    const rows = [...fs.readFileSync(path.join(origin, 'ORIGIN.md'), 'utf8').matchAll(/\| `(\w+\.js)` \| `([0-9a-f]{64})`/g)];
    assert.deepEqual(rows.map(([, name]) => name).sort(), fs.readdirSync(origin).filter((name) => name.endsWith('.js')).sort());
    for (const [, name, sum] of rows) {
        assert.equal(createHash('sha256').update(fs.readFileSync(path.join(origin, name))).digest('hex'), sum, name);
    }
});
