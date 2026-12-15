package lab.route.replay;

import android.app.*;
import android.content.*;
import android.location.*;
import android.os.*;
import android.util.Log;
import java.io.*;
import java.net.Socket;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.Locale;

public final class ReplayService extends Service {
    private static final String GPS=LocationManager.GPS_PROVIDER;
    private static final String STOP="lab.route.replay.STOP";
    private static final int MUMU_PORT=17331;
    static volatile boolean running;
    static volatile String status="等待开始";
    static Plan starting;

    static final class Plan {
        final Route route;
        final Route.Pace pace;
        final Route.Motion motion;
        final double meters, seconds, period;
        final boolean mumu, orientation, automatic, fast;
        Plan(Route route,Route.Pace pace,double meters,boolean mumu) {
            this(route,pace,meters,mumu,0);
        }
        Plan(Route route,Route.Pace pace,double meters,boolean mumu,double rampSeconds) {
            this(route,pace,meters,mumu,rampSeconds,false);
        }
        Plan(Route route,Route.Pace pace,double meters,boolean mumu,double rampSeconds,boolean orientation) {
            this(route,pace,meters,mumu,rampSeconds,orientation,false);
        }
        Plan(Route route,Route.Pace pace,double meters,boolean mumu,double rampSeconds,boolean orientation,boolean automatic) {
            this(route,pace,meters,mumu,rampSeconds,orientation,automatic,false);
        }
        Plan(Route route,Route.Pace pace,double meters,boolean mumu,double rampSeconds,boolean orientation,boolean automatic,boolean fast) {
            this.route=route; this.pace=pace; this.meters=meters;
            this.fast=mumu && automatic && fast;
            motion=new Route.Motion(pace,meters,this.fast?Math.min(2,rampSeconds):rampSeconds);
            seconds=motion.seconds; period=motion.period;
            this.mumu=mumu;
            this.orientation=mumu && orientation;
            this.automatic=mumu && automatic;
        }
    }

    private final Handler worker=new Handler(Looper.getMainLooper());
    private LocationManager lm;
    private NotificationManager notifications;
    private boolean provider;
    private volatile boolean done, stopped;
    private boolean automaticRun;
    private Socket relay;
    private Thread relayThread;
    private LocationListener gpsListener;
    private long startTime, lastNotify;
    private Plan active;

