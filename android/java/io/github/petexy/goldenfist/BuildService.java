package io.github.petexy.goldenfist;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.net.Uri;
import android.os.Binder;
import android.os.Build;
import android.os.IBinder;
import android.os.ParcelFileDescriptor;
import android.os.PowerManager;
import android.util.Log;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/**
 * The game program built on the device, in the app's ":build" process: ttt2-build (from the native library folder,
 * where an app may run programs) with the kit unpacked from the app's assets, reading the player's .wua through the
 * open file it inherits. A foreground service with a notification and a wake lock, so that Android lets it run on
 * while the screen is off or the launcher is closed. Its output goes to files/logs/build.log and its end to
 * build.status ("running", then "exit N"): the launcher follows both, also after it was closed and opened again.
 * A stopped build (Cancel, Android's limit, the process killed) goes on from where it was at the next Install or
 * Update of the same game with the same kit (ttt2-build --resume, its work folder kept until it is done; the folder
 * says which game and kit it is for). The process ends with the build. Its texts are the launcher's, in its language
 * (Texts: handed over with the start).
 */
public class BuildService extends Service {
    private static final String TAG = "GoldenFist";
    static final String STOP = "io.github.petexy.goldenfist.STOP_BUILD";
    private static final String CHANNEL = "build";
    private static final int NOTE = 1;

    static {
        System.loadLibrary("ttt2spawn");
    }
    /** posix_spawn of argv with envp, `keep` inherited as it is; fds[0] gets the read end of its stdout + stderr. */
    private static native int spawn(String[] argv, String[] envp, int keep, int[] fds);
    /** Its end: the exit code, or 128 + the signal that ended it. */
    private static native int waitFor(int pid);
    private static native void signal(int pid, int signal);

    private volatile int child = -1;
    private volatile boolean stopping;
    private Thread worker;
    private PowerManager.WakeLock wake;
    private Notification.Builder note;
    private Texts texts = new Texts(null);

