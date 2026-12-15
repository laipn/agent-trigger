#!/usr/bin/env python3
"""Check that a trigger table and a skills folder agree.

Usage:
    check_triggers.py --table TRIGGERS.md [--skills SKILLS_DIR] [--root ROOT]

The table is a Markdown table or a small YAML subset. It needs an ID column
(or "id" key), an Action column and an Enforcement column.

Reports:
  missing-target       a trigger whose action matches no skill or action anchor
  unknown-trigger      a skill that claims a trigger missing from the table
  missing-enforcement  a trigger with no enforcement point, or an unknown one
  duplicate-id         a trigger ID listed more than once

Exit codes: 0 clean, 1 findings, 2 usage or input error.

Action references:
  skill:NAME              a skill folder NAME or a skill whose frontmatter name is NAME
  path/to/file            a file, relative to --root (default: the table's folder)
  path/to/file#anchor     a file and a heading anchor (GitHub-style slug) or
                          an HTML anchor (<a id="..."> or <a name="...">)
  NAME                    treated as skill:NAME when a skill NAME exists
  plain text              treated as inline instructions and not checked,
                          unless it looks like a path (contains "/" or ends in .md)

Skill claims:
  frontmatter "triggers: [a, b]" or a YAML list
  frontmatter "trigger: a"
  description text "Trigger a" or "Triggers: a, b"
  body comment "<!-- trigger: a -->"
"""
import argparse
import os
import re
import sys

ENFORCEMENT_POINTS = {
    "prompt only": "prompt only",
    "prompt-only": "prompt only",
    "prompt": "prompt only",
    "tool hook": "tool hook",
    "tool-hook": "tool hook",
    "hook": "tool hook",
    "file watcher": "file watcher",
    "file-watcher": "file watcher",
    "vcs hook": "VCS hook",
    "vcs-hook": "VCS hook",
    "git hook": "VCS hook",
    "ci": "VCS hook",
}
EMPTY_VALUES = {"", "-", "--", "none", "n/a", "na", "tbd", "?"}

ID_HEADERS = {"id", "trigger", "trigger id", "name"}
ACTION_HEADERS = {"action", "actions"}
ENFORCEMENT_HEADERS = {"enforcement", "enforcement point", "enforced by", "enforced"}


class InputError(Exception):
    pass


# ---------- helpers ----------

def strip_md(text):
    text = text.strip()
    text = re.sub(r"<!--.*?-->", "", text)
    text = text.replace("`", "").strip()
    m = re.fullmatch(r"\[([^\]]*)\]\(([^)]*)\)", text.strip())
    if m:
        # Use the link target when it looks like a reference, else the label.
        label, target = m.group(1).strip(), m.group(2).strip()
        if "/" in target or "#" in target or target.endswith(".md"):
            return target
        return label
    return text.strip().strip("`\"'").strip()


def slugify(heading):
    h = heading.strip().lower()
    h = re.sub(r"[^\w\- ]", "", h)
    return h.replace(" ", "-")


def split_row(line):
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    cells = re.split(r"(?<!\\)\|", line)
    return [c.replace("\\|", "|").strip() for c in cells]


def is_separator(line):
    cells = split_row(line)
    nonempty = [c.strip() for c in cells if c.strip()]
    return bool(nonempty) and all(re.fullmatch(r":?-+:?", c) for c in nonempty)


# ---------- table parsing ----------

def parse_markdown_tables(text):
    lines = text.splitlines()
    tables = []
    i = 0
    in_fence = False
    while i < len(lines):
        s = lines[i].strip()
        if s.startswith("```") or s.startswith("~~~"):
            in_fence = not in_fence
            i += 1
            continue
        if not in_fence and "|" in s and i + 1 < len(lines) and is_separator(lines[i + 1]):
            headers = [strip_md(h).lower() for h in split_row(s)]
            rows = []
            j = i + 2
            while j < len(lines) and "|" in lines[j] and lines[j].strip():
                cells = split_row(lines[j])
                row = {headers[k]: cells[k] if k < len(cells) else "" for k in range(len(headers))}
                row["_line"] = j + 1
                rows.append(row)
                j += 1
            tables.append((headers, rows))
            i = j
            continue
        i += 1
    return tables


