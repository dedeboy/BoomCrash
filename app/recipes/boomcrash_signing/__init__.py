"""Local p4a recipe: install a fixed debug keystore before Gradle builds the APK.

The default Android debug keystore is generated fresh inside each ephemeral CI
container, which changes the APK signing certificate and makes Android refuse
to update an installed build. Copying a stable debug key into ~/.android makes
every BoomCrash debug APK use the same certificate so future versions update
in place.
"""
import os
import shutil

from pythonforandroid.recipe import Recipe


class BoomCrashSigningRecipe(Recipe):
    version = "1"
    url = None
    depends = []

    def build_arch(self, arch):
        src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "debug.keystore")
        target_dir = os.path.expanduser("~/.android")
        os.makedirs(target_dir, exist_ok=True)
        shutil.copyfile(src, os.path.join(target_dir, "debug.keystore"))


recipe = BoomCrashSigningRecipe()