    @Override public void onCreate() {
        super.onCreate();
        lm=getSystemService(LocationManager.class);
        notifications=getSystemService(NotificationManager.class);
        NotificationChannel channel=new NotificationChannel("replay","路线回放",NotificationManager.IMPORTANCE_LOW);
        notifications.createNotificationChannel(channel);
        worker.post(new Runnable() {
            @Override public void run() {
                DesktopState.update(ReplayService.this,"running",status);
                worker.postDelayed(this,2000);
            }
        });
    }
    private Notification notice(String caption) {
        int flags=PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT;
        PendingIntent open=PendingIntent.getActivity(this,0,new Intent(this,MainActivity.class),flags);
        PendingIntent stop=PendingIntent.getService(this,1,new Intent(this,ReplayService.class).setAction(STOP),flags);
        return new Notification.Builder(this,"replay").setContentTitle("路线回放实验室")
            .setContentText(caption).setSmallIcon(android.R.drawable.ic_menu_mylocation)
            .setContentIntent(open).setOngoing(true)
            .addAction(new Notification.Action.Builder(null,"停止回放",stop).build()).build();
    }
    @Override public int onStartCommand(Intent intent,int flags,int id) {
        if(intent!=null && STOP.equals(intent.getAction())) {
            stopSelf();
            return START_NOT_STICKY;
        }
        if(running) return START_NOT_STICKY;
        Plan next=starting;
        starting=null;
        try {
            startForeground(1,notice("准备回放"));
            if(next==null) { stopSelf(); return START_NOT_STICKY; }
            boolean enabled=Build.VERSION.SDK_INT>=28 ? lm.isLocationEnabled()
                : lm.isProviderEnabled(GPS) || lm.isProviderEnabled(LocationManager.NETWORK_PROVIDER);
            if(!enabled) { fail("请打开系统定位",null); return START_NOT_STICKY; }
            if(next.mumu) {
                automaticRun=next.automatic;
                gpsListener=new LocationListener() {
                    @Override public void onLocationChanged(Location point) {}
                    @Override public void onProviderEnabled(String provider) {}
                    @Override public void onProviderDisabled(String provider) {}
                    @Override public void onStatusChanged(String provider,int state,Bundle data) {}
                };
                lm.requestLocationUpdates(GPS,500,0,gpsListener);
                relay=new Socket();
                running=true;
                status="正在连接电脑端中继…";
                final Socket connection=relay;
                relayThread=new Thread(()->replayThroughMumu(next,connection),"mumu-replay");
                relayThread.start();
                return START_NOT_STICKY;
            }
            lm.addTestProvider(GPS,false,true,false,false,true,true,true,
                Criteria.POWER_HIGH,Criteria.ACCURACY_FINE);
            provider=true;
            lm.setTestProviderEnabled(GPS,true);
            active=next;
            running=true;
            done=false;
            startTime=SystemClock.elapsedRealtimeNanos();
            tick.run();
        } catch(SecurityException e) { fail("请在开发者选项中将本应用设为模拟位置信息应用，并允许精确定位",e); }
        catch(RuntimeException e) { fail("无法启动回放："+e.getMessage(),e); }
        return START_NOT_STICKY;
    }
    private void replayThroughMumu(Plan plan,Socket connection) {
        boolean connected=false;
        try (Socket socket=connection) {
            socket.connect(new InetSocketAddress("127.0.0.1",MUMU_PORT),3500);
            socket.setSoTimeout(plan.automatic?20000:4500);
            socket.setTcpNoDelay(true);
            OutputStream output=socket.getOutputStream();
            BufferedReader input=new BufferedReader(new InputStreamReader(socket.getInputStream(),StandardCharsets.US_ASCII));
            String greeting=plan.automatic ? (plan.fast ? (plan.orientation?"ROUTE/4 AUTO 1 FAST\n":"ROUTE/4 AUTO 0 FAST\n") : (plan.orientation?"ROUTE/3 AUTO 1\n":"ROUTE/3 AUTO 0\n"))
                : (plan.orientation?"ROUTE/2 ORIENTATION\n":"ROUTE/1\n");
            output.write(greeting.getBytes(StandardCharsets.US_ASCII));
            expectAck(input);
            connected=true;
            if(plan.automatic) {
                Route.Sample first=plan.route.at(0);
                status="正在设置本次起点，尚未起跑…";
                String prepare=String.format(Locale.US,"PREPARE %.9f %.9f 0 %.3f\n",first.point.lat,first.point.lon,first.bearing);
                output.write(prepare.getBytes(StandardCharsets.US_ASCII));
                expectAck(input,240000);
                if(stopped) return;
                socket.setSoTimeout(4500);
            }
            long started=SystemClock.elapsedRealtimeNanos();
            double nextNotify=0;
            while(!stopped) {
                double now=(SystemClock.elapsedRealtimeNanos()-started)/1e9;
                double elapsed=Math.min(plan.seconds,now);
                boolean finished=elapsed==plan.seconds;
                double traveled=plan.motion.distance(elapsed);
                double speed=reportedSpeed(plan.motion,elapsed);
                Route.Sample point=plan.route.at(traveled);
                String line=String.format(Locale.US,"FIX %.9f %.9f %.5f %.3f\n",
                    point.point.lat,point.point.lon,speed,point.bearing);
                output.write(line.getBytes(StandardCharsets.US_ASCII));
                expectAck(input);
                if(stopped) return;
                if(finished) {
                    status=plan.automatic?"距离已完成，正在自动结束并确认…":String.format(Locale.US,"已完成 %.3f km",plan.meters/1000);
                    Log.i("RouteReplay",status+" (MuMu GNSS)");
                    Thread.sleep(900);
                    if(plan.automatic) socket.setSoTimeout(20000);
                    output.write("END\n".getBytes(StandardCharsets.US_ASCII));
                    expectAck(input,plan.automatic?120000:4500);
                    status=plan.automatic?"已确认结束，提交结果请在原应用查看":status;
                    DesktopState.update(this,"complete",status);
                    done=true;
                    stopSelf();
                    return;
                }
                status=String.format(Locale.US,"%s%.3f / %.3f km  ·  %.2f km/h",elapsed<plan.motion.rampSeconds?"起跑加速 · ":"",traveled/1000,plan.meters/1000,speed*3.6);
                if(elapsed>=nextNotify) {
                    notifications.notify(1,notice(status));
                    nextNotify=elapsed+3;
                }
                double next=Math.min(plan.seconds,Math.floor(elapsed+0.002)+1);
                long waitNanos=started+Math.round(next*1e9)-SystemClock.elapsedRealtimeNanos();
                long delay=(waitNanos+999_999)/1_000_000;
                if(delay>0) Thread.sleep(delay);
            }
        } catch(IOException | InterruptedException | RuntimeException e) {
            if(!stopped) fail(plan.automatic && connected ? "一键运动已停止："+e.getMessage()+"。请检查原应用状态。" : connected ? "MuMu 中继中断，请检查电脑端窗口，再查看“完整启用方法”"
                : "未连接 MuMu 中继：请在电脑运行 Start.cmd，点击“启动全部”并等待 Ready。快速一键需更新并重启 0.7.1 电脑端。详见“完整启用方法”。",e);
        }
    }

