import test from 'node:test';
import assert from 'node:assert/strict';
import {
  decodeLfChip,
  inspectLfChip,
  lfChipInfo,
  prepareLfCopy,
  programLfCopy,
  setPasswordAware
} from '../src/device/lf-program.mjs';
import { scanLf } from '../src/device/lf-reader.mjs';
import { restoreDraft, serializeDraft } from '../../../.cache/web/assets/modules/documents/workspace.mjs';

const source = {
  name: 'Source',
  kind: 'lf',
  type: 100,
  unitBytes: 5,
  card: { uid: [], atqa: [], sak: 0, ats: [] },
  memory: [[1, 2, 3, 4, 5]],
  lf: { clock: 32 }
};
const before = [0x00148041, 0xff800000, 0x0034a800, 0, 0, 0, 0];
const desired = [0x00088041, 0x11223344, 0x55667788];

test('chip details distinguish a programming candidate from unsupported protection', () => {
  assert.deepEqual(lfChipInfo(before), {
    modulation: 'Manchester',
    clock: 64,
    passwordEnabled: false,
    programmingSupported: true
  });
  assert.equal(lfChipInfo(null), null);
  assert.equal(lfChipInfo(undefined), null);
  for (const protection of [0x10, 0x100, 0x200, 0x20000]) {
    const info = lfChipInfo([before[0] | protection, ...before.slice(1)]);
    assert.equal(info.programmingSupported, false);
    assert.equal(info.passwordEnabled, protection === 0x10);
  }
});

function snapshot(blocks = before, flags = 0) {
  const bytes = new Uint8Array(36);
  bytes.set([1, 1, 127, flags]);
  const view = new DataView(bytes.buffer);
  blocks.forEach((value, index) => view.setUint32(4 + index * 4, value));
  return bytes;
}

function reply(verified = false) {
  const bytes = new Uint8Array(69);
  bytes.set(snapshot(verified ? [...desired, 0, 0, 0, 0] : before, verified ? 2 : 0));
  bytes[36] = desired.length;
  desired.forEach((value, index) => new DataView(bytes.buffer).setUint32(37 + index * 4, value));
  bytes.set([1, 2, 3, 4], 65);
  return bytes;
}

test('LF preparation binds source clock and fingerprint; programming checks final blocks', async () => {
  const calls = [];
  const device = {
    check() {},
    async command(command, data) {
      calls.push([command, [...data]]);
      return reply(data[1] === 2);
    }
  };
  const original = structuredClone(source);
  const plan = await prepareLfCopy(device, source);
  assert.equal(plan.changes, 3);
  await programLfCopy(device, plan);
  assert.deepEqual(source, original);
  assert.deepEqual(calls[0], [3033, [2, 1, 1, 0, 0, 0, 0, 0, 100, 32, 5, 1, 2, 3, 4, 5, 0]]);
  assert.deepEqual(calls[1], [3033, [1, 2, 0, 0, 0, 0, 0, 0, 100, 32, 5, 1, 2, 3, 4, 5, 1, 2, 3, 4]]);
});

test('inconclusive detection stays distinct from malformed or partial detection', async () => {
  assert.equal(await inspectLfChip({ command: async () => new Uint8Array([1, ...Array(35).fill(0)]) }), null);
  for (const bytes of [
    new Uint8Array(),
    new Uint8Array([1, 1, 1, ...Array(33).fill(0)]),
    new Uint8Array(36)
  ]) {
    assert.throws(() => decodeLfChip(bytes), /T55xx/);
  }
  await assert.rejects(prepareLfCopy({ command: async () => snapshot() }, source), /preparation/);
});

test('lost replies and verification failures never trigger a second write', async () => {
  const plan = await prepareLfCopy({ command: async () => reply() }, source);
  for (const failure of ['lost', 'stale', 'mismatch']) {
    let calls = 0;
    const device = {
      check() {},
      async command() {
        calls++;
        if (failure === 'lost') {
          throw new Error('Disconnected');
        }
        if (failure === 'stale') {
          throw Object.assign(new Error('Target changed'), { status: 0x76 });
        }
        return reply(false);
      }
    };
    await assert.rejects(
      programLfCopy(device, plan),
      failure === 'stale' ? /Target changed/ : /Read the tag/
    );
    assert.equal(calls, 1);
  }
});

test('blank T55xx discovery and recorded chip details survive a draft without claiming an ID', async () => {
  const doc = await scanLf({
    command: async (command) => {
      if (command === 3033) {
        return snapshot();
      }
      throw Object.assign(new Error('Not found'), { status: 0x41 });
    }
  });
  assert.equal(doc.type, undefined);
  assert.deepEqual(doc.memory, []);
  // A chip scan records its radio rate so a later copy keeps it.
  assert.equal(doc.lf.clock, 64);
  const restored = await restoreDraft(serializeDraft(doc));
  assert.deepEqual(restored.lf.chip, before);
  assert.equal(restored.lf.clock, 64);
  assert.deepEqual(restored.memory, []);
  doc.lf.chip[0] = -1;
  await assert.rejects(restoreDraft(serializeDraft(doc)), /LF observation/);
});

