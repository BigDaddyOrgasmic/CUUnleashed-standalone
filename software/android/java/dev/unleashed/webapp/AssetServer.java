package dev.unleashed.webapp;

import android.content.res.AssetManager;
import android.net.Uri;
import android.webkit.WebResourceResponse;

import java.io.IOException;
import java.io.InputStream;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;

/**
 * Serves the packaged web app from assets/www under the reserved
 * https://appassets.androidplatform.net origin. The https origin keeps the page
 * a secure context (Web Bluetooth requires one) and keeps module, worker and
 * WASM loading same-origin.
 */
final class AssetServer {
    static final String HOST = "appassets.androidplatform.net";
    static final String PREFIX = "/www/";

    private static final String CSP =
            "default-src 'self'; connect-src 'self' https://cu.737478.xyz; worker-src 'self' blob:; "
                    + "script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; "
                    + "img-src 'self' data: blob:; base-uri 'self'; frame-ancestors 'none'";

    private final AssetManager assets;

    AssetServer(AssetManager assets) {
        this.assets = assets;
    }

    WebResourceResponse open(Uri uri) {
        String path = uri.getPath();
        if (path == null || !path.startsWith(PREFIX) || path.contains("..")) {
            return null;
        }
        String name = path.substring(1);
        String extension = extension(name);
        String mime = mime(extension);
        InputStream stream;
        try {
            stream = assets.open(name);
        } catch (IOException missing) {
            return new WebResourceResponse("text/plain", "utf-8", 404, "Not Found", headers(extension), null);
        }
        return new WebResourceResponse(mime, charset(extension), 200, "OK", headers(extension), stream);
    }

    private static Map<String, String> headers(String extension) {
        Map<String, String> headers = new HashMap<>();
        headers.put("X-Content-Type-Options", "nosniff");
        if (extension.equals("html")) {
            headers.put("Content-Security-Policy", CSP);
            headers.put("Cache-Control", "no-store");
        } else {
            headers.put("Cache-Control", "public, max-age=31536000, immutable");
        }
        return headers;
    }

    private static String extension(String name) {
        int dot = name.lastIndexOf('.');
        return dot < 0 || dot == name.length() - 1 ? "" : name.substring(dot + 1).toLowerCase(Locale.ROOT);
    }

    private static String charset(String extension) {
        return switch (extension) {
            case "html", "css", "js", "mjs", "json", "txt", "svg" -> "utf-8";
            default -> null;
        };
    }

    private static String mime(String extension) {
        return switch (extension) {
            case "html" -> "text/html";
            case "css" -> "text/css";
            case "js", "mjs" -> "text/javascript";
            case "json", "webmanifest" -> "application/json";
            case "wasm" -> "application/wasm";
            case "svg" -> "image/svg+xml";
            case "png" -> "image/png";
            case "ico" -> "image/x-icon";
            case "woff2" -> "font/woff2";
            case "txt" -> "text/plain";
            case "zip" -> "application/zip";
            default -> "application/octet-stream";
        };
    }
}
