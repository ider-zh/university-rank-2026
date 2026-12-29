import { once } from 'node:events';

// Some hosts allocate ephemeral TCP ports that Fetch refuses even on loopback.
const blocked = new Set([1719,1720,1723,2049,3659,4045,4190,5060,5061,6000,
  6566,6665,6666,6667,6668,6669,6679,6697,10080]);

export async function listen(server) {
  for (;;) {
    server.listen(0, '127.0.0.1');
    await once(server, 'listening');
    const { port } = server.address();
    if (!blocked.has(port)) return 'http://127.0.0.1:' + port;
    await new Promise(resolve => server.close(resolve));
  }
}
