#!/usr/bin/env python3
"""Compares two builds of the virtual buffer storage library on random documents and updates.

	python3 tests/linux/vbufDiff.py CPP.so RUST.so [SEEDS]

Every answer of one library must equal the other's. Node handles differ by design, so a node is
compared by its offsets and identifier.
"""

import ctypes as C
import random
import re
import sys

P = C.POINTER
INT, H, U64, SZ = C.c_int, C.c_void_p, C.c_uint64, C.c_size_t


def load(path):
	lib = C.CDLL(path)
	sig = {
		"VBufLinux_create": (H, []),
		"VBufLinux_destroy": (None, [H]),
		"VBufLinux_build": (INT, [H, H, SZ]),
		"VBufLinux_update": (INT, [H, H, SZ]),
		"VBufLinux_buildReplacement": (INT, [H, H, SZ, P(INT), P(INT)]),
		"VBufLinux_adopt": (INT, [H, H, INT, INT]),
		"VBufLinux_free": (None, [H]),
		"VBuf_getFieldNodeOffsets": (INT, [H, U64, P(INT), P(INT)]),
		"VBuf_isFieldNodeAtOffset": (INT, [H, U64, INT]),
		"VBuf_locateTextFieldNodeAtOffset": (INT, [H, INT, P(INT), P(INT), P(U64)]),
		"VBuf_locateControlFieldNodeAtOffset": (INT, [H, INT, P(INT), P(INT), P(INT), P(INT), P(U64)]),
		"VBuf_getControlFieldNodeWithIdentifier": (INT, [H, INT, INT, P(U64)]),
		"VBuf_getIdentifierFromControlFieldNode": (INT, [H, U64, P(INT), P(INT)]),
		"VBuf_findNodeByAttributes": (INT, [H, INT, INT, H, SZ, H, SZ, P(INT), P(INT), P(U64)]),
		"VBuf_getSelectionOffsets": (INT, [H, P(INT), P(INT)]),
		"VBuf_setSelectionOffsets": (INT, [H, INT, INT]),
		"VBuf_getTextLength": (INT, [H]),
		"VBuf_getTextInRange": (H, [H, INT, INT, INT, P(SZ)]),
		"VBuf_getLineOffsets": (INT, [H, INT, INT, INT, P(INT), P(INT)]),
	}
	for name, (res, args) in sig.items():
		f = getattr(lib, name)
		f.restype, f.argtypes = res, args
	return lib


def raw(text):
	data = text.encode("utf-16-le", "surrogatepass")
	return C.create_string_buffer(data, len(data) + 2), len(data) // 2


def s(text):
	return f"{raw(text)[1]}:{text}"


ALPHABET = [
	"a",
	"b",
	"Z",
	"_",
	"9",
	" ",
	" ",
	"\n",
	"\r",
	"\t",
	"\xa0",
	"\u3000",
	"\u200b",
	"\ue001",
	"<",
	">",
	"&",
	'"',
	":",
	";",
	"\\",
	"\x01",
	"\ud800",
	"\udc00",
	"😀",
	"م",
	"ر",
	".",
]
NAMES = ["role", "name", "a b", "parent::role", "states::1"]
VALUES = ["1", "2", "link here", "a;b:c\\d", "", "x" * 120, "مرحبا بك", "😀"]


def word(rng, longest=12):
	return "".join(rng.choice(ALPHABET) for _ in range(rng.randrange(longest)))


def attrs(rng):
	chosen = [(rng.choice(NAMES), rng.choice(VALUES)) for _ in range(rng.choice([0, 0, 1, 2, 3]))]
	return f"{len(chosen)};" + "".join(s(n) + s(v) for n, v in chosen)


def field(rng, ids, depth, existing=()):
	"""A control field; with existing, its children may be R ops."""
	ident = ids.pop() if ids else rng.randrange(60)
	out = f"C{rng.choice([1, 1, 1, 2])},{ident},{rng.choice([0, 0, 1, 1, 2, 3])},{attrs(rng)}"
	for _ in range(rng.randrange(0, 6 if depth < 4 else 2)):
		pick = rng.random()
		if existing and pick < 0.25:
			doc, i = rng.choice(existing)
			out += f"R{doc},{i};"
		elif pick < 0.6 or depth >= 5:
			out += f"T{s(word(rng, 30))}{attrs(rng)}"
		else:
			out += field(rng, ids, depth + 1, existing)
	return out + "E"


def fieldsOf(stream):
	return [(int(d), int(i)) for d, i in re.findall(r"C([12]),(\d+),\d,", stream)]


def corrupt(rng, stream):
	if not stream or rng.random() > 0.08:
		return stream
	at = rng.randrange(len(stream))
	return (
		stream[:at]
		+ rng.choice(["", "E", "C", "9", "R1,1;", "S1,1;", "-", ":"])
		+ stream[at + rng.randrange(3) :]
	)


