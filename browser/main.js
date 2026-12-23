/**
 * Started by Sakura as `node main.js FOLDER CHANNEL`. Says one line when the window is there, and ends with the window.
 * There is no other option: what tests change (no window, made-up names) cannot be set from here.
 */
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import process from 'node:process';
import { startDriver } from './driver.js';

process.umask(0o077);
const [folder, channel] = process.argv.slice(2);
if (!folder || !path.isAbsolute(folder) || !['chromium', 'chrome'].includes(channel)) {
    console.error('usage: node main.js FOLDER chromium|chrome');
    process.exit(2);
}
if (!process.env.DISPLAY && !process.env.WAYLAND_DISPLAY) {
    console.error('there is no display to open a window on');
    process.exit(3);
}

const address = path.join(folder, 'driver.sock');
const running = await new Promise((done) => {
    const socket = net.connect(address, () => {
        socket.destroy();
        done(true);
    });
    socket.on('error', () => done(false));
});
if (running) {
    console.error('the window is already open');
    process.exit(4);
}
fs.rmSync(address, { force: true });

try {
    const driver = await startDriver({ folder, channel });
    console.log(JSON.stringify({ ready: true, pid: process.pid }));
    for (const signal of ['SIGTERM', 'SIGINT', 'SIGHUP']) {
        process.on(signal, () => driver.close().catch(() => {}));
    }
    await driver.closed;
    process.exit(0);
} catch (error) {
    console.error(String(error.message).split('\n').filter(Boolean).slice(0, 6).join('\n'));
    process.exit(1);
}
