"""Reads the names a .NET DLL uses (types, methods, Windows functions, text) without running it.

Standard library only. Follows the file layout in ECMA-335 partition II (PE file, metadata root, #~ tables).
"""
import struct


class NotDotNet(Exception):
    """A real Windows DLL, but not a .NET one (native code)."""


class BadFile(Exception):
    """Not a DLL at all, or a damaged one."""


# Coded indexes: the tables each one can point at (None = a slot no table uses).
CODED = {
    "TypeDefOrRef": (0x02, 0x01, 0x1B),
    "HasConstant": (0x04, 0x08, 0x17),
    "HasCustomAttribute": (0x06, 0x04, 0x01, 0x02, 0x08, 0x09, 0x0A, 0x00, 0x0E, 0x17, 0x14, 0x11, 0x1A, 0x1B,
                           0x20, 0x23, 0x26, 0x27, 0x28, 0x2A, 0x2C, 0x2B),
    "HasFieldMarshal": (0x04, 0x08),
    "HasDeclSecurity": (0x02, 0x06, 0x20),
    "MemberRefParent": (0x02, 0x01, 0x1A, 0x06, 0x1B),
    "HasSemantics": (0x14, 0x17),
    "MethodDefOrRef": (0x06, 0x0A),
    "MemberForwarded": (0x04, 0x06),
    "Implementation": (0x26, 0x23, 0x27),
    "CustomAttributeType": (None, None, 0x06, 0x0A, None),
    "ResolutionScope": (0x00, 0x1A, 0x23, 0x01),
    "TypeOrMethodDef": (0x02, 0x06),
}

# Columns of every table: 2/4 = fixed size, "s"/"g"/"b" = string/guid/blob heap index,
# an int in a tuple = index into that table, a str = coded index.
SCHEMA = {
    0x00: ("Module", [2, "s", "g", "g", "g"]),
    0x01: ("TypeRef", ["ResolutionScope", "s", "s"]),
    0x02: ("TypeDef", [4, "s", "s", "TypeDefOrRef", (0x04,), (0x06,)]),
    0x03: ("FieldPtr", [(0x04,)]),
    0x04: ("Field", [2, "s", "b"]),
    0x05: ("MethodPtr", [(0x06,)]),
    0x06: ("MethodDef", [4, 2, 2, "s", "b", (0x08,)]),
    0x07: ("ParamPtr", [(0x08,)]),
    0x08: ("Param", [2, 2, "s"]),
    0x09: ("InterfaceImpl", [(0x02,), "TypeDefOrRef"]),
    0x0A: ("MemberRef", ["MemberRefParent", "s", "b"]),
    0x0B: ("Constant", [2, "HasConstant", "b"]),
    0x0C: ("CustomAttribute", ["HasCustomAttribute", "CustomAttributeType", "b"]),
    0x0D: ("FieldMarshal", ["HasFieldMarshal", "b"]),
    0x0E: ("DeclSecurity", [2, "HasDeclSecurity", "b"]),
    0x0F: ("ClassLayout", [2, 4, (0x02,)]),
    0x10: ("FieldLayout", [4, (0x04,)]),
    0x11: ("StandAloneSig", ["b"]),
    0x12: ("EventMap", [(0x02,), (0x14,)]),
    0x13: ("EventPtr", [(0x14,)]),
    0x14: ("Event", [2, "s", "TypeDefOrRef"]),
    0x15: ("PropertyMap", [(0x02,), (0x17,)]),
    0x16: ("PropertyPtr", [(0x17,)]),
    0x17: ("Property", [2, "s", "b"]),
    0x18: ("MethodSemantics", [2, (0x06,), "HasSemantics"]),
    0x19: ("MethodImpl", [(0x02,), "MethodDefOrRef", "MethodDefOrRef"]),
    0x1A: ("ModuleRef", ["s"]),
    0x1B: ("TypeSpec", ["b"]),
    0x1C: ("ImplMap", [2, "MemberForwarded", "s", (0x1A,)]),
    0x1D: ("FieldRVA", [4, (0x04,)]),
    0x1E: ("EncLog", [4, 4]),
    0x1F: ("EncMap", [4]),
    0x20: ("Assembly", [4, 2, 2, 2, 2, 4, "b", "s", "s"]),
    0x21: ("AssemblyProcessor", [4]),
    0x22: ("AssemblyOS", [4, 4, 4]),
    0x23: ("AssemblyRef", [2, 2, 2, 2, 4, "b", "s", "s", "b"]),
    0x24: ("AssemblyRefProcessor", [4, (0x23,)]),
    0x25: ("AssemblyRefOS", [4, 4, 4, (0x23,)]),
    0x26: ("File", [4, "s", "b"]),
    0x27: ("ExportedType", [4, 4, "s", "s", "Implementation"]),
    0x28: ("ManifestResource", [4, 4, "s", "Implementation"]),
    0x29: ("NestedClass", [(0x02,), (0x02,)]),
    0x2A: ("GenericParam", [2, 2, "TypeOrMethodDef", "s"]),
    0x2B: ("MethodSpec", ["MethodDefOrRef", "b"]),
    0x2C: ("GenericParamConstraint", [(0x2A,), "TypeDefOrRef"]),
}


