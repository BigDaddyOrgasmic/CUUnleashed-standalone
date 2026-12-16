package dev.unleashed.webapp;

import android.Manifest;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.content.pm.PackageManager.NameNotFoundException;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.util.Log;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.webkit.ConsoleMessage;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.Toast;

public final class MainActivity extends Activity {
    private static final String START_URL = "https://" + AssetServer.HOST + AssetServer.PREFIX + "app/index.html";
    private static final int PICK_FILE = 1;
    private static final int PERMISSIONS = 2;

    private WebView webView;
    private BleBridge ble;
    private ValueCallback<Uri[]> fileCallback;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setDecorFitsSystemWindows(false);
        WebView.setWebContentsDebuggingEnabled(
                (getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0);

        webView = new WebView(this);
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);

        AssetServer assets = new AssetServer(getAssets());
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                String host = request.getUrl().getHost();
                return AssetServer.HOST.equals(host) ? assets.open(request.getUrl()) : null;
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri url = request.getUrl();
                if (AssetServer.HOST.equals(url.getHost())) {
                    return false;
                }
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, url));
                } catch (ActivityNotFoundException ignored) {
                }
                return true;
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(
                    WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                fileCallback = callback;
                Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
                intent.addCategory(Intent.CATEGORY_OPENABLE);
                intent.setType("*/*");
                String[] accept = params.getAcceptTypes();
                if (accept != null && accept.length > 0) {
                    intent.putExtra(Intent.EXTRA_MIME_TYPES, accept);
                }
                startActivityForResult(intent, PICK_FILE);
                return true;
            }

            @Override
            public boolean onConsoleMessage(ConsoleMessage message) {
                Log.d("ChameleonWeb", message.message() + " @" + message.lineNumber());
                return true;
            }
        });

        webView.setDownloadListener((url, userAgent, disposition, mime, length) -> {
            if (url.startsWith("blob:")) {
                Downloads.fromBlob(webView, url, disposition, mime);
            }
        });

        ble = new BleBridge(this, webView, networkAllowed());
        webView.addJavascriptInterface(ble, "ChameleonNative");

        // The page draws its own status row, so the system bars must inset the
        // content instead of drawing over it. Padding the content root (rather
        // than the WebView) survives layout changes and the IME.
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(0xff0a0c11);
        root.addView(webView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        root.setOnApplyWindowInsetsListener((View view, WindowInsets insets) -> {
            Insets bars = bars(insets);
            int bottom = Math.max(bars.bottom, insets.getInsets(WindowInsets.Type.ime()).bottom);
            view.setPadding(bars.left, bars.top, bars.right, bottom);
            return insets;
        });

        setContentView(root);
        // The page is dark: light system icons, never the light-theme defaults.
        WindowInsetsController controller = getWindow().getInsetsController();
        if (controller != null) {
            controller.setSystemBarsAppearance(0,
                    WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                            | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS);
        }
        root.requestApplyInsets();
        requestPermissions();
        webView.loadUrl(START_URL);
    }

    /**
     * System bars plus the cutout. Falls back to the root window when the
     * dispatch already arrives consumed (decor fitting or a zero first pass).
     */
    private Insets bars(WindowInsets insets) {
        int types = WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout();
        Insets value = insets.getInsets(types);
        if (value.top > 0 || value.bottom > 0) {
            return value;
        }
        WindowInsets root = getWindow().getDecorView().getRootWindowInsets();
        return root == null ? value : root.getInsets(types);
    }

    private boolean networkAllowed() {
        try {
            Bundle metaData = getPackageManager()
                    .getApplicationInfo(getPackageName(), PackageManager.GET_META_DATA)
                    .metaData;
            // aapt2 types android:value="1" as an int, which getBoolean does not
            // coerce, so compare the raw value instead.
            Object flag = metaData == null ? null : metaData.get("dev.unleashed.network");
            return "1".equals(String.valueOf(flag)) || "true".equals(String.valueOf(flag));
        } catch (NameNotFoundException error) {
            return false;
        }
    }

    void save(String name, String mime, byte[] bytes) {
        if (Downloads.save(this, name, mime, bytes)) {
            Toast.makeText(this, R.string.saved, Toast.LENGTH_SHORT).show();
        } else {
            Toast.makeText(this, "Could not save the file.", Toast.LENGTH_SHORT).show();
        }
    }

    private void requestPermissions() {
        if (Build.VERSION.SDK_INT < 31) {
            return;
        }
        String[] wanted = {Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT};
        if (checkSelfPermission(wanted[0]) == PackageManager.PERMISSION_GRANTED
                && checkSelfPermission(wanted[1]) == PackageManager.PERMISSION_GRANTED) {
            return;
        }
        requestPermissions(wanted, PERMISSIONS);
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(code, permissions, results);
        if (code != PERMISSIONS) {
            return;
        }
        for (int result : results) {
            if (result != PackageManager.PERMISSION_GRANTED) {
                Toast.makeText(this, R.string.bluetooth_denied, Toast.LENGTH_LONG).show();
                return;
            }
        }
    }

    @Override
    protected void onActivityResult(int code, int result, Intent data) {
        super.onActivityResult(code, result, data);
        if (code != PICK_FILE) {
            return;
        }
        ValueCallback<Uri[]> callback = fileCallback;
        fileCallback = null;
        if (callback == null) {
            return;
        }
        Uri uri = result == RESULT_OK && data != null ? data.getData() : null;
        callback.onReceiveValue(uri == null ? null : new Uri[] {uri});
    }

    @Override
    public void onBackPressed() {
        if (webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onDestroy() {
        ble.destroy();
        webView.destroy();
        super.onDestroy();
    }
}
