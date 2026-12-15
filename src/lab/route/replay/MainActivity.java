package lab.route.replay;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.*;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.location.*;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.text.InputType;
import android.text.Editable;
import android.text.TextWatcher;
import android.util.Xml;
import android.view.*;
import android.widget.*;
import org.xmlpull.v1.XmlPullParser;
import java.io.*;
import java.util.*;

public final class MainActivity extends Activity {
    private final ArrayList<Route.Point> points = new ArrayList<>();
    private final Handler ui = new Handler(Looper.getMainLooper());
    private EditText pace, km, deviation, acceleration;
    private TextView speedRecommendation;
    private RadioGroup mode;
    private RadioButton loop;
    private CheckBox mumu, randomStart, accelerate, orientationSync, autoExercise, fastAuto;
    private Spinner direction;
    private TextView counts, message, anchorText;
    private RouteMap map;
    private Route.Point home;
    private boolean initialLocationStarted;
    private boolean restoreReady;
    private Runnable gpsFallback;
    private LocationListener fixListener;
    private LocationManager lm;
    private final Runnable refresh = new Runnable() {
        public void run() {
            String current=ReplayService.status;
            if(!current.contentEquals(message.getText())) message.setText(current);
            ui.postDelayed(this, 500);
        }
    };

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        lm=getSystemService(LocationManager.class);
        ScrollView scroll=new ScrollView(this);
        scroll.setBackgroundColor(0xfff2f6fa);
        scroll.setFillViewport(true);
        LinearLayout form=new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        form.setPadding(dp(16),dp(12),dp(16),dp(16));
        scroll.addView(form);
        setContentView(scroll);
        scroll.setOnApplyWindowInsetsListener((v,i)->{
            if (Build.VERSION.SDK_INT>=30) {
                android.graphics.Insets s=i.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                android.graphics.Insets ime=i.getInsets(WindowInsets.Type.ime());
                v.setPadding(s.left,s.top,s.right,Math.max(s.bottom,ime.bottom));
            }
            return i;
        });
        TextView title=label(form,"路线回放实验室",24);
        title.setTypeface(Typeface.DEFAULT,Typeface.BOLD);
        label(form,"拖动地图查看周边，双指缩放，点按地图添加路线点。",14);
        LinearLayout row=row(form);
        button(row,"回到当前位置",this::locate);
        button(row,"输入经纬度",this::coordinate);
        anchorText=label(form,"",13);
        map=new RouteMap(this, points, this::push);
        form.addView(map,new LinearLayout.LayoutParams(-1,dp(300)));
        TextView attribution=label(form,"© OpenStreetMap contributors",12);
        attribution.setGravity(Gravity.END);
        attribution.setOnClickListener(v->{
            try { startActivity(new Intent(Intent.ACTION_VIEW,Uri.parse("https://www.openstreetmap.org/copyright"))); }
            catch(ActivityNotFoundException e) { alert("https://www.openstreetmap.org/copyright"); }
        });
        row=row(form);
        button(row,"放大",()->map.zoomBy(1));
        button(row,"缩小",()->map.zoomBy(-1));
        button(row,"撤销",()->{ if(!points.isEmpty()) points.remove(points.size()-1); changed(); });
        button(form,"默认跑道 · 西操场 / 主操场 / 东操场",this::selectPreset);
        row=row(form);
        button(row,"导入 GPX",()-> {
            Intent pick=new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("*/*").addCategory(Intent.CATEGORY_OPENABLE);
            startActivityForResult(pick,12);
        });
        button(row,"点位清单",()->listPoints());
        button(row,"清空路线",()->new AlertDialog.Builder(this).setMessage("清空全部路线点？")
            .setNegativeButton("取消",null).setPositiveButton("清空",(d,w)->{points.clear();changed();}).show());
        mode=new RadioGroup(this);
        mode.setOrientation(LinearLayout.HORIZONTAL);
        loop=new RadioButton(this); loop.setId(View.generateViewId()); loop.setText("成环（尾点接首点）");
        RadioButton back=new RadioButton(this); back.setId(View.generateViewId()); back.setText("来回（原路折返）");
        mode.addView(loop); mode.addView(back); form.addView(mode); loop.setChecked(true);
        mode.setOnCheckedChangeListener((g,id)->changed());
        label(form,"成环方向",13);
        direction=new Spinner(this);
        ArrayAdapter<String> directions=new ArrayAdapter<>(this,android.R.layout.simple_spinner_item,
            new String[]{"按选点顺序","顺时针","逆时针"});
        directions.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        direction.setAdapter(directions); form.addView(direction);
        button(form,"行进方向与设备朝向说明",()->alert("顺逆时针控制沿路线移动的方向。MuMu 模式另有“同步 MuMu 姿态”实验选项，需要 0.6 电脑中继。\n\n开启后，电脑中继尝试让 GPS 报告的朝向和传感器输出使用同一转向曲线，并同步磁场及转动角速度。设备按屏幕朝上、顶部朝前模拟；转向约用 0.4 秒平滑过渡。\n\n此功能本轮未做运行测试，默认关闭，尚未验证第三方最终接收结果。陀螺仪本身提供角速度，绝对朝向还依赖磁场或旋转向量。"));
        direction.setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener() {
            public void onItemSelected(AdapterView<?> parent,View view,int position,long id) { changed(); }
            public void onNothingSelected(AdapterView<?> parent) {}
        });
        randomStart=new CheckBox(this); randomStart.setText("随机起点（每次从路线上的不同位置开始）");
        form.addView(randomStart);
        counts=label(form,"",14);
        km=field(form,"目标公里数","3.0",decimal());
        deviation=field(form,"每次路线偏移上限（米，0 为不偏移）","0",decimal());
        pace=field(form,"目标配速（分:秒 / 公里）","6:00",InputType.TYPE_CLASS_DATETIME | InputType.TYPE_DATETIME_VARIATION_TIME);
        speedRecommendation=label(form,"",13);
        pace.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence text,int start,int count,int after) {}
            @Override public void onTextChanged(CharSequence text,int start,int before,int count) { recommendSpeed(); }
            @Override public void afterTextChanged(Editable value) {}
        });
        accelerate=new CheckBox(this); accelerate.setText("启用起跑加速（从 0 平滑升速）");
        form.addView(accelerate);
        acceleration=field(form,"起跑加速时长（秒）","6",decimal());
        accelerate.setOnCheckedChangeListener((button,checked)->acceleration.setEnabled(checked));
        label(form,"加速阶段可低于最低速度；稳定段在区间内补偿，保持整段平均配速。",12);
        mumu=new CheckBox(this);
        mumu.setText("使用 MuMu 内置定位（需启动电脑端中继）");
        form.addView(mumu);
        orientationSync=new CheckBox(this);
        orientationSync.setText("同步 MuMu 姿态（实验，需 0.6 电脑端）");
        form.addView(orientationSync);
        autoExercise=new CheckBox(this);
        autoExercise.setText("自动开始运动并结束提交（可选，需 0.7 电脑端）");
        form.addView(autoExercise);
        fastAuto=new CheckBox(this);
        fastAuto.setText("快速一键（更快读取页面，起跑加速最多 2 秒）");
        form.addView(fastAuto);
        autoExercise.setOnCheckedChangeListener((button,checked)->fastAuto.setEnabled(checked && mumu.isChecked()));
        label(form,"一键流程：先设置本次起点 → 等待页面加载并起跑 → 回放 → 结束并确认。请先自行登录，等待电脑端两项 Ready。",12);
        mumu.setOnCheckedChangeListener((button,checked)->{orientationSync.setEnabled(checked);autoExercise.setEnabled(checked);fastAuto.setEnabled(checked && autoExercise.isChecked());});
        button(form,"一键启动（定位 → 起跑 → 结束确认）",()->{
            if(!autoExercise.isChecked() || !mumu.isChecked()) { alert("请先勾选 MuMu 内置定位和“自动开始运动并结束提交”。"); return; }
            start();
        });
        button(form,"MuMu 模式 · 完整启用方法",this::mumuHelp);
        row=row(form);
        button(row,"开始回放",()->start());
        button(row,"停止",()->stopService(new Intent(this,ReplayService.class)));
        button(form,"打开开发者选项 · 选择模拟位置信息应用",()->{
            try { startActivity(new Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS)); }
            catch (ActivityNotFoundException e) { alert("请在系统设置中打开开发者选项"); }
        });
        message=label(form,ReplayService.status,15);
        android.content.SharedPreferences data=getPreferences(MODE_PRIVATE);
        km.setText(data.getString("km","3.0")); pace.setText(data.getString("pace","6:00"));
        deviation.setText(data.getString("deviation","0"));
        acceleration.setText(data.getString("acceleration","6"));
        accelerate.setChecked(data.getBoolean("accelerate",true));
        acceleration.setEnabled(accelerate.isChecked());
        randomStart.setChecked(data.getBoolean("randomStart",false));
        direction.setSelection(Math.max(0,Math.min(2,data.getInt("direction",0))));
        recommendSpeed();
        mumu.setChecked(data.getBoolean("mumu",false));
        orientationSync.setChecked(data.getBoolean("orientationSync",false));
        orientationSync.setEnabled(mumu.isChecked());
        autoExercise.setChecked(data.getBoolean("autoExercise",false));
        autoExercise.setEnabled(mumu.isChecked());
        fastAuto.setChecked(data.getBoolean("fastAuto",true));
        fastAuto.setEnabled(mumu.isChecked() && autoExercise.isChecked());
        if (!data.getBoolean("loop",true)) back.setChecked(true);
        String saved=data.getString("points","");
        if (!saved.isEmpty()) {
            for (String pair : saved.split(";")) {
                try { String[] xy=pair.split(","); points.add(new Route.Point(Double.parseDouble(xy[0]),Double.parseDouble(xy[1]))); }
                catch (RuntimeException ignored) { }
            }
        }
        if (!data.contains("points")) {
            points.addAll(TrackPresets.points(TrackPresets.DEFAULT));
            loop.setChecked(true);
        }
        if (data.contains("lat")) {
            try {
                Route.Point center=new Route.Point(Double.parseDouble(data.getString("lat","")),Double.parseDouble(data.getString("lon","")));
                map.center(center,data.getFloat("mapZoom",17));
            }
            catch (RuntimeException ignored) { }
        } else if (!points.isEmpty()) map.center(points.get(0),17);
        restoreReady=true;
        changed();
    }

    @Override protected void onStart() {
        super.onStart();
        ui.removeCallbacks(refresh);
        ui.post(refresh);
        if (initialLocationStarted || ReplayService.running) return;
        initialLocationStarted=true;
        if (canLocate()) requestFix(false);
        else if (!getPreferences(MODE_PRIVATE).getBoolean("mapPermissionAsked",false)) {
            getPreferences(MODE_PRIVATE).edit().putBoolean("mapPermissionAsked",true).apply();
            askLocation(22);
        }
    }
    @Override protected void onStop() { ui.removeCallbacks(refresh); cancelFix(); save(); super.onStop(); }
    @Override protected void onDestroy() { map.close(); super.onDestroy(); }
    private int dp(float n) { return Math.round(getResources().getDisplayMetrics().density*n); }
    private static String fmt(String f,Object... x) { return String.format(Locale.US,f,x); }
    private static int decimal() { return InputType.TYPE_CLASS_NUMBER|InputType.TYPE_NUMBER_FLAG_DECIMAL; }
    private TextView label(LinearLayout parent,String value,int size) {
        TextView v=new TextView(this); v.setText(value); v.setTextSize(size); v.setTextColor(0xff18324b);
        v.setPadding(0,dp(5),0,dp(5)); parent.addView(v); return v;
    }
    private LinearLayout row(LinearLayout p) { LinearLayout r=new LinearLayout(this); p.addView(r); return r; }
    private void button(LinearLayout p,String title,Runnable action) {
        Button b=new Button(this); b.setAllCaps(false); b.setText(title); b.setTextColor(0xff113757);
        b.setBackgroundTintList(ColorStateList.valueOf(0xffd8e7f7));
        if(p.getOrientation()==LinearLayout.HORIZONTAL) {
            LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,-2,1); lp.setMargins(dp(2),0,dp(2),0); p.addView(b,lp);
        } else p.addView(b);
        b.setOnClickListener(v->action.run());
    }
    private EditText field(LinearLayout p,String caption,String value,int input) {
        label(p,caption,13);
        EditText t=new EditText(this); t.setSingleLine(); t.setInputType(input); t.setText(value); p.addView(t); return t;
    }
    private void alert(String msg) { new AlertDialog.Builder(this).setMessage(msg).setPositiveButton("确定",null).show(); }
    private void mumuHelp() {
        new AlertDialog.Builder(this).setTitle("启用 MuMu 内置定位")
            .setMessage("此模式需要 Windows 电脑端中继，APK 不能自行启动电脑进程。\n\n"
                +"首次安装：\n1. 将完整 ZIP 解压到电脑，双击 Start.cmd。\n2. 选择已适配的 MuMu Android 12 实例，点击“安装两款 APK”。\n3. 打开本应用并允许精确定位；体育应用需自行登录。\n\n"
                +"每次使用：\n1. 打开体育应用，停留在首页。\n2. 在电脑启动窗口点击“启动全部”，等待两项组件均 Ready。\n3. 进入体育应用的起跑页面。\n4. 回到本应用，选择路线和参数，勾选 MuMu 内置定位，再点“开始回放”。\n\n"
                +"结束：先在本应用停止回放，再在电脑点击“停止全部”，等待清理完成。\n\n"
                +"连接失败时，请确认实例一致、电脑端已 Ready，且没有同时运行旧版中继。体育应用重启后，先停止回放，再重新启动电脑端两项组件。完整说明在 ZIP 的“安装与使用”文档。")
            .setPositiveButton("知道了",null).show();
    }
    private void changed() {
        if(!restoreReady) return;
        anchorText.setText(fixListener!=null ? "正在获取当前位置…" : home==null
            ? "可浏览地图，或允许定位以查看当前位置"
            : fmt("设备位置  %.5f, %.5f",home.lat,home.lon));
        String s=points.size()+" 个点";
        try { s+=fmt("  ·  每轮 %.3f km",new Route(points,loop.isChecked()).length/1000); }
        catch (IllegalArgumentException ignored) { }
        counts.setText(s); map.closeRoute(loop.isChecked());
        if(direction!=null) direction.setEnabled(loop.isChecked());
    }
    private void save() {
        if(!restoreReady) return;
        StringBuilder data=new StringBuilder();
        for(Route.Point p:points) data.append(p.lat).append(',').append(p.lon).append(';');
        SharedPreferences.Editor e=getPreferences(MODE_PRIVATE).edit().putString("points",data.toString())
            .putBoolean("loop",loop.isChecked()).putString("km",km.getText().toString())
            .putString("pace",pace.getText().toString()).putBoolean("mumu",mumu.isChecked());
        e.putString("deviation",deviation.getText().toString());
        e.putBoolean("randomStart",randomStart.isChecked()).putInt("direction",direction.getSelectedItemPosition())
            .putBoolean("accelerate",accelerate.isChecked()).putString("acceleration",acceleration.getText().toString());
        e.putBoolean("orientationSync",orientationSync.isChecked());
        e.putBoolean("autoExercise",autoExercise.isChecked());
        e.putBoolean("fastAuto",fastAuto.isChecked());
        Route.Point center=map.centerPoint();
        e.putString("lat",String.valueOf(center.lat)).putString("lon",String.valueOf(center.lon))
            .putFloat("mapZoom",(float)map.zoomLevel());
        e.apply();
    }
    private void push(Route.Point point) {
        if(points.size()>=Route.LIMIT) { alert("路线最多可包含 "+Route.LIMIT+" 个点"); return; }
        points.add(point); changed();
    }
    private void selectPreset() {
        if (ReplayService.running) { alert("请先停止回放，再切换默认跑道"); return; }
        new AlertDialog.Builder(this).setTitle("默认跑道（约 400 米 / 圈）")
            .setItems(TrackPresets.NAMES,(dialog,index)->{
                Runnable load=()->{
                    cancelFix();
                    points.clear(); points.addAll(TrackPresets.points(index));
                    loop.setChecked(true);
                    double lat=0,lon=0;
                    for (Route.Point p:points) { lat+=p.lat; lon+=p.lon; }
                    map.center(new Route.Point(lat/points.size(),lon/points.size()),18);
                    changed(); save();
                };
                if(points.isEmpty()) load.run();
                else new AlertDialog.Builder(this).setMessage("用"+TrackPresets.NAMES[index]+"替换当前路线，并切换为成环模式？")
                    .setNegativeButton("取消",null).setPositiveButton("使用",(d,w)->load.run()).show();
            }).setNegativeButton("取消",null).show();
    }
    private void coordinate() {
        LinearLayout frame=new LinearLayout(this); frame.setOrientation(1); frame.setPadding(dp(20),0,dp(20),0);
        Route.Point pref=points.isEmpty() ? home : points.get(points.size()-1);
        int signed=decimal()|InputType.TYPE_NUMBER_FLAG_SIGNED;
        EditText lat=field(frame,"纬度",pref==null?"":fmt("%.7f",pref.lat),signed);
        EditText lon=field(frame,"经度",pref==null?"":fmt("%.7f",pref.lon),signed);
        AlertDialog d=new AlertDialog.Builder(this).setTitle("添加经纬度").setView(frame)
            .setNegativeButton("取消",null).setPositiveButton("添加",null).create();
        d.setOnShowListener(unused->d.getButton(-1).setOnClickListener(v->{
            try {
                Route.Point point=new Route.Point(parse(lat),parse(lon));
                if(points.size()<Route.LIMIT) map.center(point,17);
                push(point);
                d.dismiss();
            }
            catch (IllegalArgumentException e) { lat.setError("请检查经纬度"); }
        }));
        d.show();
    }
    private void listPoints() {
        if (points.isEmpty()) { alert("还没有路线点"); return; }
        int n=Math.min(points.size(),200);
        String[] names=new String[n+(n<points.size()?1:0)];
        for(int i=0;i<n;i++) names[i]=fmt("%d.  %.6f, %.6f",i+1,points.get(i).lat,points.get(i).lon);
        if(n<points.size()) names[n]="其余 "+(points.size()-n)+" 个点已保留";
        new AlertDialog.Builder(this).setTitle("路线点（轻触可移除）").setItems(names,(dlg,i)->{
            if(i<n) new AlertDialog.Builder(this).setMessage("移除第 "+(i+1)+" 个点？").setNegativeButton("取消",null)
                .setPositiveButton("移除",(a,b)->{points.remove(i);changed();}).show();
        }).setNegativeButton("关闭",null).show();
    }
    private static double parse(EditText input) { return Double.parseDouble(input.getText().toString().trim()); }
    private void recommendSpeed() {
        try {
            Route.Pace plan=Route.Pace.fromPace(secondsPerKm());
            int fast=(int)Math.round(1000/plan.max), slow=(int)Math.round(1000/plan.min);
            speedRecommendation.setText(fmt("自动配速区间 %d:%02d–%d:%02d / km",fast/60,fast%60,slow/60,slow%60));
        } catch(IllegalArgumentException e) {
            speedRecommendation.setText("输入有效配速后显示推荐区间，例如 6:00");
        }
    }
    private double secondsPerKm() {
        String[] a=pace.getText().toString().trim().split(":",-1);
        if(a.length!=2 || !a[0].matches("[0-9]{1,3}") || !a[1].matches("[0-5][0-9]"))
            throw new IllegalArgumentException("配速格式为 分:秒，例如 6:00");
        int s=Integer.parseInt(a[0])*60+Integer.parseInt(a[1]);
        if(s<36 || s>3600) throw new IllegalArgumentException("配速范围为 0:36–60:00 / 公里");
        return s;
    }
    private boolean precise() { return checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)==PackageManager.PERMISSION_GRANTED; }
    private boolean canLocate() { return precise() || checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION)==PackageManager.PERMISSION_GRANTED; }
    private void askLocation(int request) {
        requestPermissions(new String[]{Manifest.permission.ACCESS_FINE_LOCATION,Manifest.permission.ACCESS_COARSE_LOCATION},request);
    }
    private void locate() {
        if (ReplayService.running) { alert("请先停止回放，再读取当前位置"); return; }
        if (canLocate()) requestFix(true); else askLocation(20);
    }
    private void cancelFix() {
        if(fixListener!=null) { lm.removeUpdates(fixListener); fixListener=null; }
        if(gpsFallback!=null) { ui.removeCallbacks(gpsFallback); gpsFallback=null; }
    }
    private static boolean real(Location l) {
        return l!=null && !(Build.VERSION.SDK_INT>=31 ? l.isMock() : l.isFromMockProvider());
    }
    private void requestFix(boolean interactive) {
        cancelFix();
        final int version=map.interactionVersion();
        final float accuracyLimit=precise()?100:5000;
        try {
            Location best=null;
            for(String provider:lm.getProviders(true)) {
                Location l;
                try { l=lm.getLastKnownLocation(provider); }
                catch(SecurityException e) { continue; }
                if(real(l) && l.hasAccuracy() && l.getAccuracy()<=accuracyLimit
                    && SystemClock.elapsedRealtimeNanos()-l.getElapsedRealtimeNanos()<120_000_000_000L
                    && (best==null || l.getAccuracy()<best.getAccuracy())) best=l;
            }
            if(best!=null) { acceptFix(best,version); return; }
            fixListener=new LocationListener() {
                @Override public void onLocationChanged(Location l) {
                    if(fixListener==this && real(l) && l.hasAccuracy() && l.getAccuracy()<=accuracyLimit) acceptFix(l,version);
                }
                @Override public void onProviderEnabled(String p) {}
                @Override public void onProviderDisabled(String p) {}
                @Override public void onStatusChanged(String p,int s,Bundle b) {}
            };
            int providers=0;
            for(String p:lm.getProviders(true)) {
                if (LocationManager.PASSIVE_PROVIDER.equals(p) || (!precise() && LocationManager.GPS_PROVIDER.equals(p))) continue;
                try { lm.requestLocationUpdates(p,500L,0,fixListener); providers++; }
                catch(SecurityException ignored) { }
            }
            if(providers==0) {
                cancelFix();
                changed();
                if(interactive) alert("系统定位未打开，请打开定位或手填首点");
                return;
            }
            changed();
            gpsFallback=()->{
                cancelFix(); changed();
                if(interactive) Toast.makeText(this,"暂未取得当前位置，可以手动输入首点",Toast.LENGTH_LONG).show();
            };
            ui.postDelayed(gpsFallback,20000);
        } catch (SecurityException | IllegalArgumentException e) {
            cancelFix();
            changed();
            if(interactive) alert("无法读取当前位置，请检查系统定位权限");
        }
    }
    private void acceptFix(Location l,int version) {
        cancelFix();
        if (!ReplayService.running) {
            home=new Route.Point(l.getLatitude(),l.getLongitude());
            map.showDevice(home);
            if (map.interactionVersion()==version) map.center(home,l.getAccuracy()>100 ? 13 : 17);
        }
        changed();
    }
    @Override public void onRequestPermissionsResult(int req,String[] permissions,int[] results) {
        super.onRequestPermissionsResult(req,permissions,results);
        if(req==20 || req==22) {
            if(canLocate() && !ReplayService.running) requestFix(req==20);
            else if(req==20) alert("请允许定位以查看当前位置");
        }
        if(req==21) {
            if(precise()) start(); else alert("请授予精确位置权限");
        }
    }
    private void start() {
        if(ReplayService.running) { alert("正在回放。请先停止再更换路线或参数。"); return; }
        try {
            List<Route.Point> runPoints=Route.varied(points,parse(deviation));
            Route route=new Route(runPoints,loop.isChecked(),loop.isChecked()?direction.getSelectedItemPosition():0,randomStart.isChecked());
            if(route.length<1) throw new IllegalArgumentException("每轮至少需要 1 米，请拉开路线点");
            double distance=parse(km)*1000;
            if(!(distance>=1 && distance<=500000)) throw new IllegalArgumentException("目标距离范围为 0.001–500 km");
            Route.Pace plan=Route.Pace.fromPace(secondsPerKm());
            if(!precise()) { askLocation(21); return; }
            cancelFix();
            save();
            ReplayService.starting=new ReplayService.Plan(route,plan,distance,mumu.isChecked(),accelerate.isChecked()?parse(acceleration):0,orientationSync.isChecked(),autoExercise.isChecked(),fastAuto.isChecked());
            map.showRunStart(route.at(0));
            startForegroundService(new Intent(this,ReplayService.class));
        } catch(NumberFormatException e) { alert("请检查公里数和速度区间"); }
        catch(IllegalArgumentException | IllegalStateException | SecurityException e) { alert(e.getMessage()); }
    }
    @Override protected void onActivityResult(int req,int result,Intent data) {
        super.onActivityResult(req,result,data);
        if(req!=12 || result!=RESULT_OK || data==null || data.getData()==null) return;
        android.net.Uri file=data.getData();
        new Thread(()->{
            try(InputStream in=getContentResolver().openInputStream(file)) {
                if(in==null) throw new IOException("未能打开文件");
                ArrayList<Route.Point> parsed=readGpx(in);
                runOnUiThread(()->{
                    if(isFinishing() || isDestroyed()) return;
                    new AlertDialog.Builder(this).setMessage("用 GPX 的 "+parsed.size()+" 个点替换当前路线？")
                        .setNegativeButton("取消",null).setPositiveButton("导入",(a,b)->{
                            cancelFix(); points.clear(); points.addAll(parsed); map.center(points.get(0),17); changed();
                        }).show();
                });
            } catch(Exception e) { runOnUiThread(()->{ if(!isFinishing()&&!isDestroyed()) alert("GPX 导入失败："+e.getMessage()); }); }
        },"gpx-reader").start();
    }
    private static ArrayList<Route.Point> readGpx(InputStream in) throws Exception {
        XmlPullParser p=Xml.newPullParser();
        p.setFeature(XmlPullParser.FEATURE_PROCESS_DOCDECL,false);
        p.setInput(in,null);
        ArrayList<Route.Point> points=new ArrayList<>();
        boolean seenRoot=false;
        String pointTag=null;
        int part=0;
        for(int token=p.nextToken();token!=XmlPullParser.END_DOCUMENT;token=p.nextToken()) {
            if(token==XmlPullParser.DOCDECL) throw new IOException("不支持带有 DTD 的文件");
            if(token!=XmlPullParser.START_TAG) continue;
            String name=p.getName();
            if(!seenRoot) { if(!"gpx".equals(name)) throw new IOException("文件不是 GPX"); seenRoot=true; }
            if("trkseg".equals(name)||"rte".equals(name)) part++;
            if("trkpt".equals(name)||"rtept".equals(name)) {
                if (pointTag==null) pointTag=name;
                if(!pointTag.equals(name) || part>1) throw new IOException("请选择仅包含一条连续轨迹或路线的 GPX");
                if(points.size()>=Route.LIMIT) throw new IOException("路线点过多");
                String lat=p.getAttributeValue(null,"lat"), lon=p.getAttributeValue(null,"lon");
                if(lat==null||lon==null) throw new IOException("定位点缺少经纬度");
                points.add(new Route.Point(Double.parseDouble(lat),Double.parseDouble(lon)));
            }
        }
        new Route(points,false);
        return points;
    }
}
