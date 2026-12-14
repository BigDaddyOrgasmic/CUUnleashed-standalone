// Web Bluetooth subset over the Android shell's native BluetoothGatt bridge.
// Installed only when the page runs inside the app (window.ChameleonNative).
// The browser build keeps its real navigator.bluetooth.

const NOT_FOUND = 'NotFoundError';

/** @param {any} [bridge] */
export function installNativeBluetooth(bridge = globalThis.ChameleonNative) {
  if (!bridge) {
    return globalThis.navigator.bluetooth;
  }

  let nextId = 1;
  /** @type {Map<number, {resolve: (value: any) => void, reject: (error: any) => void}>} */
  const pending = new Map();
  /** @type {Map<string, NativeDevice>} */
  const devices = new Map();

  /**
   * @param {string} method
   * @param {...any} args
   */
  function call(method, ...args) {
    const id = nextId++;
    return new Promise((resolve, reject) => {
      pending.set(id, { resolve, reject });
      try {
        bridge[method](id, ...args);
      } catch (error) {
        pending.delete(id);
        reject(error);
      }
    });
  }

  globalThis.__chameleonNative = {
    /** @param {number} id @param {any} payload */
    resolve(id, payload) {
      const entry = pending.get(id);
      if (!entry) {
        return;
      }
      pending.delete(id);
      if (payload.ok) {
        entry.resolve(payload.value);
      } else if (payload.name === NOT_FOUND) {
        entry.reject(new DOMException(payload.message || 'No device selected.', NOT_FOUND));
      } else {
        const error = new Error(payload.message || 'Bluetooth operation failed.');
        error.name = payload.name || 'NetworkError';
        entry.reject(error);
      }
    },

    /** @param {any} payload */
    event(payload) {
      const device = devices.get(payload.device);
      if (!device) {
        return;
      }
      if (payload.type === 'disconnected') {
        device.gatt.connected = false;
        device.dispatchEvent(new Event('gattserverdisconnected'));
        return;
      }
      const characteristic = device.characteristics.get(payload.characteristic);
      if (!characteristic || payload.type !== 'notification') {
        return;
      }
      const bytes = fromBase64(payload.data);
      characteristic.value = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
      characteristic.dispatchEvent(new Event('characteristicvaluechanged'));
    }
  };

  class NativeCharacteristic extends EventTarget {
    /** @param {NativeDevice} device @param {string} serviceUuid @param {{uuid: string, properties: number}} entry */
    constructor(device, serviceUuid, entry) {
      super();
      this.device = device;
      this.serviceUuid = serviceUuid;
      this.uuid = entry.uuid;
      this.value = null;
      this.properties = {
        write: !!(entry.properties & 0x08),
        writeWithoutResponse: !!(entry.properties & 0x04),
        notify: !!(entry.properties & 0x10),
        indicate: !!(entry.properties & 0x20)
      };
    }

    async startNotifications() {
      await call('subscribe', this.device.id, this.uuid, true);
      return this;
    }

    async stopNotifications() {
      await call('subscribe', this.device.id, this.uuid, false);
      return this;
    }

    /** @param {Uint8Array} bytes */
    writeValueWithResponse(bytes) {
      return call('write', this.device.id, this.uuid, toBase64(bytes), false);
    }

    /** @param {Uint8Array} bytes */
    writeValueWithoutResponse(bytes) {
      return call('write', this.device.id, this.uuid, toBase64(bytes), true);
    }
  }

  class NativeService {
    /** @param {NativeDevice} device @param {string} uuid */
    constructor(device, uuid) {
      this.device = device;
      this.uuid = uuid;
      this.characteristics = device.services.get(uuid) ?? [];
    }

    /** @param {string | number} uuid */
    async getCharacteristic(uuid) {
      const wanted = normalize(uuid);
      const found = this.characteristics.find((entry) => entry.uuid === wanted);
      if (!found) {
        throw new DOMException('No matching characteristic.', NOT_FOUND);
      }
      return found;
    }

    async getCharacteristics() {
      return this.characteristics;
    }
  }

  class NativeServer {
    /** @param {NativeDevice} device */
    constructor(device) {
      this.device = device;
    }

    /** @param {string | number} uuid */
    async getPrimaryService(uuid) {
      const wanted = normalize(uuid);
      if (!this.device.services.has(wanted)) {
        throw new DOMException('No matching service.', NOT_FOUND);
      }
      return new NativeService(this.device, wanted);
    }

    async getPrimaryServices() {
      return [...this.device.services.keys()].map((uuid) => new NativeService(this.device, uuid));
    }
  }

  class NativeGatt {
    /** @param {NativeDevice} device */
    constructor(device) {
      this.device = device;
      this.connected = false;
    }

    async connect() {
      const { services } = await call('connect', this.device.id);
      this.device.services = new Map();
      for (const [uuid, entries] of Object.entries(services)) {
        this.device.services.set(
          uuid,
          entries.map((entry) => {
            const characteristic = new NativeCharacteristic(this.device, uuid, entry);
            this.device.characteristics.set(entry.uuid, characteristic);
            return characteristic;
          })
        );
      }
      this.connected = true;
      return new NativeServer(this.device);
    }

    disconnect() {
      this.connected = false;
      bridge.disconnect(this.device.id);
    }
  }

  class NativeDevice extends EventTarget {
    /** @param {string} id @param {string} name */
    constructor(id, name) {
      super();
      this.id = id;
      this.name = name;
      /** @type {Map<string, NativeCharacteristic[]>} */
      this.services = new Map();
      /** @type {Map<string, NativeCharacteristic>} */
      this.characteristics = new Map();
      this.gatt = new NativeGatt(this);
    }
  }

  /** @param {{filters?: any[]}} options */
  async function requestDevice({ filters } = {}) {
    const parsed = (filters ?? [{}]).map((filter) => ({
      namePrefix: filter.namePrefix ?? null,
      services: filter.services ?? []
    }));
    const found = await call('scan', JSON.stringify(parsed));
    let device = devices.get(found.id);
    if (!device) {
      device = new NativeDevice(found.id, found.name);
      devices.set(found.id, device);
    }
    return device;
  }

  const bluetooth = {
    native: true,
    requestDevice
  };
  Object.defineProperty(globalThis.navigator, 'bluetooth', { configurable: true, value: bluetooth });

  // A WebView has no download manager for blob: URLs. Catch the anchor the
  // app's download() helper clicks and hand the bytes to the shell instead.
  globalThis.document?.addEventListener('click', async (event) => {
    const link = event.target instanceof Element ? event.target.closest('a[download]') : null;
    if (!link || !link.href.startsWith('blob:')) {
      return;
    }
    event.preventDefault();
    const response = await fetch(link.href);
    const bytes = new Uint8Array(await response.arrayBuffer());
    bridge.saveDownload(
      link.download || 'export.bin',
      response.headers.get('Content-Type') || 'application/octet-stream',
      toBase64(bytes)
    );
  });

  return bluetooth;
}

/** @param {string | number} uuid */
export function normalize(uuid) {
  if (typeof uuid === 'number') {
    return `0000${uuid.toString(16).padStart(4, '0')}-0000-1000-8000-00805f9b34fb`;
  }
  return String(uuid).toLowerCase();
}

/** @param {Uint8Array} bytes */
export function toBase64(bytes) {
  let binary = '';
  for (const byte of bytes) {
    binary += String.fromCharCode(byte);
  }
  return btoa(binary);
}

/** @param {string} text */
export function fromBase64(text) {
  return Uint8Array.from(atob(text), (character) => character.charCodeAt(0));
}

// Injected as its own module in the shell, where the bridge exists. In a browser
// the guard is false and the real navigator.bluetooth stays in place.
if (globalThis.ChameleonNative) {
  installNativeBluetooth();
}
