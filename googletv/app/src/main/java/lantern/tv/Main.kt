package lantern.tv

import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.content.pm.ApplicationInfo
import android.graphics.Color
import android.graphics.drawable.ColorDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.view.Gravity
import android.view.KeyEvent
import android.view.SurfaceView
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.WindowInsets
import android.view.WindowManager
import android.view.inputmethod.InputMethodManager
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import org.json.JSONObject
import java.net.ServerSocket
import java.security.SecureRandom

/**
 * Lantern's window. In front the pages, which are those of the LG version (index.html, css, js) and transparent while a film is on. Behind them the layer that Android's player shows the film on:
 * only that way there are 4K, HDR10+, Dolby Vision and every sound track of an MKV.
 */
class Main : Activity() {
    lateinit var film: Film; private set
    private lateinit var web: WebView
    private val later = Handler(Looper.getMainLooper())
    private var helper: ServiceConnection? = null
    private var gone = false                                               // there are no pages any more to talk to
    private var typing = false                                             // a text field of the page is being filled in
    private var keyboard = false                                           // the keyboard is on the screen
    @Volatile private var wanted = ""                                      // the title of the card on the home screen that Lantern was opened with

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        wanted = title(intent)
        val screen = SurfaceView(this).apply { visibility = View.GONE }
        web = WebView(this).apply {
            setBackgroundColor(Color.TRANSPARENT)
            isVerticalScrollBarEnabled = false; isHorizontalScrollBarEnabled = false; overScrollMode = View.OVER_SCROLL_NEVER
            settings.apply {
                javaScriptEnabled = true; domStorageEnabled = true
                allowFileAccess = false                                    // the pages are in the app itself
                @Suppress("DEPRECATION") run { allowUniversalAccessFromFileURLs = true }      // a WebDAV server doesn't know about web pages, and needn't: this isn't one
                cacheMode = WebSettings.LOAD_DEFAULT
                useWideViewPort = true; loadWithOverviewMode = true; setSupportZoom(false)
                textZoom = 100; minimumFontSize = 1; minimumLogicalFontSize = 1
            }
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(v: WebView, r: WebResourceRequest) = !r.url.toString().startsWith(PAGES)          // nothing ever leaves the pages
                override fun onPageFinished(v: WebView, url: String) { later.postDelayed({ window.setBackgroundDrawable(ColorDrawable(Color.BLACK)) }, 400) }      // until now the picture with the name was there
                override fun onRenderProcessGone(v: WebView, d: RenderProcessGoneDetail): Boolean { gone = true; film.release(); recreate(); return true }      // the TV was short of memory
            }
        }
        if (applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0) WebView.setWebContentsDebuggingEnabled(true)
        film = Film(this, screen) { news("film", it) }
        web.addJavascriptInterface(Page(this), "LanternTV")
        setContentView(object : FrameLayout(this) {
            /* Before the keyboard gets it. Unless that is on the screen, it has nothing to do with these buttons. Android would ask it all the same, and when it has just been closed, nobody answers:
               a Chromecast with Google TV then waits for two and a half seconds. (github.com/NuvioMedia/NuvioTV/pull/5167) */
            override fun dispatchKeyEventPreIme(e: KeyEvent): Boolean {
                val k = e.keyCode; val up = if (Build.VERSION.SDK_INT >= 30) rootWindowInsets?.isVisible(WindowInsets.Type.ime()) == true else keyboard
                if (!up && k in KEYS && !(typing && (k == KeyEvent.KEYCODE_DPAD_LEFT || k == KeyEvent.KEYCODE_DPAD_RIGHT))) return this@Main.dispatchKeyEvent(e)
                if (Build.VERSION.SDK_INT < 30 && typing && keyboard && k == KeyEvent.KEYCODE_BACK && e.action == KeyEvent.ACTION_UP) later.post { keyboardIs(false) }
                return super.dispatchKeyEventPreIme(e)
            }
        }.apply { addView(screen, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT, Gravity.CENTER)); addView(web, MATCH_PARENT, MATCH_PARENT) })
        web.requestFocus()
        val now = WebView.getCurrentWebViewPackage()?.versionName?.substringBefore('.')?.toIntOrNull() ?: 999
        if (now < 94) AlertDialog.Builder(this).setTitle("Android System WebView is too old").setPositiveButton("OK", null)
            .setMessage("Lantern’s pages need version 94 or later. This TV has version $now. Update “Android System WebView” in the Play Store.").show()
        web.loadUrl(PAGES + "index.html")
    }

    override fun onNewIntent(i: Intent) { super.onNewIntent(i); title(i).let { if (it.isNotEmpty()) news("wanted", JSONObject().put("contentTarget", it)) } }
    override fun onStart() { super.onStart(); web.onResume(); film.wake() }
    override fun onStop() { film.sleep(); if (!gone) web.onPause(); super.onStop() }
    override fun onDestroy() { film.close(); film.release(); helper?.let { unbindService(it) }; helper = null; gone = true; web.destroy(); super.onDestroy() }

    /* ---- to the pages ---- */
    private fun js(code: String) { if (!gone) web.evaluateJavascript(code, null) }
    private fun news(what: String, x: Any) = js("window.LanternNews&&LanternNews('$what',$x)")
    private fun title(i: Intent?) = i?.data?.takeIf { it.scheme == "lantern" }?.getQueryParameter("id") ?: ""
    fun wanted() = wanted.also { wanted = "" }

    /* ---- the remote ----
       The pages decide what a button does. Volume, Home and everything else that isn't in the list stays with the TV. */
    override fun dispatchKeyEvent(e: KeyEvent): Boolean {
        val k = e.keyCode
        if (typing && (e.isPrintingKey || k == KeyEvent.KEYCODE_SPACE || k == KeyEvent.KEYCODE_DEL || k == KeyEvent.KEYCODE_FORWARD_DEL || k == KeyEvent.KEYCODE_DPAD_LEFT || k == KeyEvent.KEYCODE_DPAD_RIGHT)) return web.dispatchKeyEvent(e)      // a real keyboard
        if (k !in KEYS) return super.dispatchKeyEvent(e)
        js("window.LanternKey&&LanternKey($k,${e.action == KeyEvent.ACTION_DOWN},${e.repeatCount > 0})")
        return true
    }

    /* ---- the keyboard on the screen ---- */
    fun typing(on: Boolean) {
        typing = on; later.removeCallbacksAndMessages(TYPING)
        val im = getSystemService(InputMethodManager::class.java)
        if (on) longArrayOf(60, 300, 900).forEach { ms -> later.postDelayed({ if (typing && !keyboard) { if (!web.isFocused) web.requestFocus(); im.showSoftInput(web, 0) } }, TYPING, ms) }      // the page needs a moment before it takes any text. (With the focus already there, requestFocus would move it to the page's first button)
        else im.hideSoftInputFromWindow(web.windowToken, 0)
        if (!on) keyboardIs(false) else if (Build.VERSION.SDK_INT < 30) keyboardIs(true) else watch()
    }
    /** A TV's keyboard comes and goes without a word, but one can ask. (Before Android 11 one can't: there it is taken to be there until Back.) */
    private fun watch() { if (typing && Build.VERSION.SDK_INT >= 30) { keyboardIs(web.rootWindowInsets?.isVisible(WindowInsets.Type.ime()) == true); later.postDelayed({ watch() }, TYPING, 200) } }
    private fun keyboardIs(up: Boolean) { if (up != keyboard) { keyboard = up; news("keyboard", up) } }

    /* ---- the helper: Python, in a process of its own, for as long as Lantern is there ---- */
    fun helper() {
        if (helper != null) return
        val c = object : ServiceConnection {
            override fun onServiceConnected(n: ComponentName, b: IBinder) {}
            override fun onServiceDisconnected(n: ComponentName) {}        // Android starts it again
            override fun onBindingDied(n: ComponentName) { if (helper === this) { helper = null; unbindService(this) } }
        }
        if (bindService(Intent(this, Helper::class.java).putExtra("port", PORT).putExtra("door", DOOR), c, Context.BIND_AUTO_CREATE)) helper = c
    }

    /** The TV must not go to sleep during a film. During a pause it may. */
    fun awake(on: Boolean) = if (on) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) else window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

    companion object {
        private val TYPING = Any()
        private const val PAGES = "file:///android_asset/app/"
        /* Where the helper listens. Every app on this TV could knock there, and it knows the login of the server: so its address has a long random word in it that is made up anew every time. */
        val PORT: Int = ServerSocket(0).use { it.localPort }
        val DOOR: String = ByteArray(16).also { SecureRandom().nextBytes(it) }.joinToString("") { "%02x".format(it) }
        val HELPER = "http://127.0.0.1:$PORT/$DOOR"

        private val KEYS = setOf(
            KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_DOWN, KeyEvent.KEYCODE_DPAD_LEFT, KeyEvent.KEYCODE_DPAD_RIGHT, KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_NUMPAD_ENTER,
            KeyEvent.KEYCODE_BACK, KeyEvent.KEYCODE_ESCAPE, KeyEvent.KEYCODE_BUTTON_A, KeyEvent.KEYCODE_BUTTON_B, KeyEvent.KEYCODE_MENU, KeyEvent.KEYCODE_INFO,
            KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE, KeyEvent.KEYCODE_HEADSETHOOK, KeyEvent.KEYCODE_MEDIA_PLAY, KeyEvent.KEYCODE_MEDIA_PAUSE, KeyEvent.KEYCODE_MEDIA_STOP, KeyEvent.KEYCODE_MEDIA_FAST_FORWARD,
            KeyEvent.KEYCODE_MEDIA_REWIND, KeyEvent.KEYCODE_MEDIA_NEXT, KeyEvent.KEYCODE_MEDIA_PREVIOUS, KeyEvent.KEYCODE_CHANNEL_UP, KeyEvent.KEYCODE_CHANNEL_DOWN, KeyEvent.KEYCODE_PAGE_UP, KeyEvent.KEYCODE_PAGE_DOWN,
            KeyEvent.KEYCODE_PROG_RED, KeyEvent.KEYCODE_PROG_GREEN, KeyEvent.KEYCODE_PROG_YELLOW, KeyEvent.KEYCODE_PROG_BLUE)

        /** What a card on the home screen opens. */
        fun open(c: Context, id: String): Intent = Intent(Intent.ACTION_VIEW, Uri.Builder().scheme("lantern").authority("open").appendQueryParameter("id", id).build(), c, Main::class.java)
    }
}
