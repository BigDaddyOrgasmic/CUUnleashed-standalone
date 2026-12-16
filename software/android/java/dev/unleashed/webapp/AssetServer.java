package dev.unleashed.webapp;

import android.content.res.AssetManager;
import android.net.Uri;
import android.webkit.WebResourceResponse;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Serves the packaged web app from assets/www under the reserved
 * https://appassets.androidplatform.net origin. The https origin keeps the page
 * a secure context (Web Bluetooth requires one) and keeps module, worker and
 * WASM loading same-origin.
 *
 * The WebView gives the handler none of the resolution a real server does, so
 * this does it: a trailing slash means that directory's index.html, the origin
 * root is the app directory, an extensionless name falls back to .html, and a
 * root-absolute path is also tried against the package root because the page's
 * resource base is "../". A miss answers 404 with a body; a 404 with a null
 * stream is exactly the ERR_INVALID_RESPONSE this shell used to show.
 */
final class AssetServer {
    static final String HOST = "appassets.androidplatform.net";
    static final String PREFIX = "/www/";
    /** Asset-side app directory, without the leading slash. */
    private static final String APP = "www/app/";
    private static final byte[] NOT_FOUND = "Not found\n".getBytes(StandardCharsets.UTF_8);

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
        if (path == null) {
            return null;
        }
        if (path.isEmpty()) {
            path = "/";
        }
        if (!safe(path)) {
            return null;
        }
        for (String name : candidates(path)) {
            try {
                return response(name, assets.open(name));
            } catch (IOException missing) {
                // Try the next mapping.
            }
        }
        return notFound();
    }

    /**
     * True when no path segment is exactly "..". A substring test would also
     * refuse a file like a..b.mjs; a real parent segment need not be resolved
     * because AssetManager does not normalize.
     */
    static boolean safe(String path) {
        for (String segment : path.split("/")) {
            if (segment.equals("..")) {
                return false;
            }
        }
        return true;
    }

    /**
     * Asset names to probe, in order, for a URL path. Prefixed paths are taken
     * as-is; a root-absolute path is aliased onto the app directory and then
     * onto the package root.
     */
    static List<String> candidates(String path) {
        List<String> names = new ArrayList<>(3);
        if (path.startsWith(PREFIX)) {
            add(names, path.substring(1));
        } else {
            add(names, "www/app" + path);
            add(names, path.substring(1));
        }
        return names;
    }

    private static void add(List<String> names, String name) {
        String indexed = name.isEmpty() || name.endsWith("/") ? name + "index.html" : name;
        names.add(indexed);
        if (extension(indexed).isEmpty()) {
            names.add(indexed + ".html");
        }
    }

    private static WebResourceResponse response(String name, InputStream stream) {
        String extension = extension(name);
        return new WebResourceResponse(mime(extension), charset(extension), 200, "OK",
                headers(name, extension), stream);
    }

    private static WebResourceResponse notFound() {
        Map<String, String> headers = new HashMap<>();
        headers.put("X-Content-Type-Options", "nosniff");
        headers.put("Cache-Control", "no-store");
        return new WebResourceResponse("text/plain", "utf-8", 404, "Not Found", headers,
                new ByteArrayInputStream(NOT_FOUND));
    }

    private static Map<String, String> headers(String name, String extension) {
        Map<String, String> headers = new HashMap<>();
        headers.put("X-Content-Type-Options", "nosniff");
        if (extension.equals("html")) {
            headers.put("Content-Security-Policy", CSP);
            headers.put("Cache-Control", "no-store");
        } else if (name.startsWith(APP)) {
            // The shell keeps stable file names, so a package update must not be
            // masked by a year-long entry in the WebView cache.
            headers.put("Cache-Control", "no-cache");
        } else {
            // Resource directories are content-hashed.
            headers.put("Cache-Control", "public, max-age=31536000, immutable");
        }
        return headers;
    }

    private static String extension(String name) {
        int slash = name.lastIndexOf('/');
        int dot = name.lastIndexOf('.');
        return dot < 0 || dot < slash || dot == name.length() - 1
                ? "" : name.substring(dot + 1).toLowerCase(Locale.ROOT);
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
