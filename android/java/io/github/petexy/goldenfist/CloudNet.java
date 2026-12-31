package io.github.petexy.goldenfist;

import android.util.Log;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;

import javax.net.ssl.SSLParameters;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.SSLSocketFactory;

/**
 * (CATONIX) CATONIX Online for the game's online modes: one WebSocket (wss://SERVER/wiiu/net?vip=..&name=..&run=..)
 * to the CATONIX Online server, which keeps the rooms phones host and relays the game's datagrams between phones.
 * The game's side is native (runtime/src/os/cloud.cpp and nex_server.cpp): lines (searches, rooms, joins) and the
 * datagrams queued there are sent here; what the server sends goes back to it. Connected only while the player is in
 * the game's Online (nativeWanted), and then connected again by itself when the connection is lost. (The way the CATONIX Tekken 6 port's relay connects, with this game's lines.)
 */
final class CloudNet {
    static final String TAG = "CatonixOnline";
    /** The one place that names the server: also for VolvisionUpdateChannel and the live check (catonix-server.yml). */
    static final String SERVER = "online.catonix.in";

    static native String nativeInit();
    static native String nativeName();
    static native void nativeLog(String text);
    static native void nativeConnected(boolean on);
    static native void nativeIncoming(byte[] data);
    static native void nativeText(String line);
    static native String nativeOutgoingText();
    static native byte[] nativeOutgoing(int timeoutMs);
    static native String nativeNotice();
    static native boolean nativeWanted();

    private static volatile boolean running;
    /** The player is in the game's Online, or was a moment ago (nativeWanted, asked by the notices' thread). */
    private static volatile boolean wanted;
    /** A random id for this launch of the app. */
    private static final String RUN = Long.toHexString(new SecureRandom().nextLong());
    private static final SecureRandom RANDOM = new SecureRandom();
    /** Relay health: the last time anything came from the server, and whether it answers "ping" with "pong". */
    private static volatile long lastRx;
    private static volatile boolean pongs;
    /** The way to the server and back, for the log: when the last ping went out, and since the last line of it. */
    private static volatile long pingAt;
    private static long tripSum, tripMax, tripCount;
    private static final long STALL_MS = 3000;
    private static final long PING_MS = 1000;

    private CloudNet() { }

    static void log(String s) {
        Log.i(TAG, s);
        try { nativeLog(s); } catch (Throwable ignored) { }
    }

    /** From GameActivity once the game's program is loaded, when Online is on in the launcher. */
    static synchronized void start(android.app.Activity activity) {
        if (running) return;
        final android.app.Activity screen = activity;
        final String vip, name;
        try {
            vip = nativeInit();
            name = nativeName();
        } catch (Throwable t) {
            Log.w(TAG, "the game program has no CATONIX Online (built before it: press Update)", t);
            return;
        }
        if (vip == null) return;  // Online is off
        running = true;
        try {
            wanted = nativeWanted();
        } catch (UnsatisfiedLinkError e) {
            wanted = true;  // (a game program from before it, played before its update: connected all the time, as it was)
        }
        Thread t = new Thread(() -> {
            int fails = 0;
            while (running) {
                if (!wanted) {
                    fails = 0;
                    try { Thread.sleep(200); } catch (InterruptedException ignored) { }
                    continue;
                }
                try {
                    if (connect(vip, name)) fails = 0;
                } catch (Throwable e) {
                    if (fails < 3 || fails % 30 == 0)
                        log("connection: " + e.getClass().getSimpleName() + ": " +
                            String.valueOf(e.getMessage()).replace(SERVER, "the server"));
                }
                try { nativeConnected(false); } catch (Throwable ignored) { }
                try { Thread.sleep(fails++ == 0 ? 200 : Math.min(5000, 1000L * fails)); } catch (InterruptedException ignored) { }
            }
        }, "CatonixOnline");
        t.setDaemon(true);
        t.start();
        // What the game's online part tells the player (whom they play, and how the phones are linked), and whether it
        // wants the server: on a thread of its own, as making a connection can take seconds.
        Thread notices = new Thread(() -> {
            while (running) {
                try {
                    Thread.sleep(300);
                    try { wanted = nativeWanted(); } catch (UnsatisfiedLinkError ignored) { }
                    final String text = nativeNotice();
                    if (text != null)
                        screen.runOnUiThread(() ->
                                android.widget.Toast.makeText(screen, text, android.widget.Toast.LENGTH_LONG).show());
                } catch (Throwable e) {
                    return;  // (the game program is older than this)
                }
            }
        }, "CatonixOnlineNotices");
        notices.setDaemon(true);
        notices.start();
    }

