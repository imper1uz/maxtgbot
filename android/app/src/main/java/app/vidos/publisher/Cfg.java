package app.vidos.publisher;

import android.content.Context;
import android.content.SharedPreferences;

/** Настройки приложения (адрес сервера, токен, адресаты). */
final class Cfg {
    private static SharedPreferences sp(Context c) {
        return c.getSharedPreferences("cfg", Context.MODE_PRIVATE);
    }

    static String url(Context c) { return sp(c).getString("url", ""); }
    static String token(Context c) { return sp(c).getString("token", ""); }
    static boolean tg(Context c) { return sp(c).getBoolean("tg", true); }
    static boolean mx(Context c) { return sp(c).getBoolean("mx", true); }
    static boolean mxFile(Context c) { return sp(c).getBoolean("mxfile", false); }

    static void save(Context c, String url, String token, boolean tg, boolean mx, boolean mxFile) {
        sp(c).edit().putString("url", url.trim()).putString("token", token.trim())
                .putBoolean("tg", tg).putBoolean("mx", mx).putBoolean("mxfile", mxFile).apply();
    }

    /** Адрес сервера без пробелов и закрывающего слэша; без схемы добавляется http://. */
    static String baseUrl(Context c) {
        String u = url(c).trim();
        if (u.length() == 0) return "";
        if (!u.startsWith("http://") && !u.startsWith("https://")) u = "http://" + u;
        while (u.endsWith("/")) u = u.substring(0, u.length() - 1);
        return u;
    }
}
