import pathlib
p = pathlib.Path("static/canvas.html")
txt = p.read_text(encoding="utf-8")
anchor = '<script src="/static/js/schedule-panel.js?v=0de42a372ed55ba2"></script>'
assert anchor in txt
if "usage-entry.js" not in txt:
    txt = txt.replace(anchor, anchor + '\n<script src="/static/js/usage-entry.js"></script>', 1)
p.write_text(txt, encoding="utf-8")
print("ok")
