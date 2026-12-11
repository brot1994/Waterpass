package id.bram.lampudisko;

import android.content.Context;
import android.graphics.BlendMode;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PorterDuff;
import android.graphics.PorterDuffXfermode;
import android.graphics.RadialGradient;
import android.graphics.Shader;
import android.os.Build;
import android.view.View;

import java.util.Random;

/** Stage-light renderer. Coordinates use a virtual space ~300 units on the short side. */
public class DiscoView extends View {

    public static final String[] COLOR_NAMES = {"Pelangi", "Merah", "Biru", "Hijau", "Ungu", "Emas"};
    static final float[][] HUES = {
            {0, 40, 60, 120, 190, 220, 280, 320},
            {0, 350, 10},
            {200, 220, 240},
            {110, 130, 150},
            {270, 290, 310},
            {35, 45, 55}};

    public int colorSet = 0;
    public int speed = 5;
    public boolean front = true;
    private volatile boolean beatPending;

    private float t, flash;
    private long lastNanos;
    private final Paint add = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint solid = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path path = new Path();
    private final float[] hsv = new float[3];
    private final float[] dotA = new float[40], dotR = new float[40], dotS = new float[40];

    public DiscoView(Context c) {
        super(c);
        if (Build.VERSION.SDK_INT >= 29) add.setBlendMode(BlendMode.PLUS);
        else add.setXfermode(new PorterDuffXfermode(PorterDuff.Mode.ADD));
        add.setStyle(Paint.Style.FILL);
        Random r = new Random(7);
        for (int i = 0; i < 40; i++) {
            dotA[i] = r.nextFloat() * 6.28f;
            dotR[i] = 40 + r.nextFloat() * 180;
            dotS[i] = 0.3f + r.nextFloat();
        }
    }

    public void beat() { beatPending = true; }

    private int hsla(float h, float s, float l, float a) {
        // HSL -> RGB
        float c = (1 - Math.abs(2 * l - 1)) * s;
        float hp = ((h % 360) + 360) % 360 / 60f;
        float x = c * (1 - Math.abs(hp % 2 - 1));
        float r = 0, g = 0, b = 0;
        if (hp < 1) { r = c; g = x; } else if (hp < 2) { r = x; g = c; }
        else if (hp < 3) { g = c; b = x; } else if (hp < 4) { g = x; b = c; }
        else if (hp < 5) { r = x; b = c; } else { r = c; b = x; }
        float m = l - c / 2;
        int A = (int) (Math.max(0, Math.min(1, a)) * 255);
        return Color.argb(A, (int) ((r + m) * 255), (int) ((g + m) * 255), (int) ((b + m) * 255));
    }

    @Override
    protected void onDraw(Canvas cv) {
        long now = System.nanoTime();
        float dt = lastNanos == 0 ? 1 / 60f : Math.min(0.1f, (now - lastNanos) / 1e9f);
        lastNanos = now;
        t += 0.24f * speed * dt;               // 0.004*speed per 1/60 s, as in the mockup
        if (beatPending) { flash = 1; beatPending = false; }
        flash *= (float) Math.pow(0.9, dt * 60);

        int w = getWidth(), h = getHeight();
        cv.drawColor(Color.BLACK);
        float s = Math.min(w, h) / 300f;
        float VW = w / s, VH = h / s;
        cv.save();
        cv.scale(s, s);
        float[] hs = HUES[colorSet];
        if (front) drawFront(cv, hs, VW, VH); else drawDown(cv, hs, VW, VH);
        cv.restore();
        if (!front && flash > 0.05f) {
            solid.setColor(Color.argb((int) (flash * 0.12f * 255), 255, 255, 255));
            cv.drawRect(0, 0, w, h, solid);
        }
        postInvalidateOnAnimation();
    }

