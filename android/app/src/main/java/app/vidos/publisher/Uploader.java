package app.vidos.publisher;

import android.content.ContentResolver;
import android.content.Context;
import android.database.Cursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;

import java.io.InputStream;

/** Связка Android и протокола: по Uri определяет имя и размер файла и отправляет его на сервер. */
final class Uploader {
    static final class Info {
        String name = "video.mp4";
        long size = -1;
    }

    static Info info(Context ctx, Uri uri) {
        Info info = new Info();
        ContentResolver cr = ctx.getContentResolver();
        Cursor cur = null;
        try {
            cur = cr.query(uri, new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE}, null, null, null);
            if (cur != null && cur.moveToFirst()) {
                int ni = cur.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                int si = cur.getColumnIndex(OpenableColumns.SIZE);
                if (ni >= 0 && !cur.isNull(ni)) info.name = cur.getString(ni);
                if (si >= 0 && !cur.isNull(si)) info.size = cur.getLong(si);
            }
        } catch (Exception ignored) {
            // имя и размер необязательны: ниже попробуем определить размер иначе
        } finally {
            if (cur != null) cur.close();
        }
        if (info.size <= 0) {
            ParcelFileDescriptor pfd = null;
            try {
                pfd = cr.openFileDescriptor(uri, "r");
                if (pfd != null) info.size = pfd.getStatSize();
            } catch (Exception ignored) {
                // размер останется неизвестным, отправка сообщит об этом
            } finally {
                if (pfd != null) {
                    try { pfd.close(); } catch (Exception ignored) { }
                }
            }
        }
        return info;
    }

    static Protocol.Result upload(Context ctx, Uri uri, Protocol.Options o, Protocol.Listener l) throws Exception {
        Info info = info(ctx, uri);
        InputStream in = ctx.getContentResolver().openInputStream(uri);
        if (in == null) throw new Protocol.Fatal("Не удалось открыть файл");
        try {
            return Protocol.publish(Cfg.baseUrl(ctx), Cfg.token(ctx), in, info.name, info.size, o, l);
        } finally {
            in.close();
        }
    }

    static String ping(Context ctx) throws Exception {
        return Protocol.ping(Cfg.baseUrl(ctx), Cfg.token(ctx));
    }
}
