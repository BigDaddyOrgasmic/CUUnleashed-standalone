package dev.unleashed.webapp;

import android.Manifest;
import android.app.Activity;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothGatt;
import android.bluetooth.BluetoothGattCallback;
import android.bluetooth.BluetoothGattCharacteristic;
import android.bluetooth.BluetoothGattDescriptor;
import android.bluetooth.BluetoothGattService;
import android.bluetooth.BluetoothManager;
import android.bluetooth.BluetoothProfile;
import android.bluetooth.BluetoothStatusCodes;
import android.content.Context;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.util.Base64;
import android.util.Log;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * BluetoothGatt backend for the page's Web Bluetooth shim.
 * Every JS call carries a request id; the answer returns through
 * __chameleonNative.resolve(id, {ok, value} | {ok:false, name, message}).
 * Notifications and link losses arrive through __chameleonNative.event().
 *
 * All GATT traffic is serialized on one worker thread because Android allows a
 * single outstanding GATT operation per client. A disconnect closes the client
 * and the next connect builds a new one, which is what keeps repeated connects
 * working where Chromium's stack stalls.
 */
final class BleBridge {
    private static final String TAG = "ChameleonBle";
    private static final long CONNECT_TIMEOUT_MS = 20000;
    private static final String CCCD = "00002902-0000-1000-8000-00805f9b34fb";

    private final Activity activity;
    private final WebView webView;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final Map<String, Client> clients = new ConcurrentHashMap<>();
    private final Map<String, Integer> pendingConnectId = new ConcurrentHashMap<>();
    private final DeviceChooser chooser;
    private final boolean network;

    private static final class Client {
        BluetoothGatt gatt;
        boolean ready;
        boolean closed;
        final Map<String, BluetoothGattCharacteristic> characteristics = new HashMap<>();
        Integer writeId;
        Integer subscribeId;
        Runnable timeout;
    }

    BleBridge(Activity activity, WebView webView, boolean network) {
        this.activity = activity;
        this.webView = webView;
        this.network = network;
        this.chooser = new DeviceChooser(activity);
    }

    @JavascriptInterface
    public void scan(int id, String filters) {
        if (!permitted()) {
            fail(id, "SecurityError", activity.getString(R.string.bluetooth_denied));
            return;
        }
        main.post(() -> chooser.open(filters, new DeviceChooser.Listener() {
            @Override
            public void picked(String address, String name) {
                succeed(id, device(address, name));
            }

            @Override
            public void failed(String name, String message) {
                fail(id, name, message);
            }
        }));
    }

    @JavascriptInterface
    public void connect(int id, String address) {
        worker.execute(() -> connectNow(id, address));
    }

    @JavascriptInterface
    public void disconnect(String address) {
        worker.execute(() -> close(address, null));
    }

    @JavascriptInterface
    public boolean isConnected(String address) {
        Client client = clients.get(address);
        return client != null && client.ready && !client.closed;
    }

    @JavascriptInterface
    public void subscribe(int id, String address, String characteristic, boolean enable) {
        worker.execute(() -> subscribeNow(id, address, characteristic, enable));
    }

    @JavascriptInterface
    public void write(int id, String address, String characteristic, String data, boolean withoutResponse) {
        worker.execute(() -> writeNow(id, address, characteristic, data, withoutResponse));
    }

    /** Whether this build declares the INTERNET permission. */
    @JavascriptInterface
    public boolean network() {
        return network;
    }

    @JavascriptInterface
    public void saveDownload(String name, String mime, String data) {
        byte[] bytes = Base64.decode(data, Base64.NO_WRAP);
        main.post(() -> ((MainActivity) activity).save(name, mime, bytes));
    }

    void destroy() {
        main.post(chooser::close);
        worker.execute(() -> {
            for (String address : new ArrayList<>(clients.keySet())) {
                close(address, "The app closed.");
            }
        });
        worker.shutdown();
    }

    // ---- connection -----------------------------------------------------

    private void connectNow(int id, String address) {
        if (!permitted()) {
            fail(id, "SecurityError", activity.getString(R.string.bluetooth_denied));
            return;
        }
        close(address, null);
        BluetoothManager manager = (BluetoothManager) activity.getSystemService(Context.BLUETOOTH_SERVICE);
        BluetoothAdapter adapter = manager == null ? null : manager.getAdapter();
        if (adapter == null || !adapter.isEnabled()) {
            fail(id, "NotSupportedError", "Bluetooth is off.");
            return;
        }
        Client client = new Client();
        clients.put(address, client);
        BluetoothDevice device = adapter.getRemoteDevice(address);
        client.timeout = () -> {
            if (!client.ready && !client.closed) {
                close(address, "Bluetooth connection timed out.");
                fail(id, "NetworkError", "Bluetooth connection timed out.");
            }
        };
        pendingConnectId.put(address, id);
        main.postDelayed(client.timeout, CONNECT_TIMEOUT_MS);
        client.gatt = device.connectGatt(activity, false, callback(address), BluetoothDevice.TRANSPORT_LE);
        if (client.gatt == null) {
            close(address, null);
            fail(id, "NetworkError", "Could not start a GATT connection.");
        }
    }