    private void drawDown(Canvas cv, float[] hs, float VW, float VH) {
        int n = Math.max(6, Math.round(VW / 50f));
        float gap = VW / n;
        float len = VH * 1.25f, bw = 42;
        for (int i = 0; i < n; i++) {
            float bx = gap * (i + 0.5f), ph = i * 1.3f;
            float ang = (float) Math.sin(t * 1.6f + ph) * 0.7f;
            float hue = hs[(i + (int) Math.floor(t * 0.6f)) % hs.length];
            float ex = bx + (float) Math.sin(ang) * len, ey = (float) Math.cos(ang) * len;
            float nx = (float) Math.cos(ang) * bw, ny = -(float) Math.sin(ang) * bw;
            float a = 0.18f + 0.35f * flash;
            add.setShader(new LinearGradient(bx, 0, ex, ey, hsla(hue, 1, .65f, a + .25f), hsla(hue, 1, .5f, 0), Shader.TileMode.CLAMP));
            path.reset();
            path.moveTo(bx - 3, 0); path.lineTo(bx + 3, 0); path.lineTo(ex + nx, ey + ny); path.lineTo(ex - nx, ey - ny); path.close();
            cv.drawPath(path, add);
            add.setShader(null);
            add.setColor(hsla(hue, 1, .8f, .9f));
            cv.drawCircle(bx, 2, 5, add);
        }
        float cx = VW / 2, cy = VH * 0.68f;
        for (int i = 0; i < 40; i++) {
            float a = dotA[i] + t * dotS[i];
            float px = cx + (float) Math.cos(a) * dotR[i] * VW / 300f, py = cy + (float) Math.sin(a) * dotR[i] * 0.35f;
            add.setColor(hsla(hs[i % hs.length], 1, .7f, .35f + .5f * flash));
            cv.drawCircle(px, py, 2.2f + flash * 2, add);
        }
    }

    private void drawFront(Canvas cv, float[] hs, float VW, float VH) {
        float[][] heads = {{0.18f, 0.22f}, {0.5f, 0.16f}, {0.82f, 0.22f}, {0.33f, 0.46f}, {0.67f, 0.46f}};
        float total = 0;
        for (int i = 0; i < heads.length; i++) {
            float px = heads[i][0] * VW, py = heads[i][1] * VH;
            float hue = hs[(i + (int) Math.floor(t * 0.5f)) % hs.length];
            float aim = Math.max(0, (float) Math.cos(t * 1.8f + i * 1.7f));
            float inten = (float) Math.pow(aim, 3) * 0.85f + 0.15f + flash * 0.6f;
            total += (float) Math.pow(aim, 6);
            float rot = t * 0.8f + i;
            int nr = 10;
            for (int k = 0; k < nr; k++) {
                float a = rot + k * 6.283f / nr;
                float L = 80 + inten * 260;
                float ex = px + (float) Math.cos(a) * L, ey = py + (float) Math.sin(a) * L;
                add.setShader(new LinearGradient(px, py, ex, ey, hsla(hue, 1, .7f, .22f * inten), hsla(hue, 1, .5f, 0), Shader.TileMode.CLAMP));
                path.reset();
                path.moveTo(px, py);
                path.lineTo(px + (float) Math.cos(a - 0.05f) * L, py + (float) Math.sin(a - 0.05f) * L);
                path.lineTo(px + (float) Math.cos(a + 0.05f) * L, py + (float) Math.sin(a + 0.05f) * L);
                path.close();
                cv.drawPath(path, add);
            }
            float R = 18 + inten * 70;
            add.setShader(new RadialGradient(px, py, R,
                    new int[]{Color.argb((int) (Math.min(1, 0.5f + inten) * 255), 255, 255, 255), hsla(hue, 1, .65f, .7f * inten), hsla(hue, 1, .5f, 0)},
                    new float[]{0, 0.25f, 1}, Shader.TileMode.CLAMP));
            cv.drawCircle(px, py, R, add);
            add.setShader(null);
            add.setColor(hsla(hue, 1, .92f, 1));
            cv.drawCircle(px, py, 6, add);
        }
        float wash = Math.min(0.25f, total * 0.06f + flash * 0.1f);
        add.setShader(null);
        add.setColor(Color.argb((int) (wash * 255), 255, 255, 255));
        cv.drawRect(0, 0, VW, VH, add);
    }
}
