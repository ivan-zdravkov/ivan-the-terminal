"""PreToolUse guard for the headless retro-hunt judge. Fails closed: any error, and any tool not listed, is blocked.

  guard.py WORK_DIR RECIPIENT...

- ToolSearch: yes (it only loads schemas, and the Gmail tools are deferred)
- Read / Glob / Grep: only inside WORK_DIR (the sweep's listings and photos)
- send_message: only to RECIPIENT(s), only known fields, never a stored draft; plain HTML with https links only
- everything else (Bash, PowerShell, Write, Edit, web tools, other Gmail tools, ...): never
Listings are written by strangers, so the judge must not be able to run, fetch or write anything.
"""
import json
import os
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

SEND_FIELDS = {"to", "cc", "bcc", "subject", "body", "htmlBody", "html_body", "includeSignature"}
# Anything a mail client fetches on open (images, CSS) would carry data out without a click: structure and
# <a href="https://..."> only. Parsed, not pattern-matched, so entities are decoded first.
TAGS = {"a", "p", "div", "span", "br", "hr", "b", "strong", "i", "em", "u", "small", "code", "blockquote", "h1", "h2",
        "h3", "h4", "ul", "ol", "li", "table", "thead", "tbody", "tr", "td", "th"}
HREF = re.compile(r"https://[^\s\\<>\"'`]*")


class PlainHtml(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.bad = []

    def handle_starttag(self, tag, attrs):
        if tag not in TAGS:
            self.bad.append(f"<{tag}>")
        for k, v in attrs:
            if not (tag == "a" and k == "href" and HREF.fullmatch(v or "")):
                self.bad.append(f"<{tag} {k}=...>")

    handle_startendtag = handle_starttag

    def handle_endtag(self, tag):
        if tag not in TAGS:
            self.bad.append(f"</{tag}>")

    def handle_comment(self, data):
        self.bad.append("comment")

    def handle_decl(self, decl):
        self.bad.append("declaration")

    def unknown_decl(self, data):
        self.bad.append("declaration")

    def handle_pi(self, data):
        self.bad.append("processing instruction")


def block(reason):
    print(f"Blocked by retro-hunt guard: {reason}", file=sys.stderr)
    sys.exit(2)


def addresses(value):
    items = value if isinstance(value, list) else [value] if value else []
    if not all(isinstance(i, str) and re.fullmatch(r"[^\s<>,;\"]+@[^\s<>,;\"]+", i.strip()) for i in items):
        block("recipients must be plain addresses, one per entry")
    return [i.strip().lower() for i in items]


def inside(work, path):
    p = Path(os.path.expanduser(str(path)))  # Claude Code expands ~, so the guard must too
    p = (p if p.is_absolute() else Path(work) / p).resolve()
    return p == Path(work).resolve() or Path(work).resolve() in p.parents


def check(work, allowed, event):
    tool = event.get("tool_name", "")
    args = event.get("tool_input") or {}
    if tool == "ToolSearch":
        return  # only loads tool schemas (the Gmail tools are deferred); what may then be called is checked here
    if tool in ("Read", "Glob", "Grep"):
        path = args.get("file_path") if tool == "Read" else args.get("path")
        if tool == "Read" and not path:
            block("Read needs a file_path")
        if path and not inside(work, path):
            block(f"{tool} only inside {work}")
        pattern = str(args.get("pattern", "")) if tool == "Glob" else ""
        if ".." in pattern or re.match(r"[~/\\]|[A-Za-z]:", pattern):
            block("Glob patterns are relative and stay inside the work dir")
    elif tool.endswith("__send_message"):
        if args.get("draftId") or set(args) - SEND_FIELDS:
            block(f"send_message only with {sorted(SEND_FIELDS)}")
        recipients = [a for key in ("to", "cc", "bcc") for a in addresses(args.get(key))]
        if not allowed or not recipients or any(r not in allowed for r in recipients):
            block("send_message may only go to the configured recipient")
        parser = PlainHtml()
        for key in ("htmlBody", "html_body"):
            parser.feed(str(args.get(key) or ""))
        parser.close()
        if parser.bad:
            block(f"plain HTML only: tags {sorted(TAGS)}, <a href=https://...>, no other attributes "
                  f"(found {', '.join(parser.bad[:5])})")
    else:
        block(f"{tool} is not available to this run")


def main():
    try:
        work = sys.argv[1]
        allowed = {a.strip().lower() for a in sys.argv[2:] if a.strip()}
        check(work, allowed, json.load(sys.stdin))
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001 - fail closed
        block(f"guard error ({type(e).__name__}: {e})")
    sys.exit(0)


if __name__ == "__main__":
    main()