def _yaml_scalar(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    v = re.sub(r"\s+#.*$", "", v)
    return v.strip()


def parse_yaml(text):
    """Parse a small YAML subset: a top-level list of mappings, or a mapping
    with one key whose value is a list of mappings. Values are scalars or
    inline lists."""
    items = []
    current = None
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        if not line.strip() or line.strip().startswith("#"):
            continue
        if re.fullmatch(r"[A-Za-z_][\w-]*:\s*", line):
            continue  # top-level key such as "triggers:"
        m = re.match(r"^\s*-\s*(.*)$", line)
        if m:
            current = {"_line": n}
            items.append(current)
            rest = m.group(1)
            if rest:
                km = re.match(r"^([\w -]+):\s*(.*)$", rest)
                if not km:
                    raise InputError("line %d: expected 'key: value' after '-'" % n)
                current[km.group(1).strip().lower()] = _yaml_scalar(km.group(2))
            continue
        km = re.match(r"^\s+([\w -]+):\s*(.*)$", line)
        if km and current is not None:
            current[km.group(1).strip().lower()] = _yaml_scalar(km.group(2))
            continue
        raise InputError("line %d: unsupported YAML line: %s" % (n, line.strip()))
    return items


def _pick(row, names):
    for k in row:
        if k in names:
            return k
    return None


def load_table(path):
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        raise InputError("cannot read table %s: %s" % (path, e))
    ext = os.path.splitext(path)[1].lower()
    rows = []
    if ext in (".yaml", ".yml"):
        raw_rows = parse_yaml(text)
        has_enf_col = any(_pick(r, ENFORCEMENT_HEADERS) for r in raw_rows)
        for r in raw_rows:
            idk = _pick(r, ID_HEADERS)
            ak = _pick(r, ACTION_HEADERS)
            ek = _pick(r, ENFORCEMENT_HEADERS)
            rows.append({
                "id": strip_md(str(r.get(idk, ""))) if idk else "",
                "action": strip_md(str(r.get(ak, ""))) if ak else "",
                "enforcement": str(r.get(ek, "")) if ek else "",
                "has_enforcement_col": has_enf_col,
                "line": r["_line"],
            })
    else:
        tables = parse_markdown_tables(text)
        chosen = None
        for headers, trows in tables:
            if _pick({h: 1 for h in headers}, ID_HEADERS):
                chosen = (headers, trows)
                break
        if chosen is None:
            raise InputError("no Markdown table with an ID column found in %s" % path)
        headers, trows = chosen
        hmap = {h: 1 for h in headers}
        idk = _pick(hmap, ID_HEADERS)
        ak = _pick(hmap, ACTION_HEADERS)
        ek = _pick(hmap, ENFORCEMENT_HEADERS)
        for r in trows:
            rows.append({
                "id": strip_md(r.get(idk, "")),
                "action": strip_md(r.get(ak, "")) if ak else "",
                "enforcement": r.get(ek, "") if ek else "",
                "has_enforcement_col": ek is not None,
                "line": r["_line"],
            })
    rows = [r for r in rows if r["id"] or r["action"] or r["enforcement"]]
    if not rows:
        raise InputError("no triggers found in %s" % path)
    return rows


# ---------- skills ----------

def parse_frontmatter(text):
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    fm = {}
    key = None
    i = 1
    while i < len(lines) and lines[i].strip() != "---":
        line = lines[i]
        m = re.match(r"^([\w-]+):\s*(.*)$", line)
        if m:
            key = m.group(1).lower()
            val = m.group(2).strip()
            if val.startswith("[") and val.endswith("]"):
                fm[key] = [_yaml_scalar(x) for x in val[1:-1].split(",") if x.strip()]
            elif val == "":
                fm[key] = []
            else:
                fm[key] = _yaml_scalar(val)
        elif key and re.match(r"^\s*-\s+", line) and isinstance(fm.get(key), list):
            fm[key].append(_yaml_scalar(re.sub(r"^\s*-\s+", "", line)))
        i += 1
    body = "\n".join(lines[i + 1:]) if i < len(lines) else ""
    return fm, body


def _split_ids(value):
    if isinstance(value, list):
        parts = value
    else:
        parts = re.split(r"[,\s]+", str(value))
    out = []
    for p in parts:
        p = strip_md(str(p)).strip(".;:")
        if p:
            out.append(p)
    return out


def skill_claims(fm, body):
    claims = []
    for key in ("triggers", "trigger"):
        if key in fm:
            claims += _split_ids(fm[key])
    desc = fm.get("description", "")
    if isinstance(desc, list):
        desc = " ".join(desc)
    for m in re.finditer(r"\b[Tt]riggers?:?\s+([A-Za-z0-9][\w-]*(?:\s*,\s*[A-Za-z0-9][\w-]*)*)", str(desc)):
        claims += _split_ids(m.group(1))
    for m in re.finditer(r"<!--\s*triggers?:\s*([^>]*?)-->", body):
        claims += _split_ids(m.group(1))
    seen = []
    for c in claims:
        if c not in seen:
            seen.append(c)
    return seen


def load_skills(skills_dir):
    skills = {}
    if not skills_dir or not os.path.isdir(skills_dir):
        return skills
    for dirpath, dirnames, filenames in os.walk(skills_dir):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        skill_files = [f for f in filenames if f.lower() == "skill.md"]
        if not skill_files and os.path.abspath(dirpath) == os.path.abspath(skills_dir):
            skill_files = sorted(f for f in filenames if f.endswith(".md"))
        for f in sorted(skill_files):
            path = os.path.join(dirpath, f)
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            fm, body = parse_frontmatter(text)
            folder = os.path.basename(dirpath) if f.lower() == "skill.md" else os.path.splitext(f)[0]
            name = fm.get("name") if isinstance(fm.get("name"), str) else folder
            skills[path] = {"folder": folder, "name": name, "claims": skill_claims(fm, body), "path": path}
    return skills


# ---------- anchors ----------

def file_anchors(path):
    anchors = set()
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    in_fence = False
    counts = {}
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("```") or s.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = re.match(r"^#{1,6}\s+(.*?)\s*#*\s*$", line)
        if m:
            slug = slugify(m.group(1))
            n = counts.get(slug, 0)
            counts[slug] = n + 1
            anchors.add(slug if n == 0 else "%s-%d" % (slug, n))
        for a in re.finditer(r"<a\s+(?:id|name)=[\"']([^\"']+)[\"']", line):
            anchors.add(a.group(1))
    return anchors


# ---------- checks ----------

def check_enforcement(value):
    v = strip_md(value).lower().strip()
    if v in EMPTY_VALUES:
        return False
    parts = [p.strip() for p in re.split(r"\s*(?:,|;|\+|/|\band\b)\s*", v) if p.strip()]
    return bool(parts) and all(p in ENFORCEMENT_POINTS for p in parts)


def looks_like_path(ref):
    return "/" in ref or ref.lower().endswith(".md") or "#" in ref


def resolve_action(action, skills, roots):
    """Return (ok, reason). ok is True when the action resolves or is inline text."""
    ref = action.strip()
    if not ref:
        return True, ""
    names = {}
    for s in skills.values():
        names[s["folder"]] = s
        names[s["name"]] = s
    if ref.lower().startswith("skill:"):
        name = ref[6:].strip().strip("/")
        anchor = None
        if "#" in name:
            name, anchor = name.split("#", 1)
        if name not in names:
            return False, "skill '%s' not found" % name
        if anchor and anchor not in file_anchors(names[name]["path"]):
            return False, "anchor '#%s' not found in skill '%s'" % (anchor, name)
        return True, ""
    if ref in names and not looks_like_path(ref):
        return True, ""
    if not looks_like_path(ref):
        return True, ""  # inline instructions
    path, _, anchor = ref.partition("#")
    if not path:
        return False, "anchor '#%s' has no file" % anchor
    candidates = [path] if os.path.isabs(path) else [os.path.join(b, path) for b in roots]
    full = next((c for c in candidates if os.path.exists(c)), candidates[0])
    if os.path.isdir(full):
        cand = os.path.join(full, "SKILL.md")
        if os.path.isfile(cand):
            full = cand
        else:
            return (True, "") if not anchor else (False, "cannot check anchor in folder '%s'" % path)
    if not os.path.isfile(full):
        return False, "file '%s' not found" % path
    if anchor and anchor not in file_anchors(full):
        return False, "anchor '#%s' not found in '%s'" % (anchor, path)
    return True, ""


def run_checks(table_path, skills_dir, root=None):
    roots = [os.path.dirname(os.path.abspath(table_path))]
    if root and os.path.abspath(root) not in roots:
        roots.append(os.path.abspath(root))
    rows = load_table(table_path)
    skills = load_skills(skills_dir)
    findings = []
    ids = {}
    for r in rows:
        tid = r["id"] or "(no id)"
        if r["id"]:
            ids.setdefault(r["id"], []).append(r["line"])
        enf = r["enforcement"] if r["has_enforcement_col"] else ""
        if not check_enforcement(enf):
            shown = strip_md(enf)
            if not r["has_enforcement_col"] or shown.lower() in EMPTY_VALUES:
                findings.append(("missing-enforcement", "trigger '%s' (line %d) has no enforcement point" % (tid, r["line"])))
            else:
                findings.append(("missing-enforcement", "trigger '%s' (line %d) has unknown enforcement point '%s'" % (tid, r["line"], shown)))
        ok, reason = resolve_action(r["action"], skills, roots)
        if not ok:
            findings.append(("missing-target", "trigger '%s' (line %d): %s" % (tid, r["line"], reason)))
    for tid, lines in ids.items():
        if len(lines) > 1:
            findings.append(("duplicate-id", "trigger '%s' is listed %d times (lines %s)" % (tid, len(lines), ", ".join(map(str, lines)))))
    for s in sorted(skills.values(), key=lambda x: x["path"]):
        for c in s["claims"]:
            if c not in ids:
                findings.append(("unknown-trigger", "skill '%s' claims trigger '%s', which is not in the table" % (s["name"], c)))
    return findings, len(rows), len(skills)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check that a trigger table and a skills folder agree.")
    ap.add_argument("--table", required=True, help="trigger table (Markdown or YAML)")
    ap.add_argument("--skills", default=None, help="skills folder")
    ap.add_argument("--root", default=None, help="extra base folder for relative action paths (paths are tried relative to the table's folder first)")
    args = ap.parse_args(argv)
    if args.skills and not os.path.isdir(args.skills):
        print("error: skills folder not found: %s" % args.skills, file=sys.stderr)
        return 2
    try:
        findings, ntrig, nskills = run_checks(args.table, args.skills, args.root)
    except InputError as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
    for kind, msg in findings:
        print("%s: %s" % (kind, msg))
    if findings:
        print("%d finding(s) in %d trigger(s), %d skill(s)" % (len(findings), ntrig, nskills))
        return 1
    print("ok: %d trigger(s), %d skill(s), no findings" % (ntrig, nskills))
    return 0


if __name__ == "__main__":
    sys.exit(main())
