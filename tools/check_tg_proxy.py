#!/usr/bin/env python3
"""Проверка: до каких адресов Telegram достаёт ваш SOCKS5-прокси (TG_PROXY из .env). Пароль не выводится.

Запуск из папки проекта:  python tools/check_tg_proxy.py            (берёт TG_MT_PROXY, а если его нет, TG_PROXY из .env)
                          python tools/check_tg_proxy.py socks5://логин:пароль@адрес:порт   (проверить другой прокси)
Ничего не отправляет и не меняет: только открывает TCP-соединения через прокси и сразу закрывает.
"""
import sys
import time
from urllib.parse import urlparse

from dotenv import dotenv_values
from python_socks.sync import Proxy

TIMEOUT = 10
# (метка, адрес, порт, пояснение)
TARGETS = [
    ("api", "api.telegram.org", 443, "Bot API по имени (через него уходят файлы до 50 МБ)"),
    ("api_ip", "149.154.166.110", 443, "Bot API по IP-адресу (текущий адрес api.telegram.org; со временем может смениться)"),
    ("dc2", "149.154.167.51", 443, "дата-центр 2, MTProto: сюда ходит Telethon"),
    ("dc2_80", "149.154.167.51", 80, "дата-центр 2, порт 80"),
    ("dc1", "149.154.175.53", 443, "дата-центр 1"),
    ("dc3", "149.154.175.100", 443, "дата-центр 3"),
    ("dc4", "149.154.167.91", 443, "дата-центр 4"),
    ("dc5", "91.108.56.130", 443, "дата-центр 5"),
    ("dc2_v6", "2001:67c:4e8:f002::a", 443, "дата-центр 2 по IPv6 (подключение через прокси, на сервере IPv6 не нужен)"),
    ("dc4_v6", "2001:67c:4e8:f004::a", 443, "дата-центр 4 по IPv6"),
    ("other_ip", "1.1.1.1", 443, "не Telegram, по IP-адресу"),
    ("other_name", "example.com", 443, "не Telegram, по имени"),
]


def verdict(r: dict) -> str:
    dcs = [r[k] for k in ("dc2", "dc2_80", "dc1", "dc3", "dc4", "dc5")]
    v6 = [r.get("dc2_v6", False), r.get("dc4_v6", False)]
    if not r["api"]:
        return "Прокси не достаёт даже до api.telegram.org: проверьте адрес, порт и логин/пароль."
    if not any(dcs) and any(v6):
        return ("По IPv4 дата-центры Telegram недоступны, а по IPv6 прокси их открывает. Добавьте в .env TG_MT_IPV6=1 "
                "(и TG_MAX_MB=2000, TG_MTPROTO=1, если ещё не заданы): большие файлы пойдут по IPv6 через этот же прокси.")
    if all(dcs):
        return "Прокси достаёт до дата-центров Telegram: Telethon должен работать. Если нет, увеличьте TG_MT_TIMEOUT."
    if r["api"] and not r["api_ip"] and not r["other_ip"] and r["other_name"]:
        return ("Прокси принимает только имена сайтов и не пропускает соединения по IP-адресу (даже к api.telegram.org и 1.1.1.1). "
                "Telethon ходит в Telegram по IP, поэтому через такой прокси он не заработает.")
    if r["other_ip"] and not any(dcs):
        extra = ""
        if r["api"] and not r["api_ip"]:
            extra = (" Даже Bot API по IP-адресу не открывается, хотя по имени открывается: адреса Telegram режутся, а имена нет. "
                     "Это похоже на фильтр на пути до прокси (SOCKS5 не шифруется, адрес в запросе виден открытым текстом).")
        return ("Прокси пропускает другие адреса по IP, но не адреса дата-центров Telegram (MTProto)." + extra +
                " Проверьте тот же прокси через шифрованный SSH-туннель: ssh -N -D 127.0.0.1:1080 пользователь@адрес_VPS, затем "
                "python tools/check_tg_proxy.py socks5://127.0.0.1:1080 (см. README).")
    return "Результат смешанный: часть адресов Telegram доступна, часть нет. Пришлите вывод целиком."


def _proxy_url() -> str:
    if len(sys.argv) > 1:
        return sys.argv[1].strip()
    env = dotenv_values(".env")
    return (env.get("TG_MT_PROXY") or env.get("TG_PROXY") or "").strip()


url = _proxy_url() if __name__ == "__main__" else ""
if __name__ == "__main__":
    if not url:
        sys.exit("В .env не задан TG_MT_PROXY/TG_PROXY (запускайте из папки проекта) и адрес прокси не передан аргументом")
    u = urlparse(url)
    print(f"Прокси: {u.scheme}://{u.hostname}:{u.port} (логин: {u.username or '-'}, пароль: {'задан' if u.password else 'нет'})\n")
    res = {}
    for key, host, port, what in TARGETS:
        t = time.time()
        try:
            s = Proxy.from_url(url, rdns=True).connect(dest_host=host, dest_port=port, timeout=TIMEOUT)
            s.close()
            res[key] = True
            print(f"  OK    {time.time() - t:5.1f} c  {host}:{port}  {what}")
        except Exception as e:
            res[key] = False
            print(f"  СБОЙ  {time.time() - t:5.1f} c  {host}:{port}  {what}  [{type(e).__name__}: {str(e)[:60]}]")
    print(f"\nУдалось {sum(res.values())} из {len(TARGETS)}.\nВывод: {verdict(res)}")
