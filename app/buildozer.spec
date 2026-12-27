[app]

title = BoomCrash EA
icon.filename = %(source.dir)s/data/icon.png
android.presplash_color = #070d18
package.name = boomcrash
package.domain = org.boomcrash
source.dir = .
source.include_exts = py,yaml,json,txt,pem,ttf,png,svg
source.exclude_dirs = tests,bin,.buildozer,_lib/__pycache__
version = 1.2.1
android.numeric_version = 1020100

requirements = python3,kivy,pyjnius,android,boomcrash_signing

orientation = portrait
fullscreen = 0

android.permissions = INTERNET, WAKE_LOCK, FOREGROUND_SERVICE, POST_NOTIFICATIONS
services = bckeepalive:service_keepalive.py:foreground:sticky
android.archs = arm64-v8a
android.allow_backup = False
android.release_artifact = apk
android.api = 33
android.minapi = 24
android.ndk = 25b
android.build_tools_version = 34.0.0
android.accept_sdk_license = True
android.logcat_filters = *:S python:V

# p4a
# pinned: the 2026.x python-for-android pipeline breaks on Android-tagged
# wheels for the app's python deps; v2024.01.21 is the last stable recipe set
p4a.branch = v2024.01.21

p4a.local_recipes = recipes

log_level = 2
warn_on_root = True

# Fixed debug signing key (repo file) so APK updates install over earlier builds.
# These options are injected into android { } by p4a's build.gradle template.
[app:android.add_compile_options]
} // end compileOptions
signingConfigs {
debug { // signing debug
storeFile file("../../../../../../recipes/boomcrash_signing/debug.keystore")
storeType "PKCS12"
keyAlias "androiddebugkey"
storePassword "android"
keyPassword "android"
} // end signing debug
} // end signingConfigs
buildTypes {
debug { // debug buildType
signingConfig signingConfigs.debug
} // end debug buildType
} // end buildTypes
compileOptions { // reopen compileOptions
