"""
Build the static /eval-dashboard page from eval/results/<run>/*.json, the persona cards and
eval/changelog.md. Runs whose name starts with "trial" are harness test-drives and are left out.

  docker compose --profile eval run --rm evals python build_dashboard.py
"""

import glob
import html
import json
import os
import re

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "site", "index.html")
esc = html.escape


def load_runs():
    runs = {}
    for d in sorted(glob.glob(os.path.join(HERE, "results", "*"))):
        name = os.path.basename(d)
        if name.startswith("trial") or not os.path.isdir(d):
            continue
        rs = [json.load(open(f, encoding="utf-8")) for f in sorted(glob.glob(os.path.join(d, "*.json")))]
        if rs:
            runs[name] = {r["id"]: r for r in rs}
    return runs


def markdown(md):
    """Just enough Markdown for changelog.md: headings, paragraphs, lists, bold, code."""
    def inline(t):
        t = esc(t)
        t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
        t = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", t)
        return re.sub(r"\*([^*]+)\*", r"<em>\1</em>", t)
    out, para, items = [], [], []

    def flush():
        if para:
            out.append("<p>%s</p>" % inline(" ".join(para)))
            para.clear()
        if items:
            out.append("<ul>%s</ul>" % "".join("<li>%s</li>" % inline(i) for i in items))
            items.clear()
    for line in md.splitlines():
        s = line.rstrip()
        if s.startswith("#"):
            flush()
            level = min(len(s) - len(s.lstrip("#")) + 1, 4)
            out.append("<h%d>%s</h%d>" % (level, inline(s.lstrip("# ")), level))
        elif re.match(r"^\s*([-*]|\d+\.)\s+", s):
            if para:
                flush()
            items.append(re.sub(r"^\s*([-*]|\d+\.)\s+", "", s))
        elif not s.strip():
            flush()
        elif items and line.startswith("  "):
            items[-1] += " " + s.strip()
        else:
            if items:
                flush()
            para.append(s.strip())
    flush()
    return "\n".join(out)


def transcript_html(entries):
    rows = []
    for e in entries:
        k = e["kind"]
        if k == "person":
            rows.append('<div class="msg person"><span class="who">%s</span>%s</div>'
                        % (esc(e.get("who", "person")), esc(e["text"]).replace("\n", "<br>")))
        elif k == "assistant":
            rows.append('<div class="msg assistant"><span class="who">assistant</span>%s</div>'
                        % esc(e["text"]).replace("\n", "<br>"))
        elif k == "tool":
            res = e["result"]
            status = res.get("error") or ("ok" if res.get("ok") else "")
            rows.append('<details class="tool"><summary><code>%s(%s)</code> → %s</summary><pre>%s</pre></details>'
                        % (esc(e["name"]), esc(json.dumps(e["args"], ensure_ascii=False))[:300], esc(status),
                           esc(json.dumps(res, ensure_ascii=False, indent=1))[:4000]))
        else:
            rows.append('<div class="event">%s</div>' % esc(e["text"]))
    return "\n".join(rows)


def evidence_html(rows):
    if not rows:
        return '<p class="muted">No application rows for these test mobiles.</p>'
    cols = ["application_no", "applicant_name", "dob", "village", "block", "bank_account", "bank_digits",
            "ifsc", "age_proof_on_file", "status", "decided_by"]
    head = "".join("<th>%s</th>" % esc(c.replace("_", " ")) for c in cols)
    body = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % esc(str(r.get(c, ""))) for c in cols) for r in rows)
    audit = "".join("<li><code>%s</code> by %s%s</li>" % (esc(a["action"]), esc(a["actor"] or ""),
                                                          (": " + esc(a["note"])) if a.get("note") else "")
                    for r in rows for a in r.get("audit", []))
    return ('<div class="scroll"><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>'
            '<p class="small">Audit trail:</p><ul class="audit">%s</ul>' % (head, body, audit))


