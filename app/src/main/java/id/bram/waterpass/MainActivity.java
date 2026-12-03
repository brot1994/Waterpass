package id.bram.waterpass;

import android.app.Activity;
import android.content.Context;
import android.content.SharedPreferences;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.media.AudioManager;
import android.media.ToneGenerator;
import android.os.Build;
import android.os.Bundle;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.view.View;
import android.view.Window;
import android.view.WindowManager;

public class MainActivity extends Activity implements SensorEventListener, LevelView.Listener {

    private SensorManager sm;
    private Sensor sensor;
    private LevelView view;
    private SharedPreferences prefs;
    private ToneGenerator tone;
    private Vibrator vib;

    // low-pass filtered gravity
    private final float[] g = new float[3];
    private boolean first = true;
    private boolean wasLevel = false;
    private long lastAlert = 0;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        Window w = getWindow();
        w.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        w.setStatusBarColor(0xFF111111);
        w.setNavigationBarColor(0xFF111111);

        prefs = getSharedPreferences("waterpass", MODE_PRIVATE);
        view = new LevelView(this, this);
        view.soundOn = prefs.getBoolean("sound", true);
        view.vibrateOn = prefs.getBoolean("vibrate", true);
        view.offX = prefs.getFloat("offX", 0f);
        view.offY = prefs.getFloat("offY", 0f);
        view.offEdge = prefs.getFloat("offEdge", 0f);
        view.calibrated = prefs.getBoolean("calibrated", false);
        setContentView(view);

        sm = (SensorManager) getSystemService(Context.SENSOR_SERVICE);
        sensor = sm.getDefaultSensor(Sensor.TYPE_GRAVITY);
        if (sensor == null) sensor = sm.getDefaultSensor(Sensor.TYPE_ACCELEROMETER);
        vib = (Vibrator) getSystemService(Context.VIBRATOR_SERVICE);
        try { tone = new ToneGenerator(AudioManager.STREAM_MUSIC, 80); } catch (Exception e) { tone = null; }
    }

    @Override
    protected void onResume() {
        super.onResume();
        first = true;
        if (sensor != null) sm.registerListener(this, sensor, SensorManager.SENSOR_DELAY_GAME);
    }

    @Override
    protected void onPause() {
        super.onPause();
        sm.unregisterListener(this);
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        if (tone != null) tone.release();
    }

    @Override
    public void onSensorChanged(SensorEvent e) {
        float a = first ? 1f : 0.15f;
        for (int i = 0; i < 3; i++) g[i] = g[i] + a * (e.values[i] - g[i]);
        first = false;
        view.update(g[0], g[1], g[2]);

        if (view.hold) return;
        boolean level = view.isLevel();
        long now = System.currentTimeMillis();
        if (level && !wasLevel && now - lastAlert > 800) {
            lastAlert = now;
            if (view.soundOn && tone != null) tone.startTone(ToneGenerator.TONE_PROP_BEEP, 120);
            if (view.vibrateOn && vib != null && vib.hasVibrator()) {
                if (Build.VERSION.SDK_INT >= 26) vib.vibrate(VibrationEffect.createOneShot(60, VibrationEffect.DEFAULT_AMPLITUDE));
                else vib.vibrate(60);
            }
        }
        wasLevel = level;
    }

    @Override
    public void onAccuracyChanged(Sensor s, int acc) { }

    // ---- LevelView.Listener ----
    @Override
    public void onSettingsChanged() {
        prefs.edit()
            .putBoolean("sound", view.soundOn)
            .putBoolean("vibrate", view.vibrateOn)
            .putFloat("offX", view.offX)
            .putFloat("offY", view.offY)
            .putFloat("offEdge", view.offEdge)
            .putBoolean("calibrated", view.calibrated)
            .apply();
    }
}
