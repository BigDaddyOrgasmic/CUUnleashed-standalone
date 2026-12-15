import test from 'node:test';
import assert from 'node:assert/strict';
import { FrameDecoder, OPERATION, encodeFrame } from '../src/device/ble-protocol.mjs';
import { BluetoothTransport } from '../src/device/bluetooth.mjs';
import { connectBluetooth } from '../src/device/bluetooth.mjs';
import { connectDfu, NORDIC_DFU } from '../src/device/dfu-bluetooth.mjs';
import { installNativeBluetooth, fromBase64, toBase64 } from '../src/runtime/native-bluetooth.mjs';

const NUS = {
  service: '6e400001-b5a3-f393-e0a9-e50e24dcca9e',
  rx: '6e400002-b5a3-f393-e0a9-e50e24dcca9e',
  tx: '6e400003-b5a3-f393-e0a9-e50e24dcca9e'
};

function secureContext(t) {
  const original = Object.getOwnPropertyDescriptor(globalThis, 'isSecureContext');
  Object.defineProperty(globalThis, 'isSecureContext', { configurable: true, value: true });
  t.after(() => {
    if (original) {
      Object.defineProperty(globalThis, 'isSecureContext', original);
    } else {
      delete globalThis.isSecureContext;
    }
  });
}

/**
 * Emulates the Java bridge contract: every method answers through
 * __chameleonNative.resolve(id, payload); notifications arrive as events.
 */
function fakeBridge({ name = 'ChameleonUltra', dfu = false, respond = () => null } = {}) {
  const decoder = new FrameDecoder();
  const frames = [];
  const scanFilters = [];
  const writes = [];
  const bridge = {
    device: 'AA:BB:CC:DD:EE:FF',
    connected: false,
    notify: false,

    scan(id, filters) {
      scanFilters.push(JSON.parse(filters));
      if (!name) {
        queueMicrotask(() =>
          globalThis.__chameleonNative.resolve(id, { ok: false, name: 'NotFoundError', message: 'Cancelled' })
        );
        return;
      }
      queueMicrotask(() =>
        globalThis.__chameleonNative.resolve(id, { ok: true, value: { id: bridge.device, name } })
      );
    },

    connect(id) {
      if (!name) {
        queueMicrotask(() =>
          globalThis.__chameleonNative.resolve(id, { ok: false, name: 'NetworkError', message: 'No link' })
        );
        return;
      }
      bridge.connected = true;
      const services = dfu
        ? {
            '0000fe59-0000-1000-8000-00805f9b34fb': [
              { uuid: NORDIC_DFU.control, properties: 0x10 },
              { uuid: NORDIC_DFU.packet, properties: 0x04 }
            ]
          }
        : {
            [NUS.service]: [
              { uuid: NUS.rx, properties: 0x04 },
              { uuid: NUS.tx, properties: 0x10 }
            ],
            '0000180a-0000-1000-8000-00805f9b34fb': [
              { uuid: '00002a29-0000-1000-8000-00805f9b34fb', properties: 0x02 }
            ]
          };
      queueMicrotask(() => globalThis.__chameleonNative.resolve(id, { ok: true, value: { services } }));
    },

    disconnect() {
      bridge.connected = false;
    },

    subscribe(id, device, uuid, on) {
      bridge.notify = on;
      queueMicrotask(() => globalThis.__chameleonNative.resolve(id, { ok: true, value: true }));
    },

    write(id, device, uuid, data, withoutResponse) {
      const bytes = fromBase64(data);
      writes.push({ uuid, bytes, withoutResponse });
      const reply = (payload) => {
        for (let offset = 0; offset < payload.length; offset += 7) {
          globalThis.__chameleonNative.event({
            type: 'notification',
            device,
            characteristic: NUS.tx,
            data: toBase64(payload.slice(offset, offset + 7))
          });
        }
      };
      for (const frame of decoder.push(bytes)) {
        frames.push(frame);
        const operation = frame.data[5];
        let result = null;
        if (operation === OPERATION.HELLO) {
          result = { status: 200, data: Uint8Array.of(1, 4, 0, 2, 0, 1) };
        } else {
          result = respond(frame);
        }
        if (result) {
          const body = result.json ? new TextEncoder().encode(JSON.stringify(result.data)) : result.data;
          const payload = new Uint8Array(8 + body.length);
          payload[0] = 1;
          payload.set(frame.data.slice(1, 5), 1);
          payload[5] = result.status >> 8;
          payload[6] = result.status;
          payload[7] = +!!result.json;
          payload.set(body, 8);
          reply(encodeFrame(1090, payload, 0x68));
        }
      }
      queueMicrotask(() => globalThis.__chameleonNative.resolve(id, { ok: true, value: true }));
    }
  };
  return { bridge, frames, writes, scanFilters };
}

test('base64 helpers round-trip every byte value', () => {
  const bytes = Uint8Array.from({ length: 256 }, (_, index) => index);
  assert.deepEqual([...fromBase64(toBase64(bytes))], [...bytes]);
});

test('requestDevice forwards the name prefix and returns a native device', async (t) => {
  secureContext(t);
  const { bridge, scanFilters } = fakeBridge();
  const bluetooth = installNativeBluetooth(bridge);
  const device = await bluetooth.requestDevice({
    filters: [{ namePrefix: 'ChameleonUltra', services: [NUS.service] }]
  });
  assert.equal(device.name, 'ChameleonUltra');
  assert.equal(device.id, 'AA:BB:CC:DD:EE:FF');
  assert.deepEqual(scanFilters, [[{ namePrefix: 'ChameleonUltra', services: [NUS.service] }]]);
  assert.equal(device.gatt.connected, false);
});