    /** True when the connection was made (then closed); throws when it could not be made. */
    private static boolean connect(String vip, String player) throws Exception {
        Socket raw = new Socket();
        raw.connect(new InetSocketAddress(SERVER, 443), 6000);
        raw.setTcpNoDelay(true);
        raw.setSoTimeout(8000);  // the handshake; no time limit once connected (the ping watchdog covers that)
        SSLSocket s = (SSLSocket) ((SSLSocketFactory) SSLSocketFactory.getDefault()).createSocket(raw, SERVER, 443, true);
        SSLParameters p = s.getSSLParameters();
        p.setEndpointIdentificationAlgorithm("HTTPS");
        s.setSSLParameters(p);
        s.startHandshake();
        InputStream in = s.getInputStream();
        OutputStream out = s.getOutputStream();
        byte[] key = new byte[16];
        RANDOM.nextBytes(key);
        String req = "GET /wiiu/net?vip=" + vip + "&run=" + RUN + "&name=" + URLEncoder.encode(player == null ? "" : player, "UTF-8")
                + " HTTP/1.1\r\nHost: " + SERVER + "\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                + "Sec-WebSocket-Key: " + android.util.Base64.encodeToString(key, android.util.Base64.NO_WRAP) + "\r\n"
                + "Sec-WebSocket-Version: 13\r\nUser-Agent: CATONIX-TTT2\r\n\r\n";
        out.write(req.getBytes(StandardCharsets.US_ASCII));
        out.flush();
        StringBuilder head = new StringBuilder();
        while (!head.toString().endsWith("\r\n\r\n")) {
            int b = in.read();
            if (b < 0 || head.length() > 8192) throw new Exception("refused");
            head.append((char) b);
        }
        if (!head.toString().startsWith("HTTP/1.1 101")) throw new Exception("refused: " + head.substring(0, head.indexOf("\r")));
        raw.setSoTimeout(0);
        lastRx = System.currentTimeMillis();
        nativeConnected(true);
        Thread w = new Thread(() -> {
            long ping = 0;
            try {
                while (running && wanted && !s.isClosed()) {
                    for (String line = nativeOutgoingText(); line != null; line = nativeOutgoingText())
                        frame(out, 0x1, line.getBytes(StandardCharsets.UTF_8));
                    byte[] m = nativeOutgoing(50);
                    if (m != null) frame(out, 0x2, m);
                    long now = System.currentTimeMillis();
                    if (now - ping >= PING_MS) {
                        ping = now;
                        pingAt = android.os.SystemClock.elapsedRealtime();
                        frame(out, 0x1, "ping".getBytes(StandardCharsets.US_ASCII));
                    }
                    // mobile data can stop delivering on an open connection without closing it: a new one gets through
                    if (pongs && now - lastRx > STALL_MS) {
                        log("no answer for " + (now - lastRx) + " ms: reconnecting");
                        break;
                    }
                }
            } catch (Throwable ignored) {
            }
            try { s.close(); } catch (Throwable ignored) { }
        }, "CatonixOnlineSend");
        w.setDaemon(true);
        w.start();
        ByteArrayOutputStream msg = new ByteArrayOutputStream();
        int msgOp = 0;
        try {
            while (running) {
                int b0 = in.read(), b1 = in.read();
                if (b0 < 0 || b1 < 0) break;
                int op = b0 & 0x0F;
                long len = b1 & 0x7F;
                if (len == 126) len = (in.read() << 8) | in.read();
                else if (len == 127) { len = 0; for (int i = 0; i < 8; i++) len = (len << 8) | in.read(); }
                if (len < 0 || len > (1 << 20)) throw new Exception("bad frame");
                byte[] mask = null;
                if ((b1 & 0x80) != 0) { mask = new byte[4]; readFully(in, mask); }
                byte[] data = new byte[(int) len];
                readFully(in, data);
                if (mask != null) for (int i = 0; i < data.length; i++) data[i] ^= mask[i & 3];
                lastRx = System.currentTimeMillis();
                if (op == 0x8) break;
                if (op == 0x9) { frame(out, 0xA, data); continue; }
                if (op == 0xA) continue;
                if (op != 0) { msg.reset(); msgOp = op; }
                msg.write(data);
                if ((b0 & 0x80) == 0) continue;
                if (msgOp == 0x2) nativeIncoming(msg.toByteArray());
                else if (msgOp == 0x1) {
                    String text = msg.toString("UTF-8");
                    if (text.equals("pong")) {
                        pongs = true;
                        final long trip = android.os.SystemClock.elapsedRealtime() - pingAt;
                        tripSum += trip;
                        tripMax = Math.max(tripMax, trip);
                        if (++tripCount == 15) {
                            log("to the server and back: " + tripSum / tripCount + " ms, at most " + tripMax + " ms");
                            tripSum = tripMax = tripCount = 0;
                        }
                    }
                    else nativeText(text);
                }
            }
        } catch (Throwable e) {
            // closed under the reader (a stall, or the network went away): still a connection that was made
        }
        try { s.close(); } catch (Throwable ignored) { }
        nativeConnected(false);
        return true;
    }

    private static void readFully(InputStream in, byte[] b) throws Exception {
        int at = 0;
        while (at < b.length) {
            int n = in.read(b, at, b.length - at);
            if (n < 0) throw new Exception("closed");
            at += n;
        }
    }

    private static void frame(OutputStream out, int op, byte[] data) throws Exception {
        byte[] mask = new byte[4];
        RANDOM.nextBytes(mask);
        ByteArrayOutputStream f = new ByteArrayOutputStream(data.length + 14);
        f.write(0x80 | op);
        if (data.length < 126) f.write(0x80 | data.length);
        else if (data.length < 65536) { f.write(0x80 | 126); f.write(data.length >> 8); f.write(data.length & 0xFF); }
        else { f.write(0x80 | 127); for (int i = 7; i >= 0; i--) f.write((int) ((long) data.length >> (8 * i)) & 0xFF); }
        f.write(mask);
        for (int i = 0; i < data.length; i++) f.write(data[i] ^ mask[i & 3]);
        synchronized (out) {
            out.write(f.toByteArray());
            out.flush();
        }
    }
}
