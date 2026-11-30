package org.xbmc.kodi;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Canvas;
import android.graphics.Color;
import android.os.Bundle;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.View;
import android.view.WindowManager;

/** A test-only activity for the exact Java preview player from the packaged Kodi APK. */
public final class PreviewSurfaceTest extends Activity implements SurfaceHolder.Callback {
  private CinemaPreview preview;
  private SurfaceView background;

  @Override public void onCreate(Bundle state) {
    super.onCreate(state);
    getWindow().addFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN
        | WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
    getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN
        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
    background = new SurfaceView(this);
    background.setZOrderOnTop(true);
    background.getHolder().addCallback(this);
    setContentView(background);
    preview = new CinemaPreview(this);
  }

  @Override public void surfaceCreated(SurfaceHolder holder) {
    Canvas canvas = holder.lockCanvas();
    if (canvas != null) {
      canvas.drawColor(Color.rgb(18, 23, 36));
      holder.unlockCanvasAndPost(canvas);
    }
  }
  @Override public void surfaceChanged(SurfaceHolder holder, int format, int w, int h) {}
  @Override public void surfaceDestroyed(SurfaceHolder holder) {}

  @Override protected void onNewIntent(Intent intent) {
    super.onNewIntent(intent);
    String source = intent.getStringExtra("source");
    if (source == null) preview.stop();
    else preview.show(background, source, .615f, .093f, .35f, .35f);
  }
  @Override protected void onPause() {
    preview.stop();
    super.onPause();
  }
  @Override protected void onDestroy() {
    preview.destroy();
    super.onDestroy();
  }
}