class Assembly:
    """What a .NET DLL refers to. Every list holds plain strings or tuples, ready for matching."""

    def __init__(self):
        self.type_refs = []      # "System.Diagnostics.Process"
        self.member_refs = []    # ("System.Diagnostics.Process", "Start", signature bytes)
        self.imports = []        # ("kernel32", "VirtualAllocEx")  (DllImport)
        self.assembly_refs = []  # "System.Net.Http"
        self.type_defs = []      # the DLL's own type names
        self.method_defs = []    # the DLL's own method names
        self.strings = []        # text written in the code ("https://...")


def _u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def _u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def compressed(b, o):
    """ECMA-335 compressed unsigned int at b[o]. Returns (value, size)."""
    first = b[o]
    if first & 0x80 == 0:
        return first, 1
    if first & 0xC0 == 0x80:
        return ((first & 0x3F) << 8) | b[o + 1], 2
    if first & 0xE0 == 0xC0:
        return ((first & 0x1F) << 24) | (b[o + 1] << 16) | (b[o + 2] << 8) | b[o + 3], 4
    raise BadFile("bad compressed number")


def _sections(data):
    if len(data) < 0x40 or data[:2] != b"MZ":
        raise BadFile("not a Windows DLL")
    pe = _u32(data, 0x3C)
    if data[pe:pe + 4] != b"PE\0\0":
        raise BadFile("not a Windows DLL")
    count = _u16(data, pe + 6)
    opt_size = _u16(data, pe + 20)
    opt = pe + 24
    magic = _u16(data, opt)
    if magic == 0x10B:
        n_dirs, dirs = _u32(data, opt + 92), opt + 96
    elif magic == 0x20B:
        n_dirs, dirs = _u32(data, opt + 108), opt + 112
    else:
        raise BadFile("unknown DLL format")
    secs = []
    table = opt + opt_size
    for i in range(count):
        s = table + 40 * i
        vsize, va, raw_size, raw = struct.unpack_from("<IIII", data, s + 8)
        secs.append((va, max(vsize, raw_size), raw))
    clr = struct.unpack_from("<II", data, dirs + 14 * 8) if n_dirs > 14 else (0, 0)
    return secs, clr


def _offset(secs, rva):
    for va, size, raw in secs:
        if va <= rva < va + size:
            return rva - va + raw
    raise BadFile("address outside the file")


def read(data):
    """Parses a DLL's bytes into an Assembly. Raises NotDotNet or BadFile."""
    try:
        return _read(bytes(data))
    except (struct.error, IndexError) as e:
        raise BadFile("damaged file") from e


