/* SEC-003: the plugin must not send the pairing token to an unproven peer. */
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const token = 'synthetic-pairing-token';
const health = {
  service: 'zotero-research-agent',
  version: '0.0.0',
  protocol: 1,
  capabilities: ['model_discovery_v1']
};

function fixture(answer, port = 23951) {
  const requests = [];
  const clock = { now: 0, starts: 0, port };
  const win = {
    AbortController,
    setTimeout,
    clearTimeout,
    crypto: crypto.webcrypto,
    TextEncoder,
    Uint8Array,
    fetch: async (url, options = {}) => {
      const request = { url, authorization: options.headers?.Authorization };
      requests.push(request);
      const parsed = new URL(url);
      if (parsed.pathname === '/v1/proof') {
        const nonce = parsed.searchParams.get('nonce');
        const response = await answer(nonce, Number(parsed.port));
        const body = await response.json();
        request.proven = body?.proof === proofFor(Number(parsed.port), nonce);
        return response;
      }
      return { ok: true, status: 200, json: async () => health };
    }
  };
  const context = vm.createContext({
    Date: { now: () => clock.now },
    Zotero: {
      getMainWindow: () => win,
      Promise: {
        delay: async (ms) => {
          clock.now += ms;
        }
      }
    },
    ZRARuntime: {
      start: async () => {
        clock.starts++;
      }
    },
    IOUtils: {
      readJSON: async (name) =>
        name === 'pairing.json'
          ? { protocol: 1, token }
          : {
              service: 'zotero-research-agent',
              protocol: 1,
              port: clock.port
            }
    }
  });
  vm.runInContext(
    fs.readFileSync(path.join(__dirname, '../plugin/controller.js'), 'utf8'),
    context
  );
  const app = context.ZRA;
  app.homeFile = (name) => name;
  return { app, requests, clock };
}

const proofFor = (port, nonce, key = token) =>
  crypto
    .createHmac('sha256', key)
    .update(`zotero-research-agent/backend-proof/v1\n${port}\n${nonce}`)
    .digest('hex');
const json = (value, status = 200) => ({
  ok: status === 200,
  status,
  json: async () => value
});
const tokenNeverSent = (requests) => {
  assert.ok(requests.length >= 1);
  for (const request of requests) {
    assert.equal(request.authorization, undefined);
    assert.equal(request.url.includes(token), false);
  }
  assert.equal(
    requests.some((request) => request.url.endsWith('/v1/health')),
    false
  );
};

// Every request that carries the token directly follows a successful,
// unauthenticated proof request to the same origin.
const everyTokenProven = (requests, expected) => {
  const sent = requests.filter((request) => request.authorization);
  assert.deepEqual(
    sent.map((request) => new URL(request.url).pathname),
    expected
  );
  requests.forEach((request, i) => {
    if (!request.authorization) return;
    const proof = requests[i - 1];
    assert.equal(request.authorization, 'Bearer ' + token);
    assert.equal(proof.proven, true);
    assert.equal(proof.authorization, undefined);
    assert.equal(new URL(proof.url).pathname, '/v1/proof');
    assert.equal(new URL(proof.url).origin, new URL(request.url).origin);
  });
};
const session = (answer) => {
  const f = fixture(answer);
  Object.assign(f.app, {
    base: 'http://127.0.0.1:23951',
    token,
    namespace: 'fixture',
    render: () => {},
    error: () => {},
    visibleViews: () => []
  });
  return f;
};

