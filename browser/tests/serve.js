/** For Sakura's tests and its benchmark: the real driver without a window, on the made-up sites. `node serve.js FOLDER [PACE]` */
import process from 'node:process';
import { startDriver } from '../driver.js';
import { serveSites } from './sites.js';

const sites = await serveSites();
const driver = await startDriver({ folder: process.argv[2], ...sites.options, pace: Number(process.argv[3] ?? 0.03) });
console.log(JSON.stringify({ ready: true, pid: process.pid }));
process.on('SIGTERM', () => driver.close());
await driver.closed;
sites.close();
process.exit(0);
