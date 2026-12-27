# BoomCrash iOS build

**Important: Apple does not allow installing iOS apps directly from GitHub the
way Android installs APKs.** The options are:

1. **Standalone web app (easiest, no Mac)** - the `pwa/` folder is a complete
   app with the spike engine built in; it talks straight to Deriv from the
   phone. Host it anywhere (GitHub Pages) or run `boomcrash serve` once, open
   the URL in Safari, then Share -> **Add to Home Screen**. After that it runs
   from its own icon with no server and no PC.
2. **Native build (this folder)** - requires macOS + Xcode, then TestFlight or
   AltStore/SideStore to install on a device.

## Native build steps (macOS + Xcode)

```bash
# 1. system tools
xcode-select --install
brew install autoconf automake libtool pkg-config

# 2. kivy-ios toolchain
python3 -m pip install kivy-ios

# 3. build the Python dependencies for iOS (once)
toolchain build python3 kivy

# 4. create the Xcode project
toolchain create BoomCrash /path/to/boom_crash/ios

# 5. add the engine to the Xcode project
#    copy /path/to/boom_crash/boomcrash into the Xcode project so it is
#    bundled next to main.py, or point PYTHONPATH at it in the app target.

# 6. open and run on a device / TestFlight
open BoomCrash-ios/BoomCrash.xcodeproj
```

## Install on your iPhone

| Way | Requirement | Notes |
|---|---|---|
| TestFlight | Apple Developer account ($99/yr) | share a public link, install from it |
| AltStore / SideStore | free Apple ID + a PC | sideload the `.ipa`, re-sign every 7 days |
| PWA | nothing | `boomcrash serve` + Safari Add to Home Screen |

## Exporting an .ipa

In Xcode: Product -> Archive -> Distribute App -> App Store Connect (TestFlight)
or "Custom" -> "Ad Hoc"/"Development" for AltStore sideloading.
