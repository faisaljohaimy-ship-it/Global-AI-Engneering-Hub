import { probeAppServer } from './app-server.mjs';
import { inspectSdk } from './sdk.mjs';

const [appServer, sdk] = await Promise.all([probeAppServer(), inspectSdk()]);
console.log(JSON.stringify({ appServer, sdk }, null, 2));
