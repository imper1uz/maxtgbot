#!/usr/bin/env bash
# Сборка APK без Gradle: aapt + javac + dx + zipalign + apksigner.
# Нужны: JDK 17+, пакеты aapt, dalvik-exchange, zipalign, apksigner (Debian/Ubuntu: apt install ...) и android.jar (API 30+):
#   curl -L -o android.jar https://raw.githubusercontent.com/Sable/android-platforms/master/android-30/android.jar
# Результат: build/vidos.apk (подписан ключом debug.keystore из этой папки).
# В коде нет лямбд и ссылок на методы: dx их не поддерживает (Gradle/D8 поддерживает, но этот скрипт нет).
set -euo pipefail
cd "$(dirname "$0")"

ANDROID_JAR="${ANDROID_JAR:-android.jar}"
SRC=app/src/main
OUT=build
[ -f "$ANDROID_JAR" ] || { echo "Не найден $ANDROID_JAR (см. комментарий в начале скрипта)"; exit 1; }

rm -rf "$OUT" && mkdir -p "$OUT/classes"

# 1. Манифест для aapt: к исходному добавляется <uses-sdk> (в Gradle эти значения задаются в build.gradle)
sed '0,/<uses-permission/s||<uses-sdk android:minSdkVersion="26" android:targetSdkVersion="30" />\n    <uses-permission|' \
    "$SRC/AndroidManifest.xml" > "$OUT/AndroidManifest.xml"

# 2. Ресурсы и манифест -> APK без кода
aapt package -f -M "$OUT/AndroidManifest.xml" -S "$SRC/res" -I "$ANDROID_JAR" -F "$OUT/unsigned.apk"

# 3. Java -> .class -> classes.dex
javac -Xlint:-options --release 8 -encoding UTF-8 -cp "$ANDROID_JAR" -d "$OUT/classes" $(find "$SRC/java" -name '*.java')
dalvik-exchange --dex --min-sdk-version=26 --output="$OUT/classes.dex" "$OUT/classes"

# 4. Добавить код, выровнять и подписать
( cd "$OUT" && aapt add unsigned.apk classes.dex > /dev/null )
zipalign -f -p 4 "$OUT/unsigned.apk" "$OUT/aligned.apk"
apksigner sign --ks debug.keystore --ks-pass pass:android --key-pass pass:android --out "$OUT/vidos.apk" "$OUT/aligned.apk"
apksigner verify "$OUT/vidos.apk"
rm -f "$OUT/unsigned.apk" "$OUT/aligned.apk" "$OUT/vidos.apk.idsig"
echo "Готово: $OUT/vidos.apk ($(du -h "$OUT/vidos.apk" | cut -f1))"
