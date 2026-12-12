# MLBB — what actually works

Everything here was established against the live package `com.mobile.legends`,
`versionName 22.2.26.12361`, `arm64-v8a`, 199 MB.

## 1. The package is a loader, not a game

```
assets/bin/Data/Managed/Metadata/global-metadata.dat            0 bytes
assets/bin/Data/Managed/Metadata/global-first-metadata.dat      0 bytes
assets/bin/Data/Managed/Metadata/global-csharp-metadata.dat     0 bytes
lib/arm64-v8a/libil2cpp.so                                 384,824 bytes
lib/arm64-v8a/libEncryptorP.so                              83,928 bytes
lib/arm64-v8a/libResources_z0_0..z1_4.so      2.1 MB each, entropy 8.00
assets/Document/android/LoadResMgrHigh_xxh_and.unity3d
```

The three metadata partitions are placeholders. `libil2cpp.so` is a thunk layer
(`il2cpp_api_lookup_symbol`, `m_il2cpp_*_ptr`). The payload arrives in
`libResources_z*` — entropy 8.00 on every 64 KB block, i.e. encrypted or
compressed, no byte-XOR shortcut — and `libEncryptorP.so` (`JNI_OnLoad`,
malloc/memcpy, no strings) does the decrypt in-process. Rest of the game data is
downloaded after first launch by `LoadResMgr`.

Consequence: `Il2CppDumper libil2cpp.so global-metadata.dat` cannot work on this
package. It isn't a version problem or a flag problem. There is nothing on disk
to parse.

## 2. Runtime dump, or nothing

Dump after the process has built the domain — login screen onwards.

```
install mlbb-gadget.apk  (this repo's mlbb-gadget workflow builds it)
adb forward tcp:27042 tcp:27042
frida -H 127.0.0.1:27042 -l scripts/mlbb-dump.js -o mlbb-dump.cs -q
```

`scripts/mlbb-dump.js` scans every loaded module for one that exports
`il2cpp_domain_get_assemblies` rather than assuming `libil2cpp.so`, because after
decryption the API host is not the file you saw in the zip. It walks
domain → assemblies → image → class → fields/methods and emits `dump.cs` with
real field offsets and method RVAs, chunked to stdout.

## 3. The three partitions (from the last good dump)

| Partition | Metadata | Assembly | Types | Methods |
|---|---|---|---|---|
| 1 | `global-metadata.dat` | `UnityEngine.CoreModule.dll` | 6,063 | 41,758 |
| 2 | `global-first-metadata.dat` | `Assembly-CSharp-firstpass.dll` | 1,701 | 11,846 |
| 3 | `global-csharp-metadata.dat` | `Assembly-CSharp.dll` | 20,375 | 150,770 |

Partition 3 is the one that matters for gameplay mods — hero definitions, combat
state machine, UI, networking.

## 4. Repack

```
apktool d -r -f -q -o dec app.apk        # -r: keep resources packed, no aapt pass
patch Application class smali            # System.loadLibrary("gadget")
put libgadget.so + libgadget.config.so   # lib/<abi>/
apktool b -o unsigned.apk dec
zipalign -p -f 4 unsigned.apk aligned.apk
apksigner sign --ks mlbb.keystore --out mlbb-gadget.apk aligned.apk
```

`-r` is not optional on a small box: full resource decode aborts inside aapt at
~2 GB RAM on a 481 MB tree.

Integrity: MLBB ships `libsigner.so` and a repacked APK is signed with a
different key. Expect the check to fire; that's the next link in the chain, not a
build defect.

## 5. Why the runner can't run the game

```
BlueStacks / LDPlayer / MEmu / Nox / Genymotion   hypervisor front-ends, need VT-x
android SDK emulator                              needs WHPX/HAXM, needs VT-x
redroid (container, no KVM)                       works, but x86_64 only
MLBB                                              arm64-v8a only
```

GitHub-hosted runners are Hyper-V guests with nested virtualisation disabled, so
there is no VT-x to expose. The only path left is TCG (software CPU emulation):

```
gh workflow run android-arm64.yml -f api=30
```

That boots `system-images;android-30;default;arm64-v8a` with `-accel off`.

It does not work. The emulator carries a hard guard:

```
FATAL | Avd's CPU Architecture 'arm64' is not supported by the QEMU2 emulator
        on x86_64 host. System image must match the host architecture.
```

Verified end to end: SDK installed, licences accepted, 548 MB image downloaded,
AVD created, launcher reached the image and refused. The guard lives in the
launcher, not in QEMU, so the only remaining route is calling the emulator's own
`qemu-system-aarch64` binary with a hand-built `-machine ranchu` argv. Research
project, not a workflow.

```
your phone + mlbb-gadget.apk      works today, this repo already builds it
ARM VPS with /dev/kvm             real arm64 emulator, costs money, permanent
hand-rolled qemu-system-aarch64   possible, unbounded time
GitHub-hosted runner              no. confirmed, not a config problem
```

## 6. Control channel

`main.yml` boots a box with RustDesk (for a human) plus a repo-polling agent (for
anything scripted). Orders go in `ctl/cmd.txt`, output comes back in `ctl/out.txt`.
See `ctl/README.md`.

## 7. APK sourcing

GitHub runner IPs are Cloudflare-403'd on every APK mirror tested:

```
apkpure 403   apkmirror 403   apkfab 403   apkcombo 200   apkdone 200   apkgk 200
```

So `mlbb-gadget.yml` takes an `apk_url` you host yourself. `d.apkpure.com` works
fine from an ordinary residential/VPS IP.
