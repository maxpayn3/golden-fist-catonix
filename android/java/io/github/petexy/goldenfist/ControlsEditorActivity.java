package io.github.petexy.goldenfist;

import android.app.Activity;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RadialGradient;
import android.graphics.RectF;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.os.Build;
import android.os.Bundle;
import android.util.DisplayMetrics;
import android.view.DisplayCutout;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowManager;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.Locale;

/**
 * (CATONIX) The on-screen gamepad's editor: the game's controls where the game puts them (the same millimetres as
 * runtime/src/host/touch_pad.cpp, from the same dpi), drawn as the game draws them. Tap one to pick it and drag it;
 * the bar at the top sets the picked one's size, hides or shows it, and sets the whole pad's size and opacity. SAVE
 * writes touch_pad.ini beside the game's game.ini (touch_pad.h says its lines), which the game reads as it starts.
 * The bar moves to the bottom while a control is dragged near it, so it never sits on what is being placed.
 */
public class ControlsEditorActivity extends Activity {
    // The controls the editor places (touch_pad.h's names); the zones between buttons follow them.
    static final String[] SHORT = {"D-PAD", "1 · LP", "2 · RP", "3 · LK", "4 · RK", "L", "R · TAG", "SELECT", "START"};
    static final int TEXT_COLOR = Color.rgb(0xf4, 0xf6, 0xfb);
    static final String[] NAMES = {"dpad", "one", "two", "three", "four", "l", "r", "minus", "plus"};
    static final String[] LABELS = {"D-PAD", "1 · LEFT PUNCH", "2 · RIGHT PUNCH", "3 · LEFT KICK", "4 · RIGHT KICK",
                                    "L", "R · TAG", "SELECT", "START"};
    static final int DPAD = 0, ONE = 1, TWO = 2, THREE = 3, FOUR = 4, L = 5, R = 6, MINUS = 7, PLUS = 8;

    // touch_pad.h's millimetres.
    static final float DPAD_X = 27, DPAD_Y = 27, DPAD_D = 32, NEUTRAL = 4.5f;
    static final float FACE_X = 28, FACE_Y = 27, SPREAD = 12.5f, BUTTON = 12, ZONE = 7;
    static final float SHOULDER_X = 16, SHOULDER_Y = 55, SHOULDER_W = 14, SHOULDER_H = 8;
    static final float PILL_GAP = 20, PILL_Y = 7.5f, PILL_W = 15, PILL_H = 6, CLEAR = 1;

    // The launcher's colours (launcher/ui theme.h).
    static final int GOLD = Color.rgb(0xff, 0xb0, 0x20), GOLD_LIGHT = Color.rgb(0xff, 0xd2, 0x7a);
    static final int SLAB_TOP = Color.rgb(0xff, 0xc0, 0x40), SLAB_BOTTOM = Color.rgb(0x9e, 0x62, 0x08);
    static final int TEXT = Color.rgb(0xf4, 0xf6, 0xfb), DIM = Color.rgb(0xaa, 0xb2, 0xc4), CYAN = Color.rgb(0x62, 0xd4, 0xff);

    final float[] fx = new float[NAMES.length], fy = new float[NAMES.length], scale = new float[NAMES.length];
    final boolean[] placed = new boolean[NAMES.length], shown = new boolean[NAMES.length];
    float size = 1, opacity = 1;
    boolean changed;

    Pad pad;

