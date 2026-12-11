package id.bram.lampudisko;

import android.Manifest;
import android.app.Activity;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.HorizontalScrollView;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.TextView;
import android.widget.Toast;

import java.util.ArrayList;
import java.util.List;

public class MainActivity extends Activity {
    private DiscoView disco;
    private LinearLayout panel;
    private TextView badge, hint;
    private Button micBtn;
    private SharedPreferences prefs;
    private boolean micOn;
    private volatile boolean recording;
    private Thread micThread;
    private final List<Button> colorBtns = new ArrayList<>(), dirBtns = new ArrayList<>();

    private int dp(float v) { return (int) (v * getResources().getDisplayMetrics().density + 0.5f); }

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        WindowManager.LayoutParams lp = getWindow().getAttributes();
        lp.screenBrightness = 1f;
        getWindow().setAttributes(lp);
        prefs = getSharedPreferences("disko", MODE_PRIVATE);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.BLACK);
        disco = new DiscoView(this);
        disco.colorSet = prefs.getInt("color", 0);
        disco.speed = prefs.getInt("speed", 5);
        disco.front = prefs.getBoolean("front", true);
        root.addView(disco, new FrameLayout.LayoutParams(-1, -1));

        badge = new TextView(this);
        badge.setTextColor(Color.WHITE);
        badge.setTextSize(12);
        badge.setPadding(dp(10), dp(4), dp(10), dp(4));
        badge.setBackground(round(0x30FFFFFF, 14));
        FrameLayout.LayoutParams bl = new FrameLayout.LayoutParams(-2, -2, Gravity.TOP | Gravity.END);
        bl.setMargins(dp(12), dp(12), dp(12), dp(12));
        root.addView(badge, bl);

        hint = new TextView(this);
        hint.setText("Ketuk layar untuk sembunyikan / tampilkan menu");
        hint.setTextColor(0x99FFFFFF);
        hint.setTextSize(12);
        FrameLayout.LayoutParams hl = new FrameLayout.LayoutParams(-2, -2, Gravity.TOP | Gravity.START);
        hl.setMargins(dp(12), dp(14), dp(12), dp(12));
        root.addView(hint, hl);

        panel = buildPanel();
        root.addView(panel, new FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM));

        disco.setOnClickListener(v -> togglePanel());
        setContentView(root);
        updateBadge();
        hideSystemBars();
    }

    private GradientDrawable round(int color, int radiusDp) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(color);
        g.setCornerRadius(dp(radiusDp));
        return g;
    }

    private Button chip(String text) {
        Button bt = new Button(this);
        bt.setText(text);
        bt.setAllCaps(false);
        bt.setTextColor(Color.WHITE);
        bt.setTextSize(13);
        bt.setMinHeight(0); bt.setMinimumHeight(0); bt.setMinWidth(0); bt.setMinimumWidth(0);
        bt.setPadding(dp(14), dp(8), dp(14), dp(8));
        return bt;
    }

    private void styleChip(Button bt, boolean on) {
        GradientDrawable g = round(on ? 0xFF3A3A44 : 0xFF181818, 8);
        g.setStroke(dp(1), on ? 0xFFBBBBBB : 0xFF555555);
        bt.setBackground(g);
    }

    private TextView label(String s) {
        TextView tv = new TextView(this);
        tv.setText(s);
        tv.setTextColor(0xFFAAAAAA);
        tv.setTextSize(13);
        tv.setPadding(0, dp(6), 0, dp(4));
        return tv;
    }

    private LinearLayout row() {
        LinearLayout r = new LinearLayout(this);
        r.setOrientation(LinearLayout.HORIZONTAL);
        return r;
    }

    private LinearLayout.LayoutParams gapLp() {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(-2, -2);
        p.setMargins(0, 0, dp(6), 0);
        return p;
    }

    private LinearLayout buildPanel() {
        LinearLayout p = new LinearLayout(this);
        p.setOrientation(LinearLayout.VERTICAL);
        p.setBackgroundColor(0xE6111111);
        p.setPadding(dp(16), dp(10), dp(16), dp(16));

        p.addView(label("Arah sorot"));
        LinearLayout dr = row();
        String[] dirs = {"Ke depan", "Ke bawah"};
        for (int i = 0; i < 2; i++) {
            final boolean f = i == 0;
            Button bt = chip(dirs[i]);
            bt.setOnClickListener(v -> { disco.front = f; prefs.edit().putBoolean("front", f).apply(); refreshChips(); });
            dirBtns.add(bt);
            dr.addView(bt, gapLp());
        }
        p.addView(dr);

        LinearLayout sr = row();
        sr.setGravity(Gravity.CENTER_VERTICAL);
        TextView sl = label("Kecepatan");
        sr.addView(sl, new LinearLayout.LayoutParams(dp(84), -2));
        SeekBar sb = new SeekBar(this);
        sb.setMax(9);
        sb.setProgress(disco.speed - 1);
        TextView sv = new TextView(this);
        sv.setTextColor(Color.WHITE);
        sv.setText(String.valueOf(disco.speed));
        sb.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            public void onProgressChanged(SeekBar s, int v, boolean u) {
                disco.speed = v + 1; sv.setText(String.valueOf(v + 1));
                prefs.edit().putInt("speed", v + 1).apply();
            }
            public void onStartTrackingTouch(SeekBar s) {}
            public void onStopTrackingTouch(SeekBar s) {}
        });
        sr.addView(sb, new LinearLayout.LayoutParams(0, -2, 1));
        sr.addView(sv, new LinearLayout.LayoutParams(dp(24), -2));
        p.addView(sr);

        p.addView(label("Warna"));
        HorizontalScrollView hs = new HorizontalScrollView(this);
        hs.setHorizontalScrollBarEnabled(false);
        LinearLayout cr = row();
        for (int i = 0; i < DiscoView.COLOR_NAMES.length; i++) {
            final int idx = i;
            Button bt = chip(DiscoView.COLOR_NAMES[i]);
            bt.setOnClickListener(v -> { disco.colorSet = idx; prefs.edit().putInt("color", idx).apply(); refreshChips(); });
            colorBtns.add(bt);
            cr.addView(bt, gapLp());
        }
        hs.addView(cr);
        p.addView(hs);

        micBtn = chip("");
        micBtn.setOnClickListener(v -> toggleMic());
        LinearLayout.LayoutParams ml = new LinearLayout.LayoutParams(-1, -2);
        ml.setMargins(0, dp(12), 0, 0);
        p.addView(micBtn, ml);
        refreshChips();
        return p;
    }

    private void refreshChips() {
        for (int i = 0; i < colorBtns.size(); i++) styleChip(colorBtns.get(i), i == disco.colorSet);
        styleChip(dirBtns.get(0), disco.front);
        styleChip(dirBtns.get(1), !disco.front);
        micBtn.setText("Ikut irama musik: " + (micOn ? "nyala" : "mati"));
        styleChip(micBtn, micOn);
    }

    private void updateBadge() {
        badge.setText(micOn ? "Mendengarkan musik" : "Mode: otomatis");
    }

    private void togglePanel() {
        boolean show = panel.getVisibility() != View.VISIBLE;
        panel.setVisibility(show ? View.VISIBLE : View.GONE);
        hint.setVisibility(show ? View.VISIBLE : View.GONE);
        badge.setVisibility(show ? View.VISIBLE : View.GONE);
        hideSystemBars();
    }

    private void toggleMic() {
        if (micOn) { stopMic(); micOn = false; }
        else {
            if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 1);
                return;
            }
            micOn = startMic();
        }
        refreshChips(); updateBadge();
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] res) {
        if (code == 1 && res.length > 0 && res[0] == PackageManager.PERMISSION_GRANTED) {
            micOn = startMic();
        } else {
            Toast.makeText(this, "Izin mikrofon dibutuhkan agar lampu ikut irama musik", Toast.LENGTH_LONG).show();
        }
        refreshChips(); updateBadge();
    }

    private boolean startMic() {
        final int rate = 44100;
        int min = AudioRecord.getMinBufferSize(rate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
        if (min <= 0) return false;
        final AudioRecord rec;
        try {
            rec = new AudioRecord(MediaRecorder.AudioSource.MIC, rate, AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT, Math.max(min, 4096) * 2);
            if (rec.getState() != AudioRecord.STATE_INITIALIZED) { rec.release(); return false; }
            rec.startRecording();
        } catch (Exception e) { return false; }
        recording = true;
        micThread = new Thread(() -> {
            short[] buf = new short[1024];
            double[] hist = new double[43];
            int hi = 0, filled = 0;
            long last = 0;
            while (recording) {
                int n = rec.read(buf, 0, buf.length);
                if (n <= 0) continue;
                double e = 0;
                for (int i = 0; i < n; i++) e += (double) buf[i] * buf[i];
                e /= n;
                double avg = 0;
                for (int i = 0; i < filled; i++) avg += hist[i];
                avg = filled > 0 ? avg / filled : e;
                long now = System.currentTimeMillis();
                // beat = energy spike above the recent average, not too quiet, at most ~4 per second
                if (filled > 10 && e > avg * 1.45 && e > 2.0e5 && now - last > 230) {
                    last = now;
                    disco.beat();
                }
                hist[hi] = e; hi = (hi + 1) % hist.length; if (filled < hist.length) filled++;
            }
            try { rec.stop(); } catch (Exception ignored) {}
            rec.release();
        }, "mic");
        micThread.start();
        return true;
    }

    private void stopMic() {
        recording = false;
        micThread = null;
    }

    private void hideSystemBars() {
        getWindow().getDecorView().setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY | View.SYSTEM_UI_FLAG_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                        | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN);
    }

    @Override
    public void onWindowFocusChanged(boolean f) {
        super.onWindowFocusChanged(f);
        if (f) hideSystemBars();
    }

    @Override
    protected void onPause() {
        super.onPause();
        if (micOn) stopMic();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (micOn && checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
            micOn = startMic();
            refreshChips(); updateBadge();
        }
    }
}
