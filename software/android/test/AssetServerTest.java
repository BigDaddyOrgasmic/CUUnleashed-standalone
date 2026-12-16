package dev.unleashed.webapp;

import java.util.List;

/**
 * Runs on the JVM: exits non-zero on a bad mapping. Builds with android.jar on
 * the classpath but never constructs a WebResourceResponse, whose stubs throw.
 */
public final class AssetServerTest {
    private static int failures;

    public static void main(String[] args) {
        // A directory URL is its index.html: the reported ERR_INVALID_RESPONSE.
        first("/www/app/", "www/app/index.html");
        // The origin root is the app directory, followed by the package root.
        whole("/", "www/app/index.html", "index.html");
        // Root-absolute files resolve against the app directory.
        first("/style.css", "www/app/style.css");
        // ../ from a page at the root reaches the hashed package resources.
        whole("/core/abc/nfc.wasm", "www/app/core/abc/nfc.wasm", "core/abc/nfc.wasm");
        // Extensionless names fall back to .html, like the firmware's http.c.
        whole("/www/app/update", "www/app/update", "www/app/update.html");
        whole("/update", "www/app/update", "www/app/update.html", "update", "update.html");
        // Prefixed files and the package index are untouched.
        first("/www/app/app.mjs", "www/app/app.mjs");
        first("/www/", "www/index.html");

        // Only a ".." segment is traversal; a dotted asset name is not.
        safety("/www/app/a..b.mjs", true);
        safety("/www/app/...", true);
        safety("/www/app/../x", false);
        safety("/www/app/sub/../index.html", false);

        if (failures > 0) {
            System.out.println(failures + " mapping(s) failed");
            System.exit(1);
        }
        System.out.println("asset server mappings: ok");
    }

    private static void first(String path, String expected) {
        List<String> names = AssetServer.candidates(path);
        if (names.isEmpty() || !names.get(0).equals(expected)) {
            fail(path, expected, names);
        }
    }

    private static void whole(String path, String... expected) {
        List<String> names = AssetServer.candidates(path);
        if (!names.equals(List.of(expected))) {
            fail(path, String.join(", ", expected), names);
        }
    }

    private static void safety(String path, boolean expected) {
        if (AssetServer.safe(path) != expected) {
            failures++;
            System.out.println(path + ": expected safe=" + expected);
        }
    }

    private static void fail(String path, String expected, List<String> actual) {
        failures++;
        System.out.println(path + ": expected " + expected + ", got " + actual);
    }

    private AssetServerTest() {
    }
}
