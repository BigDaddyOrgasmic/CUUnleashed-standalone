package dev.unleashed.webapp;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.net.Uri;
import android.os.Environment;
import android.provider.MediaStore;
import android.webkit.WebView;

import java.io.IOException;
import java.io.OutputStream;

/** Writes exported documents into the public Downloads/Chameleon folder. */
final class Downloads {
    private static final String FOLDER = Environment.DIRECTORY_DOWNLOADS + "/Chameleon";

    static boolean save(Context context, String name, String mime, byte[] bytes) {
        ContentValues values = new ContentValues();
        values.put(MediaStore.Downloads.DISPLAY_NAME, name);
        values.put(MediaStore.Downloads.MIME_TYPE, mime);
        values.put(MediaStore.Downloads.RELATIVE_PATH, FOLDER);
        values.put(MediaStore.Downloads.IS_PENDING, 1);
        ContentResolver resolver = context.getContentResolver();
        Uri uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values);
        if (uri == null) {
            return false;
        }
        try (OutputStream stream = resolver.openOutputStream(uri)) {
            if (stream == null) {
                return false;
            }
            stream.write(bytes);
        } catch (IOException error) {
            resolver.delete(uri, null, null);
            return false;
        }
        values.clear();
        values.put(MediaStore.Downloads.IS_PENDING, 0);
        resolver.update(uri, values, null, null);
        return true;
    }

    /** The page hands over a blob URL; fetch it in the page and post the bytes back. */
    static void fromBlob(MainActivity activity, WebView webView, String url, String mime) {
        String script =
                "(async () => { const r = await fetch(" + quote(url) + "); const b = new Uint8Array(await r.arrayBuffer());"
                        + " let s = ''; for (const x of b) s += String.fromCharCode(x);"
                        + " ChameleonNative.saveDownload(decodeURIComponent(" + quote(nameFrom(url)) + "),"
                        + " " + quote(mime == null ? "application/octet-stream" : mime) + ", btoa(s)); })();";
        webView.evaluateJavascript(script, null);
    }

    private static String nameFrom(String url) {
        return "export.bin";
    }

    private static String quote(String text) {
        return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'";
    }

    private Downloads() {
    }
}
