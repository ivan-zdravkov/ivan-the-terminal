#!/usr/bin/env python3
"""retro-hunt: sweep Bulgarian classifieds for original retro games on a want list, email the candidates.
  run.py                 real run (what the task does): sweep, then a headless judge emails what is worth buying
  run.py --sweep         sweep only: write the candidates to the work dir and print a summary; no email, no state
  run.py --dry-run       show the want list, caps, sources and the judge's command; touches no network
  run.py --login         open Edge so you log in to Facebook once; the headless sweeps reuse that session
  run.py --install-task  Windows: schedule the runs at RUN_AT (comma-separated times) via Task Scheduler
Private config: ~/.config/ivan-the-terminal/retro-hunt/{config.env,profile.md,wants.txt} (see ../config.example)
Stdlib only; the sweep subprocess also uses Playwright (with the installed Edge) for Facebook.
"""
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
TOOLS = SKILL / "scripts"
HOME = Path.home()
CONF = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "ivan-the-terminal/retro-hunt"
STATE = Path(os.environ.get("XDG_STATE_HOME") or HOME / ".local/state") / "ivan-the-terminal/retro-hunt"
G = "mcp__claude_ai_Gmail"
DEFAULTS = {"MODEL": "claude-sonnet-5-5", "DIGEST_TO": "", "RUN_AT": "09:00,19:00", "WANT_DIR": "", "CAP_EUR": "20",
            "HUNT_NAME": "Retro hunt", "QUERIES": "sega mega drive|mega drive|сега мега драйв|sega genesis",
            "FB_MARKETPLACE": "", "FB_QUERIES": "sega mega drive|sega игри|mega drive", "FB_GROUPS": "",
            "MAX_PHOTOS": "40", "MAX_DETAILS": "60", "MAX_FB_ITEMS": "12"}
PY = Path(sys.executable).with_name("python.exe") if Path(sys.executable).name.lower() == "pythonw.exe" \
    else Path(sys.executable)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sweep = load("retro_hunt_sweep", TOOLS / "sweep.py")  # stdlib at import time; Playwright only inside facebook()


def rule_path(path):
    """Permission-rule form of an absolute path: "//" + the POSIX path, with a Windows drive as /c/..."""
    p = Path(path).as_posix()
    drive, sep, rest = p.partition(":/")
    return f"//{drive.lower()}/{rest}" if sep and len(drive) == 1 else f"/{p}"


def split(value):
    return [v.strip() for v in value.split("|") if v.strip()]


def wants_for(conf):
    folder = Path(conf["WANT_DIR"]).expanduser()
    if not folder.is_dir():
        sys.exit(f"retro-hunt: WANT_DIR {folder} is not a folder (set it in {CONF}/config.env)")
    overrides = (CONF / "wants.txt").read_text(encoding="utf-8") if (CONF / "wants.txt").is_file() else ""
    names = [p.name for p in folder.iterdir() if p.is_file() or p.is_dir()]
    return sweep.build_wants(names, overrides, float(conf["CAP_EUR"]))


def job_for(conf, work, wants):
    return {"work": str(work), "seen": str(STATE / "seen.json"), "fb_profile": str(STATE / "fb-profile"),
            "wants": wants, "queries": split(conf["QUERIES"]), "fb_marketplace": conf["FB_MARKETPLACE"].strip(),
            "fb_queries": split(conf["FB_QUERIES"]), "fb_groups": split(conf["FB_GROUPS"]),
            "max_photos": int(conf["MAX_PHOTOS"]), "max_details": int(conf["MAX_DETAILS"]),
            "max_fb_items": int(conf["MAX_FB_ITEMS"])}


def want_lines(wants, cap):
    """Compact want list for the judge: titles at the default cap on one line, raised caps one per line."""
    raised = [f"- {w['title']}: up to {w['cap']:g} €" for w in wants if w["cap"] != cap]
    normal = ", ".join(w["title"] for w in wants if w["cap"] == cap)
    return "\n".join(raised + [f"- Everything else, up to {cap:g} €: {normal}"])


