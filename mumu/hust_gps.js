'use strict';

Java.perform(() => {
    if (globalThis.routeBluetoothCompat === true) {
        const Bluetooth = Java.use('android.bluetooth.BluetoothAdapter');
        Bluetooth.isEnabled.implementation = function () { return true; };
        Bluetooth.getState.implementation = function () { return 12; };
        Bluetooth.enable.implementation = function () { return true; };
        const Advertiser = Java.use('android.bluetooth.le.BluetoothLeAdvertiser');
        const testAdvertiser = Java.retain(Advertiser.$new(Bluetooth.getDefaultAdapter()));
        Bluetooth.getBluetoothLeAdvertiser.implementation = function () { return testAdvertiser; };
        for (const overload of Advertiser.startAdvertising.overloads) {
            overload.implementation = function () {
                const callback = arguments[arguments.length - 1];
                const settings = arguments[0];
                if (callback) {
                    const pending = Java.retain(callback);
                    const saved = Java.retain(settings);
                    Java.scheduleOnMainThread(() => {
                        try { pending.onStartSuccess(saved); }
                        finally { pending.$dispose(); saved.$dispose(); }
                    });
                }
            };
        }
        for (const overload of Advertiser.stopAdvertising.overloads) {
            overload.implementation = function () {};
        }
    }
    const activityName = 'net.crigh.cgsport.mysport_.ExerciseActivity';
    let factory;
    for (const loader of Java.enumerateClassLoadersSync()) {
        try {
            const candidate = Java.ClassFactory.get(loader);
            candidate.use(activityName);
            factory = candidate;
            break;
        } catch (_) {}
    }
    if (!factory) throw new Error('The exercise activity was not found in this process.');

    const Exercise = factory.use(activityName);
    const Client = factory.use('com.amap.api.location.AMapLocationClient');
    const Modes = factory.use('com.amap.api.location.AMapLocationClientOption$AMapLocationMode');
    const activate = Exercise.activate.overload('com.amap.api.maps.LocationSource$OnLocationChangedListener');
    const setOptions = Client.setLocationOption.overload('com.amap.api.location.AMapLocationClientOption');
    let exerciseThread = null;
    activate.implementation = function (listener) {
        exerciseThread = Process.getCurrentThreadId();
        try {
            return activate.call(this, listener);
        } finally {
            exerciseThread = null;
        }
    };
    setOptions.implementation = function (options) {
        if (exerciseThread === Process.getCurrentThreadId() && options) {
            options.setLocationMode(Modes.Device_Sensors.value);
            options.setNeedAddress(false);
            send({mode: 'Device_Sensors'});
        }
        return setOptions.call(this, options);
    };
    rpc.exports.uiSnapshot = function () {
        return new Promise((resolve, reject) => {
            let expired = false;
            const timer = setTimeout(() => { expired = true; reject(new Error('UI thread unavailable')); }, 1500);
            Java.performNow(() => Java.scheduleOnMainThread(() => {
                if (expired) return;
                try {
                    const View = Java.use('android.view.View');
                    const Group = Java.use('android.view.ViewGroup');
                    const Text = Java.use('android.widget.TextView');
                    const Edit = Java.use('android.widget.EditText');
                    const Web = Java.use('android.webkit.WebView');
                    const Rect = Java.use('android.graphics.Rect');
                    const Windows = Java.use('android.view.WindowManagerGlobal');
                    const App = Java.use('android.app.ActivityThread').currentApplication();
                    const pkg = App.getPackageName().toString();
                    const views = Windows.getInstance().mViews.value;
                    let root = null;
                    let focused = -1;
                    for (let i=views.size()-1; i>=0; i--) {
                        const candidate = Java.cast(views.get(i), View);
                        if (candidate.hasWindowFocus() && candidate.isShown() && candidate.getWindowVisibility()===0) { focused=i; break; }
                    }
                    // A non-focusable popup can sit above the focused activity.
                    if(focused>=0) for(let i=views.size()-1;i>=focused;i--) {
                        const candidate=Java.cast(views.get(i),View);
                        if(candidate.isShown() && candidate.getWindowVisibility()===0) { root=candidate;break; }
                    }
                    if (!root) { clearTimeout(timer); resolve('<hierarchy/>'); return; }
                    const escape = value => String(value).replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, '')
                        .replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
                    let count=0, fallback=false;
                    const deadline=Date.now()+400;
                    function walk(value,clip,depth) {
                        if (++count>3000 || depth>60 || Date.now()>deadline) throw new Error('UI tree budget exceeded');
                        const v=Java.cast(value,View);
                        if (!v.isShown() || v.getVisibility()!==0 || !v.getGlobalVisibleRect(Rect.$new())) return '';
                        const xy=Java.array('int',[0,0]); v.getLocationOnScreen(xy);
                        const box=[Math.max(clip[0],xy[0]),Math.max(clip[1],xy[1]),
                            Math.min(clip[2],xy[0]+v.getWidth()),Math.min(clip[3],xy[1]+v.getHeight())];
                        if (box[2]<=box[0] || box[3]<=box[1]) return '';
                        let id='', text='', description='';
                        try { if(v.getId()>0) id=v.getResources().getResourceName(v.getId()).toString(); } catch (_) {}
                        // Editable fields may contain credentials. Never read their contents or descriptions.
                        if (!Edit.class.isInstance(v)) {
                            if(Text.class.isInstance(v)) text=Java.cast(v,Text).getText().toString().slice(0,512);
                            const desc=v.getContentDescription(); if(desc) description=desc.toString().slice(0,512);
                        }
                        if(Web.class.isInstance(v) || v.getClass().getName().toString().includes('AndroidComposeView')) fallback=true;
                        let result='<node package="'+escape(pkg)+'" text="'+escape(text)+'" content-desc="'+escape(description)
                            +'" resource-id="'+escape(id)+'" clickable="'+v.isClickable()+'" enabled="'+v.isEnabled()
                            +'" visible-to-user="true" bounds="['+box[0]+','+box[1]+']['+box[2]+','+box[3]+']">';
                        if(Group.class.isInstance(v)) {
                            const group=Java.cast(v,Group);
                            for(let i=0;i<group.getChildCount();i++) result+=walk(group.getChildAt(i),box,depth+1);
                        }
                        return result+'</node>';
                    }
                    const body=walk(root,[-100000,-100000,100000,100000],0);
                    clearTimeout(timer);
                    resolve('<hierarchy'+(fallback?' fallback="accessibility"':'')+'>'+body+'</hierarchy>');
                } catch (error) { clearTimeout(timer); reject(error); }
            }));
        });
    };
    send({ready: true});
});
