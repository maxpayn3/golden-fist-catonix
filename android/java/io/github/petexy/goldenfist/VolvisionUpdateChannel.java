package io.github.petexy.goldenfist;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;

/**
 * (CATONIX) Updates from volvisionmods.com, as in the Tekken 6, Tekken Tag 2 (Xbox 360) and WWE 2K16 ports (the
 * site's update API); this file is the Tekken 6 port's, with this app's names.
 *  - checkForUpdates: at launcher start, in the background; a popup only when the site has a newer version.
 *  - checkNow: CHECK FOR UPDATES - always answers (update, up to date, or could not check).
 * The game page's id is not built in: the app asks CATONIX Online (GET /wiiu/volvision, the Worker variable
 * WIIU_VOLVISION_ID) and keeps the last id it got, so the page can be made or changed after this build is out.
 * To publish an update: raise RELEASE below, upload the APK to the game page, set its latest version to the same
 * number (e.g. 1.1, no "v") and What's new.
 */
public final class VolvisionUpdateChannel {
    private VolvisionUpdateChannel() {}

    /** This release's number, as the game page's "latest version" gives it (the APK's own version is the kit's). */
    static final String RELEASE = "1.1";
    static final String SITE = "https://volvisionmods.com";
    private static final String API = "https://volvision-api.syprusseal2.workers.dev/api/update-check?appId=";
    private static final String PREFS = "volvision";

    /** What the site said. reached = false without internet, without a page id, or when the site does not answer. */
    static final class Result {
        boolean reached, newer, noPage;
        String latest = "", notes = "", url = SITE;
    }

    /** The game page's id: from CATONIX Online, else the last one it gave; "" when none was ever set. Blocking. */
    static String appId(Context c) {
        SharedPreferences p = c.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String known = p.getString("app_id", "");
        String body = get("https://" + CloudNet.SERVER + "/wiiu/volvision", 5000);
        if (body != null) {
            try {
                String id = new JSONObject(body).optString("appId", "").trim();
                if (id.matches("[A-Za-z0-9_-]{4,64}")) {
                    if (!id.equals(known)) p.edit().putString("app_id", id).apply();
                    return id;
                }
                if (id.isEmpty()) return known;  // not set on the server: keep using the last one
            } catch (Exception ignored) { }
        }
        return known;
    }

    static String pageUrl(String id) {
        return id == null || id.isEmpty() ? SITE : SITE + "/game/" + id;
    }

    /** Asks the site. Blocking: call it on a worker thread. */
    static Result fetch(Context c, String currentVersion) {
        Result r = new Result();
        String id = appId(c);
        if (id.isEmpty()) { r.noPage = true; return r; }
        r.url = pageUrl(id);
        String body = get(API + id, 7000);
        if (body == null) return r;
        try {
            JSONObject json = new JSONObject(body);
            r.reached = true;
            r.latest = json.optString("latestVersion", "");
            r.notes = json.optString("whatsNew", "New features, improved performance, and bug fixes.");
            String store = json.optString("storeUrl", "");
            if (store != null && !store.isEmpty()) r.url = store;
            r.newer = !r.latest.isEmpty() && isNewerVersion(r.latest, currentVersion);
        } catch (Exception e) {
            r.reached = false;
        }
        return r;
    }

    private static String get(String url, int timeoutMs) {
        HttpURLConnection conn = null;
        try {
            conn = (HttpURLConnection) new URL(url).openConnection();
            conn.setConnectTimeout(timeoutMs);
            conn.setReadTimeout(timeoutMs);
            conn.setRequestProperty("Accept", "application/json");
            conn.setRequestProperty("User-Agent", "CATONIX-TTT2-WIIU");
            conn.setUseCaches(false);
            if (conn.getResponseCode() != 200) return null;
            StringBuilder sb = new StringBuilder();
            try (BufferedReader reader = new BufferedReader(new InputStreamReader(conn.getInputStream()))) {
                String line;
                while ((line = reader.readLine()) != null) sb.append(line);
            }
            return sb.toString();
        } catch (Exception e) {
            return null;
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    /** Launcher start: a popup only when there is a newer version (silent when offline or no page yet). */
    public static void checkForUpdates(final Activity activity) {
        check(activity, false);
    }

    /** CHECK FOR UPDATES: always answers. */
    public static void checkNow(final Activity activity) {
        Toast.makeText(activity, "Checking volvisionmods.com…", Toast.LENGTH_SHORT).show();
        check(activity, true);
    }

    private static void check(final Activity activity, final boolean manual) {
        final Context app = activity.getApplicationContext();
        final String current = RELEASE;
        new Thread(() -> {
            final Result r = fetch(app, current);
            new Handler(Looper.getMainLooper()).post(() -> {
                if (activity.isFinishing() || activity.isDestroyed()) return;
                if (r.reached && r.newer) {
                    showDialog(activity, r.latest, r.notes, r.url);
                } else if (manual) {
                    String title = r.reached ? "You're up to date" : "Could not check";
                    String msg = r.reached
                            ? "You have the latest version (v" + current + ")."
                            : r.noPage
                                ? "Updates for Tekken Tag 2 are posted on volvisionmods.com."
                                : "volvisionmods.com could not be reached. Check your internet connection and try again.";
                    new AlertDialog.Builder(activity)
                            .setTitle(title)
                            .setMessage(msg)
                            .setPositiveButton("OK", null)
                            .setNeutralButton("Open website", (d, w) -> open(activity, r.url))
                            .show();
                }
            });
        }, "update-check").start();
    }

    private static void showDialog(final Activity activity, String newVersion, String whatsNew, final String url) {
        new AlertDialog.Builder(activity)
                .setTitle("Update Available (v" + newVersion + ")")
                .setMessage(whatsNew + "\n\nTap Update Now to open the game page.")
                .setPositiveButton("Update Now", (dialog, which) -> open(activity, url))
                .setNegativeButton("Later", null)
                .setCancelable(true)
                .show();
    }

    static void open(Context c, String url) {
        try {
            Intent i = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
            if (!(c instanceof Activity)) i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            c.startActivity(i);
        } catch (RuntimeException e) {
            Toast.makeText(c, "No browser found: " + url, Toast.LENGTH_LONG).show();
        }
    }

    static String versionName(Context c) {
        try {
            String v = c.getPackageManager().getPackageInfo(c.getPackageName(), 0).versionName;
            return v == null ? "0" : v;
        } catch (Exception e) {
            return "0";
        }
    }

    /** "1.0.1" against "1.0.0-native": numbers only, part by part. */
    static boolean isNewerVersion(String remote, String local) {
        String[] r = remote.trim().replaceFirst("^[vV]", "").split("[.-]");
        String[] l = local.trim().replaceFirst("^[vV]", "").split("[.-]");
        int max = Math.max(r.length, l.length);
        for (int i = 0; i < max; i++) {
            int rv = i < r.length ? parseIntSafe(r[i]) : 0;
            int lv = i < l.length ? parseIntSafe(l[i]) : 0;
            if (rv > lv) return true;
            if (rv < lv) return false;
        }
        return false;
    }

    private static int parseIntSafe(String s) {
        try { return Integer.parseInt(s.replaceAll("\\D+", "")); } catch (Exception e) { return 0; }
    }
}
