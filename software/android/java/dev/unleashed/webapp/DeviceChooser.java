package dev.unleashed.webapp;

import android.app.Activity;
import android.app.AlertDialog;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothManager;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.le.BluetoothLeScanner;
import android.bluetooth.le.ScanCallback;
import android.bluetooth.le.ScanResult;
import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.widget.ArrayAdapter;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Native stand-in for the Web Bluetooth device chooser: scans for the requested
 * name prefixes and shows the matches in an alert dialog.
 */
final class DeviceChooser {
    interface Listener {
        void picked(String address, String name);

        void failed(String name, String message);
    }

    private static final long TIMEOUT_MS = 15000;

    private final Activity activity;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Map<String, String> found = new LinkedHashMap<>();
    private BluetoothLeScanner scanner;
    private AlertDialog dialog;
    private ArrayAdapter<String> list;
    private Runnable timeout;
    private volatile List<String> prefixes = List.of();
    private Listener listener;

    DeviceChooser(Activity activity) {
        this.activity = activity;
    }

    void open(String filters, Listener listener) {
        if (scanner != null) {
            listener.failed("InvalidStateError", "A device chooser is already open.");
            return;
        }
        BluetoothManager manager = (BluetoothManager) activity.getSystemService(Context.BLUETOOTH_SERVICE);
        BluetoothAdapter bluetooth = manager == null ? null : manager.getAdapter();
        scanner = bluetooth == null ? null : bluetooth.getBluetoothLeScanner();
        if (scanner == null) {
            listener.failed("NotSupportedError", "Bluetooth is off.");
            return;
        }
        prefixes = prefixes(filters);
        this.listener = listener;
        found.clear();

        list = new ArrayAdapter<>(activity, android.R.layout.simple_list_item_1, new ArrayList<>());
        dialog = new AlertDialog.Builder(activity)
                .setTitle(R.string.choose_device)
                .setAdapter(list, (view, which) -> {
                    List<String> addresses = new ArrayList<>(found.keySet());
                    String address = addresses.get(which);
                    String name = found.get(address);
                    close();
                    listener.picked(address, name);
                })
                .setNegativeButton(android.R.string.cancel, (view, which) -> cancel())
                .setOnCancelListener(view -> cancel())
                .create();
        dialog.show();

        timeout = () -> {
            if (found.isEmpty()) {
                cancel("No Chameleon Ultra found.");
            } else if (activity != null) {
                Toast.makeText(activity, "Still scanning…", Toast.LENGTH_SHORT).show();
                main.postDelayed(timeout, TIMEOUT_MS);
            }
        };
        main.postDelayed(timeout, TIMEOUT_MS);
        try {
            scanner.startScan(callback);
        } catch (SecurityException error) {
            close();
            listener.failed("SecurityError", activity.getString(R.string.bluetooth_denied));
        }
    }

    void close() {
        if (timeout != null) {
            main.removeCallbacks(timeout);
            timeout = null;
        }
        if (scanner != null) {
            try {
                scanner.stopScan(callback);
            } catch (SecurityException ignored) {
            }
            scanner = null;
        }
        if (dialog != null) {
            dialog.dismiss();
            dialog = null;
        }
        listener = null;
    }

    private void cancel() {
        cancel("Cancelled.");
    }

    private void cancel(String message) {
        Listener target = listener;
        close();
        if (target != null) {
            target.failed("NotFoundError", message);
        }
    }

    private final ScanCallback callback = new ScanCallback() {
        @Override
        public void onScanResult(int type, ScanResult result) {
            BluetoothDevice device = result.getDevice();
            String name = result.getScanRecord() == null ? null : result.getScanRecord().getDeviceName();
            if (name == null) {
                name = device.getName();
            }
            if (name == null || device.getAddress() == null) {
                return;
            }
            final String label = name;
            final String address = device.getAddress();
            main.post(() -> {
                if (listener == null || found.containsKey(address) || !matches(label)) {
                    return;
                }
                found.put(address, label);
                if (list != null) {
                    list.add(label + "\n" + address);
                }
            });
        }

        @Override
        public void onScanFailed(int error) {
            main.post(() -> {
                Listener target = listener;
                close();
                if (target != null) {
                    target.failed("NetworkError", "Bluetooth scan failed: " + error);
                }
            });
        }
    };

    private boolean matches(String name) {
        if (prefixes.isEmpty()) {
            return true;
        }
        for (String prefix : prefixes) {
            if (name.startsWith(prefix)) {
                return true;
            }
        }
        return false;
    }

    private static List<String> prefixes(String filters) {
        List<String> prefixes = new ArrayList<>();
        try {
            JSONArray array = new JSONArray(filters);
            for (int index = 0; index < array.length(); index++) {
                JSONObject filter = array.optJSONObject(index);
                String prefix = filter == null ? null : filter.optString("namePrefix", "");
                if (prefix != null && !prefix.isEmpty()) {
                    prefixes.add(prefix);
                }
            }
        } catch (Exception ignored) {
        }
        return prefixes;
    }
}
