package lab.route.replay;

import android.content.Context;
import android.content.SharedPreferences;
import org.json.JSONObject;

final class DesktopState {
    private static SharedPreferences prefs(Context c) { return c.getSharedPreferences("desktop-job",0); }
    static synchronized boolean begin(Context c,String job) {
        if(!job.matches("[a-f0-9]{32}")) throw new IllegalArgumentException("Invalid desktop job id");
        SharedPreferences p=prefs(c);
        if(job.equals(p.getString("job",""))) return false;
        if(ReplayService.running || active(p.getString("state","")))
            throw new IllegalStateException("Previous replay is active or interrupted; inspect and stop it first");
        if(!p.edit().putString("job",job).putString("state","starting").putString("message","准备启动")
            .putInt("pid",android.os.Process.myPid()).putLong("updated",System.currentTimeMillis()).commit())
            throw new IllegalStateException("Cannot save replay job");
        return true;
    }
    static boolean active(String state) { return state.equals("starting") || state.equals("running"); }
    static synchronized void reject(Context c,String job,String message) {
        if(job==null || !job.matches("[a-f0-9]{32}") || ReplayService.running) return;
        SharedPreferences p=prefs(c);
        if(active(p.getString("state",""))) return;
        p.edit().putString("job",job).putString("state","failed").putString("message",message)
            .putInt("pid",android.os.Process.myPid()).putLong("updated",System.currentTimeMillis()).commit();
    }
    static synchronized void update(Context c,String state,String message) {
        SharedPreferences p=prefs(c);
        if(!active(p.getString("state",""))) return;
        p.edit().putString("state",state).putString("message",message)
            .putLong("updated",System.currentTimeMillis()).commit();
    }
    static synchronized JSONObject read(Context c) {
        SharedPreferences p=prefs(c);
        JSONObject result=new JSONObject();
        try {
            String state=p.getString("state","idle");
            if(active(state) && p.getInt("pid",0)!=android.os.Process.myPid()) state="interrupted";
            result.put("job",p.getString("job","")); result.put("state",state);
            result.put("message",ReplayService.running?ReplayService.status:p.getString("message","等待电脑端启动"));
            result.put("updated",p.getLong("updated",0)); result.put("running",ReplayService.running);
        } catch(org.json.JSONException e) { throw new IllegalStateException(e); }
        return result;
    }
    static synchronized void acknowledgeStop(Context c,String job) {
        SharedPreferences p=prefs(c);
        if(!job.equals(p.getString("job",""))) throw new IllegalStateException("Job id mismatch");
        if(!ReplayService.running) p.edit().putString("state","cancelled").putString("message","已取消；请自行核对原应用运动状态")
            .putLong("updated",System.currentTimeMillis()).commit();
    }
}
