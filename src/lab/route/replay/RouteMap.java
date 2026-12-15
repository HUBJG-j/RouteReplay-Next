package lab.route.replay;

import android.content.Context;
import android.graphics.*;
import android.net.http.HttpResponseCache;
import android.os.SystemClock;
import android.util.LruCache;
import android.view.*;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

final class RouteMap extends View {
    private static final double MERCATOR_LIMIT = 85.05112878;
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.FILTER_BITMAP_FLAG);
    private final RectF tileRect = new RectF();
    private final LruCache<String, Bitmap> tiles = new LruCache<String, Bitmap>(18 * 1024 * 1024) {
        @Override protected int sizeOf(String key, Bitmap value) { return value.getByteCount(); }
    };
    private final Set<String> loading = new HashSet<>();
    private final LruCache<String, Long> retryAfter = new LruCache<>(96);
    private final ExecutorService downloads = Executors.newFixedThreadPool(3);
    private final Consumer<Route.Point> onPoint;
    private final GestureDetector gestures;
    private final ScaleGestureDetector pinch;
    private final float density;
    private double centerX = 0.5, centerY = 0.5, zoom = 2;
    private List<Route.Point> route;
    private Route.Point device;
    private Route.Sample runStart;
    private boolean closeRoute, multitouch, closed;
    private int gesturesVersion;

    RouteMap(Context context, List<Route.Point> route, Consumer<Route.Point> onPoint) {
        super(context);
        this.route = route;
        this.onPoint = onPoint;
        density = getResources().getDisplayMetrics().density;
        setContentDescription("路线地图，拖动平移，双指缩放，轻触添加路线点");
        gestures = new GestureDetector(context, new GestureDetector.SimpleOnGestureListener() {
            @Override public boolean onDown(MotionEvent event) { return true; }
            @Override public boolean onScroll(MotionEvent start, MotionEvent current, float dx, float dy) {
                if (!multitouch) {
                    centerX = wrap(centerX + dx / worldPixels());
                    centerY = clamp(centerY + dy / worldPixels(), 0, 1);
                    invalidate();
                }
                return true;
            }
            @Override public boolean onSingleTapUp(MotionEvent event) {
                if (!multitouch) {
                    performClick();
                    onPoint.accept(coordinateAt(event.getX(), event.getY()));
                }
                return true;
            }
        });
        pinch = new ScaleGestureDetector(context, new ScaleGestureDetector.SimpleOnScaleGestureListener() {
            @Override public boolean onScale(ScaleGestureDetector detector) {
                zoomBy(Math.log(detector.getScaleFactor()) / Math.log(2), detector.getFocusX(), detector.getFocusY());
                return true;
            }
        });
        pinch.setQuickScaleEnabled(false);
    }

    void center(Route.Point point, double level) {
        centerX = wrap((point.lon + 180) / 360);
        centerY = mercatorY(point.lat);
        zoom = clamp(level, 2, 19);
        invalidate();
    }

    void showDevice(Route.Point point) { device = point; invalidate(); }
    void showRunStart(Route.Sample point) { runStart=point; invalidate(); }
    void closeRoute(boolean value) { closeRoute = value; invalidate(); }
    int interactionVersion() { return gesturesVersion; }
    double zoomLevel() { return zoom; }
    Route.Point centerPoint() { return coordinateAt(getWidth() / 2f, getHeight() / 2f); }

    void zoomBy(int steps) {
        gesturesVersion++;
        zoomBy(steps, getWidth() / 2f, getHeight() / 2f);
    }

    private void zoomBy(double steps, float x, float y) {
        if (!Double.isFinite(steps)) return;
        double before = worldPixels();
        zoom = clamp(zoom + steps, 2, 19);
        double shift = 1 / before - 1 / worldPixels();
        centerX = wrap(centerX + (x - getWidth() / 2.0) * shift);
        centerY = clamp(centerY + (y - getHeight() / 2.0) * shift, 0, 1);
        invalidate();
    }

    private double worldPixels() { return 240 * density * Math.pow(2, zoom); }
    private static double clamp(double v, double min, double max) { return Math.max(min, Math.min(max, v)); }
    private static double wrap(double v) { return v - Math.floor(v); }
    private static double mercatorY(double lat) {
        double rad = Math.toRadians(clamp(lat, -MERCATOR_LIMIT, MERCATOR_LIMIT));
        return (1 - Math.log(Math.tan(Math.PI / 4 + rad / 2)) / Math.PI) / 2;
    }

    private Route.Point coordinateAt(float x, float y) {
        double px = wrap(centerX + (x - getWidth() / 2.0) / worldPixels());
        double py = clamp(centerY + (y - getHeight() / 2.0) / worldPixels(), 0, 1);
        return new Route.Point(Math.toDegrees(Math.atan(Math.sinh(Math.PI * (1 - 2 * py)))), px * 360 - 180);
    }

    private float x(Route.Point p) {
        double delta = (p.lon + 180) / 360 - centerX;
        return (float) (getWidth() / 2.0 + (delta - Math.floor(delta + .5)) * worldPixels());
    }

    private float y(Route.Point p) {
        return (float) (getHeight() / 2.0 + (mercatorY(p.lat) - centerY) * worldPixels());
    }

    @Override protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        canvas.drawColor(0xffdce9ee);
        drawTiles(canvas);
        drawRoute(canvas);
        if (device != null) {
            paint.setColor(0x454285f4);
            canvas.drawCircle(x(device), y(device), 13 * density, paint);
            paint.setColor(Color.WHITE);
            canvas.drawCircle(x(device), y(device), 7 * density, paint);
            paint.setColor(0xff2969d3);
            canvas.drawCircle(x(device), y(device), 5 * density, paint);
        }
        if(runStart!=null) {
            float sx=x(runStart.point), sy=y(runStart.point);
            double angle=Math.toRadians(runStart.bearing);
            paint.setColor(0xffe06d16); paint.setStrokeWidth(3*density);
            canvas.drawCircle(sx,sy,6*density,paint);
            float ex=sx+(float)Math.sin(angle)*24*density;
            float ey=sy-(float)Math.cos(angle)*24*density;
            canvas.drawLine(sx,sy,ex,ey,paint);
            for(double turn:new double[]{-0.55,0.55}) {
                canvas.drawLine(ex,ey,ex-(float)Math.sin(angle+turn)*10*density,
                    ey+(float)Math.cos(angle+turn)*10*density,paint);
            }
            paint.setTextSize(12*density);
            canvas.drawText("本次起点",sx+9*density,sy-9*density,paint);
        }
    }

    private void drawTiles(Canvas canvas) {
        int z = (int)Math.round(zoom), count = 1 << z;
        double size = worldPixels() / count;
        double left = centerX * count - getWidth() / (2 * size);
        double top = centerY * count - getHeight() / (2 * size);
        int visible = 0;
        paint.setColor(Color.WHITE);
        for (int row = Math.max(0, (int)Math.floor(top)); row < count && row < top + getHeight() / size; row++) {
            for (int col = (int)Math.floor(left); col < left + getWidth() / size; col++) {
                int wrapped = Math.floorMod(col, count);
                String key = z + "/" + wrapped + "/" + row;
                Bitmap bitmap = tiles.get(key);
                if (bitmap == null) {
                    requestTile(key);
                } else {
                    float x = (float)((col - left) * size), y = (float)((row - top) * size);
                    tileRect.set(x, y, x + (float)size, y + (float)size);
                    canvas.drawBitmap(bitmap, null, tileRect, paint);
                    visible++;
                }
            }
        }
        if (visible == 0) {
            paint.setTextSize(14 * density);
            paint.setColor(0xff355568);
            canvas.drawText(loading.isEmpty() ? "底图暂不可用，请检查网络" : "正在加载地图…",
                12 * density, 24 * density, paint);
        }
    }

    private void drawRoute(Canvas canvas) {
        paint.setStrokeWidth(4 * density);
        paint.setStrokeCap(Paint.Cap.ROUND);
        paint.setColor(0xff007c76);
        for (int i = 1; i < route.size(); i++) {
            Route.Point a = route.get(i - 1), b = route.get(i);
            line(canvas, a, b);
        }
        if (closeRoute && route.size() >= 3) {
            paint.setPathEffect(new DashPathEffect(new float[]{6*density, 5*density}, 0));
            line(canvas, route.get(route.size() - 1), route.get(0));
            paint.setPathEffect(null);
        }
        for (int i = 0; i < route.size(); i++) {
            Route.Point point = route.get(i);
            float x = x(point), y = y(point);
            if (x < -20 || x > getWidth() + 20 || y < -20 || y > getHeight() + 20) continue;
            paint.setColor(Color.WHITE);
            canvas.drawCircle(x, y, 7 * density, paint);
            paint.setColor(i == 0 ? 0xff166233 : 0xff007c76);
            canvas.drawCircle(x, y, 5 * density, paint);
        }
    }

    private void line(Canvas canvas, Route.Point a, Route.Point b) {
        float start = x(a), end = x(b);
        double width = worldPixels();
        if (Math.abs(start - end) <= width / 2) canvas.drawLine(start, y(a), end, y(b), paint);
    }

    private void requestTile(String key) {
        if (closed || loading.size() >= 18 || loading.contains(key)) return;
        Long retry = retryAfter.get(key);
        if (retry != null && retry > SystemClock.elapsedRealtime()) return;
        loading.add(key);
        downloads.execute(() -> {
            Bitmap bitmap = fetchTile(key);
            post(() -> {
                if (closed) return;
                loading.remove(key);
                if (bitmap != null) tiles.put(key, bitmap);
                else retryAfter.put(key, SystemClock.elapsedRealtime() + 30_000);
                invalidate();
            });
        });
    }

    private static synchronized void ensureCache(Context context) throws IOException {
        if (HttpResponseCache.getInstalled() == null) {
            HttpResponseCache.install(new File(context.getCacheDir(), "osm-http"), 40L * 1024 * 1024);
        }
    }

    private Bitmap fetchTile(String key) {
        HttpURLConnection connection = null;
        try {
            ensureCache(getContext());
            connection = (HttpURLConnection)new URL("https://tile.openstreetmap.org/" + key + ".png").openConnection();
            connection.setConnectTimeout(5000);
            connection.setReadTimeout(7000);
            connection.setRequestProperty("User-Agent", "RouteReplayLab/0.3 (Android route editor)");
            if (connection.getResponseCode() != 200) return null;
            try (InputStream stream = connection.getInputStream()) {
                return BitmapFactory.decodeStream(stream);
            }
        } catch (IOException e) {
            return null;
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    @Override public boolean onTouchEvent(MotionEvent event) {
        int action = event.getActionMasked();
        if (action == MotionEvent.ACTION_DOWN) {
            gesturesVersion++;
            multitouch = false;
            getParent().requestDisallowInterceptTouchEvent(true);
        }
        if (action == MotionEvent.ACTION_POINTER_DOWN) multitouch = true;
        pinch.onTouchEvent(event);
        gestures.onTouchEvent(event);
        if (action == MotionEvent.ACTION_UP || action == MotionEvent.ACTION_CANCEL) {
            getParent().requestDisallowInterceptTouchEvent(false);
        }
        return true;
    }

    @Override public boolean performClick() { super.performClick(); return true; }

    void close() {
        closed = true;
        downloads.shutdownNow();
    }
}