    private BluetoothGattCallback callback(String address) {
        return new BluetoothGattCallback() {
            @Override
            public void onConnectionStateChange(BluetoothGatt gatt, int status, int state) {
                worker.execute(() -> {
                    Client client = clients.get(address);
                    if (client == null) {
                        gatt.close();
                        return;
                    }
                    if (state == BluetoothProfile.STATE_CONNECTED && status == BluetoothGatt.GATT_SUCCESS) {
                        gatt.requestConnectionPriority(BluetoothGatt.CONNECTION_PRIORITY_HIGH);
                        if (!gatt.requestMtu(517)) {
                            gatt.discoverServices();
                        }
                        return;
                    }
                    if (status != BluetoothGatt.GATT_SUCCESS) {
                        close(address, "Bluetooth connection failed: " + status);
                        return;
                    }
                    if (state == BluetoothProfile.STATE_DISCONNECTED) {
                        close(address, "Bluetooth disconnected.");
                    }
                });
            }

            @Override
            public void onMtuChanged(BluetoothGatt gatt, int mtu, int status) {
                worker.execute(() -> {
                    Client client = clients.get(address);
                    if (client != null && !client.closed) {
                        gatt.discoverServices();
                    }
                });
            }

            @Override
            public void onServicesDiscovered(BluetoothGatt gatt, int status) {
                worker.execute(() -> {
                    Client client = clients.get(address);
                    if (client == null || client.closed) {
                        return;
                    }
                    if (status != BluetoothGatt.GATT_SUCCESS) {
                        close(address, "Service discovery failed.");
                        return;
                    }
                    JSONObject services = new JSONObject();
                    for (BluetoothGattService service : gatt.getServices()) {
                        JSONArray entries = new JSONArray();
                        for (BluetoothGattCharacteristic characteristic : service.getCharacteristics()) {
                            client.characteristics.put(uuid(characteristic), characteristic);
                            JSONObject entry = new JSONObject();
                            try {
                                entry.put("uuid", uuid(characteristic));
                                entry.put("properties", characteristic.getProperties());
                            } catch (JSONException ignored) {
                            }
                            entries.put(entry);
                        }
                        try {
                            services.put(uuid(service), entries);
                        } catch (JSONException ignored) {
                        }
                    }
                    client.ready = true;
                    if (client.timeout != null) {
                        main.removeCallbacks(client.timeout);
                        client.timeout = null;
                    }
                    Integer id = pendingConnectId.remove(address);
                    JSONObject value = new JSONObject();
                    try {
                        value.put("services", services);
                    } catch (JSONException ignored) {
                    }
                    if (id != null) {
                        succeed(id, value);
                    }
                });
            }

            @Override
            public void onCharacteristicChanged(BluetoothGatt gatt, BluetoothGattCharacteristic characteristic) {
                if (Build.VERSION.SDK_INT < 33) {
                    emitNotification(address, characteristic, characteristic.getValue());
                }
            }

            @Override
            public void onCharacteristicChanged(BluetoothGatt gatt, BluetoothGattCharacteristic characteristic, byte[] value) {
                emitNotification(address, characteristic, value);
            }

            @Override
            public void onCharacteristicWrite(BluetoothGatt gatt, BluetoothGattCharacteristic characteristic, int status) {
                worker.execute(() -> {
                    Client client = clients.get(address);
                    if (client == null || client.writeId == null) {
                        return;
                    }
                    int id = client.writeId;
                    client.writeId = null;
                    if (status == BluetoothGatt.GATT_SUCCESS) {
                        succeed(id, new JSONObject());
                    } else {
                        fail(id, "NetworkError", "GATT write failed: " + status);
                    }
                });
            }

            @Override
            public void onDescriptorWrite(BluetoothGatt gatt, BluetoothGattDescriptor descriptor, int status) {
                worker.execute(() -> {
                    Client client = clients.get(address);
                    if (client == null || client.subscribeId == null) {
                        return;
                    }
                    int id = client.subscribeId;
                    client.subscribeId = null;
                    if (status == BluetoothGatt.GATT_SUCCESS) {
                        succeed(id, new JSONObject());
                    } else {
                        fail(id, "NetworkError", "GATT descriptor write failed: " + status);
                    }
                });
            }
        };
    }

    // ---- characteristic traffic -----------------------------------------