const versioned = (version, blocks = before, flags = 0) => {
  const bytes = snapshot(blocks, flags);
  bytes[0] = version;
  return bytes;
};

const planReply = (version, verified = false) => {
  const bytes = reply(verified);
  bytes[0] = version;
  return bytes;
};

test('the password flags and old-key tail travel only on protocol 2', async () => {
  const calls = [];
  const device = {
    check() {},
    async command(_command, data) {
      calls.push([...data]);
      return planReply(2);
    }
  };

  const plan = await prepareLfCopy(device, source, {
    setPassword: true,
    password: 'deadbeef',
    oldPassword: '1234 5678'
  });

  assert.equal(plan.protocol, 2);
  assert.equal(plan.passwordSet, true);
  assert.equal(plan.warning, undefined);
  assert.deepEqual(calls[0].slice(0, 7), [2, 1, 2, 0, 0, 0, 0]);
  assert.deepEqual(calls[0].slice(16), [1, 0x12, 0x34, 0x56, 0x78, 0xde, 0xad, 0xbe, 0xef]);
  assert.equal(calls[0].length, 25);
});

test('an older firmware falls back to version 1 without a tail and warns', async () => {
  const calls = [];
  const device = {
    check() {},
    async command(_command, data) {
      calls.push([...data]);
      if (data[0] === 2) {
        throw Object.assign(new Error('Parameter error'), { status: 0x60 });
      }
      return data[1] === 2 ? reply(true) : planReply(1);
    }
  };

  const plan = await prepareLfCopy(device, source, { setPassword: true, password: 'DEADBEEF' });

  assert.equal(calls.length, 2);
  assert.deepEqual(calls[0].slice(0, 3), [2, 1, 2]);
  assert.deepEqual(calls[1], [1, 1, 0, 0, 0, 0, 0, 0, 100, 32, 5, 1, 2, 3, 4, 5]);
  assert.equal(plan.protocol, 1);
  assert.equal(plan.passwordSet, false);
  assert.match(plan.warning, /password/i);

  await programLfCopy(device, plan);
  assert.deepEqual(calls[2], [1, 2, 0, 0, 0, 0, 0, 0, 100, 32, 5, 1, 2, 3, 4, 5, 1, 2, 3, 4]);
});

test('a password must be exactly four bytes and is checked before any call', async () => {
  let calls = 0;
  const device = {
    check() {},
    async command() {
      calls++;
      return versioned(2);
    }
  };

  await assert.rejects(prepareLfCopy(device, source, { setPassword: true, password: 'DEAD' }), /4 bytes/i);
  await assert.rejects(prepareLfCopy(device, source, { oldPassword: 'ZZZZZZZZ' }), /4 bytes/i);
  assert.equal(calls, 0);
});

test('inspection accepts a protocol 2 snapshot and refuses a foreign version', async () => {
  const blocks = await inspectLfChip({ command: async () => versioned(2) });
  assert.equal(blocks.length, 7);
  assert.equal(blocks[0], before[0]);
  await assert.rejects(inspectLfChip({ command: async () => versioned(3) }), /T55xx/);
});

test('inspection carries the password flag only while the switch is on', async () => {
  const sent = [];
  const device = {
    command: async (id, payload) => {
      sent.push([...payload]);
      return versioned(2);
    }
  };
  await inspectLfChip(device, false);
  assert.equal(sent.at(-1)[2], 0);
  await inspectLfChip(device, true);
  assert.equal(sent.at(-1)[2], 2);
  setPasswordAware(true);
  await inspectLfChip(device);
  assert.equal(sent.at(-1)[2], 2);
  setPasswordAware(false);
  await inspectLfChip(device);
  assert.equal(sent.at(-1)[2], 0);
});

test('a protocol 2 read-back decodes against its own plan', async () => {
  const device = {
    check() {},
    async command(_command, data) {
      return data[1] === 2 ? planReply(2, true) : planReply(2);
    }
  };
  const plan = await prepareLfCopy(device, source);
  assert.equal(plan.protocol, 2);
  const actual = await programLfCopy(device, plan);
  assert.deepEqual(actual.slice(0, 3), desired.slice(0, 3));
});

test('a plan that turns the password bit on is accepted', async () => {
  const device = {
    check() {},
    async command(_command, data) {
      if (data[1] !== 1) {
        return planReply(2);
      }
      // The firmware sets T5577_PWD (bit 4) in the desired configuration.
      const bytes = planReply(2);
      const view = new DataView(bytes.buffer);
      view.setUint32(37, view.getUint32(37) | 0x10);
      return bytes;
    }
  };
  const plan = await prepareLfCopy(device, source, { setPassword: true, password: '20206666' });
  assert.equal((plan.blocks[0] & 0x10) !== 0, true);
  assert.equal(plan.protocol, 2);
});

test('preparing a copy keeps a non-standard radio clock', async () => {
  const sent = [];
  const device = {
    command: async (_command, payload) => {
      sent.push([...payload]);
      return planReply(2);
    }
  };
  await prepareLfCopy(device, { ...source, lf: { clock: 40 } });
  assert.equal(sent[0][9], 40);
});
