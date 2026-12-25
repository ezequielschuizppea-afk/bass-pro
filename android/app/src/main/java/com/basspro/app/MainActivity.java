package com.basspro.app;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.DownloadManager;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.util.Base64;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.MimeTypeMap;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;

public class MainActivity extends Activity {
    private static final String PREFS = "bass_pro_prefs";
    private static final String KEY_SERVER = "server_url";
    private static final String CONNECT_URL = "file:///android_asset/connect.html";
    private static final int FILE_CHOOSER_CODE = 1001;

    private WebView webView;
    private TextView switchBtn;
    private ValueCallback<Uri[]> fileCallback;
    private SharedPreferences prefs;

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

        // Compact floating button to switch/reconnect server anytime while inside the editor
        switchBtn = new TextView(this);
        switchBtn.setText("切换服务");
        switchBtn.setTextColor(Color.parseColor("#6ee3cb"));
        switchBtn.setTextSize(11f);
        switchBtn.setBackgroundColor(Color.parseColor("#cc191e25"));
        switchBtn.setPadding(18, 10, 18, 10);
        switchBtn.setVisibility(View.GONE);
        switchBtn.setOnClickListener(v -> showConnectPage(""));
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT, FrameLayout.LayoutParams.WRAP_CONTENT);
        lp.gravity = Gravity.TOP | Gravity.END;
        lp.topMargin = 110;
        lp.rightMargin = 12;
        root.addView(switchBtn, lp);

        setContentView(root);

        String saved = prefs.getString(KEY_SERVER, "");
        if (!saved.isEmpty()) {
            connectWithHealthCheck(saved);
        } else {
            showConnectPage("");
        }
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
                    prefs.edit().putString(KEY_SERVER, base).apply();
                    runOnUiThread(() -> {
                        switchBtn.setVisibility(View.VISIBLE);
                        webView.loadUrl(base);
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

    private class BassWebViewClient extends WebViewClient {
        @Override
        public void onPageFinished(WebView view, String url) {
            super.onPageFinished(view, url);
            if (url != null && url.startsWith("http")) {
                switchBtn.setVisibility(View.VISIBLE);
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

    private class BassChromeClient extends WebChromeClient {
        @Override
        public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                                         FileChooserParams params) {
            if (fileCallback != null) fileCallback.onReceiveValue(null);
            fileCallback = callback;
            try {
                Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
                intent.addCategory(Intent.CATEGORY_OPENABLE);
                intent.setType("*/*");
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
                    results = new Uri[]{data.getClipData().getItemAt(0).getUri()};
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
        public String getSavedUrl() {
            return prefs.getString(KEY_SERVER, "");
        }

        @JavascriptInterface
        public void connect(String url) {
            runOnUiThread(() -> connectWithHealthCheck(url));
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