def node(lib, h, handle):
	if not handle:
		return None
	a, b, d, i = INT(-7), INT(-7), INT(-7), INT(-7)
	ok = lib.VBuf_getFieldNodeOffsets(h, handle, C.byref(a), C.byref(b))
	isControl = lib.VBuf_getIdentifierFromControlFieldNode(h, handle, C.byref(d), C.byref(i))
	return ok, a.value, b.value, isControl, d.value, i.value


def text(lib, h, start, end, markup):
	n = SZ()
	p = lib.VBuf_getTextInRange(h, start, end, markup, C.byref(n))
	if not p:
		return None
	out = C.string_at(p, n.value * 2)
	lib.VBufLinux_free(p)
	return out


EXPRESSIONS = [
	(["role"], r"role:(?:1;|2;)"),
	(["role", "name"], r"role:(?:\;|[^;])+;name:(?:\;|[^;])*;"),
	(["name"], r"name:(?:\;|[^;])*\b(?:link|here|مرحبا)\b(?:\;|[^;])*;"),
	(["parent::role", "role"], r"parent::role:(?:1;)role:(?:;|2;)|parent::role:(?:2;)role:(?:\;|[^;])*;"),
	(["name"], r"name:(?:a\;b\\:c\\\\d;|😀;)"),
	(["name"], r"name:(?:x+;)"),
	(["role"], r"role:(?:"),
]


def query(rng, lib, h, handles):
	"""One random question, as a list of comparable answers. handles is this library's own."""
	length = lib.VBuf_getTextLength(h)
	kind = rng.randrange(9)
	off = rng.randrange(-2, length + 3)
	a, b, d, i, n = INT(-7), INT(-7), INT(-7), INT(-7), U64()
	if kind == 0:
		other = off + rng.randrange(-1, 40)
		markup = rng.randrange(2)
		return ["text", off, other, markup, text(lib, h, off, other, markup), text(lib, h, 0, length, 1)]
	if kind == 1:
		longest, screen = rng.choice([0, 1, 3, 10, 100]), rng.randrange(2)
		ok = lib.VBuf_getLineOffsets(h, off, longest, screen, C.byref(a), C.byref(b))
		return ["line", off, longest, screen, ok, a.value, b.value]
	if kind == 2:
		ok = lib.VBuf_locateTextFieldNodeAtOffset(h, off, C.byref(a), C.byref(b), C.byref(n))
		handles.append(n.value)
		return ["locateText", off, ok, a.value, b.value, node(lib, h, n.value)]
	if kind == 3:
		ok = lib.VBuf_locateControlFieldNodeAtOffset(h, off, *map(C.byref, (a, b, d, i, n)))
		handles.append(n.value)
		return ["locateControl", off, ok, a.value, b.value, d.value, i.value]
	if kind == 4:
		which = rng.randrange(len(EXPRESSIONS))
		names, expression = EXPRESSIONS[which]
		direction = rng.randrange(3)
		if rng.random() < 0.3:
			off = -1
		(np, nn), (ep, en) = raw(" ".join(names)), raw(expression)
		ok = lib.VBuf_findNodeByAttributes(h, off, direction, np, nn, ep, en, *map(C.byref, (a, b, n)))
		handles.append(n.value)
		return ["find", which, off, direction, ok, a.value, b.value, node(lib, h, n.value)]
	if kind == 5:
		other = off + rng.randrange(-1, 10)
		ok = lib.VBuf_setSelectionOffsets(h, off, other)
		lib.VBuf_getSelectionOffsets(h, C.byref(a), C.byref(b))
		return ["select", off, other, ok, a.value, b.value]
	if kind == 6 and handles:
		# The same position in each library's list: stale handles included.
		handle = handles[rng.randrange(len(handles))]
		return ["handle", node(lib, h, handle), lib.VBuf_isFieldNodeAtOffset(h, handle, off)]
	ident = rng.randrange(60)
	doc = rng.choice([1, 2])
	ok = lib.VBuf_getControlFieldNodeWithIdentifier(h, doc, ident, C.byref(n))
	handles.append(n.value)
	return ["byId", doc, ident, ok, node(lib, h, n.value)]


def childrenOf(markup, doc, ident):
	"""The identifiers of the control fields directly inside one, read from the buffer's markup."""
	stack, found = [], []
	for close, d, i in re.findall(
		rb"<(/?)control(?: controlIdentifier_docHandle=\"(-?\d+)\" controlIdentifier_ID=\"(-?\d+)\"[^>]*>|>)",
		markup,
	):
		if close:
			stack.pop()
			continue
		if stack and stack[-1] == (doc, ident):
			found.append((int(d), int(i)))
		stack.append((int(d), int(i)))
	return found