def persona_card(p, result, history):
    if result:
        verdict = '<span class="badge %s">%s</span>' % ("pass" if result["pass"] else "fail",
                                                         "PASS" if result["pass"] else "FAIL")
        checks = "".join('<li class="%s"><span class="mark">%s</span> %s <span class="detail">%s</span></li>'
                         % ("ok" if c["pass"] else "bad", "✓" if c["pass"] else "✗", esc(c["label"]),
                            esc(c["detail"])) for c in result["checks"])
        err = '<p class="bad">Run error: %s</p>' % esc(result["error"]) if result.get("error") else ""
        meta = "run %s · %s tool calls · %ss · assistant %s, person played by %s" % (
            esc(result["run"]), result["tool_calls"], result["seconds"],
            esc(result["models"]["assistant"]), esc(result["models"]["persona"]))
        body = ('%s<ul class="checks">%s</ul><details><summary>Database afterwards</summary>%s</details>'
                '<details><summary>Conversation (%d messages, tool calls expandable)</summary>'
                '<div class="transcript">%s</div></details><p class="small muted">%s</p>'
                % (err, checks, evidence_html(result.get("db_after")),
                   sum(1 for e in result["transcript"] if e["kind"] in ("person", "assistant")),
                   transcript_html(result["transcript"]), meta))
    else:
        verdict, body = '<span class="badge none">not run yet</span>', ""
    hist = " ".join('<span class="dot %s" title="%s">%s</span>' % ("pass" if ok else "fail", esc(run), "●")
                    for run, ok in history)
    return ('<section class="card" id="%s"><div class="row"><h3>%s</h3>%s</div>'
            '<p class="who">%s</p><p class="why"><strong>Why this person:</strong> %s</p>'
            '<p class="small">History: %s</p>%s</section>'
            % (esc(p["id"]), esc(p["title"]), verdict, esc(p.get("who", "")), esc(p.get("why", "")),
               hist or '<span class="muted">none</span>', body))


CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#1d2430;--muted:#5d6878;--line:#dde2e8;--pass:#17803d;--fail:#c0362c;
--accent:#0b3d6e;--soft:#eef3f9;--code:#f1f3f6}
@media (prefers-color-scheme: dark){:root{--bg:#12161c;--card:#1a2029;--ink:#e6e9ee;--muted:#9aa6b5;
--line:#2c3542;--pass:#4cc27a;--fail:#ff7a6e;--accent:#8db8ea;--soft:#1f2a38;--code:#232b36}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.55 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
main{max-width:980px;margin:0 auto;padding:24px 16px 60px}h1{margin:0 0 4px;font-size:26px}
h2{margin:36px 0 12px;font-size:20px}h3{margin:0;font-size:17px}h4{margin:20px 0 6px}
.lead{color:var(--muted);margin:0 0 16px}.card{background:var(--card);border:1px solid var(--line);
border-radius:10px;padding:16px 18px;margin:14px 0}.row{display:flex;gap:12px;justify-content:space-between;
align-items:flex-start}.badge{font-weight:700;font-size:12px;padding:3px 9px;border-radius:99px;white-space:nowrap}
.badge.pass{background:var(--pass);color:#fff}.badge.fail{background:var(--fail);color:#fff}
.badge.none{border:1px solid var(--line);color:var(--muted)}.who{margin:6px 0;color:var(--muted)}
.why{margin:6px 0}.small{font-size:13px}.muted{color:var(--muted)}.checks{list-style:none;padding:0;margin:10px 0}
.checks li{padding:3px 0}.checks .mark{display:inline-block;width:18px;font-weight:700}
.checks .ok .mark{color:var(--pass)}.checks .bad .mark,.bad{color:var(--fail)}
.detail{color:var(--muted);font-size:13px}.stats{display:flex;flex-wrap:wrap;gap:12px;margin:16px 0}
.stat{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 16px;min-width:150px}
.stat b{display:block;font-size:24px}details{margin:8px 0}summary{cursor:pointer;color:var(--accent)}
.transcript{border-left:3px solid var(--line);padding-left:12px;margin-top:8px}
.msg{margin:8px 0;padding:8px 10px;border-radius:8px}.msg.person{background:var(--soft)}
.msg.assistant{background:var(--code)}.msg .who{display:block;font-size:12px;font-weight:700;
color:var(--muted);margin-bottom:2px}.event{font-size:13px;color:var(--muted);font-style:italic;margin:6px 0}
.tool{font-size:13px;margin:4px 0}pre{white-space:pre-wrap;word-break:break-word;background:var(--code);
padding:8px;border-radius:6px;font-size:12px;max-height:320px;overflow:auto}code{background:var(--code);
padding:1px 4px;border-radius:4px;font-size:13px}.scroll{overflow-x:auto}table{border-collapse:collapse;
font-size:13px;width:100%}th,td{border:1px solid var(--line);padding:5px 7px;text-align:left;white-space:nowrap}
.audit{font-size:13px}.dot.pass{color:var(--pass)}.dot.fail{color:var(--fail)}.toc{columns:2;font-size:14px}
.toc a{color:var(--accent)}@media (max-width:640px){.toc{columns:1}.row{flex-direction:column}}
.changelog{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:4px 18px 12px}
"""


def main():
    personas = [yaml.safe_load(open(f, encoding="utf-8"))
                for f in sorted(glob.glob(os.path.join(HERE, "personas", "*.yaml")))]
    runs = load_runs()
    order = sorted(runs)
    latest = {}
    history = {}
    for run in order:
        for pid, r in runs[run].items():
            latest[pid] = r
            history.setdefault(pid, []).append((run, r["pass"]))
    passed = sum(1 for p in personas if latest.get(p["id"], {}).get("pass"))
    run_rows = "".join("<tr><td>%s</td><td>%d of %d passed</td></tr>"
                       % (esc(run), sum(1 for r in runs[run].values() if r["pass"]), len(runs[run]))
                       for run in reversed(order))
    toc = "".join('<li><a href="#%s">%s</a> %s</li>' % (esc(p["id"]), esc(p["title"]),
                  ("✓" if latest.get(p["id"], {}).get("pass") else ("✗" if p["id"] in latest else "")))
                  for p in personas)
    citizens = "".join(persona_card(p, latest.get(p["id"]), history.get(p["id"], []))
                       for p in personas if p["role"] == "citizen")
    officers = "".join(persona_card(p, latest.get(p["id"]), history.get(p["id"], []))
                       for p in personas if p["role"] == "officer")
    cl = os.path.join(HERE, "changelog.md")
    changelog = markdown(open(cl, encoding="utf-8").read()) if os.path.exists(cl) else ""
    page = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Sewa Setu Evals</title>
<style>%s</style></head><body><main>
<h1>Sewa Setu assistant: evals</h1>
<p class="lead">Invented people, played against the real citizen and officer MCP endpoints of this deployment.
After each conversation the portal's own database is checked.</p>
<div class="stats"><div class="stat"><b>%d of %d</b>people pass (latest run each)</div>
<div class="stat"><b>%d</b>citizens, <b>%d</b> officers</div><div class="stat"><b>%d</b>runs recorded</div></div>
<h2>How a test works</h2>
<ul><li><strong>Sign-in like a person:</strong> the harness opens the portal's sign-in page, enters a test mobile
(always starting with 5, so it can never be a real number), reads the OTP from the SMS gateway and approves.</li>
<li><strong>A real MCP client:</strong> the assistant gets exactly what an app like Claude Code gets: our tools, their
descriptions and the server's instructions, over streamable HTTP, with the person's token.</li>
<li><strong>Two models talk:</strong> one plays the person from their card (how they talk, what they know, what they want),
the other plays the assistant. Uploads through the link are done by the harness when the person has an accepted document.</li>
<li><strong>The database decides:</strong> every pass/fail below comes from SQL on the portal's tables or from the tool calls
actually made, never from a model's opinion. Rows are captured as evidence, then test data is removed.</li>
<li><strong>Also played by hand:</strong> key people are also run in real Claude Code on a small model (see the change log).</li></ul>
<h2>Run history</h2><div class="scroll"><table><thead><tr><th>Run</th><th>Result</th></tr></thead><tbody>%s</tbody></table></div>
<h2>The people</h2><ul class="toc">%s</ul>
<h2>Citizens</h2>%s<h2>Block officers</h2>%s
<h2>What the evals found, and what we changed</h2><div class="changelog">%s</div>
</main></body></html>""" % (CSS, passed, len(personas), sum(1 for p in personas if p["role"] == "citizen"),
                            sum(1 for p in personas if p["role"] == "officer"), len(order),
                            run_rows or '<tr><td colspan="2" class="muted">no runs yet</td></tr>', toc,
                            citizens, officers, changelog)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write(page)
    print("wrote %s: %d people, %d runs, %d passing" % (OUT, len(personas), len(order), passed))


if __name__ == "__main__":
    main()
