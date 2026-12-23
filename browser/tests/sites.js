/**
 * Made-up sites for tests: every folder in `sites/` and `practice/` is a host, served from this computer with a certificate made on
 * the spot. The tasks for `sites/` were set aside before there was any code; `practice/` is what the model's words were tuned on.
 */
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import https from 'node:https';
import os from 'node:os';
import path from 'node:path';

const SITES = ['sites', 'practice'].map((folder) => path.join(import.meta.dirname, folder));

/** @param {Record<string, string>} [pages] more pages, by address without the scheme: { 'a.test/x': '<h1>…' } */
export async function serveSites(pages = {}) {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'sakura-sites-'));
    const [key, cert] = ['key.pem', 'cert.pem'].map((name) => path.join(folder, name));
    execFileSync('openssl', ['req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes', '-keyout', key, '-out', cert, '-subj', '/CN=made-up', '-days', '2'], { stdio: 'ignore' });
    const asked = [];
    const server = https.createServer({ key: fs.readFileSync(key), cert: fs.readFileSync(cert) }, (request, response) => {
        const host = request.headers.host.split(':')[0];
        const name = request.url.split('?')[0];
        asked.push(`${request.method} ${host}${request.url}`);
        const own = pages[host + name];
        const file = SITES.map((folder) => path.join(folder, host, path.basename(name === '/' ? 'index.html' : name))).find(fs.existsSync);
        if (typeof own === 'function') {
            own(request, response);
        } else if (own !== undefined || file) {
            response.writeHead(200, { 'content-type': 'text/html; charset=utf-8' }).end(own ?? fs.readFileSync(file));
        } else {
            response.writeHead(404, { 'content-type': 'text/html' }).end('<h1>Not found</h1>');
        }
    });
    await new Promise((done) => server.listen(0, '127.0.0.1', done));
    fs.rmSync(folder, { recursive: true });
    return {
        asked,
        close: () => { server.closeAllConnections(); server.close(); },
        /** For `startDriver`: no window, names that lead here, and a quick hand. */
        options: {
            headless: true, pace: 0.03, context: { ignoreHTTPSErrors: true, viewport: { width: 1100, height: 800 } },
            route: () => ({ host: '127.0.0.1', port: server.address().port }),
            resolve: async (host) => (host.endsWith('.home.test') ? ['192.168.1.1'] : host.endsWith('.test') ? ['203.0.113.7'] : []),
            isPublic: (address) => address === '203.0.113.7',
        },
    };
}
