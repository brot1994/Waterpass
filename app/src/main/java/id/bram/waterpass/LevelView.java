package id.bram.waterpass;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.RadialGradient;
import android.graphics.RectF;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.view.MotionEvent;
import android.view.View;

public class LevelView extends View {

    public interface Listener { void onSettingsChanged(); }

    private final Listener listener;

    // settings
    public boolean soundOn = true, vibrateOn = true, hold = false, calibrated = false;
    public float offX = 0, offY = 0, offEdge = 0;

    // raw gravity
    private float gx = 0, gy = 0, gz = 9.81f;
    // computed (live or held)
    private float angX, angY, angEdge, rawX, rawY, rawEdge;
    private boolean edgeMode = false;

    private static final float RANGE = 15f;      // degrees shown edge-to-edge
    private static final float LEVEL_TOL = 0.5f; // degrees

    private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint tp = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF r = new RectF();

    // touch areas
    private final RectF bSound = new RectF(), bVib = new RectF(), bCal = new RectF(), bHold = new RectF();
    private long calArmed = 0, downAt = 0;
    private String toast = null; private long toastUntil = 0;

    public LevelView(Context c, Listener l) {
        super(c);
        listener = l;
        tp.setTypeface(Typeface.create(Typeface.SERIF, Typeface.NORMAL));
        setKeepScreenOn(true);
    }

    public void update(float x, float y, float z) {
        gx = x; gy = y; gz = z;
        float g = (float) Math.sqrt(x * x + y * y + z * z);
        if (g < 1f) g = 9.81f;
        edgeMode = Math.abs(z) < 0.55f * g;
        rawX = (float) Math.toDegrees(Math.atan2(x, z));
        rawY = (float) Math.toDegrees(Math.atan2(y, z));
        rawEdge = (float) Math.toDegrees(Math.atan2(x, y));
        if (!hold) {
            angX = rawX - offX;
            angY = rawY - offY;
            float e = rawEdge - Math.round(rawEdge / 90f) * 90f;
            angEdge = e - offEdge;
        }
        invalidate();
    }

    public boolean isLevel() {
        if (edgeMode) return Math.abs(angEdge) < LEVEL_TOL;
        return Math.abs(angX) < LEVEL_TOL && Math.abs(angY) < LEVEL_TOL;
    }

    // ------------------------------------------------------------ drawing
    @Override
    protected void onDraw(Canvas c) {
        int W = getWidth(), H = getHeight();
        p.setShader(new LinearGradient(0, 0, 0, H, 0xFF2B2B2B, 0xFF151515, Shader.TileMode.CLAMP));
        c.drawRect(0, 0, W, H, p);
        p.setShader(null);

        drawTopBar(c, W, H);
        if (edgeMode) drawEdge(c, W, H); else drawFlat(c, W, H);
        drawBottom(c, W, H);

        if (toast != null && System.currentTimeMillis() < toastUntil) {
            tp.setTextSize(W * 0.042f); tp.setColor(Color.WHITE); tp.setTextAlign(Paint.Align.CENTER);
            float tw = tp.measureText(toast) + W * 0.08f;
            r.set(W / 2f - tw / 2, H * 0.135f, W / 2f + tw / 2, H * 0.185f);
            p.setColor(0xE0000000); c.drawRoundRect(r, 30, 30, p);
            c.drawText(toast, W / 2f, H * 0.17f, tp);
            postInvalidateDelayed(200);
        }
    }

    private void button(Canvas c, RectF b, String label, boolean on) {
        p.setColor(on ? 0xFF3E5A12 : 0xFF2E2E2E);
        c.drawRoundRect(b, b.height() / 2, b.height() / 2, p);
        p.setStyle(Paint.Style.STROKE); p.setStrokeWidth(3);
        p.setColor(on ? 0xFFA6D40F : 0xFF555555);
        c.drawRoundRect(b, b.height() / 2, b.height() / 2, p);
        p.setStyle(Paint.Style.FILL);
        tp.setTypeface(Typeface.DEFAULT_BOLD);
        tp.setTextAlign(Paint.Align.CENTER);
        tp.setTextSize(b.height() * 0.38f);
        tp.setColor(on ? 0xFFE6FF66 : 0xFFAAAAAA);
        c.drawText(label, b.centerX(), b.centerY() + tp.getTextSize() * 0.35f, tp);
    }

