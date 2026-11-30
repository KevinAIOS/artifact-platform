// stdin: { lampJs, payload, roles: [{ items: [{ref,title,status,end,blocker,pauseReason}], bot }] }
// stdout: { roles: [{ lamp, runState, open: { doing, blocked, paused } }] }
// The lamp rule is ui/agent/lamp.js itself (require), not a copy. Read-only, no network, no store.
'use strict';
let buf = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', (c) => { buf += c; });
process.stdin.on('end', () => {
  const input = JSON.parse(buf || '{}');
  const L = require(input.lampJs);
  const payload = input.payload || null;
  const pick = (it) => ({ ref: it.ref, title: it.title });
  const roles = (input.roles || []).map((job) => {
    const runState = L.effectiveRunState(payload, job.bot || null);
    const role = { items: job.items || [], runState };
    return {
      lamp: L.computeLamp(role),
      runState,
      open: {
        doing: L.openItems(role, 'doing').map(pick),
        blocked: L.openItems(role, 'blocked').map((it) => Object.assign(pick(it), { blocker: it.blocker || null })),
        paused: L.openItems(role, 'paused').map((it) => Object.assign(pick(it), { pauseReason: it.pauseReason || '' })),
      },
    };
  });
  process.stdout.write(JSON.stringify({ roles }));
});