    static File file(Context c) { return new File(new File(new File(Storage.home(c), "config"), "ttt2"), "touch_pad.ini"); }
    static File displayIni(Context c) { return new File(new File(new File(Storage.home(c), "config"), "ttt2"), "display.ini"); }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (Build.VERSION.SDK_INT >= 28) {
            getWindow().getAttributes().layoutInDisplayCutoutMode =
                    WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
        }
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN
                | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
        reset();
        load();
        pad = new Pad(this);
        setContentView(pad);
    }

    void reset() {
        for (int i = 0; i < NAMES.length; ++i) { placed[i] = false; scale[i] = 1; shown[i] = true; }
        size = 1;
        opacity = 1;
    }

    void load() {
        try {
            final File f = file(this);
            if (!f.isFile()) return;
            for (String line : new String(Files.readAllBytes(f.toPath()), StandardCharsets.UTF_8).split("\n")) {
                final int hash = line.indexOf('#');
                if (hash >= 0) line = line.substring(0, hash);
                final int eq = line.indexOf('=');
                if (eq < 0) continue;
                final String key = line.substring(0, eq).trim();
                final String[] w = line.substring(eq + 1).trim().split("\\s+");
                try {
                    if (key.equals("size")) size = clamp(Float.parseFloat(w[0]), 0.5f, 2);
                    else if (key.equals("opacity")) opacity = clamp(Float.parseFloat(w[0]), 0.2f, 1);
                    for (int i = 0; i < NAMES.length; ++i) {
                        if (!key.equals(NAMES[i]) || w.length < 4) continue;
                        placed[i] = !w[0].equals("-") && !w[1].equals("-");
                        if (placed[i]) { fx[i] = clamp(Float.parseFloat(w[0]), 0, 1); fy[i] = clamp(Float.parseFloat(w[1]), 0, 1); }
                        scale[i] = clamp(Float.parseFloat(w[2]), 0.5f, 2);
                        shown[i] = !w[3].equals("0");
                    }
                } catch (NumberFormatException e) {
                    // (a line it cannot read: left as it was)
                }
            }
        } catch (IOException e) {
            // (no layout yet)
        }
    }

    boolean save() {
        final StringBuilder b = new StringBuilder();
        b.append("# The on-screen gamepad's layout, from Settings > Launcher > Edit the on-screen controls.\n");
        b.append("# (runtime/src/host/touch_pad.h: name = X Y SIZE SHOWN; X and Y a share of the picture, - for the default place)\n");
        b.append(String.format(Locale.ROOT, "size = %.3f\nopacity = %.3f\n", size, opacity));
        for (int i = 0; i < NAMES.length; ++i) {
            b.append(NAMES[i]).append(" = ");
            if (placed[i]) b.append(String.format(Locale.ROOT, "%.4f %.4f", fx[i], fy[i]));
            else b.append("- -");
            b.append(String.format(Locale.ROOT, " %.3f %d\n", scale[i], shown[i] ? 1 : 0));
        }
        final File f = file(this), part = new File(f.getPath() + ".part");
        f.getParentFile().mkdirs();
        try (FileOutputStream out = new FileOutputStream(part)) {
            out.write(b.toString().getBytes(StandardCharsets.UTF_8));
        } catch (IOException e) {
            return false;
        }
        return part.renameTo(f);
    }

    static float clamp(float v, float lo, float hi) { return Math.max(lo, Math.min(hi, v)); }

    @Override
    public void onBackPressed() {
        finish();
    }

    /** The screen: the pad as the game lays it out, and the editor's bar. */
    class Pad extends View {
        final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG), line = new Paint(Paint.ANTI_ALIAS_FLAG),
                text = new Paint(Paint.ANTI_ALIAS_FLAG);
        final float mm;
        final Typeface heavy = Typeface.create(Typeface.DEFAULT, Typeface.BOLD_ITALIC);
        // The picture the game lays the pad on, and the part clear of cut-outs.
        RectF area = new RectF(), safe = new RectF();
        // Each control's centre, size (width, height) and whether it is round, in pixels.
        final float[] x = new float[NAMES.length], y = new float[NAMES.length], w = new float[NAMES.length],
                h = new float[NAMES.length];
        int picked = -1, dragging = -1;
        float grabX, grabY;
        boolean barBottom;
        // The bar's buttons, laid out each frame: [action, left, top, right, bottom].
        final java.util.List<float[]> buttons = new java.util.ArrayList<>();
        String toast = "";
        long toastUntil;

        Pad(Context c) {
            super(c);
            final DisplayMetrics m = getResources().getDisplayMetrics();
            mm = (m.xdpi + m.ydpi) / 2 / 25.4f;
            text.setTypeface(heavy);
            text.setTextAlign(Paint.Align.CENTER);
        }

        boolean fill16x9() {
            try {
                final File f = displayIni(getContext());
                if (!f.isFile()) return true;
                for (String l : new String(Files.readAllBytes(f.toPath()), StandardCharsets.UTF_8).split("\n")) {
                    final String t = l.replace(" ", "").toLowerCase(Locale.ROOT);
                    if (t.startsWith("picture=")) return !t.startsWith("picture=16:9");
                }
            } catch (IOException e) {
                // (the default: fill)
            }
            return true;
        }

        void lay() {
            final float W = getWidth(), H = getHeight();
            area.set(0, 0, W, H);
            if (!fill16x9() && Math.abs(W / H - 16f / 9) > 0.01f) {
                final float aw = Math.min(W, H * 16 / 9), ah = aw * 9 / 16;
                area.set((W - aw) / 2, (H - ah) / 2, (W + aw) / 2, (H + ah) / 2);
            }
            safe.set(area);
            final WindowInsets in = getRootWindowInsets();
            if (in != null && Build.VERSION.SDK_INT >= 28) {
                final DisplayCutout cut = in.getDisplayCutout();
                if (cut != null) safe.set(cut.getSafeInsetLeft(), cut.getSafeInsetTop(), W - cut.getSafeInsetRight(),
                                          H - cut.getSafeInsetBottom());
            }
            // touch_pad.cpp's layout(): the clusters in from the cut-outs.
            final float leftEdge = Math.min(DPAD_X - DPAD_D / 2, SHOULDER_X - SHOULDER_W / 2) * mm;
            final float rightEdge = Math.min(FACE_X - SPREAD - BUTTON / 2, SHOULDER_X - SHOULDER_W / 2) * mm;
            final float bottomEdge = (PILL_Y - PILL_H / 2) * mm, clear = CLEAR * mm;
            final float left = area.left + Math.max(0, (safe.left - area.left) + clear - leftEdge);
            final float right = area.right - Math.max(0, area.right - safe.right + clear - rightEdge);
            final float bottom = area.bottom - Math.max(0, area.bottom - safe.bottom + clear - bottomEdge);
            final float faceX = right - FACE_X * mm, faceY = bottom - FACE_Y * mm, s = SPREAD * mm;
            final float mid = (area.left + area.right) / 2;
            set(DPAD, left + DPAD_X * mm, bottom - DPAD_Y * mm, DPAD_D, DPAD_D);
            set(ONE, faceX - s, faceY, BUTTON, BUTTON);
            set(TWO, faceX, faceY - s, BUTTON, BUTTON);
            set(THREE, faceX, faceY + s, BUTTON, BUTTON);
            set(FOUR, faceX + s, faceY, BUTTON, BUTTON);
            set(L, left + SHOULDER_X * mm, bottom - SHOULDER_Y * mm, SHOULDER_W, SHOULDER_H);
            set(R, right - SHOULDER_X * mm, bottom - SHOULDER_Y * mm, SHOULDER_W, SHOULDER_H);
            set(MINUS, mid - PILL_GAP / 2 * mm, bottom - PILL_Y * mm, PILL_W, PILL_H);
            set(PLUS, mid + PILL_GAP / 2 * mm, bottom - PILL_Y * mm, PILL_W, PILL_H);
        }

        void set(int i, float dx, float dy, float wmm, float hmm) {
            final float s = size * scale[i];
            x[i] = placed[i] ? area.left + fx[i] * area.width() : dx;
            y[i] = placed[i] ? area.top + fy[i] * area.height() : dy;
            w[i] = wmm * mm * s;
            h[i] = hmm * mm * s;
        }

        boolean round(int i) { return i <= FOUR; }

        @Override
        protected void onDraw(Canvas c) {
            lay();
            // The launcher's backdrop: a gold field fading into the dark on the left, blue on the right.
            fill.setColor(Color.BLACK);
            fill.setShader(new LinearGradient(0, 0, getWidth(), 0, new int[] {Color.rgb(46, 30, 6), Color.rgb(8, 9, 14),
                    Color.rgb(8, 18, 52)}, null, Shader.TileMode.CLAMP));
            c.drawRect(0, 0, getWidth(), getHeight(), fill);
            fill.setShader(null);
            if (area.width() < getWidth() - 1 || area.height() < getHeight() - 1) {
                line.setStyle(Paint.Style.STROKE);
                line.setStrokeWidth(2);
                line.setColor(Color.argb(60, 255, 255, 255));
                c.drawRect(area, line);
            }
            // The zones between two buttons, as the game keeps them (touch_pad.cpp).
            zone(c, ONE, TWO);
            zone(c, TWO, FOUR);
            zone(c, THREE, FOUR);
            zone(c, ONE, THREE);
            for (int i = 0; i < NAMES.length; ++i) draw(c, i);
            bar(c);
            if (System.currentTimeMillis() < toastUntil) {
                text.setTextSize(15 * mm / 6);
                text.setColor(GOLD_LIGHT);
                c.drawText(toast, getWidth() / 2f, getHeight() / 2f, text);
                postInvalidateDelayed(200);
            }
        }

        void zone(Canvas c, int a, int b) {
            if (!shown[a] || !shown[b]) return;
            final float s = Math.min(size * scale[a], size * scale[b]);
            final float ra = round(a) ? w[a] / 2 : h[a] / 2, rb = round(b) ? w[b] / 2 : h[b] / 2;
            final float gap = (float) Math.hypot(x[a] - x[b], y[a] - y[b]) - ra - rb;
            if (gap > 2 * ZONE * mm * s) return;
            final float zx = (x[a] + x[b]) / 2, zy = (y[a] + y[b]) / 2, r = ZONE * mm * s * 0.33f;
            final Path p = new Path();
            p.moveTo(zx, zy - r); p.lineTo(zx + r, zy); p.lineTo(zx, zy + r); p.lineTo(zx - r, zy); p.close();
            fill.setColor(Color.argb((int) (180 * opacity), 12, 14, 24));
            c.drawPath(p, fill);
            line.setStyle(Paint.Style.STROKE);
            line.setStrokeWidth(Math.max(2, mm * 0.35f));
            line.setColor(withAlpha(GOLD, opacity));
            c.drawPath(p, line);
        }

        int withAlpha(int colour, float a) {
            return Color.argb((int) (Color.alpha(colour) * a), Color.red(colour), Color.green(colour), Color.blue(colour));
        }

        // A control as the game draws it (touch_pad_look.cpp): smoked glass, a gold edge, white italic figures.
        void draw(Canvas c, int i) {
            final boolean sel = i == picked;
            final float a = shown[i] ? opacity : 0.25f;
            final float cx = x[i], cy = y[i], hw = w[i] / 2, hh = h[i] / 2;
            final Path shape = new Path();
            if (round(i)) {
                shape.addCircle(cx, cy, hw, Path.Direction.CW);
            } else {
                final float lean = 0.28f * h[i], r = hh * 0.35f;
                final RectF box = new RectF(cx - hw + lean / 2, cy - hh, cx + hw - lean / 2, cy + hh);
                shape.addRoundRect(box, r, r, Path.Direction.CW);
                final android.graphics.Matrix skew = new android.graphics.Matrix();
                skew.setSkew(-0.28f, 0, cx, cy);
                shape.transform(skew);
            }
            fill.setShader(new LinearGradient(0, cy - hh, 0, cy + hh, withAlpha(Color.argb(140, 41, 48, 69), a),
                    withAlpha(Color.argb(140, 8, 10, 20), a), Shader.TileMode.CLAMP));
            c.drawPath(shape, fill);
            fill.setShader(null);
            line.setStyle(Paint.Style.STROKE);
            line.setStrokeWidth(Math.max(3, mm * 0.45f));
            line.setColor(sel ? withAlpha(CYAN, 1) : withAlpha(GOLD, a));
            c.drawPath(shape, line);
            if (sel) {
                line.setStrokeWidth(2);
                line.setColor(Color.argb(140, 98, 212, 255));
                final float g = mm * 1.5f;
                c.drawRect(cx - hw - g, cy - hh - g, cx + hw + g, cy + hh + g, line);
            }
            text.setColor(withAlpha(TEXT, a));
            switch (i) {
            case DPAD: {
                line.setStrokeWidth(Math.max(4, mm * 0.6f));
                line.setColor(withAlpha(Color.WHITE, a * 0.85f));
                final float r = hw * 0.70f, k = hw * 0.14f;
                for (int d = 0; d < 4; ++d) {
                    final float ax = cx + (d == 2 ? -r : d == 3 ? r : 0), ay = cy + (d == 0 ? -r : d == 1 ? r : 0);
                    final float ux = d == 2 ? -1 : d == 3 ? 1 : 0, uy = d == 0 ? -1 : d == 1 ? 1 : 0;
                    final Path chevron = new Path();
                    chevron.moveTo(ax - uy * k - ux * k, ay - ux * k - uy * k);
                    chevron.lineTo(ax + ux * k * 0.6f, ay + uy * k * 0.6f);
                    chevron.lineTo(ax + uy * k - ux * k, ay + ux * k - uy * k);
                    c.drawPath(chevron, line);
                }
                line.setStrokeWidth(2);
                line.setColor(withAlpha(CYAN, a * 0.55f));
                c.drawCircle(cx, cy, NEUTRAL * mm * size * scale[i], line);
                break;
            }
            case ONE: case TWO: case THREE: case FOUR: {
                text.setTextSize(hw * 0.95f);
                c.drawText(String.valueOf(i), cx, cy + hw * 0.18f, text);
                text.setTextSize(hw * 0.34f);
                text.setColor(withAlpha(GOLD_LIGHT, a));
                c.drawText(new String[] {"", "LP", "RP", "LK", "RK"}[i], cx, cy + hw * 0.66f, text);
                break;
            }
            case R:
                text.setTextSize(hh * 1.05f);
                c.drawText("R", cx, cy + hh * 0.15f, text);
                text.setTextSize(hh * 0.42f);
                text.setColor(withAlpha(GOLD_LIGHT, a));
                c.drawText("TAG", cx, cy + hh * 0.75f, text);
                break;
            case L:
                text.setTextSize(hh * 1.3f);
                c.drawText("L", cx, cy + hh * 0.45f, text);
                break;
            default: // SELECT (the Wii U's −) and START (+)
                text.setTextSize(hh * 0.78f);
                c.drawText(i == MINUS ? "SELECT" : "START", cx, cy + hh * 0.27f, text);
                break;
            }
        }

        // (CATONIX, build 16) The bar: a short strip at the top's middle, between L and R (the picked control's name,
        // its size and Hide, MORE and SAVE), fitted to the screen's width; MORE opens a panel in the middle with the
        // pad's size, how see-through it is, Reset and Cancel. Build 15's one bar across the top was wider than a
        // 2392 x 1080 screen: its buttons overlapped each other and L and R sat on it.
        final float CHIP_H = 6.8f, TEXT_MM = 3.2f, GAP = 1.6f, STRIP_H = 9.6f, STRIP_MAX = 100;
        boolean more;
        float k = 1; // the strip's scale, below 1 when it would not fit

        float chipW(String label) {
            text.setTextSize(TEXT_MM * mm * k);
            return Math.max(text.measureText(label) + 4 * mm * k, 7.5f * mm * k);
        }

        float labelW(String s, float size) {
            text.setTextSize(size * mm * k);
            return text.measureText(s);
        }

        void bar(Canvas c) {
            buttons.clear();
            final String title = picked < 0 ? "TAP A CONTROL" : SHORT[picked];
            final String pct = picked < 0 ? "" : String.format(Locale.ROOT, "%d%%", Math.round(scale[picked] * 100));
            // The strip's width at scale 1, then the scale that fits it in the screen (and at most STRIP_MAX mm).
            k = 1;
            float want = 3 * mm + labelW(title, 3.6f) + 3 * mm;
            if (picked >= 0) want += chipW("−") + GAP * mm + labelW("200%", TEXT_MM) + GAP * mm + chipW("+") + 2 * GAP * mm +
                                    chipW("SHOW") + 2 * GAP * mm;
            want += chipW("MORE") + GAP * mm + chipW("SAVE") + 3 * mm;
            final float room = Math.min(safe.width() - 4 * mm, STRIP_MAX * mm);
            k = Math.min(1, room / want);
            final float sw = want * k, sh = STRIP_H * mm * Math.max(k, 0.8f), pad = 1.5f * mm;
            final float left = safe.centerX() - sw / 2, top = barBottom ? safe.bottom - sh - pad : safe.top + pad;
            final RectF r = new RectF(left, top, left + sw, top + sh);
            panel(c, r);
            final float cy = r.centerY();
            float at = r.left + 3 * mm * k;
            text.setTextAlign(Paint.Align.LEFT);
            text.setTextSize(3.6f * mm * k);
            text.setColor(picked < 0 ? DIM : GOLD);
            c.drawText(title, at, cy + 1.3f * mm * k, text);
            at += labelW(title, 3.6f) + 3 * mm * k;
            if (picked >= 0) {
                at = chip(c, "−", "smaller", at, cy);
                text.setTextAlign(Paint.Align.CENTER);
                text.setTextSize(TEXT_MM * mm * k);
                text.setColor(TEXT_COLOR);
                final float vw = labelW("200%", TEXT_MM);
                c.drawText(pct, at + vw / 2, cy + 1.2f * mm * k, text);
                at += vw + GAP * mm * k;
                at = chip(c, "+", "bigger", at, cy);
                at = chip(c, shown[picked] ? "HIDE" : "SHOW", "hide", at + GAP * mm * k, cy, chipW("SHOW")) + GAP * mm * k;
            }
            at = chip(c, more ? "CLOSE" : "MORE", "more", at, cy, chipW("MORE"));
            drawChip(c, "SAVE", "save", at, cy, chipW("SAVE"), true);
            if (more) morePanel(c);
            text.setTextAlign(Paint.Align.CENTER);
        }

        void panel(Canvas c, RectF r) {
            fill.setColor(Color.BLACK);  // (full alpha, as drawChip)
            fill.setShader(new LinearGradient(0, r.top, 0, r.bottom, Color.argb(235, 22, 26, 38), Color.argb(235, 6, 8, 14),
                    Shader.TileMode.CLAMP));
            c.drawRoundRect(r, mm, mm, fill);
            fill.setShader(null);
            line.setStyle(Paint.Style.STROKE);
            line.setStrokeWidth(2);
            line.setColor(Color.argb(150, 255, 196, 90));
            c.drawRoundRect(r, mm, mm, line);
        }

        // MORE: the whole pad's size and see-through, Reset and Cancel, in a panel in the screen's middle; a tap
        // outside it closes it.
        void morePanel(Canvas c) {
            final float kk = k;
            k = Math.min(1, (safe.width() - 6 * mm) / (112 * mm));
            fill.setColor(Color.argb(120, 0, 0, 0));
            c.drawRect(0, 0, getWidth(), getHeight(), fill);
            final float pw = 112 * mm * k, rowH = 10 * mm * k, ph = rowH * 3 + 8 * mm * k;
            final RectF r = new RectF(safe.centerX() - pw / 2, safe.centerY() - ph / 2, safe.centerX() + pw / 2,
                                      safe.centerY() + ph / 2);
            panel(c, r);
            buttons.add(new float[] {"inside".hashCode(), r.left, r.top, r.right, r.bottom});
            final float labelX = r.left + 4 * mm * k, controlsX = r.left + 44 * mm * k;
            float cy = r.top + 4 * mm * k + rowH / 2;
            row(c, "PAD SIZE", String.format(Locale.ROOT, "%d%%", Math.round(size * 100)), "pad-", "pad+", labelX,
                controlsX, cy);
            cy += rowH;
            row(c, "SEE-THROUGH", String.format(Locale.ROOT, "%d%%", Math.round(opacity * 100)), "see-", "see+", labelX,
                controlsX, cy);
            cy += rowH;
            float at = labelX;
            at = chip(c, "RESET ALL", "reset", at, cy) + GAP * mm * k;
            at = chip(c, "LEAVE WITHOUT SAVING", "cancel", at, cy) + GAP * mm * k;
            final float closeW = chipW("CLOSE");
            drawChip(c, "CLOSE", "more", r.right - 4 * mm * k - closeW, cy, closeW, false);
            k = kk;
        }

        void row(Canvas c, String label, String value, String minus, String plus, float labelX, float controlsX, float cy) {
            text.setTextAlign(Paint.Align.LEFT);
            text.setTextSize(3.4f * mm * k);
            text.setColor(DIM);
            c.drawText(label, labelX, cy + 1.2f * mm * k, text);
            float at = chip(c, "−", minus, controlsX, cy);
            text.setTextAlign(Paint.Align.CENTER);
            text.setTextSize(TEXT_MM * mm * k);
            text.setColor(TEXT_COLOR);
            final float vw = labelW("200%", TEXT_MM);
            c.drawText(value, at + vw / 2, cy + 1.2f * mm * k, text);
            chip(c, "+", plus, at + vw + GAP * mm * k, cy);
        }

        float chip(Canvas c, String label, String action, float at, float cy) {
            return chip(c, label, action, at, cy, chipW(label));
        }

        float chip(Canvas c, String label, String action, float at, float cy, float wdt) {
            drawChip(c, label, action, at, cy, wdt, false);
            return at + wdt + GAP * mm * k;
        }

        void drawChip(Canvas c, String label, String action, float left, float cy, float wdt, boolean primary) {
            final float hh = CHIP_H / 2 * mm * k;
            final RectF r = new RectF(left, cy - hh, left + wdt, cy + hh);
            if (primary) {
                fill.setColor(Color.BLACK);  // (full alpha: a shader is drawn at the paint's alpha, left by the controls)
                fill.setShader(new LinearGradient(0, r.top, 0, r.bottom, SLAB_TOP, SLAB_BOTTOM, Shader.TileMode.CLAMP));
            } else {
                fill.setColor(Color.argb(40, 255, 255, 255));
            }
            c.drawRoundRect(r, 0.8f * mm, 0.8f * mm, fill);
            fill.setShader(null);
            line.setStyle(Paint.Style.STROKE);
            line.setStrokeWidth(2);
            line.setColor(primary ? Color.argb(230, 255, 236, 200) : Color.argb(90, 255, 214, 140));
            c.drawRoundRect(r, 0.8f * mm, 0.8f * mm, line);
            text.setTextAlign(Paint.Align.CENTER);
            text.setTextSize(TEXT_MM * mm * k);
            text.setColor(primary ? Color.rgb(11, 13, 20) : TEXT_COLOR);
            c.drawText(label, r.centerX(), cy + 1.15f * mm * k, text);
            // (Touch areas: half the gap round each, so two neighbours never share a point.)
            final float g = GAP / 2 * mm * k;
            buttons.add(0, new float[] {action.hashCode(), r.left - g, r.top - g, r.right + g, r.bottom + g});
        }

        void say(String s) {
            toast = s;
            toastUntil = System.currentTimeMillis() + 1600;
        }

        void act(String action) {
            switch (action) {
            case "smaller": scale[picked] = clamp(scale[picked] - 0.1f, 0.5f, 2); break;
            case "bigger": scale[picked] = clamp(scale[picked] + 0.1f, 0.5f, 2); break;
            case "hide": shown[picked] = !shown[picked]; break;
            case "more": more = !more; invalidate(); return;
            case "pad-": size = clamp(size - 0.05f, 0.5f, 2); break;
            case "pad+": size = clamp(size + 0.05f, 0.5f, 2); break;
            case "see-": opacity = clamp(opacity - 0.1f, 0.2f, 1); break;
            case "see+": opacity = clamp(opacity + 0.1f, 0.2f, 1); break;
            case "reset":
                reset();
                picked = -1;
                more = false;
                say("BACK TO THE GAME'S OWN LAYOUT · SAVE TO KEEP IT");
                break;
            case "cancel": finish(); return;
            case "save":
                if (save()) {
                    say("SAVED · THE GAME USES IT FROM ITS NEXT START");
                    postDelayed(ControlsEditorActivity.this::finish, 700);
                } else {
                    say("COULD NOT SAVE THE LAYOUT");
                }
                break;
            default: break;
            }
            changed = true;
            invalidate();
        }

        @Override
        public boolean onTouchEvent(MotionEvent e) {
            final float tx = e.getX(), ty = e.getY();
            switch (e.getActionMasked()) {
            case MotionEvent.ACTION_DOWN: {
                for (float[] b : buttons) {
                    if (tx >= b[1] && tx <= b[3] && ty >= b[2] && ty <= b[4]) {
                        for (String a : new String[] {"smaller", "bigger", "hide", "pad-", "pad+", "see-", "see+",
                                                      "reset", "cancel", "save", "more"}) {
                            if (a.hashCode() == (int) b[0]) act(a);
                        }
                        return true; // (a button, or the MORE panel's inside)
                    }
                }
                if (more) { // (a tap outside the MORE panel closes it)
                    more = false;
                    invalidate();
                    return true;
                }
                int best = -1;
                float bestD = Float.MAX_VALUE;
                for (int i = 0; i < NAMES.length; ++i) {
                    final float reach = Math.max(w[i], h[i]) / 2 + 3 * mm;
                    final float d = (float) Math.hypot(tx - x[i], ty - y[i]);
                    if (d <= reach && d < bestD) { best = i; bestD = d; }
                }
                picked = best;
                dragging = best;
                if (best >= 0) { grabX = x[best] - tx; grabY = y[best] - ty; }
                invalidate();
                return true;
            }
            case MotionEvent.ACTION_MOVE:
                if (dragging >= 0) {
                    final float nx = clamp(tx + grabX, area.left, area.right), ny = clamp(ty + grabY, area.top, area.bottom);
                    placed[dragging] = true;
                    fx[dragging] = (nx - area.left) / area.width();
                    fy[dragging] = (ny - area.top) / area.height();
                    barBottom = ny < 22 * mm;
                    changed = true;
                    invalidate();
                }
                return true;
            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_CANCEL:
                dragging = -1;
                invalidate();
                return true;
            default: return true;
            }
        }
    }
}