    private void drawTopBar(Canvas c, int W, int H) {
        float y0 = H * 0.035f, bh = H * 0.06f, gap = W * 0.03f, bw = (W - gap * 4) / 3f;
        bSound.set(gap, y0, gap + bw, y0 + bh);
        bVib.set(gap * 2 + bw, y0, gap * 2 + bw * 2, y0 + bh);
        bCal.set(gap * 3 + bw * 2, y0, gap * 3 + bw * 3, y0 + bh);
        button(c, bSound, soundOn ? "Suara: ON" : "Suara: OFF", soundOn);
        button(c, bVib, vibrateOn ? "Getar: ON" : "Getar: OFF", vibrateOn);
        boolean armed = System.currentTimeMillis() - calArmed < 3000;
        button(c, bCal, armed ? "Tekan lagi" : (calibrated ? "Kalibrasi ✓" : "Kalibrasi"), armed || calibrated);
        if (armed) postInvalidateDelayed(300);
    }

    private void tube(Canvas c, RectF t, boolean horizontal, float ang) {
        float rad = horizontal ? t.height() * 0.28f : t.width() * 0.28f;
        // frame
        r.set(t.left - 14, t.top - 14, t.right + 14, t.bottom + 14);
        p.setColor(0xFF0E0E0E); c.drawRoundRect(r, rad + 10, rad + 10, p);
        r.set(t.left - 6, t.top - 6, t.right + 6, t.bottom + 6);
        p.setColor(0xFF3A3A3A); c.drawRoundRect(r, rad + 6, rad + 6, p);
        // liquid
        if (horizontal) p.setShader(new LinearGradient(0, t.top, 0, t.bottom, new int[]{0xFF6E9A00, 0xFFC8F21A, 0xFF7FAE00}, null, Shader.TileMode.CLAMP));
        else p.setShader(new LinearGradient(t.left, 0, t.right, 0, new int[]{0xFF6E9A00, 0xFFC8F21A, 0xFF7FAE00}, null, Shader.TileMode.CLAMP));
        c.drawRoundRect(t, rad, rad, p);
        p.setShader(null);
        // bubble
        float f = clamp(ang / RANGE, -1, 1);
        float bw, bh, cx, cy;
        if (horizontal) {
            bh = t.height() * 0.78f; bw = bh * 1.35f;
            cx = t.centerX() + f * (t.width() / 2f - bw / 2f - 6); cy = t.centerY();
        } else {
            bw = t.width() * 0.78f; bh = bw * 1.35f;
            cx = t.centerX(); cy = t.centerY() + f * (t.height() / 2f - bh / 2f - 6);
        }
        bubble(c, cx, cy, bw / 2f, bh / 2f);
        // marks
        p.setColor(0xFF143000); p.setStrokeWidth(4);
        if (horizontal) {
            float m = bw / 2f + 6;
            c.drawLine(t.centerX() - m, t.top - 14, t.centerX() - m, t.bottom + 14, p);
            c.drawLine(t.centerX() + m, t.top - 14, t.centerX() + m, t.bottom + 14, p);
        } else {
            float m = bh / 2f + 6;
            c.drawLine(t.left - 14, t.centerY() - m, t.right + 14, t.centerY() - m, p);
            c.drawLine(t.left - 14, t.centerY() + m, t.right + 14, t.centerY() + m, p);
        }
    }

    private void bubble(Canvas c, float cx, float cy, float rx, float ry) {
        boolean lvl = isLevel();
        p.setShader(new RadialGradient(cx - rx * 0.3f, cy - ry * 0.35f, Math.max(rx, ry) * 1.2f,
                new int[]{0xFFFFFFE0, lvl ? 0xFFF4FF8A : 0xFFDDF56A, lvl ? 0xFFB8E000 : 0xFF9CC414}, new float[]{0f, 0.35f, 1f}, Shader.TileMode.CLAMP));
        r.set(cx - rx, cy - ry, cx + rx, cy + ry);
        c.drawOval(r, p);
        p.setShader(null);
        p.setStyle(Paint.Style.STROKE); p.setStrokeWidth(3); p.setColor(0x66324A00);
        c.drawOval(r, p); p.setStyle(Paint.Style.FILL);
    }

