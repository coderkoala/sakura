/**
 * The way out for everything the browser sends (SPEC-browser.md, rule 13): a proxy on this computer. It resolves every name
 * itself, refuses this computer and its networks, and connects to the address that it checked, so a redirect, a script or a
 * name that changes its mind cannot get around it. Encrypted traffic passes through unread.
 */
import dns from 'node:dns/promises';
import http from 'node:http';
import net from 'node:net';

/** What is not the public internet (IANA's special-purpose registries). */
const NOT_PUBLIC = new net.BlockList();
for (const [address, bits] of [
    ['0.0.0.0', 8], ['10.0.0.0', 8], ['100.64.0.0', 10], ['127.0.0.0', 8], ['169.254.0.0', 16], ['172.16.0.0', 12], ['192.0.0.0', 24],
    ['192.0.2.0', 24], ['192.88.99.0', 24], ['192.168.0.0', 16], ['198.18.0.0', 15], ['198.51.100.0', 24], ['203.0.113.0', 24], ['224.0.0.0', 3],
]) {
    NOT_PUBLIC.addSubnet(address, bits, 'ipv4');
}
for (const [address, bits] of [['2001::', 23], ['2001:db8::', 32], ['2002::', 16], ['3fff::', 20]]) {
    NOT_PUBLIC.addSubnet(address, bits, 'ipv6');
}
const PUBLIC_V6 = new net.BlockList();
PUBLIC_V6.addSubnet('2000::', 3, 'ipv6');
const CONNECT_MS = 15_000;

/** Whether an IP address is out on the internet, not on this computer or its networks. */
export function isPublicAddress(address) {
    if (net.isIPv4(address)) {
        return !NOT_PUBLIC.check(address, 'ipv4');
    }
    if (!net.isIPv6(address)) {
        return false;
    }
    // An IPv4 address as an IPv6-only network writes it: the address inside decides.
    const inside = /^\[64:ff9b::(?:([0-9a-f]{1,4}):)?([0-9a-f]{1,4})\]$/.exec(new URL(`http://[${address}]`).hostname);
    if (inside) {
        const [high, low] = [parseInt(inside[1] ?? '0', 16), parseInt(inside[2], 16)];
        return isPublicAddress([high >> 8, high & 255, low >> 8, low & 255].join('.'));
    }
    return PUBLIC_V6.check(address, 'ipv6') && !NOT_PUBLIC.check(address, 'ipv6');
}

const lookup = async (host) => (await dns.lookup(host, { all: true })).map((found) => found.address);

/** Where to connect for a host. One private address among them is enough to refuse. */
async function checked(host, { resolve, isPublic }) {
    const bare = host.replace(/^\[|\]$/g, '');
    const found = net.isIP(bare) ? [bare] : await resolve(bare).catch(() => []);
    if (found.length === 0) {
        throw Object.assign(new Error(`${bare} was not found`), { status: 502 });
    }
    if (!found.every(isPublic)) {
        throw Object.assign(new Error(`${bare} is on this computer or its own network`), { status: 403 });
    }
    return found[0];
}

/**
 * @param {{resolve?: (host: string) => Promise<string[]>, isPublic?: (address: string) => boolean, route?: (address: string, port: number) => {host: string, port: number}}} [options]
 *        made-up ones, in tests only
 * @returns {Promise<{port: number, refused: string[], close: () => void}>}
 */
export async function startFence({ resolve = lookup, isPublic = isPublicAddress, route = (host, port) => ({ host, port }) } = {}) {
    const refused = [];
    const sockets = new Set();
    const note = (error) => {
        if (error.status === 403) {
            refused.push(error.message);
            refused.splice(0, refused.length - 20);
        }
    };
    const keep = (socket) => {
        sockets.add(socket);
        socket.on('close', () => sockets.delete(socket));
        socket.on('error', () => socket.destroy());
        return socket;
    };

    const server = http.createServer(async (request, response) => {
        try {
            const url = new URL(request.url);
            if (url.protocol !== 'http:') {
                throw Object.assign(new Error('not a web address'), { status: 400 });
            }
            const address = await checked(url.hostname, { resolve, isPublic });
            const headers = Object.fromEntries(Object.entries(request.headers).filter(([name]) => !name.startsWith('proxy-')));
            const onward = http.request({
                ...route(address, Number(url.port || 80)), method: request.method, path: url.pathname + url.search, headers, setHost: false, agent: false,
            }, (answer) => {
                response.writeHead(answer.statusCode, answer.rawHeaders);
                answer.pipe(response);
            });
            onward.on('error', () => (response.headersSent ? response.destroy() : response.writeHead(502).end()));
            response.on('close', () => onward.destroy());
            request.pipe(onward);
        } catch (error) {
            note(error);
            response.writeHead(error.status ?? 400).end();
        }
    });
    server.on('connection', keep);
    // Encrypted pages, and sockets of either kind.
    server.on('connect', async (request, socket, head) => {
        try {
            const target = new URL(`http://${request.url}`);
            const address = await checked(target.hostname, { resolve, isPublic });
            const onward = keep(net.connect({ ...route(address, Number(target.port || 80)), timeout: CONNECT_MS }));
            onward.on('timeout', () => onward.connecting && onward.destroy());
            onward.on('connect', () => {
                socket.write('HTTP/1.1 200 Connection Established\r\n\r\n');
                onward.write(head);
                socket.pipe(onward).pipe(socket);
            });
            onward.on('close', () => socket.destroy());
            socket.on('close', () => onward.destroy());
        } catch (error) {
            note(error);
            socket.end(`HTTP/1.1 ${error.status ?? 400} Refused\r\n\r\n`);
        }
    });
    server.on('clientError', (_error, socket) => socket.destroy());
    await new Promise((done, failed) => server.once('error', failed).listen(0, '127.0.0.1', done));

    return {
        port: server.address().port,
        refused,
        close() {
            server.close();
            sockets.forEach((socket) => socket.destroy());
        },
    };
}