    private void expectAck(BufferedReader input) throws IOException { expectAck(input,4500); }
    private void expectAck(BufferedReader input,long maximumMillis) throws IOException {
        long deadline=SystemClock.elapsedRealtime()+maximumMillis;
        while(SystemClock.elapsedRealtime()<=deadline) {
            String reply=input.readLine();
            if("OK".equals(reply)) return;
            if(reply!=null && reply.startsWith("WAIT ")) {
                status=autoPhase(reply.substring(5));
                notifications.notify(1,notice(status));
                continue;
            }
            if(reply!=null && reply.startsWith("ERR ")) throw new IOException(autoError(reply.substring(4)));
            throw new IOException("电脑端未确认操作，请更新并重启 0.7.1 中继");
        }
        throw new IOException("等待自动操作超时");
    }
    private static String autoPhase(String phase) {
        switch(phase) {
            case "POSITION": return "设置起点定位，等待生效…";
            case "OPEN_APP": return "等待体育应用加载…";
            case "START_EXERCISE": return "等待并点击“开始锻炼”…";
            case "EXTRACURRICULAR": return "等待并点击“开始课外锻炼”…";
            case "FREE": return "等待并点击“自由运动”…";
            case "RUN_MALE": return "等待并点击“跑步-男生”…";
            case "RUNNING": return "等待进入“运动中”，尚未开始移动…";
            case "STOP": return "距离已完成，点击右侧结束按钮…";
            case "CONFIRM_END": return "等待并点击“确认结束”…";
            case "VERIFY_END": return "已点击确认，等待结束页面…";
            default: return "正在等待自动操作…";
        }
    }
    private static String autoError(String code) {
        if(code.equals("AUTO_DATA_INVALID")) return "原应用提示运动数据无效，已停止；请保留报错并核对原应用，不会自动重跑或再次提交";
        if(code.equals("AUTO_UNEXPECTED_WORKOUT")) return "导航期间检测到运动页面，已停止重复点击，请手动核对";
        if(code.startsWith("AUTO_NAVIGATION_STUCK_")) return "点击后页面仍未跳转，三次尝试后已停止："+autoPhase(code.substring(22));
        if(code.equals("AUTO_COMPAT_NOT_READY")) return "兼容辅助未就绪，请在 0.7 电脑端等待两项 Ready";
        if(code.equals("AUTO_LOGIN_REQUIRED")) return "请先自行登录体育应用";
        if(code.equals("AUTO_EXISTING_WORKOUT")) return "已有运动未处理，不会自动接管";
        if(code.equals("AUTO_END_UNCONFIRMED")) return "已点击确认，但结束结果不明，不会重复点击";
        if(code.equals("AUTO_APP_REJECTED")) return "原应用提示操作或提交失败，请手动查看";
        if(code.equals("AUTO_TARGET_RESTARTED")) return "原应用进程已重启，请手动检查运动状态";
        if(code.equals("AUTO_AMBIGUOUS_CONTROL")) return "发现多个同名控件，已停止自动点击";
        if(code.equals("AUTO_UI_UNAVAILABLE") || code.equals("AUTO_BAD_UI")) return "无法读取原应用页面，请检查模拟器连接";
        if(code.equals("AUTO_TIMEOUT_HOME")) return "等待体育应用首页超时，请先回到“开始锻炼”入口";
        if(code.equals("AUTO_TIMEOUT_RUNNING")) return "运动页未就绪或运动计时未开始";
        if(code.startsWith("AUTO_TIMEOUT_")) return "页面未能及时出现："+autoPhase(code.substring(13));
        return "自动操作未完成（"+code+"）";
    }

