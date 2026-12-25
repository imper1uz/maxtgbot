package app.vidos.publisher;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.util.Map;
import java.util.Random;

/**
 * Протокол обмена с сервером (см. maxtg/publisher.py): видео уходит частями по 4 МБ, потом опрашивается статус
 * публикации. Чистый Java без зависимостей от Android, поэтому проверяется на обычной JVM.
 */
final class Protocol {
    static final int CHUNK = 4 * 1024 * 1024;
    /** Паузы можно сократить в тестах. */
    static long retryBaseMs = 2000;
    static long pollMs = 2000;

    interface Listener { void onProgress(String text, int percent); }

    static final class Options {
        boolean tg = true, mx = true, mxFile = false;
        String caption = "";
    }

    /** Ошибка, после которой повторять бессмысленно: неверный токен, файл слишком большой и т.п. */
    static final class Fatal extends Exception {
        Fatal(String m) { super(m); }
    }

    static final class Result {
        final boolean ok;
        final String text;
        Result(boolean ok, String text) { this.ok = ok; this.text = text; }
    }

    private static final class Resp {
        final int code;
        final String body;
        Resp(int code, String body) { this.code = code; this.body = body; }
    }

    private interface Sink { void written(int n); }

    // ---------- Публичные операции ----------

    static String ping(String base, String token) throws Exception {
        check(base, token);
        Resp r = request("GET", base + "/pub/ping", token, null, 0, 10000, null);
        if (r.code == 401) throw new Fatal("Сервер доступен, но токен неверный");
        if (r.code == 404) throw new Fatal("Адрес отвечает, но такого пути нет: проверьте часть адреса после домена");
        if (r.code == 429) throw new Fatal("Слишком много запросов, подождите минуту");
        if (r.code != 200) throw new Fatal("Сервер ответил кодом " + r.code);
        Map<String, Object> j;
        try {
            j = MiniJson.parseObject(r.body);
        } catch (Exception e) {
            // например, nginx вернул главную страницу сайта: путь в адресе неверный
            throw new Fatal("Адрес отвечает, но это не сервер публикации: проверьте путь после домена");
        }
        String s = "Связь есть. Лимит Telegram: " + MiniJson.num(j, "telegram_limit_mb", 0)
                + " МБ, загрузка до " + MiniJson.num(j, "upload_limit_mb", 0) + " МБ";
        if (!MiniJson.bool(j, "max_chat_configured", false)) s += ". ВНИМАНИЕ: на сервере не задан чат MAX";
        return s;
    }

    static Result publish(String base, String token, InputStream in, String name, long size,
                          Options o, Listener l) throws Exception {
        check(base, token);
        if (!o.tg && !o.mx) throw new Fatal("Не выбран ни один адресат");
        if (size <= 0) throw new Fatal("Не удалось определить размер файла");

        final int n = (int) ((size + CHUNK - 1) / CHUNK);
        final String id = newId();
        final String common = "&n=" + n + "&name=" + enc(name) + "&tg=" + (o.tg ? 1 : 0) + "&mx=" + (o.mx ? 1 : 0)
                + "&mxfile=" + (o.mxFile ? 1 : 0) + "&cap=" + enc(o.caption);

        byte[] buf = new byte[CHUNK];
        long sentBefore = 0;
        for (int i = 0; i < n; i++) {
            final int want = (int) Math.min(CHUNK, size - (long) i * CHUNK);
            readFully(in, buf, want);
            final long before = sentBefore;
            final long total = size;
            final String label = name;
            final Listener fl = l;
            postChunk(base + "/pub/chunk?id=" + id + "&i=" + i + common, token, buf, want, new Sink() {
                long inAttempt = 0;
                public void written(int k) {
                    inAttempt += k;
                    int pct = (int) Math.min(100, (before + inAttempt) * 100 / total);
                    fl.onProgress(label + ": загрузка на сервер " + pct + "%", pct);
                }
            });
            sentBefore += want;
        }
        l.onProgress(name + ": сервер публикует…", 100);
        return waitResult(base, token, id, name, l);
    }

    // ---------- Внутреннее ----------

    private static void check(String base, String token) throws Fatal {
        if (base.length() == 0 || token.length() == 0) throw new Fatal("Укажите адрес сервера и токен в настройках");
    }

