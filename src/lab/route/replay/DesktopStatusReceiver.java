package lab.route.replay;
import android.content.*;
import android.util.Base64;
import java.nio.charset.StandardCharsets;

public final class DesktopStatusReceiver extends BroadcastReceiver {
    @Override public void onReceive(Context c,Intent intent) {
        setResultCode(0);
        setResultData(Base64.encodeToString(DesktopState.read(c).toString().getBytes(StandardCharsets.UTF_8),Base64.NO_WRAP));
    }
}