    @Override
    public IBinder onBind(Intent intent) {
        return new Binder(); // (nothing to call: LauncherActivity.bindBuild)
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && STOP.equals(intent.getAction())) {
            stop("stopped by the player");
            if (worker == null) stopSelf();
            return START_NOT_STICKY;
        }
        if (worker != null) return START_NOT_STICKY; // (one build at a time: the launcher follows the one that runs)
        final String game = intent == null ? null : intent.getStringExtra("game");
        final boolean resume = intent != null && intent.getBooleanExtra("resume", false);
        texts = Texts.of(intent);
        foreground();
        wake = ((PowerManager) getSystemService(POWER_SERVICE)).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "goldenfist:build");
        wake.acquire(4 * 3600 * 1000L);
        worker = new Thread(() -> build(game, resume), "build");
        worker.start();
        return START_NOT_STICKY;
    }

    /** Android's limit for this kind of service (Android 15: 6 hours a day): the build stops; Install goes on later. */
    @Override
    public void onTimeout(int startId, int fgsType) {
        stop("Android's time limit for the build's service");
    }

    private void stop(String why) {
        stopping = true;
        final int pid = child;
        Log.i(TAG, "build: stopping (" + why + ")");
        if (pid > 0) signal(pid, 15); // (ttt2-build stops what it started, keeps its work, ends with 130)
    }

    private void foreground() {
        final NotificationManager nm = getSystemService(NotificationManager.class);
        // (its name in Android's settings of the app's notifications: in the language of the build that made it last)
        nm.createNotificationChannel(new NotificationChannel(CHANNEL,
                texts.get("android.note_build_channel", "Building the game"), NotificationManager.IMPORTANCE_LOW));
        final PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, LauncherActivity.class),
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        note = new Notification.Builder(this, CHANNEL)
                .setSmallIcon(android.R.drawable.stat_sys_download)
                .setContentTitle(texts.get("android.note_building", "Building Tekken Tag Tournament 2"))
                .setContentText(texts.get("android.note_starting", "Starting"))
                .setContentIntent(open)
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setProgress(0, 0, true);
        if (Build.VERSION.SDK_INT >= 34) {
            startForeground(NOTE, note.build(), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        } else {
            startForeground(NOTE, note.build());
        }
    }

    private void progress(String text, int done, int total) {
        if (text != null) note.setContentText(text);
        note.setProgress(total, done, total <= 0);
        getSystemService(NotificationManager.class).notify(NOTE, note.build());
    }

    private void status(String text) {
        try (OutputStream out = new FileOutputStream(Storage.buildStatus(this))) {
            out.write((text + "\n").getBytes(StandardCharsets.UTF_8));
        } catch (IOException e) {
            Log.e(TAG, "build: status: " + e);
        }
    }

    private void build(String game, boolean resume) {
        int code = 1;
        try (OutputStream log = new FileOutputStream(Storage.buildLog(this), true)) {
            status("running");
            final java.util.function.Consumer<String> say = line -> {
                try {
                    log.write((line + "\n").getBytes(StandardCharsets.UTF_8));
                    log.flush();
                } catch (IOException e) {
                    Log.e(TAG, "build: log: " + e);
                }
            };
            code = run(game, resume, say);
        } catch (Exception e) {
            Log.e(TAG, "build: " + e);
        }
        Log.i(TAG, "build: ended (" + code + ")");
        status("exit " + code);
        if (wake != null && wake.isHeld()) wake.release();
        stopForeground(STOP_FOREGROUND_REMOVE);
        stopSelf();
        // (The process ends with the build: the launcher sees it gone; the next build starts afresh.)
        System.exit(0);
    }

    private int run(String game, boolean resume, java.util.function.Consumer<String> say) throws Exception {
        if (game == null || game.isEmpty()) {
            say.accept("@error " + texts.get("app.android_choose_game", "Choose the game's .wua first."));
            return 1;
        }
        progress(texts.get("android.note_kit", "Unpacking the build kit"), 0, 0);
        final String version = Storage.kitVersion(this);
        if (version.isEmpty()) {
            say.accept("@error " + texts.get("android.build_no_kit", "This app has no kit to build the game with."));
            return 1;
        }
        unpackKit(version, say);
        ParcelFileDescriptor file;
        try {
            file = getContentResolver().openFileDescriptor(Uri.parse(game), "r");
        } catch (Exception e) {
            // (the document moved or deleted, or its grant gone: the provider throws)
            Log.w(TAG, "build: open " + game + ": " + e);
            file = null;
        }
        if (file == null) {
            say.accept("@error " + texts.get("check.android_game_gone",
                                             "The chosen .wua cannot be opened any more: choose it again."));
            return 1;
        }
        final int fd = file.detachFd();
        final File work = Storage.buildWork(this);
        // What a stopped build made is used again only by the same game, compiled the same way (ttt2-build --resume
        // trusts its work folder): else it starts afresh. (CATONIX) A new app whose kit differs only in what is linked
        // goes on with it.
        final File stamp = new File(work, ".for");
        final String compile = Storage.kitCompile(this);
        final String key = game + "\n" + (compile.isEmpty() ? version : "compiled as " + compile) + "\n";
        final String was = Storage.read(stamp, 4096);
        if (!key.equals(was) && !sameCompile(was, game, compile)) {
            deleteTree(work);
            work.mkdirs();
            try (OutputStream out = new FileOutputStream(stamp)) {
                out.write(key.getBytes(StandardCharsets.UTF_8));
            }
        } else {
            if (!key.equals(was)) {
                // (A kit of SAME_COMPILE's: its work is taken on under this kit's name.)
                try (OutputStream out = new FileOutputStream(stamp)) {
                    out.write(key.getBytes(StandardCharsets.UTF_8));
                }
                say.accept("ttt2-build: going on from the stopped build's work (same game; kit "
                        + was.substring(was.indexOf('\n') + 1).trim() + " compiles it as kit " + version + " does)");
            } else {
                say.accept("ttt2-build: going on from the stopped build's work (same game, kit " + version + ")");
            }
        }
        final String tools = getApplicationInfo().nativeLibraryDir;
        final File home = Storage.home(this);
        final String[] argv = {tools + "/libttt2-build.so", "build", "/proc/self/fd/" + fd,
                               Storage.library(this).getAbsolutePath(), "--work", work.getAbsolutePath(), "--resume",
                               "--objects-cache", Storage.buildObjects(this).getAbsolutePath()};
        final String[] envp = {"HOME=" + home, "XDG_CONFIG_HOME=" + new File(home, "config"),
                               "XDG_DATA_HOME=" + new File(home, "data"), "XDG_CACHE_HOME=" + getCacheDir(),
                               "TMPDIR=" + getCacheDir(), "TTT2_KIT=" + Storage.kit(this), "TTT2_TOOLS=" + tools,
                               "PATH=/system/bin", "LANG=C.UTF-8"};
        waitForCores(say);
        say.accept("ttt2-build: " + String.join(" ", argv));
        final int[] fds = new int[1];
        final int pid = spawn(argv, envp, fd, fds);
        if (pid <= 0) {
            say.accept("@error " + texts.get("android.build_not_started", "The build's program did not start ({code}).",
                                             "code", Integer.toString(-pid)));
            return 1;
        }
        child = pid;
        if (stopping) signal(pid, 15);
        try (InputStream out = new ParcelFileDescriptor.AutoCloseInputStream(ParcelFileDescriptor.adoptFd(fds[0]));
             BufferedReader lines = new BufferedReader(new InputStreamReader(out, StandardCharsets.UTF_8))) {
            String step = null;
            for (String line; (line = lines.readLine()) != null;) {
                say.accept(line);
                if (line.startsWith("@step ")) {
                    // ("@step ID WORDS": the step as the launcher names it, else ttt2-build's words)
                    final int space = line.indexOf(' ', 6);
                    final String id = space > 0 ? line.substring(6, space) : line.substring(6);
                    step = texts.get("step." + id, space > 0 ? line.substring(space + 1) : id);
                    progress(step, 0, 0);
                } else if (line.startsWith("@progress ")) {
                    final String[] p = line.split(" ");
                    if (p.length >= 3) progress(step, (int) Math.min(Integer.MAX_VALUE, Long.parseLong(p[1])),
                                                (int) Math.min(Integer.MAX_VALUE, Long.parseLong(p[2])));
                }
            }
        }
        final int code = waitFor(pid);
        child = -1;
        try {
            ParcelFileDescriptor.adoptFd(fd).close();
        } catch (IOException e) {
            // (closed with the process anyway)
        }
        // (Android refuses to load code from a file the app can still write: ttt2-build writes the program whole.)
        if (code == 0) {
            Storage.library(this).setReadOnly();
            deleteTree(work); // (ttt2-build removed its run-resume: nothing is left to go on from)
        }
        return code;
    }

    /**
     * (CATONIX) The programs started here stay in the group of cores this process is in then, to their end. Bound by
     * the launcher in front (LauncherActivity.bindBuild) it comes into that one's, all of them: waited for, 3 s at
     * most (the player may have left the launcher already). Both are noted, for a log that says why a build was slow.
     */
    private static void waitForCores(java.util.function.Consumer<String> say) {
        final String before = cores();
        String now = before;
        for (int i = 0; i < 30 && !now.contains("top-app"); ++i) {
            try {
                Thread.sleep(100);
            } catch (InterruptedException e) {
                break;
            }
            now = cores();
        }
        say.accept("the build's cores: " + now + (now.equals(before) ? "" : " (at first " + before + ")"));
    }

    /** The cores this process may use and its group of them, as "0-7 /top-app". */
    private static String cores() {
        String allowed = "?", group = "";
        try (BufferedReader in = new BufferedReader(new InputStreamReader(new FileInputStream("/proc/self/status"),
                                                                          StandardCharsets.UTF_8))) {
            for (String line; (line = in.readLine()) != null;) {
                if (line.startsWith("Cpus_allowed_list:")) allowed = line.substring(18).trim();
            }
        } catch (IOException e) {
            // (not said, then)
        }
        try (BufferedReader in = new BufferedReader(new InputStreamReader(new FileInputStream("/proc/self/cpuset"),
                                                                          StandardCharsets.UTF_8))) {
            group = in.readLine();
        } catch (IOException e) {
            // (not said, then)
        }
        return allowed + " " + group;
    }

    // (CATONIX) Builds 9 to 23 named a stopped build's work by their kit's version. These compile the game as
    // COMPILE_THEN says (headers, compiler and cafe-recomp the same; only the linked runtime archive differs).
    private static final String COMPILE_THEN = "98faf9d7d4c14f5a";
    private static final String[] SAME_COMPILE = {"0.10.2-866d62002b0b", "0.10.2-5debb2164e78", "0.10.2-eaeca050db04",
                                                  "0.10.2-a500b0a77227", "0.10.2-cdeb4ca90c65"}; // (last: build 20)

    private static boolean sameCompile(String was, String game, String compile) {
        if (was == null || !COMPILE_THEN.equals(compile)) return false;
        for (String kit : SAME_COMPILE) {
            if (was.equals(game + "\n" + kit + "\n")) return true;
        }
        return false;
    }

    /** kit/ABI.zip of the app's assets into files/kit, when the version there is not this one. */
    private void unpackKit(String version, java.util.function.Consumer<String> say) throws IOException {
        final File kit = Storage.kit(this), stamp = new File(kit, ".unpacked");
        if (version.equals(Storage.read(stamp, 256) == null ? null : Storage.read(stamp, 256).trim())) return;
        final long t0 = System.nanoTime();
        final File part = new File(getFilesDir(), "kit.part");
        deleteTree(part);
        deleteTree(kit);
        int files = 0;
        try (ZipInputStream zip = new ZipInputStream(getAssets().open("kit/" + Build.SUPPORTED_ABIS[0] + ".zip"))) {
            final byte[] buffer = new byte[1 << 16];
            for (ZipEntry e; (e = zip.getNextEntry()) != null;) {
                final File to = new File(part, e.getName());
                if (!to.getCanonicalPath().startsWith(part.getCanonicalPath() + File.separator)) {
                    throw new IOException("a kit entry outside the kit: " + e.getName());
                }
                if (e.isDirectory()) {
                    to.mkdirs();
                    continue;
                }
                to.getParentFile().mkdirs();
                try (OutputStream out = new FileOutputStream(to)) {
                    for (int n; (n = zip.read(buffer)) > 0;) out.write(buffer, 0, n);
                }
                ++files;
            }
        }
        try (OutputStream out = new FileOutputStream(new File(part, ".unpacked"))) {
            out.write((version + "\n").getBytes(StandardCharsets.UTF_8));
        }
        if (!part.renameTo(kit)) throw new IOException("the kit cannot be put in place");
        say.accept(String.format("kit %s unpacked: %d files in %.1f s", version, files, (System.nanoTime() - t0) / 1e9));
    }

    private static void deleteTree(File f) {
        if (f.isDirectory() && !java.nio.file.Files.isSymbolicLink(f.toPath())) {
            final File[] inside = f.listFiles();
            if (inside != null) for (File g : inside) deleteTree(g);
        }
        f.delete();
    }
}