    private void drawFlat(Canvas c, int W, int H) {
        // horizontal tube (X)
        RectF th = new RectF(W * 0.13f, H * 0.17f, W * 0.87f, H * 0.17f + H * 0.065f);
        tube(c, th, true, angX);

        // circle (X,Y)
        float R = W * 0.255f, ccx = W * 0.13f + R + 8, ccy = H * 0.17f + H * 0.065f + H * 0.05f + R;
        p.setColor(0xFF0E0E0E); c.drawCircle(ccx, ccy, R + 22, p);
        p.setColor(0xFF3A3A3A); c.drawCircle(ccx, ccy, R + 10, p);
        p.setShader(new RadialGradient(ccx, ccy + R * 0.5f, R * 1.6f, new int[]{0xFFD8FF10, 0xFF8BBA00, 0xFF3F6E00}, new float[]{0f, 0.5f, 1f}, Shader.TileMode.CLAMP));
        c.drawCircle(ccx, ccy, R, p); p.setShader(null);
        float br = R * 0.2f;
        float fx = clamp(angX / RANGE, -1, 1), fy = clamp(-angY / RANGE, -1, 1);
        float d = (float) Math.hypot(fx, fy); if (d > 1) { fx /= d; fy /= d; }
        float lim = R - br - 4;
        bubble(c, ccx + fx * lim, ccy + fy * lim, br, br);
        p.setColor(0xFF143000); p.setStrokeWidth(4);
        c.drawLine(ccx - R, ccy, ccx + R, ccy, p);
        c.drawLine(ccx, ccy - R, ccx, ccy + R, p);
        p.setStyle(Paint.Style.STROKE); c.drawCircle(ccx, ccy, br + 8, p); p.setStyle(Paint.Style.FILL);

        // vertical tube (Y)
        RectF tv = new RectF(W * 0.74f, ccy - R - 10, W * 0.87f, ccy + R + H * 0.13f);
        tube(c, tv, false, -angY);

        // readout
        r.set(W * 0.13f, ccy + R + H * 0.045f, W * 0.68f, ccy + R + H * 0.13f);
        p.setColor(0xFF0B0B0B); c.drawRoundRect(r, 18, 18, p);
        tp.setTypeface(Typeface.create(Typeface.SERIF, Typeface.NORMAL));
        tp.setTextAlign(Paint.Align.CENTER);
        tp.setColor(isLevel() ? 0xFFE6FF66 : 0xFFE0E0E0);
        String s = String.format(java.util.Locale.US, "x=%.1f°  y=%.1f°", angX, angY);
        tp.setTextSize(r.height() * 0.5f);
        while (tp.measureText(s) > r.width() * 0.92f) tp.setTextSize(tp.getTextSize() * 0.95f);
        c.drawText(s, r.centerX(), r.centerY() + tp.getTextSize() * 0.35f, tp);
    }

