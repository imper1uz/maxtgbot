package app.vidos.publisher;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.ClipData;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.net.Uri;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;

import java.util.ArrayList;

/**
 * Служба переднего плана: отправляет выбранные видео по очереди. Работает, даже если приложение свернуто
 * или закрыто, пока идёт загрузка (иначе система убила бы длинную загрузку большого видео).
 */
public class UploadService extends Service {
    private static final String CH_PROGRESS = "progress";
    private static final String CH_RESULT = "result";
    private static final int ID_PROGRESS = 1;
    private static final int ID_RESULT = 2;

    private static final class Job {
        final Uri uri;
        final Protocol.Options options;
        Job(Uri uri, Protocol.Options options) { this.uri = uri; this.options = options; }
    }

    private final ArrayList<Job> queue = new ArrayList<Job>();
    private boolean running = false;
    private int lastStartId = 0;
    private int total = 0, ok = 0, failed = 0;
    private NotificationManager nm;

    @Override
    public IBinder onBind(Intent intent) { return null; }

    @Override
    public void onCreate() {
        super.onCreate();
        nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        nm.createNotificationChannel(new NotificationChannel(CH_PROGRESS, "Ход отправки", NotificationManager.IMPORTANCE_LOW));
        nm.createNotificationChannel(new NotificationChannel(CH_RESULT, "Результат отправки", NotificationManager.IMPORTANCE_DEFAULT));
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        lastStartId = startId;
        Notification n = progressNotification("Подготовка…", -1);
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(ID_PROGRESS, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        } else {
            startForeground(ID_PROGRESS, n);
        }

        if (intent != null) {
            Protocol.Options o = new Protocol.Options();
            o.tg = intent.getBooleanExtra("tg", true);
            o.mx = intent.getBooleanExtra("mx", true);
            o.mxFile = intent.getBooleanExtra("mxfile", false);
            String cap = intent.getStringExtra("cap");
            o.caption = cap == null ? "" : cap;
            ClipData cd = intent.getClipData();
            synchronized (queue) {
                if (cd != null) {
                    for (int i = 0; i < cd.getItemCount(); i++) {
                        Uri u = cd.getItemAt(i).getUri();
                        if (u != null) {
                            queue.add(new Job(u, o));
                            total++;
                        }
                    }
                }
                if (!running && !queue.isEmpty()) {
                    running = true;
                    new Thread(worker, "upload-worker").start();
                }
            }
        }
        synchronized (queue) {
            if (!running) finishService();
        }
        return START_NOT_STICKY;
    }

    private final Runnable worker = new Runnable() {
        public void run() {
            PowerManager pm = (PowerManager) getSystemService(Context.POWER_SERVICE);
            PowerManager.WakeLock wl = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "vidos:upload");
            wl.acquire(3L * 60 * 60 * 1000);  // не дольше 3 часов
            try {
                for (;;) {
                    Job job;
                    synchronized (queue) {
                        if (queue.isEmpty()) {
                            running = false;
                            break;
                        }
                        job = queue.remove(0);
                    }
                    process(job);
                }
            } finally {
                if (wl.isHeld()) wl.release();
            }
            synchronized (queue) {
                if (!running) finishService();
            }
        }
    };

    private void process(Job job) {
        String name = Uploader.info(this, job.uri).name;
        Status.setCurrent(name + ": подготовка…");
        try {
            Protocol.Result r = Uploader.upload(this, job.uri, job.options, new Protocol.Listener() {
                public void onProgress(String text, int percent) {
                    Status.setCurrent(text);
                    nm.notify(ID_PROGRESS, progressNotification(text, percent));
                }
            });
            if (r.ok) ok++; else failed++;
            Status.finish((r.ok ? "✓ " : "✗ ") + name + "\n   " + r.text);
        } catch (Exception e) {
            failed++;
            String m = e.getMessage();
            Status.finish("✗ " + name + "\n   " + (m == null || m.length() == 0 ? e.getClass().getSimpleName() : m));
        }
    }

    private void finishService() {
        stopForeground(true);
        if (total > 0) {
            String text = ok + " из " + total + " отправлено" + (failed > 0 ? ", с ошибками: " + failed : "");
            Notification.Builder b = new Notification.Builder(this, CH_RESULT)
                    .setSmallIcon(failed > 0 ? android.R.drawable.stat_notify_error : android.R.drawable.stat_sys_upload_done)
                    .setContentTitle(failed > 0 ? "Отправка завершена с ошибками" : "Видео отправлено")
                    .setContentText(text)
                    .setContentIntent(openApp())
                    .setAutoCancel(true);
            nm.notify(ID_RESULT, b.build());
        }
        total = ok = failed = 0;
        stopSelf(lastStartId);
    }

    private PendingIntent openApp() {
        return PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class),
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    private Notification progressNotification(String text, int percent) {
        Notification.Builder b = new Notification.Builder(this, CH_PROGRESS)
                .setSmallIcon(android.R.drawable.stat_sys_upload)
                .setContentTitle("Отправка видео (" + Math.min(ok + failed + 1, Math.max(total, 1)) + "/" + Math.max(total, 1) + ")")
                .setContentText(text)
                .setContentIntent(openApp())
                .setOngoing(true)
                .setOnlyAlertOnce(true);
        if (percent >= 0) b.setProgress(100, percent, false);
        else b.setProgress(0, 0, true);
        return b.build();
    }
}
