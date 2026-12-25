package app.vidos.publisher;

import java.util.ArrayList;

/** Журнал для экрана: завершённые отправки и текущая операция. Общий для службы и активности. */
final class Status {
    private static final ArrayList<String> history = new ArrayList<String>();
    private static String current = "";

    static synchronized void setCurrent(String s) { current = s; }

    static synchronized void info(String s) {
        history.add(s);
        if (history.size() > 40) history.remove(0);
    }

    static synchronized void finish(String s) {
        info(s);
        current = "";
    }

    static synchronized String render() {
        StringBuilder sb = new StringBuilder();
        for (int i = history.size() - 1; i >= 0; i--) sb.append(history.get(i)).append("\n\n");
        if (current.length() > 0) sb.insert(0, "▶ " + current + "\n\n");
        return sb.length() == 0 ? "Здесь появится ход отправки." : sb.toString().trim();
    }
}