    private void drawEdge(Canvas c, int W, int H) {
        // inclinometer: big dial whose line stays level, big number
        float cx = W / 2f, cy = H * 0.40f, R = W * 0.36f;
        p.setColor(0xFF0E0E0E); c.drawCircle(cx, cy, R + 22, p);
        p.setColor(0xFF3A3A3A); c.drawCircle(cx, cy, R + 10, p);
        p.setShader(new RadialGradient(cx, cy + R * 0.4f, R * 1.6f, new int[]{0xFFD8FF10, 0xFF8BBA00, 0xFF3F6E00}, new float[]{0f, 0.5f, 1f}, Shader.TileMode.CLAMP));
        c.drawCircle(cx, cy, R, p); p.setShader(null);
        // ticks every 10 deg
        p.setColor(0xFF143000); p.setStrokeWidth(3);
        for (int a = 0; a < 360; a += 10) {
            double t = Math.toRadians(a);
            float l = (a % 90 == 0) ? R * 0.16f : R * 0.07f;
            c.drawLine(cx + (float) Math.cos(t) * (R - l), cy + (float) Math.sin(t) * (R - l),
                       cx + (float) Math.cos(t) * R, cy + (float) Math.sin(t) * R, p);
        }
        // fixed reference (device) line
        p.setStrokeWidth(4); p.setColor(0x88143000);
        c.drawLine(cx - R * 0.9f, cy, cx + R * 0.9f, cy, p);
        // level line rotates opposite to the tilt (stays true horizontal)
        double t = Math.toRadians(-angEdge);
        float dx = (float) Math.cos(t) * R * 0.92f, dy = (float) Math.sin(t) * R * 0.92f;
        p.setStrokeWidth(10); p.setColor(isLevel() ? 0xFFF4FF8A : 0xFFFFFFFF);
        c.drawLine(cx - dx, cy - dy, cx + dx, cy + dy, p);
        p.setColor(0xFF143000); c.drawCircle(cx, cy, 14, p);

        tp.setTypeface(Typeface.create(Typeface.SERIF, Typeface.NORMAL));
        tp.setTextAlign(Paint.Align.CENTER);
        tp.setColor(isLevel() ? 0xFFE6FF66 : 0xFFFFFFFF);
        tp.setTextSize(W * 0.2f);
        c.drawText(String.format(java.util.Locale.US, "%.1f°", Math.abs(angEdge)), cx, cy + R + W * 0.25f, tp);
        tp.setTextSize(W * 0.04f); tp.setColor(0xFFAAAAAA);
        c.drawText("Mode tepi (HP berdiri) — kemiringan dari datar/tegak", cx, cy + R + W * 0.32f, tp);

        // horizontal tube along the edge
        RectF th = new RectF(W * 0.13f, H * 0.78f - H * 0.065f, W * 0.87f, H * 0.78f);
        tube(c, th, true, angEdge);
    }

    private void drawBottom(Canvas c, int W, int H) {
        float bh = H * 0.07f;
        bHold.set(W * 0.13f, H - bh - H * 0.045f, W * 0.87f, H - H * 0.045f);
        button(c, bHold, hold ? "TAHAN: ON (ketuk untuk lepas)" : "TAHAN", hold);
        tp.setTypeface(Typeface.DEFAULT_BOLD); tp.setTextAlign(Paint.Align.CENTER);
        tp.setTextSize(W * 0.05f);
        if (isLevel()) { tp.setColor(0xFFE6FF66); c.drawText("✓ DATAR / PAS", W / 2f, bHold.top - H * 0.025f, tp); }
    }

    // ------------------------------------------------------------ touch
    @Override
    public boolean onTouchEvent(MotionEvent e) {
        float x = e.getX(), y = e.getY();
        if (e.getAction() == MotionEvent.ACTION_DOWN) { downAt = System.currentTimeMillis(); return true; }
        if (e.getAction() != MotionEvent.ACTION_UP) return true;
        if (bCal.contains(x, y) && System.currentTimeMillis() - downAt > 900) { calArmed = 0; resetCalibration(); return true; }
        if (bSound.contains(x, y)) { soundOn = !soundOn; changed(); }
        else if (bVib.contains(x, y)) { vibrateOn = !vibrateOn; changed(); }
        else if (bHold.contains(x, y)) { hold = !hold; invalidate(); }
        else if (bCal.contains(x, y)) {
            long now = System.currentTimeMillis();
            if (now - calArmed < 3000) {
                if (edgeMode) offEdge = rawEdge - Math.round(rawEdge / 90f) * 90f;
                else { offX = rawX; offY = rawY; }
                calibrated = true; calArmed = 0; hold = false;
                showToast("Kalibrasi tersimpan");
                changed();
            } else {
                calArmed = now;
                showToast("Taruh di permukaan datar, tekan lagi (tahan = reset)");
            }
        }
        return true;
    }

    @Override
    public boolean performClick() { return super.performClick(); }


    private void showToast(String s) { toast = s; toastUntil = System.currentTimeMillis() + 2500; invalidate(); }
    private void changed() { if (listener != null) listener.onSettingsChanged(); invalidate(); }
    private static float clamp(float v, float a, float b) { return Math.max(a, Math.min(b, v)); }

    public void resetCalibration() {
        offX = offY = offEdge = 0; calibrated = false; changed(); showToast("Kalibrasi direset");
    }
}
