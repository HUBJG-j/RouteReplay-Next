package lab.route.replay;
import android.app.Activity;
import android.content.*;
import android.os.Bundle;
import android.util.Base64;
import android.widget.TextView;
import org.json.*;
import java.io.*;
import java.util.*;
import java.util.zip.GZIPInputStream;
import java.nio.charset.StandardCharsets;

public final class DesktopActivity extends Activity {
    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        TextView text=new TextView(this); text.setText("正在接收电脑端参数…"); setContentView(text);
        try {
            String job=getIntent().getStringExtra("job");
            if("STOP".equals(getIntent().getStringExtra("command"))) {
                JSONObject previous=DesktopState.read(this);
                if(!previous.optString("job").equals(job)) throw new IllegalStateException("Job id mismatch");
                stopService(new Intent(this,ReplayService.class));
                DesktopState.acknowledgeStop(this,job); finish(); return;
            }
            String encoded=getIntent().getStringExtra("config");
            if(encoded==null || encoded.length()>24000) throw new IllegalArgumentException("Desktop configuration too large");
            ByteArrayOutputStream out=new ByteArrayOutputStream();
            try(InputStream in=new GZIPInputStream(new ByteArrayInputStream(Base64.decode(encoded,Base64.DEFAULT)))) {
                byte[] buffer=new byte[4096]; int n;
                while((n=in.read(buffer))!=-1) {
                    out.write(buffer,0,n);
                    if(out.size()>300000) throw new IllegalArgumentException("Desktop configuration too large");
                }
            }
            JSONObject data=new JSONObject(new String(out.toByteArray(),StandardCharsets.UTF_8));
            JSONArray raw=data.getJSONArray("points");
            if(raw.length()<2 || raw.length()>2000) throw new IllegalArgumentException("Route requires 2–2000 points");
            List<Route.Point> points=new ArrayList<>();
            for(int i=0;i<raw.length();i++) { JSONArray p=raw.getJSONArray(i); points.add(new Route.Point(p.getDouble(0),p.getDouble(1))); }
            double deviation=data.getDouble("deviation"), km=data.getDouble("km"), pace=data.getDouble("pace_seconds");
            double ramp=data.getDouble("ramp"); int direction=data.getInt("direction");
            if(!Double.isFinite(km) || km<.001 || km>500 || !Double.isFinite(pace) || pace<36 || pace>3600
                || !Double.isFinite(ramp) || ramp<0 || ramp>60 || direction<0 || direction>2)
                throw new IllegalArgumentException("Invalid distance, pace, acceleration or direction");
            boolean loop=data.getBoolean("loop");
            Route route=new Route(Route.varied(points,deviation),loop,loop?direction:0,data.getBoolean("random_start"));
            if(route.length<1) throw new IllegalArgumentException("Route is shorter than 1 meter");
            Route.Pace speed=Route.Pace.fromPace(pace);
            ReplayService.Plan plan=new ReplayService.Plan(route,speed,km*1000,true,ramp,
                data.getBoolean("orientation"),data.getBoolean("automatic"),data.getBoolean("fast"));
            if(DesktopState.begin(this,job)) {
                ReplayService.starting=plan;
                startForegroundService(new Intent(this,ReplayService.class));
            }
            finish();
        } catch(Exception e) {
            DesktopState.reject(this,getIntent().getStringExtra("job"),e.getMessage()==null?e.getClass().getSimpleName():e.getMessage());
            text.setText("电脑端启动未完成："+e.getMessage());
        }
    }
}
