package app.vidos.publisher;

import android.app.Activity;
import android.content.ClipData;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import java.util.ArrayList;

/**
 * Единственный экран: настройки сервера, выбор адресатов, выбор видео и журнал отправки.
 * Видео можно также отправить из галереи: «Поделиться» -> это приложение.
 */
public class MainActivity extends Activity {
    private static final int REQ_PICK = 1;
    private static final int REQ_NOTIF = 2;

    private EditText etUrl, etToken, etCaption;
    private CheckBox cbTg, cbMx, cbMxFile;
    private TextView tvSelected, tvLog;
    private Button btnSend;
    private final ArrayList<Uri> selected = new ArrayList<Uri>();
    private final Handler handler = new Handler(Looper.getMainLooper());

    private String lastLog = "";
    private final Runnable refresher = new Runnable() {
        public void run() {
            String t = Status.render();
            if (!t.equals(lastLog)) {
                lastLog = t;
                tvLog.setText(t);
            }
            handler.postDelayed(this, 700);
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        buildUi();
        etUrl.setText(Cfg.url(this));
        etToken.setText(Cfg.token(this));
        cbTg.setChecked(Cfg.tg(this));
        cbMx.setChecked(Cfg.mx(this));
        cbMxFile.setChecked(Cfg.mxFile(this));
        handleIntent(getIntent());
        refreshSelected();
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission("android.permission.POST_NOTIFICATIONS") != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"}, REQ_NOTIF);
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleIntent(intent);
        refreshSelected();
    }

    @Override
    protected void onResume() {
        super.onResume();
        handler.post(refresher);
    }

    @Override
    protected void onPause() {
        super.onPause();
        handler.removeCallbacks(refresher);
        saveCfg();
    }

    // ---------- Интерфейс ----------

    private int dp(int v) {
        return (int) (v * getResources().getDisplayMetrics().density + 0.5f);
    }

    private TextView label(String text) {
        TextView t = new TextView(this);
        t.setText(text);
        t.setTextSize(15);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setPadding(0, dp(16), 0, dp(4));
        return t;
    }

    private Button button(String text, View.OnClickListener l) {
        Button b = new Button(this);
        b.setText(text);
        b.setAllCaps(false);
        b.setOnClickListener(l);
        return b;
    }

    private EditText edit(String hint, int inputType) {
        EditText e = new EditText(this);
        e.setHint(hint);
        e.setInputType(inputType);
        return e;
    }

    private void buildUi() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(16), dp(8), dp(16), dp(24));

