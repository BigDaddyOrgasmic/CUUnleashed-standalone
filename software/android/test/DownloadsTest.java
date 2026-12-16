package dev.unleashed.webapp;

/** Runs on the JVM: content-disposition name parsing for exports. */
public final class DownloadsTest {
    private static int failures;

    public static void main(String[] args) {
        same("attachment; filename=\"My Card.nfc\"", "My Card.nfc");
        same("attachment; filename*=UTF-8''dump%20one.nfc", "dump one.nfc");
        same("attachment; filename=\"../../evil.nfc\"", "evil.nfc");
        same("attachment; filename=\"..\\\\dir\\\\x.mct\"", "x.mct");
        same("attachment; filename=\"..\"", "export.bin");
        same("attachment; filename=\"a" + (char) 0 + "b.nfc\"", "ab.nfc");
        same("attachment", "export.bin");
        same(null, "export.bin");
        longName();

        if (failures > 0) {
            System.out.println(failures + " name(s) failed");
            System.exit(1);
        }
        System.out.println("download names: ok");
    }

    private static void longName() {
        String name = "x".repeat(200) + ".nfc";
        String got = Downloads.nameFrom("attachment; filename=\"" + name + "\"");
        if (got.length() != 120 || !got.endsWith(".nfc")) {
            failures++;
            System.out.println("long name: got " + got.length() + " chars, " + got);
        }
    }

    private static void same(String disposition, String expected) {
        String got = Downloads.nameFrom(disposition);
        if (!got.equals(expected)) {
            failures++;
            System.out.println(disposition + ": expected " + expected + ", got " + got);
        }
    }

    private DownloadsTest() {
    }
}
