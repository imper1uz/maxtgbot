package app.vidos.publisher;

import java.io.File;
import java.io.FileInputStream;
import java.io.InputStream;

/** Проверка протокола на обычной JVM (не входит в APK): java ProtocolTest <режим> <адрес> <токен> [файл имя tg mx mxfile подпись] */
public class ProtocolTest {
    public static void main(String[] a) throws Exception {
        Protocol.retryBaseMs = 20;
        Protocol.pollMs = 100;
        String mode = a[0], base = a[1], token = a[2];
        try {
            if (mode.equals("ping")) {
                System.out.println("PING: " + Protocol.ping(base, token));
                return;
            }
            File f = new File(a[3]);
            Protocol.Options o = new Protocol.Options();
            o.tg = a[5].equals("1");
            o.mx = a[6].equals("1");
            o.mxFile = a[7].equals("1");
            o.caption = a[8];
            InputStream in = new FileInputStream(f);
            final int[] last = {-1};
            Protocol.Result r = Protocol.publish(base, token, in, a[4], f.length(), o, new Protocol.Listener() {
                public void onProgress(String text, int pct) {
                    if (pct / 25 != last[0] / 25) System.out.println("  прогресс: " + text);
                    last[0] = pct;
                }
            });
            System.out.println("RESULT: ok=" + r.ok + " | " + r.text);
        } catch (Protocol.Fatal e) {
            System.out.println("FATAL: " + e.getMessage());
        } catch (Exception e) {
            System.out.println("ERROR: " + e.getClass().getSimpleName() + ": " + e.getMessage());
        }
    }
}