def _read(data):
    secs, (clr_rva, clr_size) = _sections(data)
    if not clr_rva:
        raise NotDotNet("native DLL")
    cli = _offset(secs, clr_rva)
    meta = _offset(secs, _u32(data, cli + 8))
    if _u32(data, meta) != 0x424A5342:
        raise BadFile("no .NET metadata")
    ver_len = _u32(data, meta + 12)
    p = meta + 16 + ver_len
    n_streams = _u16(data, p + 2)
    p += 4
    streams = {}
    for _ in range(n_streams):
        off, size = struct.unpack_from("<II", data, p)
        end = data.index(b"\0", p + 8)
        name = data[p + 8:end].decode("ascii", "replace")
        p = p + 8 + ((end - (p + 8)) // 4 + 1) * 4
        streams[name] = data[meta + off:meta + off + size]
    tables = streams.get("#~") or streams.get("#-")
    if tables is None:
        raise BadFile("no metadata tables")
    strings = streams.get("#Strings", b"")
    blobs = streams.get("#Blob", b"")
    return _read_tables(tables, strings, blobs, streams.get("#US", b""))


def _read_tables(t, strings, blobs, us):
    heap = t[6]
    valid = struct.unpack_from("<Q", t, 8)[0]
    p = 24
    rows = {}
    for i in range(64):
        if valid >> i & 1:
            if i not in SCHEMA:
                raise BadFile("unknown metadata table")
            rows[i] = _u32(t, p)
            p += 4
    if heap & 0x40:
        p += 4  # extra data in edit-and-continue files
    str_size = 4 if heap & 1 else 2
    guid_size = 4 if heap & 2 else 2
    blob_size = 4 if heap & 4 else 2

    def coded_size(name):
        tabs = CODED[name]
        bits = (len(tabs) - 1).bit_length()
        most = max(rows.get(x, 0) for x in tabs if x is not None)
        return 2 if most < (1 << (16 - bits)) else 4

    def col_size(c):
        if isinstance(c, int):
            return c
        if c == "s":
            return str_size
        if c == "g":
            return guid_size
        if c == "b":
            return blob_size
        if isinstance(c, tuple):
            return 2 if rows.get(c[0], 0) < 0x10000 else 4
        return coded_size(c)

    layout = {}
    for i in sorted(rows):
        sizes = [col_size(c) for c in SCHEMA[i][1]]
        layout[i] = (p, sizes)
        p += sum(sizes) * rows[i]

    def table(i):
        if i not in layout:
            return []
        start, sizes = layout[i]
        width = sum(sizes)
        out = []
        for r in range(rows[i]):
            o = start + r * width
            vals = []
            for s in sizes:
                vals.append(_u16(t, o) if s == 2 else _u32(t, o))
                o += s
            out.append(vals)
        return out

    def string(i):
        if i >= len(strings):
            return ""
        end = strings.find(b"\0", i)
        return strings[i:end if end >= 0 else len(strings)].decode("utf-8", "replace")

    def blob(i):
        if i >= len(blobs):
            return b""
        n, size = compressed(blobs, i)
        return blobs[i + size:i + size + n]

    def decode(name, value):
        tabs = CODED[name]
        bits = (len(tabs) - 1).bit_length()
        return tabs[value & ((1 << bits) - 1)], value >> bits

    a = Assembly()
    typerefs = table(0x01)
    names = {}

    def typeref_name(index, depth=0):
        if index in names:
            return names[index]
        if not 1 <= index <= len(typerefs) or depth > 20:
            return ""
        scope, name, ns = typerefs[index - 1]
        kind, parent = decode("ResolutionScope", scope)
        if kind == 0x01 and parent:  # nested type
            full = typeref_name(parent, depth + 1) + "/" + string(name)
        else:
            full = (string(ns) + "." if string(ns) else "") + string(name)
        names[index] = full
        return full

    a.type_refs = [typeref_name(i + 1) for i in range(len(typerefs))]
    typedefs = table(0x02)
    a.type_defs = [string(r[1]) for r in typedefs]
    a.method_defs = [string(r[3]) for r in table(0x06)]
    for parent, name, sig in table(0x0A):
        kind, index = decode("MemberRefParent", parent)
        if kind == 0x01:
            owner = typeref_name(index)
        elif kind == 0x02 and 1 <= index <= len(typedefs):
            r = typedefs[index - 1]
            owner = (string(r[2]) + "." if string(r[2]) else "") + string(r[1])
        else:
            owner = ""
        a.member_refs.append((owner, string(name), blob(sig)))
    modules = [string(r[0]) for r in table(0x1A)]
    for _flags, _member, name, module in table(0x1C):
        dll = modules[module - 1] if 1 <= module <= len(modules) else ""
        a.imports.append((dll, string(name)))
    a.assembly_refs = [string(r[6]) for r in table(0x23)]
    a.strings = _user_strings(us)
    return a


def _user_strings(us):
    out = []
    p = 1
    while p < len(us):
        try:
            n, size = compressed(us, p)
        except (BadFile, IndexError):
            break
        p += size
        if n:
            raw = us[p:p + n - 1] if n % 2 else us[p:p + n]
            out.append(raw.decode("utf-16-le", "replace"))
        p += n
    return out


def first_param_is_byte_array(sig):
    """True when a method signature's first parameter is byte[] (e.g. Assembly.Load(byte[]))."""
    try:
        p = 0
        call = sig[p]
        p += 1
        if call & 0x10:  # generic method: skip the type-parameter count
            p += compressed(sig, p)[1]
        count, size = compressed(sig, p)
        p += size
        if count == 0:
            return False
        p = _skip_type(sig, p)
        return sig[p] == 0x1D and sig[p + 1] == 0x05
    except (BadFile, IndexError):
        return False


def _skip_type(sig, p):
    """Skips one type in a signature blob (enough of ECMA-335 II.23.2.12 for return types)."""
    t = sig[p]
    p += 1
    if t in (0x0F, 0x10, 0x1D, 0x45):  # pointer, byref, szarray, pinned: one more type follows
        return _skip_type(sig, p)
    if t in (0x11, 0x12):  # valuetype / class + token
        return p + compressed(sig, p)[1]
    if t in (0x13, 0x1E):  # generic parameter number
        return p + compressed(sig, p)[1]
    if t == 0x15:  # generic instance: class token, count, args
        p = _skip_type(sig, p)
        n, size = compressed(sig, p)
        p += size
        for _ in range(n):
            p = _skip_type(sig, p)
        return p
    if t in (0x1F, 0x20):  # custom modifier + token, then the type
        p += compressed(sig, p)[1]
        return _skip_type(sig, p)
    if t == 0x14:  # general array: type, rank, sizes, lower bounds
        p = _skip_type(sig, p)
        p += compressed(sig, p)[1]
        for _ in range(2):
            n, size = compressed(sig, p)
            p += size
            for _ in range(n):
                p += compressed(sig, p)[1]
        return p
    if t == 0x1B:  # function pointer: not expected here
        raise BadFile("function pointer in signature")
    return p  # a simple type (void, int, string, object...)
