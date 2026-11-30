#!/usr/bin/env bash
# Add the test activity alongside the original (unchanged) Kodi DEX files.
set -euo pipefail
apk=$(realpath "$1")
qa=$(cd "$(dirname "$0")" && pwd)
temp=$(mktemp -d)
trap 'rm -rf -- "$temp"' EXIT
cd "$temp"
sdk="$ANDROID_HOME/build-tools/34.0.0"
android="$ANDROID_HOME/platforms/android-34/android.jar"
mkdir -p classes dex
sed 's/@APP_PACKAGE@/org.xbmc.kodi/g' "$qa/../../xbmc/src/CinemaPreview.java.in" > CinemaPreview.java
javac --release 8 -cp "$android" -d classes CinemaPreview.java "$qa/PreviewSurfaceTest.java"
"$sdk/d8" --min-api 24 --lib "$android" --classpath classes --output dex classes/org/xbmc/kodi/PreviewSurfaceTest.class
cat > AndroidManifest.xml <<'XML'
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="org.xbmc.kodi.previewqa">
  <uses-sdk android:minSdkVersion="24" android:targetSdkVersion="28"/>
  <uses-permission android:name="android.permission.INTERNET"/>
  <application android:usesCleartextTraffic="true" android:theme="@android:style/Theme.Material.NoActionBar" android:hardwareAccelerated="true">
    <activity android:name="org.xbmc.kodi.PreviewSurfaceTest" android:exported="true"
      android:screenOrientation="landscape" android:launchMode="singleTop"/>
  </application>
</manifest>
XML
"$sdk/aapt" package -f -M AndroidManifest.xml -I "$android" -F unsigned.apk
python3 - "$apk" <<'PY'
import re
import sys
from zipfile import ZipFile
with ZipFile(sys.argv[1]) as source, ZipFile('unsigned.apk', 'a') as target:
    original = [name for name in source.namelist() if re.fullmatch(r'classes(?:\d+)?\.dex', name)]
    assert original and 'classes.dex' in original
    for name in original:
        target.writestr(name, source.read(name))
    target.write('dex/classes.dex', f'classes{len(original) + 1}.dex')
PY
"$sdk/zipalign" -f 4 unsigned.apk aligned.apk
keytool -genkeypair -keystore qa.jks -storepass android -keypass android -alias qa -keyalg RSA -keysize 2048 -validity 2 -dname 'CN=Disposable emulator test' >/dev/null
"$sdk/apksigner" sign --ks qa.jks --ks-pass pass:android --out test.apk aligned.apk
adb install test.apk