        root.addView(label("Сервер"));
        etUrl = edit("https://домен/vidos-… или http://адрес:8780", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        root.addView(etUrl);
        etToken = edit("Токен (PUBLISH_TOKEN)", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        root.addView(etToken);
        root.addView(button("Проверить связь", new View.OnClickListener() {
            public void onClick(View v) { checkConnection(); }
        }));

        root.addView(label("Куда отправить"));
        cbTg = new CheckBox(this);
        cbTg.setText("Telegram (оригинал, без пережатия)");
        root.addView(cbTg);
        cbMx = new CheckBox(this);
        cbMx.setText("MAX");
        root.addView(cbMx);
        cbMxFile = new CheckBox(this);
        cbMxFile.setText("В MAX как файл (без пережатия до 720p, но без предпросмотра)");
        root.addView(cbMxFile);

        root.addView(label("Подпись (необязательно)"));
        etCaption = edit("Текст к видео", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE);
        root.addView(etCaption);

        root.addView(label("Видео"));
        root.addView(button("Выбрать видео…", new View.OnClickListener() {
            public void onClick(View v) { pickVideos(); }
        }));
        tvSelected = new TextView(this);
        tvSelected.setPadding(0, dp(8), 0, dp(8));
        root.addView(tvSelected);
        btnSend = button("Отправить", new View.OnClickListener() {
            public void onClick(View v) { send(); }
        });
        root.addView(btnSend);
        root.addView(button("Сбросить выбор", new View.OnClickListener() {
            public void onClick(View v) {
                selected.clear();
                refreshSelected();
            }
        }));

        root.addView(label("Ход отправки"));
        tvLog = new TextView(this);
        tvLog.setTypeface(Typeface.MONOSPACE);
        tvLog.setTextSize(12);
        tvLog.setTextIsSelectable(true);
        root.addView(tvLog, new ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        ScrollView sv = new ScrollView(this);
        sv.addView(root);
        setContentView(sv);
    }

    // ---------- Действия ----------

    private void saveCfg() {
        Cfg.save(this, etUrl.getText().toString(), etToken.getText().toString(),
                cbTg.isChecked(), cbMx.isChecked(), cbMxFile.isChecked());
    }

    private void checkConnection() {
        saveCfg();
        Status.info("Проверяю связь…");
        new Thread(new Runnable() {
            public void run() {
                try {
                    Status.info("✓ " + Uploader.ping(MainActivity.this));
                } catch (Exception e) {
                    String m = e.getMessage();
                    Status.info("✗ " + (m == null || m.length() == 0 ? e.getClass().getSimpleName() : m));
                }
            }
        }).start();
    }

    private void pickVideos() {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("video/*");
        i.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
        startActivityForResult(i, REQ_PICK);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != REQ_PICK || resultCode != RESULT_OK || data == null) return;
        ClipData cd = data.getClipData();
        if (cd != null) {
            for (int i = 0; i < cd.getItemCount(); i++) addSelected(cd.getItemAt(i).getUri());
        } else if (data.getData() != null) {
            addSelected(data.getData());
        }
        refreshSelected();
    }

    /** Видео, переданные из другого приложения через «Поделиться». */
    private void handleIntent(Intent intent) {
        if (intent == null) return;
        String a = intent.getAction();
        if (Intent.ACTION_SEND.equals(a)) {
            addSelected((Uri) intent.getParcelableExtra(Intent.EXTRA_STREAM));
        } else if (Intent.ACTION_SEND_MULTIPLE.equals(a)) {
            ArrayList<Uri> list = intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
            if (list != null) {
                for (Uri u : list) addSelected(u);
            }
        }
    }

    private void addSelected(Uri u) {
        if (u != null && !selected.contains(u)) selected.add(u);
    }

    private void refreshSelected() {
        if (selected.isEmpty()) {
            tvSelected.setText("Ничего не выбрано. Можно также открыть видео в галерее и нажать «Поделиться» → «Видосы».");
            btnSend.setEnabled(false);
            return;
        }
        long total = 0;
        StringBuilder names = new StringBuilder();
        for (int i = 0; i < selected.size(); i++) {
            Uploader.Info info = Uploader.info(this, selected.get(i));
            if (info.size > 0) total += info.size;
            if (i < 3) names.append("\n• ").append(info.name);
        }
        if (selected.size() > 3) names.append("\n… и ещё ").append(selected.size() - 3);
        tvSelected.setText("Выбрано: " + selected.size() + " (" + (total / (1024 * 1024)) + " МБ)" + names);
        btnSend.setEnabled(true);
    }

    private void send() {
        saveCfg();
        if (selected.isEmpty()) return;
        if (!cbTg.isChecked() && !cbMx.isChecked()) {
            Toast.makeText(this, "Выберите, куда отправлять", Toast.LENGTH_SHORT).show();
            return;
        }
        if (Cfg.baseUrl(this).length() == 0 || Cfg.token(this).length() == 0) {
            Toast.makeText(this, "Укажите адрес сервера и токен", Toast.LENGTH_SHORT).show();
            return;
        }
        Intent i = new Intent(this, UploadService.class);
        ClipData cd = null;
        for (Uri u : selected) {
            if (cd == null) cd = ClipData.newRawUri("videos", u);
            else cd.addItem(new ClipData.Item(u));
        }
        i.setClipData(cd);
        i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);  // служба получит право читать выбранные файлы
        i.putExtra("tg", cbTg.isChecked());
        i.putExtra("mx", cbMx.isChecked());
        i.putExtra("mxfile", cbMxFile.isChecked());
        i.putExtra("cap", etCaption.getText().toString().trim());
        startForegroundService(i);
        Status.info("В очередь поставлено видео: " + selected.size());
        selected.clear();
        etCaption.setText("");
        refreshSelected();
    }
}
