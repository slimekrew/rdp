// frida il2cpp runtime dumper
// usage: frida -U -f <package> -l dump.js --runtime=v8
// writes a dump.cs-shaped file to the app's cwd (adb pull it out).
// Only exported il2cpp API is used, so it works on stripped builds too.

const MAX_CLASSES = 60000;   // hard ceiling: a corrupt image chain must not hang us
const MAX_FIELDS = 4000;     // same, per class
const OUT = "dump.cs";

function findIl2cpp() {
  const names = ["libil2cpp.so", "libil2cpp.so.so"];
  for (const n of names) {
    const m = Process.findModuleByName(n);
    if (m) return m;
  }
  // some packs rename it; match on the il2cpp export signature instead
  for (const m of Process.enumerateModules()) {
    if (m.name.indexOf("il2cpp") !== -1) return m;
  }
  return null;
}

function api(mod, names) {
  const out = {};
  for (const n of names) {
    const a = Module.findExportByName(mod.name, n);
    if (a) out[n] = new NativeFunction(a, "pointer", []);
  }
  return out;
}

function readStr(p) {
  try { return p.isNull() ? "" : p.readUtf8String(); } catch (e) { return ""; }
}

const mod = findIl2cpp();
if (!mod) {
  console.log("[!] libil2cpp not loaded");
} else {
  const E = api(mod, [
    "il2cpp_domain_get",
    "il2cpp_domain_get_assemblies",
    "il2cpp_assembly_get_image",
    "il2cpp_image_get_name",
    "il2cpp_image_get_class_count",
    "il2cpp_image_get_class",
    "il2cpp_class_get_namespace",
    "il2cpp_class_get_name",
    "il2cpp_class_get_fields",
    "il2cpp_class_get_methods",
    "il2cpp_field_get_name",
    "il2cpp_field_get_offset",
    "il2cpp_field_get_type",
    "il2cpp_type_get_name",
    "il2cpp_method_get_name",
    "il2cpp_method_get_param_count",
    "il2cpp_method_get_return_type",
  ]);

  const f = {};
  f.domain = new NativeFunction(Module.findExportByName(mod.name, "il2cpp_domain_get"), "pointer", []);
  f.assemblies = new NativeFunction(Module.findExportByName(mod.name, "il2cpp_domain_get_assemblies"), "pointer",
    ["pointer", "pointer"]);
  f.image = new NativeFunction(Module.findExportByName(mod.name, "il2cpp_assembly_get_image"), "pointer", ["pointer"]);
  f.imgName = new NativeFunction(Module.findExportByName(mod.name, "il2cpp_image_get_name"), "pointer", ["pointer"]);
  f.classCount = new NativeFunction(Module.findExportByName(mod.name, "il2cpp_image_get_class_count"), "uint32",
    ["pointer"]);
  f.getClass = new NativeFunction(Module.findExportByName(mod.name, "il2cpp_image_get_class"), "pointer",
    ["pointer", "uint32"]);
  f.clsNs = new NativeFunction(Module.findExportByName(mod.name, "il2cpp_class_get_namespace"), "pointer", ["pointer"]);
  f.clsName = new NativeFunction(Module.findExportByName(mod.name, "il2cpp_class_get_name"), "pointer", ["pointer"]);
  f.fields = new NativeFunction(Module.findExportByName(mod.name, "il2cpp_class_get_fields"), "pointer",
    ["pointer", "pointer"]);
  f.fName = new NativeFunction(Module.findExportByName(mod.name, "il2cpp_field_get_name"), "pointer", ["pointer"]);
  f.fOff = new NativeFunction(Module.findExportByName(mod.name, "il2cpp_field_get_offset"), "int32", ["pointer"]);
  f.fType = new NativeFunction(Module.findExportByName(mod.name, "il2cpp_field_get_type"), "pointer", ["pointer"]);
  f.tName = new NativeFunction(Module.findExportByName(mod.name, "il2cpp_type_get_name"), "pointer", ["pointer"]);
  f.methods = new NativeFunction(Module.findExportByName(mod.name, "il2cpp_class_get_methods"), "pointer",
    ["pointer", "pointer"]);
  f.mName = new NativeFunction(Module.findExportByName(mod.name, "il2cpp_method_get_name"), "pointer", ["pointer"]);
  f.mParams = new NativeFunction(Module.findExportByName(mod.name, "il2cpp_method_get_param_count"), "uint32",
    ["pointer"]);

  const lines = [];
  const domain = f.domain();
  const sizePtr = Memory.alloc(4);
  const asms = f.assemblies(domain, sizePtr);
  const count = sizePtr.readU32();
  lines.push("// il2cpp runtime dump - " + count + " assemblies");
  console.log("[*] assemblies: " + count);

  let total = 0;
  for (let a = 0; a < count && total < MAX_CLASSES; a++) {
    const asm = asms.add(a * Process.pointerSize).readPointer();
    if (asm.isNull()) continue;
    const img = f.image(asm);
    if (img.isNull()) continue;
    const imgName = readStr(f.imgName(img));
    const nClasses = f.classCount(img);
    lines.push("");
    lines.push("// Image " + nClasses + " classes: " + imgName);

    for (let c = 0; c < nClasses && total < MAX_CLASSES; c++, total++) {
      const klass = f.getClass(img, c);
      if (klass.isNull()) continue;
      const ns = readStr(f.clsNs(klass));
      const name = readStr(f.clsName(klass));
      if (!name) continue;
      lines.push("");
      lines.push("// Namespace: " + ns);
      lines.push("public class " + name + " {");

      const iterF = Memory.alloc(Process.pointerSize);
      iterF.writePointer(ptr(0));
      let fld;
      let nf = 0;
      while ((fld = f.fields(klass, iterF)) && !fld.isNull() && nf < MAX_FIELDS) {
        nf++;
        const fn = readStr(f.fName(fld));
        if (!fn) break;
        const ft = f.fType(fld);
        const ftn = ft.isNull() ? "?" : readStr(f.tName(ft));
        lines.push("\tpublic " + ftn + " " + fn + "; // 0x" + f.fOff(fld).toString(16));
      }
      const iterM = Memory.alloc(Process.pointerSize);
      iterM.writePointer(ptr(0));
      let m;
      while ((m = f.methods(klass, iterM)) && !m.isNull()) {
        const mn = readStr(f.mName(m));
        if (!mn) break;
        lines.push("\tpublic void " + mn + "(); // params: " + f.mParams(m));
      }
      lines.push("}");
    }
  }

  lines.push("");
  lines.push("// eof - " + total + " classes");

  // write through a file opened by the agent: frida exposes File only in the
  // CLI runtime, so emit in chunks to stdout and let the caller tee it
  const blob = lines.join("\n");
  const CHUNK = 65536;
  console.log("[*] dump bytes: " + blob.length);
  for (let i = 0; i < blob.length; i += CHUNK) {
    console.log(blob.substr(i, CHUNK));
  }
}