def validBatch(rng, lib, h, known):
	"""A batch the library should take: a new subtree that reuses some of the target's own children."""
	doc, ident = rng.choice(known)
	whole = text(lib, h, 0, lib.VBuf_getTextLength(h), 1) or b""
	kids = childrenOf(whole.decode("utf-16-le", "replace").encode(), doc, ident)
	used = set(known)

	def new(depth):
		i = rng.choice([x for x in range(60, 100000) if (doc, x) not in used])
		used.add((doc, i))
		out = f"C{doc},{i},{rng.choice([0, 1, 2])},{attrs(rng)}"
		for _ in range(rng.randrange(1, 5)):
			out += new(depth + 1) if depth < 2 and rng.random() < 0.3 else f"T{s(word(rng, 30))}{attrs(rng)}"
		return out + "E"

	body = ""
	for kid in kids:
		if rng.random() < 0.6:
			body += f"R{kid[0]},{kid[1]};"
		if rng.random() < 0.3:
			body += new(1)
	body += f"T{s(word(rng, 30))}{attrs(rng)}" + new(1)
	return f"S{doc},{ident};C{doc},{ident},{rng.choice([0, 1])},{attrs(rng)}{body}E"


def scenario(lib, seed, tally):
	rng = random.Random(seed)
	log, handles = [], []
	h = lib.VBufLinux_create()
	ids = rng.sample(range(60), 40)
	first = corrupt(rng, field(rng, ids, 0))
	p, n = raw(first)
	log.append(["build", lib.VBufLinux_build(h, p, n)])
	known = fieldsOf(first)
	for step in range(12):
		lib.VBuf_setSelectionOffsets(h, *(2 * [rng.randrange(0, lib.VBuf_getTextLength(h) + 1)]))
		log += [query(rng, lib, h, handles) for _ in range(30)]
		batch = ""
		for _ in range(rng.choice([1, 1, 1, 2, 3])):
			doc, ident = rng.choice(known) if known and rng.random() < 0.9 else (1, rng.randrange(60))
			fresh = [i for i in rng.sample(range(60), 30) if i != ident]
			fresh.append(ident)
			existing = [rng.choice(known) for _ in range(4)] if known else []
			subtree = field(rng, fresh, rng.randrange(1, 4), existing)
			# Keep the replaced field's document, so later batches can name it.
			subtree = f"C{doc}," + subtree.split(",", 1)[1]
			batch += f"S{doc},{ident};{subtree}"
		if seed % 2:
			# Odd seeds: well formed updates, so that replacing and reusing are exercised.
			here = [k for k in known if lib.VBuf_getControlFieldNodeWithIdentifier(h, *k, C.byref(U64()))]
			if here:
				batch = validBatch(rng, lib, h, here)
		else:
			batch = corrupt(rng, batch)
		p, n = raw(batch)
		if rng.random() < 0.3:
			other = lib.VBufLinux_create()
			d, i = INT(), INT()
			built = lib.VBufLinux_buildReplacement(other, p, n, C.byref(d), C.byref(i))
			adopted = built and lib.VBufLinux_adopt(h, other, d.value, i.value)
			log.append(["adopt", built, adopted])
			if not adopted:
				log.append(["update", lib.VBufLinux_update(h, p, n)])
			lib.VBufLinux_destroy(other)
		else:
			result = lib.VBufLinux_update(h, p, n)
			log.append(["update", result])
			tally[result] += 1
		known = list(
			dict.fromkeys(known + [(int(d), int(i)) for d, i in re.findall(r"C([12]),(\d+),\d,", batch)])
		)
		whole = text(lib, h, 0, lib.VBuf_getTextLength(h), 1)
		a, b = INT(), INT()
		lib.VBuf_getSelectionOffsets(h, C.byref(a), C.byref(b))
		log.append(["after", step, whole, a.value, b.value])
		# Fields gone from the buffer are no use as later targets.
		known = [
			k for k in known if lib.VBuf_getControlFieldNodeWithIdentifier(h, k[0], k[1], C.byref(U64()))
		]
	lib.VBufLinux_destroy(h)
	return log


def main():
	one, two = load(sys.argv[1]), load(sys.argv[2])
	seeds = int(sys.argv[3]) if len(sys.argv) > 3 else 2000
	first = int(sys.argv[4]) if len(sys.argv) > 4 else 0
	answers = 0
	tally = [0, 0]
	for seed in range(first, first + seeds):
		a = scenario(one, seed, tally)
		b = scenario(two, seed, [0, 0])
		answers += len(a)
		if a != b:
			at = next((k for k, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
			print(f"DIFFERENT seed {seed}, answer {at}\n one: {str(a[at])[:900]}\n two: {str(b[at])[:900]}")
			return 1
	print(f"same: {seeds} scenarios, {answers} answers; updates refused {tally[0]}, applied {tally[1]}")
	return 0


if __name__ == "__main__":
	sys.exit(main())