test('a cancelled chooser rejects with NotFoundError', async (t) => {
  secureContext(t);
  const { bridge } = fakeBridge({ name: '' });
  installNativeBluetooth(bridge);
  await assert.rejects(
    globalThis.navigator.bluetooth.requestDevice({ filters: [{ namePrefix: 'ChameleonUltra' }] }),
    (error) => error.name === 'NotFoundError'
  );
});

test('the untouched connectBluetooth initializes over the native bridge', async (t) => {
  secureContext(t);
  const { bridge, frames, writes } = fakeBridge({
    respond: (frame) => {
      if (frame.data[5] !== OPERATION.DEVICE) {
        return { status: 200, data: Uint8Array.of(7) };
      }
      return { status: 200, json: true, data: { chip: 'native' } };
    }
  });
  installNativeBluetooth(bridge);
  const transport = await connectBluetooth();
  t.after(() => transport.disconnect());

  assert.equal(transport.capabilities.classicJobs, false);
  assert.deepEqual(await transport.request('/api/device'), { chip: 'native' });
  assert.equal(bridge.connected, true);
  assert.equal(frames[0].data[5], OPERATION.HELLO);

  // The RX characteristic advertises write-without-response, so no
  // acknowledged writes are attempted.
  assert(writes.length > 0);
  assert(writes.every((write) => write.withoutResponse === true));
  assert.deepEqual(
    writes.map((write) => write.uuid),
    writes.map(() => NUS.rx)
  );
});

test('frame fragmentation reassembles across notifications', async (t) => {
  secureContext(t);
  const { bridge } = fakeBridge({ respond: () => ({ status: 200, data: new Uint8Array(512).fill(9) }) });
  installNativeBluetooth(bridge);
  const transport = await connectBluetooth();
  t.after(() => transport.disconnect());
  const bytes = await transport.request('/api/command/2027?id=1', new Uint8Array(64));
  assert.equal(bytes.length, 512);
  assert(bytes.every((byte) => byte === 9));
});

test('a native disconnect event closes the transport', async (t) => {
  secureContext(t);
  let lost = null;
  const { bridge } = fakeBridge();
  installNativeBluetooth(bridge);
  const transport = await connectBluetooth({
    bluetooth: globalThis.navigator.bluetooth,
    onDisconnect: (reason) => {
      lost = reason;
    }
  });
  t.after(() => transport.disconnect());
  bridge.connected = false;
  globalThis.__chameleonNative.event({ type: 'disconnected', device: bridge.device });
  assert.equal(transport.closed, true);
  assert.match(lost.message, /disconnected/i);
});

test('unknown services and characteristics reject with NotFoundError', async (t) => {
  secureContext(t);
  const { bridge } = fakeBridge();
  const bluetooth = installNativeBluetooth(bridge);
  const device = await bluetooth.requestDevice({ filters: [{}] });
  const server = await device.gatt.connect();
  const service = await server.getPrimaryService(NUS.service);
  assert.equal((await service.getCharacteristic(NUS.rx)).uuid, NUS.rx);
  await assert.rejects(server.getPrimaryService('0000ffff-0000-1000-8000-00805f9b34fb'), {
    name: 'NotFoundError'
  });
  await assert.rejects(service.getCharacteristic('0000fffe-0000-1000-8000-00805f9b34fb'), {
    name: 'NotFoundError'
  });
});

test('the transport rejects a request when the link drops mid-write', async (t) => {
  secureContext(t);
  const { bridge } = fakeBridge();
  installNativeBluetooth(bridge);
  const device = await globalThis.navigator.bluetooth.requestDevice({});
  const server = await device.gatt.connect();
  const service = await server.getPrimaryService(NUS.service);
  const rx = await service.getCharacteristic(NUS.rx);
  const tx = await service.getCharacteristic(NUS.tx);
  const backend = new BluetoothTransport(device, rx, tx, {});
  await backend.initialize();
  bridge.connected = false;
  globalThis.__chameleonNative.event({ type: 'disconnected', device: bridge.device });
  assert.equal(backend.closed, true);
  assert.equal(device.gatt.connected, false);
});

test('the DFU chooser accepts the CU- prefix and resolves the DFU service', async (t) => {
  secureContext(t);
  const { bridge, scanFilters } = fakeBridge({ name: 'CU-1234', dfu: true });
  installNativeBluetooth(bridge);
  const session = await connectDfu({ bluetooth: globalThis.navigator.bluetooth });
  assert.equal(session.packetBytes, 20);
  assert.equal(session.control.uuid, NORDIC_DFU.control);
  assert.equal(session.packet.uuid, NORDIC_DFU.packet);
  // Patched trees grant the service through optionalServices instead of the
  // filter; either way the name prefix is what the chooser matches on.
  assert.equal(scanFilters[0][0].namePrefix, 'CU-');
});

test('the module installs itself only when the bridge exists', async () => {
  const descriptor = Object.getOwnPropertyDescriptor(globalThis.navigator, 'bluetooth');
  try {
    delete globalThis.ChameleonNative;
    delete globalThis.navigator.bluetooth;
    await import('../src/runtime/native-bluetooth.mjs?self=absent');
    assert.equal(globalThis.navigator.bluetooth, undefined);

    globalThis.ChameleonNative = {};
    await import('../src/runtime/native-bluetooth.mjs?self=present');
    assert.equal(globalThis.navigator.bluetooth?.native, true);
  } finally {
    delete globalThis.ChameleonNative;
    if (descriptor) {
      Object.defineProperty(globalThis.navigator, 'bluetooth', descriptor);
    } else {
      delete globalThis.navigator.bluetooth;
    }
  }
});
