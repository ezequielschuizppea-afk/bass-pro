package com.basspro.app;

import android.Manifest;
import android.content.pm.PackageManager;
import android.webkit.PermissionRequest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.DownloadManager;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ActivityInfo;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.util.Base64;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.MimeTypeMap;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;

public class MainActivity extends Activity {
    private static final String PREFS = "bass_pro_prefs";
    private static final String KEY_SERVER = "server_url";
    private static final String KEY_OFFLINE = "offline_mode";
    private static final String CONNECT_URL = "file:///android_asset/connect.html";
    private static final String OFFLINE_HOST = "basspro.local";
    private static final String OFFLINE_URL = "https://" + OFFLINE_HOST + "/";
    private static final int FILE_CHOOSER_CODE = 1001;

    private static final int REQ_MIC = 1002;
    private PermissionRequest pendingMic;

    private boolean isLive() {
        return getPackageName().endsWith(".live");
    }

    private WebView webView;
    private TextView switchBtn;
    private ValueCallback<Uri[]> fileCallback;
    private SharedPreferences prefs;
    private boolean landscapeLocked = false;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        prefs = getSharedPreferences(PREFS, Context.MODE_PRIVATE);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.parseColor("#101419"));

        webView = new WebView(this);
        webView.setBackgroundColor(Color.parseColor("#101419"));
        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setAllowFileAccess(true);
        s.setAllowContentAccess(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setBuiltInZoomControls(true);
        s.setDisplayZoomControls(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(webView, true);

        webView.addJavascriptInterface(new Bridge(), "BassProAndroid");
        webView.setWebViewClient(new BassWebViewClient());
        webView.setWebChromeClient(new BassChromeClient());
        webView.setDownloadListener((url, userAgent, contentDisposition, mimetype, contentLength) -> {
            if (url == null || url.startsWith("blob:")) return;
            try {
                DownloadManager.Request req = new DownloadManager.Request(Uri.parse(url));
                req.setMimeType(mimetype);
                String name = URLUtil.guessFileName(url, contentDisposition, mimetype);
                req.setTitle(name);
                req.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                req.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name);
                DownloadManager dm = (DownloadManager) getSystemService(DOWNLOAD_SERVICE);
                if (dm != null) dm.enqueue(req);
                Toast.makeText(this, "开始下载：" + name, Toast.LENGTH_SHORT).show();
            } catch (Exception e) {
                Toast.makeText(this, "下载失败：" + e.getMessage(), Toast.LENGTH_LONG).show();
            }
        });

        root.addView(webView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));

        // Compact rounded pill button to switch/reconnect server anytime while inside the editor
        switchBtn = new TextView(this);
        switchBtn.setText("切换服务");
        switchBtn.setTextColor(Color.parseColor("#6ee3cb"));
        switchBtn.setTextSize(11f);
        GradientDrawable pill = new GradientDrawable();
        pill.setColor(Color.parseColor("#d8191e25"));
        pill.setCornerRadius(dp(16));
        pill.setStroke(dp(1), Color.parseColor("#406960"));
        switchBtn.setBackground(pill);
        switchBtn.setPadding(dp(10), dp(5), dp(10), dp(5));
        switchBtn.setVisibility(View.GONE);
        switchBtn.setOnClickListener(v -> {
            applyOrientationMode("portrait");
            showConnectPage("");
        });
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT, FrameLayout.LayoutParams.WRAP_CONTENT);
        lp.gravity = Gravity.BOTTOM | Gravity.END;
        lp.bottomMargin = dp(48);
        lp.rightMargin = dp(10);
        root.addView(switchBtn, lp);

        setContentView(root);

        String saved = prefs.getString(KEY_SERVER, "");
        boolean offline = prefs.getBoolean(KEY_OFFLINE, false);
        if (!saved.isEmpty() && !offline) {
            connectWithHealthCheck(saved);
        } else if (offline) {
            enterOfflineMode();
        } else {
            showConnectPage("");
        }
    }

    private void enterOfflineMode() {
        prefs.edit().putBoolean(KEY_OFFLINE, true).apply();
        switchBtn.setText("连接服务");
        switchBtn.setVisibility(View.VISIBLE);
        webView.loadUrl(OFFLINE_URL);
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private void applyImmersive(boolean hide) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            WindowInsetsController ctrl = getWindow().getInsetsController();
            if (ctrl != null) {
                if (hide) {
                    ctrl.hide(WindowInsets.Type.statusBars() | WindowInsets.Type.navigationBars());
                    ctrl.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
                } else {
                    ctrl.show(WindowInsets.Type.statusBars() | WindowInsets.Type.navigationBars());
                }
            }
        } else {
            View decor = getWindow().getDecorView();
            if (hide) {
                decor.setSystemUiVisibility(
                        View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                        | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                        | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_FULLSCREEN);
            } else {
                decor.setSystemUiVisibility(View.SYSTEM_UI_FLAG_VISIBLE);
            }
        }
    }

    private void applyOrientationMode(String mode) {
        landscapeLocked = "landscape".equals(mode);
        if (landscapeLocked) {
            setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
            applyImmersive(true);
            switchBtn.setVisibility(View.GONE);
        } else {
            setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED);
            applyImmersive(false);
            String cur = webView != null ? webView.getUrl() : null;
            if (cur != null && cur.startsWith("http")) switchBtn.setVisibility(View.VISIBLE);
        }
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus && landscapeLocked) applyImmersive(true);
    }

    private void showConnectPage(String errorMsg) {
        switchBtn.setVisibility(View.GONE);
        webView.loadUrl(CONNECT_URL);
        if (errorMsg != null && !errorMsg.isEmpty()) {
            Toast.makeText(this, errorMsg, Toast.LENGTH_LONG).show();
        }
    }

    private String normalizeUrl(String raw) {
        String u = raw == null ? "" : raw.trim();
        if (u.isEmpty()) return "";
        if (!u.startsWith("http://") && !u.startsWith("https://")) {
            u = "http://" + u;
        }
        while (u.endsWith("/")) u = u.substring(0, u.length() - 1);
        return u;
    }

    private void connectWithHealthCheck(String rawUrl) {
        final String base = normalizeUrl(rawUrl);
        if (base.isEmpty()) {
            runOnUiThread(() -> webView.evaluateJavascript(
                    "window.onConnectError && window.onConnectError('请输入服务器地址')", null));
            return;
        }
        new Thread(() -> {
            HttpURLConnection conn = null;
            try {
                URL health = new URL(base + "/api/health");
                conn = (HttpURLConnection) health.openConnection();
                conn.setConnectTimeout(3500);
                conn.setReadTimeout(3500);
                int code = conn.getResponseCode();
                if (code == 200) {
                    prefs.edit().putString(KEY_SERVER, base).putBoolean(KEY_OFFLINE, false).apply();
                    runOnUiThread(() -> {
                        switchBtn.setText("切换服务");
                        switchBtn.setVisibility(View.VISIBLE);
                        webView.loadUrl(isLive() ? base + "/live" : base);
                    });
                } else {
                    throw new Exception("HTTP " + code);
                }
            } catch (Exception e) {
                final String msg = "无法连接 " + base + "（请确认电脑端已用 --lan 启动并在同一 Wi-Fi）";
                runOnUiThread(() -> {
                    String current = webView.getUrl();
                    if (current != null && current.startsWith("file:///android_asset/connect.html")) {
                        webView.evaluateJavascript(
                                "window.onConnectError && window.onConnectError(" + quoteJs(msg) + ")", null);
                    } else {
                        showConnectPage(msg);
                    }
                });
            } finally {
                if (conn != null) conn.disconnect();
            }
        }).start();
    }

    private String quoteJs(String s) {
        return "'" + s.replace("\\", "\\\\").replace("'", "\\'").replace("\n", " ") + "'";
    }

    private WebResourceResponse jsonResponse(int status, String reason, byte[] body) {
        Map<String, String> headers = new HashMap<>();
        headers.put("Cache-Control", "no-store");
        return new WebResourceResponse("application/json", "UTF-8", status, reason, headers,
                new ByteArrayInputStream(body));
    }

    private WebResourceResponse assetResponse(String assetPath, String mime) {
        try {
            InputStream in = getAssets().open(assetPath);
            String enc = (mime.startsWith("text/") || mime.contains("javascript") || mime.contains("json"))
                    ? "UTF-8" : null;
            return new WebResourceResponse(mime, enc, 200, "OK", new HashMap<>(), in);
        } catch (IOException e) {
            return null;
        }
    }

    private String offlineMime(String path) {
        String low = path.toLowerCase();
        if (low.endsWith(".html")) return "text/html";
        if (low.endsWith(".js") || low.endsWith(".mjs")) return "application/javascript";
        if (low.endsWith(".css")) return "text/css";
        if (low.endsWith(".json")) return "application/json";
        if (low.endsWith(".svg")) return "image/svg+xml";
        if (low.endsWith(".png")) return "image/png";
        if (low.endsWith(".jpg") || low.endsWith(".jpeg")) return "image/jpeg";
        if (low.endsWith(".woff2")) return "font/woff2";
        return "application/octet-stream";
    }

    private class BassWebViewClient extends WebViewClient {
        @Override
        public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
            Uri uri = request.getUrl();
            if (uri == null || !OFFLINE_HOST.equals(uri.getHost())) {
                return super.shouldInterceptRequest(view, request);
            }
            String path = uri.getPath();
            if (path == null || path.isEmpty() || "/".equals(path)) {
                path = isLive() ? "/live.html" : "/index.html";
            }
            if ("/api/health".equals(path)) {
                return jsonResponse(200, "OK",
                        "{\"status\":\"ok\",\"service\":\"Bass Pro\",\"offline\":true}".getBytes(StandardCharsets.UTF_8));
            }
            if ("/api/presets".equals(path)) {
                WebResourceResponse r = assetResponse("web/api/presets.json", "application/json");
                if (r != null) return r;
            }
            if ("/api/demo".equals(path)) {
                WebResourceResponse r = assetResponse("web/api/demo.json", "application/json");
                if (r != null) return r;
            }
            if (path.startsWith("/api/")) {
                String msg = "{\"error\":\"当前处于离线模式，此功能需要连接电脑端 Bass Pro 服务（点击右下角“连接服务”即可启用）。\"}";
                return jsonResponse(503, "Service Unavailable", msg.getBytes(StandardCharsets.UTF_8));
            }
            String rel = path.startsWith("/") ? path.substring(1) : path;
            WebResourceResponse file = assetResponse("web/" + rel, offlineMime(rel));
            if (file != null) return file;
            return assetResponse(isLive() ? "web/live.html" : "web/index.html", "text/html");
        }

        @Override
        public void onPageFinished(WebView view, String url) {
            super.onPageFinished(view, url);
            if (url != null && url.startsWith("http")) {
                switchBtn.setText(url.startsWith(OFFLINE_URL) ? "连接服务" : "切换服务");
                switchBtn.setVisibility(landscapeLocked ? View.GONE : View.VISIBLE);
                // Intercept blob: anchor downloads so exported .gp5/.mid/.musicxml/.json/.txt save cleanly
                String js = "(function(){"
                        + "if(window.__bpBlobHook)return;window.__bpBlobHook=true;"
                        + "var orig=HTMLAnchorElement.prototype.click;"
                        + "HTMLAnchorElement.prototype.click=function(){"
                        + "  var h=this.getAttribute('href')||'';"
                        + "  var fn=this.getAttribute('download')||'score.gp5';"
                        + "  if(h.indexOf('blob:')===0 && window.BassProAndroid){"
                        + "    fetch(h).then(function(r){return r.blob()}).then(function(b){"
                        + "      var rd=new FileReader();"
                        + "      rd.onloadend=function(){"
                        + "        var res=String(rd.result||'');var idx=res.indexOf(',');"
                        + "        var b64=idx>=0?res.slice(idx+1):res;"
                        + "        window.BassProAndroid.saveBase64(b64,fn,b.type||'application/octet-stream');"
                        + "      };rd.readAsDataURL(b);"
                        + "    }).catch(function(e){});return;"
                        + "  }"
                        + "  return orig.apply(this,arguments);"
                        + "};"
                        + "})();";
                view.evaluateJavascript(js, null);
            } else {
                switchBtn.setVisibility(View.GONE);
            }
        }

        @Override
        public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
            if (request.isForMainFrame()) {
                showConnectPage("连接已断开，请检查电脑端 Bass Pro 是否正在运行。");
            }
        }
    }

    private boolean trustedMic(PermissionRequest request) {
        if (!isLive() || webView.getUrl() == null) return false;
        Uri origin = request.getOrigin();
        String base = prefs.getBoolean(KEY_OFFLINE, false) ? OFFLINE_URL : prefs.getString(KEY_SERVER, "");
        Uri expected = Uri.parse(base);
        Uri page = Uri.parse(webView.getUrl());
        return ("https".equals(origin.getScheme()) || "http".equals(origin.getScheme()))
                && origin.getScheme().equals(expected.getScheme())
                && origin.getScheme().equals(page.getScheme())
                && origin.getAuthority().equals(expected.getAuthority())
                && origin.getAuthority().equals(page.getAuthority());
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(code, permissions, results);
        if (code != REQ_MIC || pendingMic == null) return;
        PermissionRequest request = pendingMic;
        pendingMic = null;
        if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED && trustedMic(request)) {
            request.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
        } else request.deny();
    }

    private class BassChromeClient extends WebChromeClient {
        @Override
        public void onPermissionRequest(final PermissionRequest request) {
            runOnUiThread(() -> {
                if (!trustedMic(request) || pendingMic != null ||
                        !java.util.Arrays.asList(request.getResources()).contains(PermissionRequest.RESOURCE_AUDIO_CAPTURE)) {
                    request.deny();
                } else if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                    request.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
                } else {
                    pendingMic = request;
                    requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_MIC);
                }
            });
        }

        @Override
        public void onPermissionRequestCanceled(PermissionRequest request) {
            if (request == pendingMic) pendingMic = null;
        }

        @Override
        public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                                         FileChooserParams params) {
            if (fileCallback != null) fileCallback.onReceiveValue(null);
            fileCallback = callback;
            try {
                Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
                intent.addCategory(Intent.CATEGORY_OPENABLE);
                intent.setType("*/*");
                intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE);
                String[] accepts = params.getAcceptTypes();
                if (accepts != null && accepts.length == 1 && accepts[0].startsWith("audio/")) {
                    intent.setType("audio/*");
                }
                startActivityForResult(Intent.createChooser(intent, "选择曲谱 / PDF / 音频文件"), FILE_CHOOSER_CODE);
                return true;
            } catch (Exception e) {
                fileCallback = null;
                Toast.makeText(MainActivity.this, "无法打开文件选择器", Toast.LENGTH_SHORT).show();
                return false;
            }
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode == FILE_CHOOSER_CODE && fileCallback != null) {
            Uri[] results = null;
            if (resultCode == RESULT_OK && data != null) {
                if (data.getData() != null) {
                    results = new Uri[]{data.getData()};
                } else if (data.getClipData() != null && data.getClipData().getItemCount() > 0) {
                    results = new Uri[data.getClipData().getItemCount()];
                    for (int i = 0; i < results.length; i++) results[i] = data.getClipData().getItemAt(i).getUri();
                }
            }
            fileCallback.onReceiveValue(results);
            fileCallback = null;
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }

    private class Bridge {
        @JavascriptInterface
        public boolean isLiveEdition() { return isLive(); }

        @JavascriptInterface
        public void setKeepScreenOn(boolean on) {
            runOnUiThread(() -> {
                if (on) getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            });
        }

        @JavascriptInterface
        public String getSavedUrl() {
            return prefs.getString(KEY_SERVER, "");
        }

        @JavascriptInterface
        public void connect(String url) {
            runOnUiThread(() -> connectWithHealthCheck(url));
        }

        @JavascriptInterface
        public void skipToOffline() {
            runOnUiThread(() -> enterOfflineMode());
        }

        @JavascriptInterface
        public void setOrientation(String mode) {
            runOnUiThread(() -> applyOrientationMode(mode));
        }

        @JavascriptInterface
        public boolean isNativeApp() {
            return true;
        }

        @JavascriptInterface
        public void saveBase64(String b64, String filename, String mimeType) {
            String safeName = (filename == null || filename.trim().isEmpty())
                    ? "basspro_export.bin"
                    : filename.replaceAll("[\\\\/:*?\"<>|\\r\\n]", "_");
            String mime = (mimeType == null || mimeType.isEmpty())
                    ? guessMime(safeName) : mimeType;
            try {
                byte[] bytes = Base64.decode(b64, Base64.DEFAULT);
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    ContentValues cv = new ContentValues();
                    cv.put(MediaStore.Downloads.DISPLAY_NAME, safeName);
                    cv.put(MediaStore.Downloads.MIME_TYPE, mime);
                    cv.put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS);
                    ContentResolver cr = getContentResolver();
                    Uri uri = cr.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, cv);
                    if (uri == null) throw new Exception("无法创建下载文件");
                    try (OutputStream out = cr.openOutputStream(uri)) {
                        out.write(bytes);
                    }
                } else {
                    File dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
                    dir.mkdirs();
                    try (FileOutputStream out = new FileOutputStream(new File(dir, safeName))) {
                        out.write(bytes);
                    }
                }
                runOnUiThread(() -> Toast.makeText(MainActivity.this,
                        "已保存到下载目录：" + safeName, Toast.LENGTH_LONG).show());
            } catch (Exception e) {
                runOnUiThread(() -> Toast.makeText(MainActivity.this,
                        "保存失败：" + e.getMessage(), Toast.LENGTH_LONG).show());
            }
        }

        private String guessMime(String name) {
            int dot = name.lastIndexOf('.');
            if (dot >= 0) {
                String m = MimeTypeMap.getSingleton().getMimeTypeFromExtension(name.substring(dot + 1).toLowerCase());
                if (m != null) return m;
            }
            return "application/octet-stream";
        }
    }
}