    private static Result waitResult(String base, String token, String id, String name, Listener l) throws Exception {
        long deadline = System.currentTimeMillis() + 3L * 3600 * 1000;
        int notFound = 0;
        while (System.currentTimeMillis() < deadline) {
            try {
                Resp r = request("GET", base + "/pub/status?id=" + id, token, null, 0, 30000, null);
                if (r.code == 200) {
                    Map<String, Object> j = MiniJson.parseObject(r.body);
                    String st = MiniJson.str(j, "state", "processing");
                    String txt = targets(MiniJson.obj(j, "targets"));
                    if (!"processing".equals(st)) return new Result("done".equals(st), txt);
                    l.onProgress(name + ": сервер публикует (" + txt + ")", 100);
                } else if (r.code == 404) {
                    if (++notFound > 5) return new Result(false, "статус неизвестен (сервер перезапущен?)");
                } else if (r.code == 401) {
                    throw new Fatal("Неверный токен");
                }
            } catch (IOException e) {
                // временная потеря связи: просто ждём и спрашиваем снова
            }
            Thread.sleep(pollMs);
        }
        return new Result(false, "время ожидания публикации истекло");
    }

    private static String targets(Map<String, Object> t) {
        if (t == null) return "";
        StringBuilder sb = new StringBuilder();
        for (Map.Entry<String, Object> e : t.entrySet()) {
            if (sb.length() > 0) sb.append("; ");
            String k = e.getKey();
            sb.append("telegram".equals(k) ? "Telegram" : "max".equals(k) ? "MAX" : k).append(": ").append(e.getValue());
        }
        return sb.toString();
    }

    private static void postChunk(String url, String token, byte[] buf, int len, Sink sink) throws Exception {
        IOException last = null;
        for (int attempt = 1; attempt <= 5; attempt++) {
            try {
                Resp r = request("POST", url, token, buf, len, 120000, sink);
                if (r.code >= 200 && r.code < 300) return;
                if (r.code == 401) throw new Fatal("Неверный токен");
                if (r.code == 413) throw new Fatal("Файл больше лимита сервера");
                if (r.code >= 400 && r.code < 500) throw new Fatal("Сервер отклонил запрос (" + r.code + "): " + shorten(r.body));
                last = new IOException("HTTP " + r.code);
            } catch (IOException e) {
                last = e;
            }
            Thread.sleep(retryBaseMs * attempt);
        }
        throw new IOException("Нет связи с сервером: " + (last == null ? "" : last.getMessage()));
    }

    private static Resp request(String method, String url, String token, byte[] body, int len,
                                int readTimeoutMs, Sink sink) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        try {
            c.setRequestMethod(method);
            c.setConnectTimeout(15000);
            c.setReadTimeout(readTimeoutMs);
            c.setUseCaches(false);
            c.setRequestProperty("X-Token", token);
            if (body != null) {
                c.setDoOutput(true);
                c.setFixedLengthStreamingMode(len);
                c.setRequestProperty("Content-Type", "application/octet-stream");
                OutputStream os = c.getOutputStream();
                try {
                    int off = 0;
                    while (off < len) {
                        int k = Math.min(64 * 1024, len - off);
                        os.write(body, off, k);
                        off += k;
                        if (sink != null) sink.written(k);
                    }
                    os.flush();
                } finally {
                    os.close();
                }
            }
            int code = c.getResponseCode();
            InputStream is = code >= 400 ? c.getErrorStream() : c.getInputStream();
            return new Resp(code, is == null ? "" : readAll(is));
        } finally {
            c.disconnect();
        }
    }

    private static String readAll(InputStream is) throws IOException {
        try {
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            byte[] b = new byte[4096];
            int k;
            while ((k = is.read(b)) > 0) bos.write(b, 0, k);
            return new String(bos.toByteArray(), "UTF-8");
        } finally {
            is.close();
        }
    }

    private static void readFully(InputStream in, byte[] buf, int want) throws IOException {
        int off = 0;
        while (off < want) {
            int k = in.read(buf, off, want - off);
            if (k < 0) throw new IOException("Файл закончился раньше, чем ожидалось (изменился во время отправки?)");
            off += k;
        }
    }

    private static String enc(String s) {
        try {
            return URLEncoder.encode(s == null ? "" : s, "UTF-8");
        } catch (java.io.UnsupportedEncodingException e) {
            throw new IllegalStateException(e);
        }
    }

    private static String shorten(String s) {
        s = s == null ? "" : s.trim();
        return s.length() > 160 ? s.substring(0, 160) + "…" : s;
    }

    private static String newId() {
        return "a" + Long.toString(System.currentTimeMillis(), 36) + Integer.toString(new Random().nextInt(1679616), 36);
    }
}