def prompt_for(work, to, conf, wants):
    text = (SKILL / "references/prompt.md").read_text(encoding="utf-8")
    profile = (CONF / "profile.md").read_text(encoding="utf-8").strip()
    for key, value in (("{{PROFILE}}", profile), ("{{WANTS}}", want_lines(wants, float(conf["CAP_EUR"]))),
                       ("{{DIGEST_TO}}", to), ("{{WORK}}", work.as_posix()), ("{{HUNT_NAME}}", conf["HUNT_NAME"]),
                       ("{{NOW}}", f"{datetime.now():%Y-%m-%d %H:%M}")):
        text = text.replace(key, value)
    return text


def settings_for(work, to):
    guard = shlex.join([str(PY), "-I", TOOLS.joinpath("guard.py").as_posix(), work.as_posix(), to])
    return {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": guard}]}]}}


def command(model, settings, work):
    """The judge reads strangers' listings: it may read its work dir and send the one email, nothing else."""
    work_rule = f"{rule_path(work)}/**"
    allowed = [f"Read({work_rule})", f"Glob({work_rule})", f"Grep({work_rule})", "ToolSearch", f"{G}__send_message"]
    disallowed = ["Bash", "PowerShell", "Monitor", "Write", "Edit", "NotebookEdit", "WebFetch", "WebSearch", "Agent",
                  "Task", f"{G}__create_draft", f"{G}__forward", f"{G}__reply", f"{G}__update_draft"]
    return ["claude", "-p", "--model", model, "--permission-mode", "dontAsk", "--settings", str(settings),
            "--allowedTools", *allowed, "--disallowedTools", *disallowed], allowed


def install_task(run_at):
    if os.name != "nt":
        sys.exit("retro-hunt: --install-task is for Windows; on Linux use a systemd timer or cron")
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    q = lambda s: "'" + str(s).replace("'", "''") + "'"
    times = [t.strip() for t in run_at.split(",") if t.strip()]
    triggers = ", ".join(f"(New-ScheduledTaskTrigger -Daily -At {q(t)})" for t in times)
    ps = (f"$a = New-ScheduledTaskAction -Execute {q(pyw if pyw.exists() else exe)} "
          f"-Argument {q(chr(34) + str(Path(__file__).resolve()) + chr(34))} -WorkingDirectory {q(HOME)}; "
          f"$t = @({triggers}); "
          "$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
          "-RunOnlyIfNetworkAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 40); "
          "Register-ScheduledTask -TaskName retro-hunt -Action $a -Trigger $t -Settings $s -Force | Out-Null")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
    print(f"retro-hunt: scheduled daily at {', '.join(times)} (Task Scheduler: retro-hunt)")
    return 0


def run_sweep(job_file, log):
    """Not -I: Playwright lives in the user site. -E -P still ignore PYTHONPATH and the current directory."""
    no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        return subprocess.run([str(PY), "-E", "-P", str(TOOLS / "sweep.py"), str(job_file)], stdout=log,
                              stderr=subprocess.STDOUT, cwd=STATE, timeout=1500, creationflags=no_window).returncode
    except subprocess.TimeoutExpired:
        print("retro-hunt: sweep timed out", file=log)
        return 124


def fresh_alerts(alerts):
    """Each alert at most once a day, so an expired Facebook session doesn't mail twice daily with nothing else."""
    sent_file, today = STATE / "alerts.json", date.today().isoformat()
    sent = json.loads(sent_file.read_text(encoding="utf-8")) if sent_file.is_file() else {}
    return [a for a in alerts if sent.get(a) != today], sent


def commit(work, alerts, sent):
    nxt = work / "seen.next.json"
    if nxt.is_file():
        shutil.copyfile(nxt, STATE / "seen.json")
    today = date.today().isoformat()
    sent = {k: v for k, v in sent.items() if v == today} | {a: today for a in alerts}
    (STATE / "alerts.json").write_text(json.dumps(sent, ensure_ascii=False), encoding="utf-8")


def main(argv):
    if sys.stdout:  # None under pythonw (the Windows task)
        sys.stdout.reconfigure(encoding="utf-8")
    mode = argv[0] if argv else ""
    if not (CONF / "config.env").is_file() or not (CONF / "profile.md").is_file():
        print(f"retro-hunt: not configured: create {CONF}/config.env, profile.md and wants.txt "
              f"(templates in {SKILL}/config.example)")
        return 0
    conf = load("envfile", SKILL.parents[3] / "tools/envfile.py").env(CONF / "config.env", DEFAULTS)
    to = conf["DIGEST_TO"].strip()
    if not to:
        print(f"retro-hunt: DIGEST_TO missing in {CONF}/config.env", file=sys.stderr)
        return 2
    if mode == "--install-task":
        return install_task(conf["RUN_AT"])
    STATE.mkdir(parents=True, exist_ok=True)
    if mode == "--login":
        return subprocess.run([str(PY), "-E", "-P", str(TOOLS / "sweep.py"), "--login",
                               str(STATE / "fb-profile")], cwd=STATE).returncode

    wants = wants_for(conf)
    (STATE / "work").mkdir(exist_ok=True)
    (STATE / "logs").mkdir(exist_ok=True)
    work, logs = (STATE / "work").resolve(), STATE / "logs"
    job = job_for(conf, work, wants)
    settings = STATE / "settings.json"
    cmd, allowed = command(conf["MODEL"], settings, work)
    if mode == "--dry-run":
        prompt = prompt_for(work, to, conf, wants)
        print(f"wants: {len(wants)} titles ({sum(w['cap'] != float(conf['CAP_EUR']) for w in wants)} with a raised cap)")
        print(want_lines(wants, float(conf["CAP_EUR"])))
        print(f"queries: {job['queries']}  facebook: marketplace={'yes' if job['fb_marketplace'] else 'no'} "
              f"groups={len(job['fb_groups'])} logged in={'yes' if Path(job['fb_profile']).is_dir() else 'no'}")
        print(f"prompt: {len(prompt.encode())} bytes, {sum('{{' in l for l in prompt.splitlines())} unfilled placeholders")
        print(f"model: {conf['MODEL']}  email to: {to}  runs at: {conf['RUN_AT']} (Windows task)")
        print(f"guard: {settings_for(work, to)['hooks']['PreToolUse'][0]['hooks'][0]['command']}")
        print(f"allowed: {' '.join(allowed)}")
        return 0

    for p in work.iterdir():
        shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()
    job_file = STATE / "job.json"
    job_file.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    log = logs / f"{datetime.now():%Y-%m-%d_%H%M}.log"
    with open(log, "w", encoding="utf-8") as out:
        status = run_sweep(job_file, out)
        found = work / "candidates.json"
        if status != 0 or not found.is_file():
            print(f"retro-hunt: sweep failed ({status}); see {log}", file=sys.stderr if sys.stderr else out)
            return status or 1
        result = json.loads(found.read_text(encoding="utf-8"))
        alerts, sent = fresh_alerts(result["alerts"])
        result["alerts"] = alerts
        found.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        if mode == "--sweep":
            print(f"retro-hunt: {len(result['listings'])} candidates, alerts {alerts}, notes {result['notes']}; "
                  f"see {found}")
            return 0
        if not result["listings"] and not alerts:
            print("retro-hunt: nothing new; no email", file=out)
            commit(work, alerts, sent)
            return 0
        settings.write_text(json.dumps(settings_for(work, to), indent=2), encoding="utf-8")
        no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        out.flush()
        try:  # cwd = work dir: nothing else is in default read scope; prompt on stdin, not in the process list
            status = subprocess.run(cmd, input=prompt_for(work, to, conf, wants), text=True, encoding="utf-8",
                                    stdout=out, stderr=subprocess.STDOUT, cwd=work,
                                    creationflags=no_window).returncode
        except FileNotFoundError as e:
            print(f"retro-hunt: {e}", file=out)
            status = 127
        if status == 0:
            commit(work, alerts, sent)  # only now: a failed email means the same listings are judged next run
    cutoff = time.time() - 30 * 86400
    for old in logs.glob("*.log"):
        if old.stat().st_mtime < cutoff:
            old.unlink()
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
