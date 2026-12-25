package lantern.tv

import android.app.Service
import android.content.Intent
import android.os.Binder
import android.os.IBinder
import android.os.Process
import android.util.Log
import com.chaquo.python.PyException
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.File

/** Lantern's helper, the same one as on an LG TV: Python, and python/start.py. It has a process of its own, which ends together with Lantern. */
class Helper : Service() {
    private var runs = false

    override fun onBind(i: Intent): IBinder {
        if (!runs) {
            runs = true
            Thread({
                try {
                    if (!Python.isStarted()) Python.start(AndroidPlatform(this))
                    Python.getInstance().getModule("start").callAttr("main", i.getIntExtra("port", 0), filesDir.path, File(cacheDir, "helper").path, i.getStringExtra("door"))
                } catch (e: PyException) { Log.e("Lantern", "the helper stopped", e) }
                Process.killProcess(Process.myPid())                       // Android starts it again as long as Lantern is there
            }, "helper").start()
        }
        return Binder()
    }

    override fun onDestroy() { super.onDestroy(); Process.killProcess(Process.myPid()) }
}
