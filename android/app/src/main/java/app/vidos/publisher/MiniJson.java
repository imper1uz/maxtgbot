package app.vidos.publisher;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Минимальный разбор JSON (ответы сервера простые). Без зависимостей, поэтому код проверяется и вне Android. */
final class MiniJson {
    private final String s;
    private int p;

    private MiniJson(String s) { this.s = s; }

    @SuppressWarnings("unchecked")
    static Map<String, Object> parseObject(String text) throws Exception {
        MiniJson j = new MiniJson(text);
        Object v = j.value();
        if (!(v instanceof Map)) throw new Exception("Ожидался JSON-объект");
        return (Map<String, Object>) v;
    }

    @SuppressWarnings("unchecked")
    static Map<String, Object> obj(Map<String, Object> m, String key) {
        Object v = m.get(key);
        return v instanceof Map ? (Map<String, Object>) v : null;
    }

    static String str(Map<String, Object> m, String key, String def) {
        Object v = m.get(key);
        return v instanceof String ? (String) v : def;
    }

    static long num(Map<String, Object> m, String key, long def) {
        Object v = m.get(key);
        return v instanceof Double ? ((Double) v).longValue() : def;
    }

    static boolean bool(Map<String, Object> m, String key, boolean def) {
        Object v = m.get(key);
        return v instanceof Boolean ? (Boolean) v : def;
    }

    private void ws() { while (p < s.length() && Character.isWhitespace(s.charAt(p))) p++; }

    private Object value() throws Exception {
        ws();
        if (p >= s.length()) throw new Exception("Неожиданный конец JSON");
        char c = s.charAt(p);
        if (c == '{') return object();
        if (c == '[') return array();
        if (c == '"') return string();
        if (s.startsWith("true", p)) { p += 4; return Boolean.TRUE; }
        if (s.startsWith("false", p)) { p += 5; return Boolean.FALSE; }
        if (s.startsWith("null", p)) { p += 4; return null; }
        int st = p;
        while (p < s.length() && "+-0123456789.eE".indexOf(s.charAt(p)) >= 0) p++;
        if (st == p) throw new Exception("Неожиданный символ в JSON: " + c);
        return Double.valueOf(s.substring(st, p));
    }

    private Map<String, Object> object() throws Exception {
        Map<String, Object> m = new LinkedHashMap<String, Object>();
        p++; // {
        ws();
        if (s.charAt(p) == '}') { p++; return m; }
        for (;;) {
            ws();
            String k = string();
            ws();
            if (s.charAt(p++) != ':') throw new Exception("Ожидалось ':'");
            m.put(k, value());
            ws();
            char c = s.charAt(p++);
            if (c == '}') return m;
            if (c != ',') throw new Exception("Ожидалось ',' или '}'");
        }
    }

    private List<Object> array() throws Exception {
        List<Object> l = new ArrayList<Object>();
        p++; // [
        ws();
        if (s.charAt(p) == ']') { p++; return l; }
        for (;;) {
            l.add(value());
            ws();
            char c = s.charAt(p++);
            if (c == ']') return l;
            if (c != ',') throw new Exception("Ожидалось ',' или ']'");
        }
    }

    private String string() throws Exception {
        if (s.charAt(p) != '"') throw new Exception("Ожидалась строка");
        p++;
        StringBuilder sb = new StringBuilder();
        for (;;) {
            char c = s.charAt(p++);
            if (c == '"') return sb.toString();
            if (c != '\\') { sb.append(c); continue; }
            char e = s.charAt(p++);
            switch (e) {
                case 'n': sb.append('\n'); break;
                case 't': sb.append('\t'); break;
                case 'r': sb.append('\r'); break;
                case 'b': sb.append('\b'); break;
                case 'f': sb.append('\f'); break;
                case 'u': sb.append((char) Integer.parseInt(s.substring(p, p + 4), 16)); p += 4; break;
                default: sb.append(e); // \" \\ \/
            }
        }
    }
}
