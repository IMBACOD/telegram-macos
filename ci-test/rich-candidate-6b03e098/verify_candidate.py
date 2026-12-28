#!/usr/bin/env python3
"""One actual candidate export: semantic checks and real branch telemetry. No stock comparison."""
from pathlib import Path
import argparse, hashlib, re, sys
if sys.flags.optimize: raise SystemExit("assertions must remain enabled")
P=argparse.ArgumentParser(); P.add_argument("root", type=Path); P.add_argument("log", type=Path); a=P.parse_args()
required=[
    '<h1>RICH_EXPORT_FULL &amp; &lt;fixture&gt;</h1>',
    '<h3><strong>Sub</strong></h3>',
    '<p>One <em>two</em><br><a href="https://example.org/?a=1&amp;b=2">safe</a></p>',
    '<pre>a &lt; b\n  c</pre>',
    '<li value="5">A</li>',
    '<li value="6"><p>B</p>',
    '<p>Quote</p>',
    '<p class="details">Source</p>',
    '<summary>More</summary>',
    '<p>Hidden</p>',
    'maps.google.com/?q=55.5,37.25',
    '<p class="details">Meet here</p>',
    '<h1>RICH_EXPORT_INCOMPLETE</h1>',
    '<p>Beginning only</p>',
    'The app has only the beginning of this message.',
]
assert a.root.is_dir() and not a.root.is_symlink()
hits=[]
for f in a.root.rglob("*.html"):
    if f.is_symlink() or not f.is_file(): continue
    if f.stat().st_size>8*1024*1024: raise SystemExit("unexpected large export page")
    body=f.read_bytes()
    if b"RICH_EXPORT_FULL" in body: hits.append((f, body))
assert len(hits)==1, "exactly one HTML page containing rich sentinel is required"
f, body=hits[0]; html=body.decode("utf-8")
for needle in required: assert needle in html, f"missing required fragment {needle!r}"
assert "PARTIAL_PREVIEW_MUST_NOT_EXPORT" not in html
assert html.count("The app has only the beginning of this message.")==1
log=a.log.read_text(errors="replace")
assert "RichExportDiagnostic: fallback" not in log, "Swift fallback occurred; not proof of actual Rust path"
for complete in (0,1):
    assert len(re.findall(rf"RichExportDiagnostic: rust answer mode=1 complete={complete}(?![0-9])",log))==1, "need exactly one actual accepted Rust HTML result for each page"
print(f"PASS candidate semantic HTML and two accepted Rust answers: {f.relative_to(a.root)} {len(body)} bytes {hashlib.sha256(body).hexdigest()}")
