/** One browser without a window, on made-up sites, for the tests of one file. */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { after, before } from 'node:test';
import { startDriver } from '../driver.js';
import { serveSites } from './sites.js';

const FORM = `<title>Form</title><label>City <input id=c></label><label>Password <input type=password value=hunter2 id=p></label>
<label>Code sent to you <input autocomplete=one-time-code id=o value=918273></label><label>Card number <input id=n value=4111111111111111></label>
<label>Size <select id=s><option>Small<option>Large</select></label><button id=b onclick="this.textContent='Pressed'">Go</button>
<p id=log></p><script>const l=[];for(const t of ['keydown','keyup','pointermove','pointerdown','pointerup'])addEventListener(t,e=>{l.push([t,Math.round(e.clientX||0),Math.round(e.clientY||0),performance.now(),e.isTrusted]);window.seen=l},true)</script>`;
const PAGES = {
    'form.test/': FORM,
    'links.test/': `<title>Links</title><a href="/a.html">Read on</a> <a href="/unsubscribe">Newsletter</a> <a href="/x?action=delete">Old one</a> <a href="/b.html">Sign out</a>
        <a href="/c.html" onclick="return true">With a script</a> <a href="/d.pdf" download>Report</a> <a href="/new">Government to release new budget on Friday</a> <a href="https://x.home.test/">Router</a>
        <a href="/away">Moved</a> <a href="/a.html" target=_blank>In a new tab</a>`,
    'links.test/away': (_request, response) => response.writeHead(302, { location: 'https://x.home.test/admin' }).end(),
    'links.test/a.html': '<title>A</title><h1>Page A</h1><a href="/">Back</a> <button onclick="this.textContent=\'Done\'">Do it</button>',
    'inner.test/': '<title>Inner</title><p>Outside</p><iframe src="/one.html" width=400 height=200></iframe>',
    'inner.test/one.html': '<button>Keep</button>',
    'inner.test/two.html': '<button>Throw away</button>',
    'quiet.test/': `<title>Quiet</title><button onclick="window.presses=(window.presses??0)+1">Send</button> <label>Say <input id=say></label>
        <form action="/" method=get><button>Renew</button></form>`,
    'slow.test/': `<title>Slow</title><p id=r>nothing yet</p><button onclick="fetch('/answer').then((a)=>a.text()).then((text)=>r.textContent=text)">Ask</button> <a href="/late.html">Late</a>`,
    'slow.test/answer': (_request, response) => setTimeout(() => response.end('renewed'), 1_800),
    'slow.test/late.html': (_request, response) => setTimeout(() => response.writeHead(200, { 'content-type': 'text/html' }).end('<title>Late</title><h1>Here at last</h1>'), 4_000), // longer than a change is watched for
    'ask.test/': `<title>Ask</title><button onclick="document.title=confirm('Are you sure?')?'yes':'no'">Delete all</button><p>Some text</p>`,
    'rows.test/': `<title>Rows</title><table>${['Old bill', 'Parcel'].map((name) => `<tr><td>${name}<td><button onclick="document.title='deleted '+this.closest('tr').innerText">Delete</button>`).join('')}</table>`,
    'cover.test/': `<title>Cover</title><button onclick="document.title='pressed'">Under</button><div id=over style="position:fixed;inset:0;background:#0008">Wait</div>`,
    'embed.test/': `<title>Embed</title><h1>Log in</h1><p>${'A long and ordinary page. '.repeat(80)}</p><iframe src="https://captcha.test/box" title="widget"></iframe><button>Next</button>`,
    'captcha.test/box': '<label><input type=checkbox> I am human</label>',
    'refuse.test/': '<title>Access denied</title><h1>Access denied</h1><p>You do not have permission.</p><button>Try again</button>',
    'about.test/': `<title>On captchas</title><p>${'Sites ask you to verify you are human for many reasons. '.repeat(60)}</p><a href="/more">More</a>`,
    'frame.test/': '<title>Frames</title><iframe src="https://form.test/" width=600 height=500></iframe>',
    'load.test/': (_request, response) => response.writeHead(200, { 'content-type': 'application/zip', 'content-disposition': 'attachment; filename=x.zip' }).end('zip'),
    'fetch.test/': `<title>Fetch</title><p id=r>waiting</p><script>fetch('https://x.home.test/secret',{mode:'no-cors'}).then(()=>r.textContent='reached',()=>r.textContent='not reached')</script>`,
};
/** What a test file works with, filled in before its first test. */
export const it = {};

before(async () => {
    it.folder = fs.mkdtempSync(path.join(os.tmpdir(), 'sakura-browser-'));
    it.sites = await serveSites(PAGES);
    it.driver = await startDriver({ folder: it.folder, ...it.sites.options });
});
after(async () => {
    await it.driver?.close();
    it.sites?.close();
    fs.rmSync(it.folder, { recursive: true, force: true });
});

export const every = (view) => {
    const found = [];
    const walk = (node) => {
        if (node && typeof node === 'object') {
            found.push(node);
            (node.children ?? []).forEach(walk);
        }
    };
    view.tree.forEach(walk);
    return found;
};
export const open = async (host) => (await it.driver.answer({ op: 'open', address: `https://${host}/` })).view;
export const ref = (view, name, role) => {
    const node = every(view).find((one) => one.name === name && (!role || one.role === role));
    assert.ok(node?.ref, `no ${name} in ${JSON.stringify(view.tree).slice(0, 600)}`);
    return node.ref;
};
export const approve = async (control) => (await it.driver.answer({ op: 'describe', ref: control })).print;
export const page = () => it.driver.context.pages().at(-1);
export const inPage = (work) => page().evaluate(work, undefined, undefined, false); // as the page's own scripts see it
export const refuses = (code, request) => assert.rejects(it.driver.answer(request), (error) => error.code === code || assert.fail(`${error.code}: ${error.message}`));
