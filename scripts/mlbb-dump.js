// MLBB runtime il2cpp dumper (frida)
//
//   adb forward tcp:27042 tcp:27042
//   frida -H 127.0.0.1:27042 -l mlbb-dump.js -o mlbb-dump.cs -q
//
// MLBB ships no usable metadata on disk: global-metadata.dat and its two
// partitions are 0-byte placeholders, libil2cpp.so is a 384 KB thunk layer, and
// the real payload arrives in libResources_z*.so (entropy 8) decrypted by
// libEncryptorP.so at class-init. So the only way in is after the runtime has
// built the domain — which is exactly here.
//
// The module that exports the il2cpp API is not always named libil2cpp.so after
// loading, so this scans every module for the export instead of guessing.

const MAX_CLASSES = 120000;   // ceiling: a corrupt image chain must not hang us
const MAX_FIELDS  = 8000;     // per class
const MAX_METHODS = 20000;    // per class

function findApiModule() {
  const probe = 'il2cpp_domain_get_assemblies';
  for (const m of Process.enumerateModules()) {
    if (Module.findExportByName(m.name, probe)) return m;
  }
  return null;
}

function fn(mod, name, ret, args) {
  const addr = Module.findExportByName(mod.name, name);
  if (!addr) return null;
  try { return new NativeFunction(addr, ret, args); } catch (e) { return null; }
}

function str(p) {
  try { return p.isNull() ? '' : p.readUtf8String(); } catch (e) { return ''; }
}

const mod = findApiModule();
if (!mod) {
  console.log('[!] no module exports the il2cpp API yet - attach later, after the game boots to the login screen');
  console.log('[!] loaded modules: ' + Process.enumerateModules().map(m => m.name).join(', ').slice(0, 2000));
} else {
  console.log('[*] il2cpp api host: ' + mod.name + ' @ ' + mod.base);

  const domain   = fn(mod, 'il2cpp_domain_get', 'pointer', []);
  const asms     = fn(mod, 'il2cpp_domain_get_assemblies', 'pointer', ['pointer', 'pointer']);
  const imgOf    = fn(mod, 'il2cpp_assembly_get_image', 'pointer', ['pointer']);
  const imgName  = fn(mod, 'il2cpp_image_get_name', 'pointer', ['pointer']);
  const clsCount = fn(mod, 'il2cpp_image_get_class_count', 'uint32', ['pointer']);
  const clsAt    = fn(mod, 'il2cpp_image_get_class', 'pointer', ['pointer', 'uint32']);
  const clsNs    = fn(mod, 'il2cpp_class_get_namespace', 'pointer', ['pointer']);
  const clsName  = fn(mod, 'il2cpp_class_get_name', 'pointer', ['pointer']);
  const fieldsIt = fn(mod, 'il2cpp_class_get_fields', 'pointer', ['pointer', 'pointer']);
  const fName    = fn(mod, 'il2cpp_field_get_name', 'pointer', ['pointer']);
  const fOffset  = fn(mod, 'il2cpp_field_get_offset', 'int32', ['pointer']);
  const fType    = fn(mod, 'il2cpp_field_get_type', 'pointer', ['pointer']);
  const tName    = fn(mod, 'il2cpp_type_get_name', 'pointer', ['pointer']);
  const methIt   = fn(mod, 'il2cpp_class_get_methods', 'pointer', ['pointer', 'pointer']);
  const mName    = fn(mod, 'il2cpp_method_get_name', 'pointer', ['pointer']);
  const mParams  = fn(mod, 'il2cpp_method_get_param_count', 'uint32', ['pointer']);
  const mAddr    = fn(mod, 'il2cpp_method_get_pointer', 'pointer', ['pointer']);

  if (!domain || !asms) {
    console.log('[!] il2cpp_domain_get* not resolvable - aborting clean');
  } else {
    const out = [];
    out.push('// MLBB runtime il2cpp dump');
    out.push('// module: ' + mod.name + ' base=' + mod.base);
    out.push('// process: ' + Process.id + ' arch=' + Process.arch);

    const sizePtr = Memory.alloc(4);
    const list = asms(domain(), sizePtr);
    const count = sizePtr.readU32();
    out.push('// assemblies: ' + count);
    console.log('[*] assemblies: ' + count);

    let totalClasses = 0;
    for (let a = 0; a < count && totalClasses < MAX_CLASSES; a++) {
      const asm = list.add(a * Process.pointerSize).readPointer();
      if (asm.isNull()) continue;
      const img = imgOf ? imgOf(asm) : ptr(0);
      if (img.isNull()) continue;
      const name = imgName ? str(imgName(img)) : 'image' + a;
      const n = clsCount ? clsCount(img) : 0;
      out.push('');
      out.push('// ===== image: ' + name + ' (' + n + ' classes) =====');

      for (let c = 0; c < n && totalClasses < MAX_CLASSES; c++, totalClasses++) {
        const k = clsAt(img, c);
        if (k.isNull()) continue;
        const cn = clsName ? str(clsName(k)) : '';
        if (!cn) continue;
        const ns = clsNs ? str(clsNs(k)) : '';
        out.push('');
        out.push('// namespace: ' + ns);
        out.push('public class ' + cn + ' {');

        if (fieldsIt && fName) {
          const it = Memory.alloc(Process.pointerSize);
          it.writePointer(ptr(0));
          let f, nf = 0;
          while (nf++ < MAX_FIELDS && (f = fieldsIt(k, it)) && !f.isNull()) {
            const name2 = str(fName(f));
            if (!name2) break;
            const t = fType ? fType(f) : ptr(0);
            const tn = t.isNull() ? '?' : str(tName(t));
            out.push('  public ' + tn + ' ' + name2 + '; // 0x' + (fOffset ? fOffset(f) : 0).toString(16));
          }
        }

        if (methIt && mName) {
          const it2 = Memory.alloc(Process.pointerSize);
          it2.writePointer(ptr(0));
          let m, nm = 0;
          while (nm++ < MAX_METHODS && (m = methIt(k, it2)) && !m.isNull()) {
            const mn = str(mName(m));
            if (!mn) break;
            const addr = mAddr ? mAddr(m) : ptr(0);
            const off = addr.isNull() ? '?' : addr.sub(mod.base).toString();
            out.push('  public void ' + mn + '(); // ' + (mParams ? mParams(m) : 0) + ' params, rva ' + off);
          }
        }

        out.push('}');
      }
    }

    out.push('');
    out.push('// eof: ' + totalClasses + ' classes');

    // The CLI runtime has File; a bare gadget session does not, so fall back to
    // stdout in fixed chunks either way.
    const blob = out.join('\n');
    console.log('[*] bytes: ' + blob.length + ' classes: ' + totalClasses);
    const CHUNK = 32768;
    for (let i = 0; i < blob.length; i += CHUNK) {
      console.log('DUMP>>>' + blob.substr(i, CHUNK));
    }
    console.log('[*] done');
  }
}