(async () => {
  // The real backend: proof first and unauthenticated, then the token.
  let f = fixture((nonce) => json({ proof: proofFor(23951, nonce) }));
  const connection = await f.app.readBackend();
  assert.equal(connection.base, 'http://127.0.0.1:23951');
  assert.equal(f.requests.length, 2);
  assert.match(f.requests[0].url, /\/v1\/proof\?nonce=[0-9a-f]{64}$/);
  assert.equal(f.requests[0].authorization, undefined);
  assert.equal(f.requests[1].authorization, 'Bearer ' + token);
  const second = fixture((nonce) => json({ proof: proofFor(23951, nonce) }));
  await second.app.readBackend();
  assert.notEqual(second.requests[0].url, f.requests[0].url);

  const rejected = {
    'another key': (nonce) => json({ proof: proofFor(23951, nonce, 'guess') }),
    'relayed from a backend on another port': (nonce) =>
      json({ proof: proofFor(40000, nonce) }),
    'replayed proof for another nonce': () =>
      json({ proof: proofFor(23951, 'a'.repeat(64)) }),
    'runtime without the proof route': () => json({ detail: 'Not Found' }, 404),
    'no proof field': () => json({}),
    'non-hex proof': () => json({ proof: 'z'.repeat(64) }),
    'non-string proof': () => json({ proof: 1 }),
    'null body': () => json(null),
    'connection error': () => {
      throw Error('connection refused');
    }
  };
  for (const [name, answer] of Object.entries(rejected)) {
    f = fixture(answer);
    await assert.rejects(f.app.readBackend(), undefined, name);
    tokenNeverSent(f.requests);
  }

  // An outdated runtime answers 401 before routing (404 if it only lacks the
  // route). Both are a distinct error and neither is ever sent the token.
  const outdated = (e) =>
    e.code === 'backend_outdated' && /重启电脑/.test(e.message);
  for (const status of [401, 404]) {
    f = fixture(() => json({ detail: 'x' }, status));
    await assert.rejects(f.app.readBackend(), outdated);
    tokenNeverSent(f.requests);
  }

  // A failed probe drops the cached credential, so api(), stream() and the
  // status poll cannot keep sending it to a port that is no longer proven.
  for (const [name, answer] of [
    ...Object.entries(rejected),
    ['outdated runtime', () => json({ detail: 'x' }, 401)]
  ]) {
    f = fixture(answer);
    f.app.base = 'http://127.0.0.1:23951';
    f.app.token = token;
    await assert.rejects(f.app.probeBackend(), undefined, name);
    assert.equal(f.app.base, null, name);
    assert.equal(f.app.token, null, name);
    await assert.rejects(f.app.api('/v1/browser'), /请先连接本地运行组件/);
    await f.app.refreshBrowsers();
    tokenNeverSent(f.requests);
  }

  // api() and stream() prove the peer immediately before each request.
  const real = (nonce) => json({ proof: proofFor(23951, nonce) });
  f = session(real);
  await f.app.api('/v1/browser');
  await f.app.api(f.app.path('/lifecycle'), 'POST', { state: 'active' });
  await f.app.stream('c1', 't1');
  everyTokenProven(f.requests, [
    '/v1/browser',
    '/v1/fixture/lifecycle',
    '/v1/fixture/conversations/c1/tasks/t1/events'
  ]);
  assert.equal(f.requests.length, 6);
  assert.equal(new Set(f.requests.map((r) => r.url)).size, 6);

  // The backend dies mid-session and another process binds its port: no
  // request after that carries the token, and the connection is dropped.
  for (const [name, impostor] of [
    ...Object.entries(rejected),
    ['outdated runtime', () => json({ detail: 'x' }, 401)]
  ]) {
    let taken = false;
    f = session((nonce) => (taken ? impostor(nonce) : real(nonce)));
    await f.app.api('/v1/browser');
    taken = true;
    const before = f.requests.length;
    await assert.rejects(f.app.api('/v1/browser'), undefined, name);
    assert.equal(f.app.base, null, name);
    assert.equal(f.app.token, null, name);
    f.app.base = 'http://127.0.0.1:23951';
    f.app.token = token;
    await f.app.stream('c1', 't2');
    assert.equal(f.app.base, null, name);
    await assert.rejects(f.app.api('/v1/browser'), /请先连接本地运行组件/);
    await f.app.stream('c1', 't3');
    everyTokenProven(f.requests, ['/v1/browser']);
    tokenNeverSent(f.requests.slice(before));
  }

  // A timed-out challenge sends no token but keeps the connection, so a slow
  // backend is not disconnected; the next request proves itself again.
  const timeout = () => {
    throw new DOMException('Aborted', 'AbortError');
  };
  f = session(timeout);
  await assert.rejects(f.app.probeBackend(), { name: 'AbortError' });
  await assert.rejects(f.app.api('/v1/browser'), { name: 'AbortError' });
  assert.equal(f.app.base, 'http://127.0.0.1:23951');
  assert.equal(f.app.token, token);
  tokenNeverSent(f.requests);

  // Outdated runtime, no launch: the clear error, no start, no token.
  f = fixture(() => json({ detail: 'x' }, 401));
  await assert.rejects(f.app.connectBackend(false), outdated);
  assert.equal(f.clock.starts, 0);
  tokenNeverSent(f.requests);
  // With launch: one start (a no-op while the old runtime holds the lock),
  // then the clear error after a short grace instead of the 60 s timeout.
  f = fixture(() => json({ detail: 'x' }, 401));
  await assert.rejects(f.app.connectBackend(true), outdated);
  assert.equal(f.clock.starts, 1);
  assert.ok(f.clock.now >= 15000 && f.clock.now < 20000, String(f.clock.now));
  tokenNeverSent(f.requests);
  // If the port was held by some other process, the launched runtime rewrites
  // endpoint.json and the next probe proves, and uses, only the new port.
  f = fixture((nonce, port) =>
    port === 23951
      ? json({ detail: 'Not Found' }, 404)
      : json({ proof: proofFor(port, nonce) })
  );
  await assert.rejects(f.app.readBackend(), outdated);
  f.clock.port = 40123;
  assert.equal((await f.app.readBackend()).base, 'http://127.0.0.1:40123');
  for (const request of f.requests)
    if (request.authorization)
      assert.ok(request.url.startsWith('http://127.0.0.1:40123/'));

  console.log('SEC-003 backend proof checks passed.');
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