    private void subscribeNow(int id, String address, String characteristic, boolean enable) {
        Client client = clients.get(address);
        BluetoothGattCharacteristic target = client == null ? null : client.characteristics.get(characteristic);
        if (target == null || client.gatt == null) {
            fail(id, "NetworkError", "Characteristic is not connected.");
            return;
        }
        if (!client.gatt.setCharacteristicNotification(target, enable)) {
            fail(id, "NetworkError", "Could not toggle notifications.");
            return;
        }
        if (!enable) {
            succeed(id, new JSONObject());
            return;
        }
        BluetoothGattDescriptor descriptor = target.getDescriptor(uuidFrom(CCCD));
        if (descriptor == null) {
            fail(id, "NetworkError", "Characteristic has no CCCD.");
            return;
        }
        byte[] value = (target.getProperties() & BluetoothGattCharacteristic.PROPERTY_INDICATE) != 0
                ? BluetoothGattDescriptor.ENABLE_INDICATION_VALUE
                : BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE;
        client.subscribeId = id;
        boolean written;
        if (Build.VERSION.SDK_INT >= 33) {
            written = client.gatt.writeDescriptor(descriptor, value) == BluetoothStatusCodes.SUCCESS;
        } else {
            descriptor.setValue(value);
            written = client.gatt.writeDescriptor(descriptor);
        }
        if (!written) {
            client.subscribeId = null;
            fail(id, "NetworkError", "GATT descriptor write was rejected.");
        }
    }

    private void writeNow(int id, String address, String characteristic, String data, boolean withoutResponse) {
        Client client = clients.get(address);
        BluetoothGattCharacteristic target = client == null ? null : client.characteristics.get(characteristic);
        if (target == null || client.gatt == null) {
            fail(id, "NetworkError", "Characteristic is not connected.");
            return;
        }
        byte[] bytes = Base64.decode(data, Base64.NO_WRAP);
        int type = withoutResponse
                ? BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE
                : BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT;
        target.setWriteType(type);
        client.writeId = id;
        boolean written;
        if (Build.VERSION.SDK_INT >= 33) {
            written = client.gatt.writeCharacteristic(target, bytes, type) == BluetoothStatusCodes.SUCCESS;
        } else {
            target.setValue(bytes);
            written = client.gatt.writeCharacteristic(target);
        }
        if (!written) {
            client.writeId = null;
            fail(id, "InvalidModificationError", "GATT write was rejected.");
        }
    }

    // ---- notifications and teardown -------------------------------------

    private void emitNotification(String address, BluetoothGattCharacteristic characteristic, byte[] value) {
        JSONObject event = new JSONObject();
        try {
            event.put("type", "notification");
            event.put("device", address);
            event.put("characteristic", uuid(characteristic));
            event.put("data", Base64.encodeToString(value == null ? new byte[0] : value, Base64.NO_WRAP));
        } catch (JSONException ignored) {
        }
        emit(event);
    }

    private void close(String address, String reason) {
        Client client = clients.remove(address);
        if (client == null) {
            return;
        }
        client.closed = true;
        client.ready = false;
        if (client.timeout != null) {
            main.removeCallbacks(client.timeout);
            client.timeout = null;
        }
        Integer connect = pendingConnectId.remove(address);
        if (connect != null) {
            fail(connect, "NetworkError", reason == null ? "Connection closed." : reason);
        }
        if (client.gatt != null) {
            client.gatt.disconnect();
            client.gatt.close();
        }
        JSONObject event = new JSONObject();
        try {
            event.put("type", "disconnected");
            event.put("device", address);
            if (reason != null) {
                event.put("message", reason);
            }
        } catch (JSONException ignored) {
        }
        emit(event);
    }

    // ---- bridge plumbing ------------------------------------------------

    private void succeed(int id, JSONObject value) {
        JSONObject payload = new JSONObject();
        try {
            payload.put("ok", true);
            payload.put("value", value);
        } catch (JSONException ignored) {
        }
        call("__chameleonNative.resolve(" + id + ", " + payload + ")");
    }

    private void fail(int id, String name, String message) {
        JSONObject payload = new JSONObject();
        try {
            payload.put("ok", false);
            payload.put("name", name);
            payload.put("message", message);
        } catch (JSONException ignored) {
        }
        call("__chameleonNative.resolve(" + id + ", " + payload + ")");
    }

    private void emit(JSONObject event) {
        call("__chameleonNative.event(" + event + ")");
    }

    private void call(String script) {
        main.post(() -> webView.evaluateJavascript(script, null));
        Log.d(TAG, script);
    }

    private static String uuid(BluetoothGattCharacteristic characteristic) {
        return characteristic.getUuid().toString().toLowerCase(Locale.ROOT);
    }

    private static String uuid(BluetoothGattService service) {
        return service.getUuid().toString().toLowerCase(Locale.ROOT);
    }

    private static UUID uuidFrom(String text) {
        return UUID.fromString(text);
    }

    private static JSONObject device(String address, String name) {
        JSONObject value = new JSONObject();
        try {
            value.put("id", address);
            value.put("name", name);
        } catch (JSONException ignored) {
        }
        return value;
    }

    private boolean permitted() {
        return activity.checkSelfPermission(Manifest.permission.BLUETOOTH_SCAN) == PackageManager.PERMISSION_GRANTED
                && activity.checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) == PackageManager.PERMISSION_GRANTED;
    }
}
