package systems.graal.tranibor.phone

import android.Manifest
import android.annotation.SuppressLint
import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.MediaStore
import android.provider.Settings
import android.text.InputType
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.webkit.CookieManager
import android.webkit.PermissionRequest
import android.webkit.RenderProcessGoneDetail
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.lifecycle.lifecycleScope
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import java.io.File
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import systems.graal.tranibor.net.ApiException
import systems.graal.tranibor.net.NetworkException

/**
 * The application of the people of apps (ADR 0394, S112-54): the web screens of the app in a web view of
 * the instance's origin, with a session the application holds, and what a browser would give the page. A
 * list first when the phone holds several apps.
 */
class MainActivity : ComponentActivity(), BridgeHost {
    private lateinit var sessions: AppSessions
    private lateinit var root: FrameLayout
    private var web: WebView? = null

    /** The instance of the web view on the screen: the only origin it loads and hears. */
    private var origin = ""

    private var listed = false
    private var afterPermission: (() -> Unit)? = null
    private var chosen: ValueCallback<Array<Uri>>? = null
    private var photo: File? = null

    private val permissions = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        afterPermission?.also { afterPermission = null }?.invoke()
    }

    private val chooser = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val callback = chosen ?: return@registerForActivityResult
        chosen = null
        callback.onReceiveValue(if (result.resultCode == RESULT_OK) filesOf(result.data) else null)
    }

    private val scanner = registerForActivityResult(ScanContract()) { result -> result.contents?.let(::take) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null) CacheFiles.empty(this)
        WebView.setWebContentsDebuggingEnabled(applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0)
        sessions = PhoneGraph.sessions(this)
        root = FrameLayout(this)
        ViewCompat.setOnApplyWindowInsetsListener(root) { view, insets ->
            val covered = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout() or WindowInsetsCompat.Type.ime(),
            )
            view.setPadding(covered.left, covered.top, covered.right, covered.bottom)
            WindowInsetsCompat.CONSUMED
        }
        setContentView(root)
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                val page = web
                when {
                    page != null && page.canGoBack() -> page.goBack()
                    !listed && sessions.all().size > 1 -> showList()
                    else -> finish()
                }
            }
        })
        PhoneNotifications.schedule(this)
        arrive(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        arrive(intent)
    }

    override fun onDestroy() {
        closeWeb()
        super.onDestroy()
    }

    /** A link, a tapped notification, the launcher's shortcut, or the icon. Another application may send any of them. */
    private fun arrive(intent: Intent) {
        when (intent.action) {
            // Back from the recent applications, the link that once started this is not opened again: its token is spent.
            Intent.ACTION_VIEW -> intent.dataString
                ?.takeIf { intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY == 0 }
                ?.let(::take) ?: start()
            PhoneNotifications.ACTION_OPEN -> {
                val session = intent.getStringExtra(PhoneNotifications.EXTRA_KEY)?.let(sessions::find)
                if (session == null) {
                    start()
                } else {
                    val path = Notice.pathFor(session, intent.getStringExtra(PhoneNotifications.EXTRA_PATH).orEmpty())
                    showApp(session.origin, session.org, session.app, path)
                }
            }
            ACTION_APPS -> showList()
            else -> if (web == null) start()
        }
    }

    private fun start() {
        val held = sessions.all()
        when (held.size) {
            0 -> showAdd()
            1 -> held[0].let { showApp(it.origin, it.org, it.app, "/a/${it.org}/${it.app}") }
            else -> showList()
        }
    }

    /** A link opened, pasted or scanned. */
    private fun take(text: String) {
        val address = AppAddress.parse(text)
        if (address == null) {
            showAdd(getString(R.string.add_not_a_link))
        } else if (address.token == null && sessions.find(AppSession.keyOf(address.origin, address.org, address.app)) != null) {
            showApp(address.origin, address.org, address.app, address.path)
        } else {
            showConfirm(address)
        }
    }

    // ───────────── the native screens ─────────────

    private fun column(vararg views: View): LinearLayout {
        closeWeb()
        listed = false
        val column = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            val space = (24 * resources.displayMetrics.density).toInt()
            setPadding(space, space, space, space)
            views.forEach { addView(it, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT)) }
        }
        root.removeAllViews()
        root.addView(ScrollView(this).apply { addView(column) }, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        return column
    }

    private fun words(text: String, size: Float = 16f) = TextView(this).apply {
        this.text = text
        textSize = size
        val space = (12 * resources.displayMetrics.density).toInt()
        setPadding(0, 0, 0, space)
    }

    private fun button(text: String, pressed: (Button) -> Unit) = Button(this).apply {
        this.text = text
        isAllCaps = false
        setOnClickListener { pressed(this) }
    }

    private fun showList() {
        val held = sessions.all()
        if (held.isEmpty()) return showAdd()
        val apps = held.map { session ->
            button("${session.name}\n${session.customer}") {
                showApp(session.origin, session.org, session.app, "/a/${session.org}/${session.app}")
            }.apply {
                tag = session.key
                setOnLongClickListener { askToRemove(session); true }
            }
        }
        column(words(getString(R.string.apps_title), 24f), *apps.toTypedArray(), button(getString(R.string.apps_add)) { showAdd() })
        listed = true
    }

    private fun showAdd(said: String? = null) {
        val link = EditText(this).apply {
            hint = getString(R.string.add_hint)
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
        }
        column(
            words(getString(R.string.add_title), 24f),
            words(said ?: getString(R.string.add_explain)),
            button(getString(R.string.add_scan)) {
                scanner.launch(
                    ScanOptions().setDesiredBarcodeFormats(ScanOptions.QR_CODE).setBeepEnabled(false).setOrientationLocked(false),
                )
            },
            link,
            button(getString(R.string.add_open)) { take(link.text.toString()) },
        )
    }

    /** Before anything is sent to a host that a link named: which one, and whose app it says it is. */
    private fun showConfirm(address: AppAddress) {
        val host = address.origin.removePrefix("https://")
        val says = words(getString(R.string.confirm_reading))
        val open = button(getString(R.string.confirm_open)) { accept(it, address, says) }.apply { isEnabled = false }
        column(
            words(getString(R.string.confirm_title), 24f),
            words(host, 20f),
            says,
            open,
            button(getString(R.string.confirm_cancel)) { start() },
        )
        lifecycleScope.launch {
            try {
                val app = AppApi(address.origin, { null }).publicApp(address.org, address.app)
                says.text = getString(R.string.confirm_says, app.name, app.customer, app.partner)
                open.isEnabled = true
            } catch (e: ApiException) {
                says.setText(R.string.confirm_unknown)
            } catch (e: NetworkException) {
                says.setText(R.string.no_network)
            }
        }
    }

    private fun accept(pressed: Button, address: AppAddress, says: TextView) {
        val invitation = address.token
            ?: return showApp(address.origin, address.org, address.app, address.path)
        pressed.isEnabled = false
        lifecycleScope.launch {
            try {
                val api = AppApi(address.origin, { null })
                keep(address.origin, address.org, address.app, api.join(address.org, address.app, invitation, deviceName()))
                showApp(address.origin, address.org, address.app, "/a/${address.org}/${address.app}")
            } catch (e: ApiException) {
                if (e.status == 422 || e.status == 404) {
                    // A spent link: the app itself when the phone already holds it, else its sign-in by address.
                    val held = sessions.find(AppSession.keyOf(address.origin, address.org, address.app)) != null
                    val home = "/a/${address.org}/${address.app}"
                    showApp(address.origin, address.org, address.app, if (held) home else "$home/sign-in")
                } else {
                    says.text = e.message
                    pressed.isEnabled = true
                }
            } catch (e: NetworkException) {
                says.setText(R.string.no_network)
                pressed.isEnabled = true
            }
        }
    }

    private suspend fun keep(origin: String, org: String, app: String, signed: SignedIn): AppSession {
        val language = runCatching { AppApi(origin, { null }).publicApp(org, app).language }.getOrDefault("en")
        val session = AppSession(
            origin, org, app, checkNotNull(signed.credential), signed.app.name, signed.app.customer, language,
        )
        sessions.put(session)
        // What the last session of this app had registered ended with it.
        PhoneNotifications.forget(this, session.key)
        PhoneNotifications.schedule(this)
        return session
    }

    private fun deviceName() = Build.MODEL.orEmpty().take(80).ifBlank { "Android" }

    private fun askToRemove(session: AppSession) {
        AlertDialog.Builder(this)
            .setMessage(getString(R.string.remove_ask, session.name))
            .setNegativeButton(R.string.confirm_cancel, null)
            .setPositiveButton(R.string.remove_yes) { _, _ -> remove(session) }
            .show()
    }

    private fun remove(session: AppSession) {
        val forgetting = WebRules.forgetting(session)
        CookieManager.getInstance().setCookie(forgetting.url, forgetting.value)
        PhoneNotifications.forget(this, session.key)
        sessions.remove(session.key)
        // With no network the session stays on the server until it goes idle; the phone no longer holds it.
        lifecycleScope.launch {
            runCatching { AppApi(session.origin, { session.token }).signOut(session.org, session.app) }
        }
        start()
    }

    // ───────────── the web view ─────────────

    private fun closeWeb() {
        chosen?.onReceiveValue(null)
        chosen = null
        web?.let {
            root.removeView(it)
            it.destroy()
        }
        web = null
    }

    private fun bridged() =
        runCatching { WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER) }.getOrDefault(false)

    @SuppressLint("SetJavaScriptEnabled", "RequiresFeature")
    private fun showApp(origin: String, org: String, app: String, path: String) {
        closeWeb()
        listed = false
        this.origin = origin
        val page = WebView(this)
        web = page
        page.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            setGeolocationEnabled(false)
        }
        val cookies = CookieManager.getInstance()
        cookies.setAcceptThirdPartyCookies(page, false)
        page.webViewClient = Client(origin)
        page.webChromeClient = Chrome(origin)
        val bridged = bridged()
        if (bridged) WebViewCompat.addWebMessageListener(page, Bridge.NAME, setOf(origin), Bridge(origin, this))
        root.removeAllViews()
        root.addView(page, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))

        val cookie = sessions.find(AppSession.keyOf(origin, org, app))?.let(WebRules::cookie)
        // Without the bridge the page signs in by itself: a session it opened since is not written over.
        if (cookie != null && (bridged || !WebRules.holdsCookie(cookies.getCookie(cookie.url)))) {
            cookies.setCookie(cookie.url, cookie.value) { if (web === page) page.loadUrl(origin + path) }
        } else {
            page.loadUrl(origin + path)
        }
    }

    private fun showNoNetwork(address: String) {
        val own = origin
        column(
            words(getString(R.string.no_network), 20f),
            button(getString(R.string.retry)) {
                AppAddress.parse(address)?.takeIf { it.origin == own }
                    ?.let { showApp(it.origin, it.org, it.app, it.path) } ?: start()
            },
        )
    }

    private inner class Client(private val own: String) : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            // A frame's own loads are the business of the console's content security policy.
            if (!request.isForMainFrame) return false
            val url = request.url.toString()
            if (WebRules.inside(own, url)) {
                val address = AppAddress.parse(url)?.takeIf { it.token != null } ?: return false
                // Not from inside the web view's own callback: the next screen destroys it.
                view.post { if (web === view) showConfirm(address) }
                return true
            }
            if (WebRules.opensElsewhere(url)) {
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, request.url).addCategory(Intent.CATEGORY_BROWSABLE))
                } catch (_: ActivityNotFoundException) {
                    // Nothing on the phone opens it.
                }
            }
            return true
        }

        /** A form's post or a redirect asks nothing above: it is stopped here. */
        override fun onPageStarted(view: WebView, url: String?, favicon: Bitmap?) {
            if (url != null && url != "about:blank" && !WebRules.inside(own, url)) view.stopLoading()
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (request.isForMainFrame && web === view) view.post { if (web === view) showNoNetwork(request.url.toString()) }
        }

        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            if (web === view) {
                closeWeb()
                start()
            }
            return true
        }
    }

    private inner class Chrome(private val own: String) : WebChromeClient() {
        override fun onPermissionRequest(request: PermissionRequest) {
            val wanted = WebRules.grantable(own, request.origin.toString(), request.resources)
            if (wanted.isEmpty()) return request.deny()
            withPermissions(wanted.map(::systemPermission)) {
                val given = wanted.filter { has(systemPermission(it)) }
                if (given.isEmpty()) request.deny() else request.grant(given.toTypedArray())
            }
        }

        override fun onShowFileChooser(
            webView: WebView,
            filePathCallback: ValueCallback<Array<Uri>>,
            fileChooserParams: FileChooserParams,
        ): Boolean {
            chosen?.onReceiveValue(null)
            chosen = filePathCallback
            photo = null
            val images = fileChooserParams.acceptTypes.any { it.startsWith("image") }
            if (images) {
                withPermissions(listOf(Manifest.permission.CAMERA)) {
                    choose(fileChooserParams, has(Manifest.permission.CAMERA))
                }
            } else {
                choose(fileChooserParams, false)
            }
            return true
        }
    }

    private fun systemPermission(resource: String) =
        if (resource == PermissionRequest.RESOURCE_VIDEO_CAPTURE) Manifest.permission.CAMERA else Manifest.permission.RECORD_AUDIO

    private fun has(permission: String) =
        ContextCompat.checkSelfPermission(this, permission) == PackageManager.PERMISSION_GRANTED

    /** Runs [then] once the person answered; at once when there is nothing to ask. One question at a time. */
    private fun withPermissions(wanted: List<String>, then: () -> Unit) {
        val missing = wanted.filterNot(::has)
        if (missing.isEmpty() || afterPermission != null) return then()
        afterPermission = then
        permissions.launch(missing.toTypedArray())
    }

    /** The phone's files and, for a picture, its camera. */
    private fun choose(params: WebChromeClient.FileChooserParams, camera: Boolean) {
        if (chosen == null) return
        val pick = params.createIntent()
        if (params.mode == WebChromeClient.FileChooserParams.MODE_OPEN_MULTIPLE) {
            pick.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
        }
        val shoot = if (camera) {
            val file = CacheFiles.newPhoto(this)
            photo = file
            val uri = CacheFiles.uri(this, file)
            Intent(MediaStore.ACTION_IMAGE_CAPTURE).putExtra(MediaStore.EXTRA_OUTPUT, uri).apply {
                clipData = ClipData.newRawUri("", uri)
                addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
        } else {
            null
        }
        val intent = when {
            shoot == null -> pick
            params.isCaptureEnabled -> shoot
            else -> Intent.createChooser(pick, null).putExtra(Intent.EXTRA_INITIAL_INTENTS, arrayOf(shoot))
        }
        try {
            chooser.launch(intent)
        } catch (_: ActivityNotFoundException) {
            chosen?.onReceiveValue(null)
            chosen = null
        }
    }

    /** What was picked, or the photo just taken. Only `content:` addresses of other applications are read. */
    private fun filesOf(data: Intent?): Array<Uri>? {
        val picked = data?.clipData?.let { clip -> (0 until clip.itemCount).mapNotNull { clip.getItemAt(it).uri } }
            ?: listOfNotNull(data?.data)
        val theirs = picked.filter { it.scheme == "content" && it.authority != "$packageName.files" }
        if (theirs.isNotEmpty()) return theirs.toTypedArray()
        val taken = photo?.takeIf { it.length() > 0 } ?: return null
        return arrayOf(CacheFiles.uri(this, taken))
    }

    // ───────────── what the page asks (the bridge) ─────────────

    override fun hello(): JsonObject = buildJsonObject {
        put("build", BuildConfig.FLAVOR)
        put("version", BuildConfig.VERSION_NAME)
        put("messages_and_calls", messagesAndCalls().resolveActivity(packageManager) != null)
        put("notifications", PhoneNotifications.state(this@MainActivity))
    }

    /** The screen of what leaves the phone: declared by the `direct` build alone (S112-55). */
    private fun messagesAndCalls() = Intent(ACTION_MESSAGES_AND_CALLS).setPackage(packageName)

    override fun askNotifications(answer: (JsonObject) -> Unit) {
        val wanted = if (Build.VERSION.SDK_INT >= 33) listOf(Manifest.permission.POST_NOTIFICATIONS) else emptyList()
        withPermissions(wanted) {
            PhoneNotifications.want(this)
            // A distributor, where the phone has one, is chosen on this press.
            runCatching {
                org.unifiedpush.android.connector.UnifiedPush.tryUseCurrentOrDefaultDistributor(this) { found ->
                    if (found) PhoneNotifications.schedule(this)
                }
            }
            answer(buildJsonObject { put("notifications", PhoneNotifications.state(this@MainActivity)) })
        }
    }

    override fun openSettings(screen: String) {
        val capture = messagesAndCalls()
        val intent = if (screen == "messages" && capture.resolveActivity(packageManager) != null) {
            val session = web?.url?.let(AppAddress::parse)
            capture.putExtra(PhoneNotifications.EXTRA_KEY, session?.let { AppSession.keyOf(it.origin, it.org, it.app) })
        } else {
            Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, packageName)
        }
        try {
            startActivity(intent)
        } catch (_: ActivityNotFoundException) {
            // A phone without that screen.
        }
    }

    /** Heard by the sending of the `direct` build (S112-56); nobody else receives it. */
    override fun outboxNow() = sendBroadcast(Intent(ACTION_OUTBOX_NOW).setPackage(packageName))

    override fun signIn(org: String, app: String, email: String, code: String, answer: (JsonObject) -> Unit) {
        val own = origin
        lifecycleScope.launch {
            try {
                val signed = AppApi(own, { null }).signIn(org, app, email, code, deviceName())
                val cookie = WebRules.cookie(keep(own, org, app, signed))
                CookieManager.getInstance().setCookie(cookie.url, cookie.value) { answer(JsonObject(emptyMap())) }
            } catch (e: ApiException) {
                answer(Bridge.refusal(e.status, e.codes.firstOrNull().orEmpty()))
            } catch (e: NetworkException) {
                answer(Bridge.refusal(0, "no_network"))
            }
        }
    }

    override fun saveFile(name: String, mediaType: String, content: ByteArray) {
        val pdf = mediaType == "application/pdf"
        val type = if (pdf) mediaType else "application/octet-stream"
        val uri = CacheFiles.uri(this, CacheFiles.document(this, name, content))
        // A file was sent by anybody: a PDF is shown, anything else is only handed where the person says.
        val send = Intent.createChooser(
            Intent(Intent.ACTION_SEND).setType(type).putExtra(Intent.EXTRA_STREAM, uri).apply {
                clipData = ClipData.newRawUri("", uri)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            },
            null,
        )
        try {
            startActivity(
                if (pdf) Intent(Intent.ACTION_VIEW).setDataAndType(uri, type).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                else send,
            )
        } catch (_: ActivityNotFoundException) {
            startActivity(send)
        }
    }

    companion object {
        const val ACTION_APPS = "systems.graal.tranibor.phone.APPS"
        const val ACTION_MESSAGES_AND_CALLS = "systems.graal.tranibor.phone.MESSAGES_AND_CALLS"
        const val ACTION_OUTBOX_NOW = "systems.graal.tranibor.phone.OUTBOX_NOW"
    }
}