    private static double reportedSpeed(Route.Motion motion,double elapsed) {
        double speed=motion.speed(elapsed);
        if(elapsed<motion.rampSeconds) return Math.round(speed*10_000)/10_000.0;
        Route.Pace pace=motion.steady;
        // MuMu carries four decimal places. The sampled AMap SDK truncates to two.
        double low=Math.ceil(pace.min*10_000-1e-9)/10_000;
        double high=Math.floor(pace.max*10_000+1e-9)/10_000;
        double sdkLow=Math.ceil(pace.min*100-1e-9)/100+0.0001;
        if(sdkLow<=high) low=Math.max(low,sdkLow);
        if(low>high) return speed;
        return Math.max(low,Math.min(high,Math.round(speed*10_000)/10_000.0));
    }
    private final Runnable tick=new Runnable() {
        @Override public void run() {
            try {
                long now=SystemClock.elapsedRealtimeNanos();
                double real=(now-startTime)/1_000_000_000.0;
                double elapsed=Math.min(real,active.seconds);
                boolean end=real>=active.seconds;
                double traveled=active.motion.distance(elapsed);
                Route.Sample s=active.route.at(traveled);
                double speed=active.motion.speed(elapsed);
                Location point=new Location(GPS);
                point.setLatitude(s.point.lat);
                point.setLongitude(s.point.lon);
                point.setBearing((float)s.bearing);
                point.setSpeed((float)speed);
                point.setAccuracy(5);
                point.setTime(System.currentTimeMillis());
                point.setElapsedRealtimeNanos(now);
                lm.setTestProviderLocation(GPS,point);
                if(end) {
                    done=true;
                    status=String.format(Locale.US,"已完成 %.3f km",traveled/1000);
                    DesktopState.update(ReplayService.this,"complete",status);
                    Log.i("RouteReplay",status);
                    worker.postDelayed(()->stopSelf(),1000);
                } else {
                    status=String.format(Locale.US,"%s%.3f / %.3f km  ·  %.2f km/h",elapsed<active.motion.rampSeconds?"起跑加速 · ":"",traveled/1000,active.meters/1000,speed*3.6);
                    if(now-lastNotify>=3_000_000_000L) {
                        notifications.notify(1,notice(status));
                        lastNotify=now;
                    }
                    double next=Math.min(active.seconds,Math.floor(real)+1);
                    worker.postDelayed(this,Math.max(1,(long)Math.ceil((next-real)*1000)));
                }
            } catch(RuntimeException e) { fail("回放中断："+e.getMessage(),e); }
        }
    };
    private void fail(String text,Throwable e) {
        status=text;
        DesktopState.update(this,"failed",status);
        done=true;
        if(e==null) Log.w("RouteReplay",text); else Log.w("RouteReplay",text,e);
        stopSelf();
    }
    @Override public void onDestroy() {
        stopped=true;
        if(relay!=null) {
            try { relay.close(); } catch(IOException e) { Log.w("RouteReplay","Closing relay",e); }
        }
        if(relayThread!=null) relayThread.interrupt();
        if(gpsListener!=null) lm.removeUpdates(gpsListener);
        worker.removeCallbacksAndMessages(null);
        if(provider) {
            try { lm.removeTestProvider(GPS); }
            catch (RuntimeException e) {
                status+=" · 无法主动移除测试定位，请检查开发者选项";
                done=true;
                Log.w("RouteReplay","Unable to remove GPS test provider",e);
            }
            provider=false;
        }
        running=false;
        if(!done) status=automaticRun?"一键流程已取消；如原应用已起跑，请手动结束。已发出的点击无法撤销。":"回放已停止";
        DesktopState.update(this,"cancelled",status);
        stopForeground(STOP_FOREGROUND_REMOVE);
        super.onDestroy();
    }
    @Override public IBinder onBind(Intent i) { return null; }
}
