"""One private FootballFirst shadow cycle on GitHub Actions, never FF-P0-C1."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
from urllib.request import build_opener, Request

import ff_daily
import ff_daily_autonomous as auto
from ff_daily_fd import NoRedirect

PUBLIC_REPO = "FreddieITA91/football-first"
BRANCH = "main"
SETTINGS = {"source-policy.json", "autonomous.json"}
REQUIRED = {"shadow.sqlite3", "daily.json", "autonomous-health.json"}
RUNTIME = REQUIRED | {"feed-backoff.json", "fd-backoff.json", "fd-results.json", "odds-budget.json", "fdcouk-state.json", "fdcouk-results.json", "PRONOSTICI.md",
                      "schedule.json", "apif-state.json", "bsd-state.json", "tsdb-state.json", "recalibration-auto.json", "giocata.json"}
RAW = {"raw-fd", "raw-normalized", "raw-odds", "raw-fdcouk", "raw-apif", "raw-bsd", "raw-tsdb"}
RAW_EXT = {"raw-fdcouk": "csv", "raw-apif": "gz", "raw-bsd": "gz", "raw-tsdb": "gz"}
MAX_FILE = 24 * 1024**2
MAX_STATE = 96 * 1024**2
MAX_FILES = 4000


def schedule_mode(env):
    """Scheduled starts, and dispatches of mode "timetable" from an outside timer, follow the
    Rome timetable (most find nothing to do); a manual "cycle" issues today's forecasts."""
    if env.get("GITHUB_EVENT_NAME") == "schedule" or env.get("FF_PRIVATE_MODE") == "timetable":
        return "scheduled"
    return "manual"


def context(env):
    if (env.get("GITHUB_ACTIONS") != "true" or env.get("GITHUB_REPOSITORY") != PUBLIC_REPO
            or env.get("GITHUB_REPOSITORY_OWNER", "").lower() != PUBLIC_REPO.split("/")[0].lower()
            or env.get("GITHUB_REF") != "refs/heads/main"
            or env.get("GITHUB_EVENT_NAME") not in {"schedule", "workflow_dispatch"}):
        raise ValueError("This runner is restricted to the owner default branch")
    name = env.get("FF_STATE_REPOSITORY", "")
    token = env.get("FF_STATE_TOKEN", "")
    identifier = env.get("FF_STATE_REPOSITORY_ID", "")
    if (not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+",name)
            or name.lower() == PUBLIC_REPO.lower()
            or name.split("/")[0].lower() != PUBLIC_REPO.split("/")[0].lower()
            or not re.fullmatch(r"[1-9][0-9]{0,20}",identifier)
            or not re.fullmatch(r"github_pat_[A-Za-z0-9_]{20,250}",token)):
        raise ValueError("A separate same-owner repository, ID and fine-grained token are required")
    return name, int(identifier), token


def repo_metadata(name, token):
    request = Request(f"https://api.github.com/repos/{name}", headers={"Authorization":"Bearer "+token,
                      "Accept":"application/vnd.github+json","User-Agent":"FootballFirstShadow/1.0"})
    with build_opener(NoRedirect()).open(request, timeout=15) as result:
        raw = result.read(131073)
    if len(raw)>131072:
        raise ValueError("Repository metadata response too large")
    return json.loads(raw)


def verify_target(name, expected_id, token, inspect=repo_metadata):
    obj = inspect(name, token)
    if (obj.get("private") is not True or obj.get("visibility")!="private"
            or obj.get("id") != expected_id or obj.get("full_name","").lower()!=name.lower()
            or obj.get("default_branch") != BRANCH or obj.get("fork") is not False
            or obj.get("archived") is not False or obj.get("disabled") is not False):
        raise ValueError("The destination is not the expected writable private archive")


def git(cwd, *args, token=None):
    env = {"PATH":os.environ["PATH"], "HOME":str(cwd), "GIT_CONFIG_NOSYSTEM":"1",
           "GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0","LC_ALL":"C",
           "GIT_CONFIG_COUNT":"2","GIT_CONFIG_KEY_0":"core.hooksPath",
           "GIT_CONFIG_VALUE_0":"/dev/null","GIT_CONFIG_KEY_1":"credential.helper","GIT_CONFIG_VALUE_1":""}
    if token:
        secret = base64.b64encode(("x-access-token:"+token).encode()).decode()
        env.update(GIT_CONFIG_COUNT="3", GIT_CONFIG_KEY_2="http.https://github.com/.extraHeader",
                   GIT_CONFIG_VALUE_2="Authorization: Basic "+secret)
    result = subprocess.run(["git","-c","http.followRedirects=false","-c","protocol.file.allow=always",
                             *args],cwd=cwd,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=60)
    if result.returncode:
        raise ValueError("Private archive transaction failed")
    return result.stdout


def copy_file(source, destination):
    s = source.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_size>MAX_FILE:
        raise ValueError("Invalid archive file")
    shutil.copyfile(source, destination)
    destination.chmod(0o600)
    return s.st_size


def archive_files(root):
    if not root.is_dir() or root.is_symlink():
        raise ValueError("Expected archive directory")
    for p in sorted(root.iterdir()):
        if p.name in RUNTIME:
            yield Path(p.name)
        elif p.name in RAW:
            if not p.is_dir() or p.is_symlink():
                raise ValueError("Invalid evidence directory")
            for item in sorted(p.iterdir()):
                if not re.fullmatch(r"[a-f0-9]{64}\."+RAW_EXT.get(p.name,"json"),item.name):
                    raise ValueError("Unexpected archive evidence entry")
                yield Path(p.name,item.name)
        else:
            raise ValueError("Unexpected private archive path")


def runtime_files(folder):
    for p in sorted(folder.iterdir()):
        if p.name in RUNTIME or p.name in RAW:
            if p.name in RUNTIME:
                yield Path(p.name)
            else:
                if not p.is_dir() or p.is_symlink():
                    raise ValueError("Invalid evidence directory")
                for item in sorted(p.iterdir()):
                    if not re.fullmatch(r"[a-f0-9]{64}\."+RAW_EXT.get(p.name,"json"),item.name):
                        raise ValueError("Unexpected generated evidence entry")
                    yield Path(p.name,item.name)


def transfer(source, destination, paths, *, replace=False):
    size, count = 0, 0
    for p in paths:
        count += 1
        src, dst = source/p, destination/p
        if p.parent != Path("."):
            dst.parent.mkdir(mode=0o700,exist_ok=True)
            if dst.parent.is_symlink():
                raise ValueError("Unsafe evidence directory")
        if dst.is_symlink() or (dst.exists() and not dst.is_file()):
            raise ValueError("Unsafe checkpoint destination")
        if dst.exists() and not replace:
            raise ValueError("Unexpected duplicate checkpoint path")
        size += copy_file(src,dst)
        if p.parent != Path("."):
            if hashlib.sha256(dst.read_bytes()).hexdigest()!=p.stem:
                raise ValueError("Evidence checksum mismatch")
        if size>MAX_STATE or count>MAX_FILES:
            raise ValueError("Private archive reached its configured safety limit")


def settings(checkout, work):
    config = checkout/"config"
    if not config.is_dir() or config.is_symlink() or {p.name for p in config.iterdir()}!=SETTINGS:
        raise ValueError("Expected only the two private settings files")
    for name in sorted(SETTINGS):
        if copy_file(config/name,work/name)>100000:
            raise ValueError("Private configuration too large")
    source_policy=ff_daily.read(work/"source-policy.json",100000)
    if (source_policy.get("github_private_archive") is not True
            or any(r.get("github_private_archive") is not True for r in source_policy["sources"])):
        raise ValueError("GitHub archive retention and hosting permission not reviewed")


def checkpoint(checkout, work, execute, verify, *, mode):
    settings(checkout,work)
    source = checkout/"checkpoint"
    seed = checkout/"INITIALIZE_SHADOW"
    bootstrap = seed.exists() or seed.is_symlink()
    if bootstrap:
        if (source.exists() or source.is_symlink() or seed.is_symlink() or not seed.is_file()
                or seed.stat().st_size>100 or seed.read_text().strip()!="INITIALIZE PRIVATE SHADOW ONLY"):
            raise ValueError("An explicit one-time seed and no previous checkpoint are required")
    else:
        transfer(source,work,archive_files(source))
        if not all((work/p).is_file() for p in REQUIRED):
            raise ValueError("Incomplete checkpoint; restore it rather than reset the model")
    if mode == "preflight":
        config=ff_daily.read(work/"autonomous.json",100000)
        auto.reviewed(config,work,auto.utc())
        verify()
        return "preflight"
    execute(work)
    if not all((work/p).is_file() for p in REQUIRED):
        raise ValueError("The engine did not finish its checkpoint")
    source.mkdir(mode=0o700,exist_ok=True)
    transfer(work,source,runtime_files(work),replace=True)
    # Reject unexpected tracked entries and ensure every selected file is bounded.
    list(archive_files(source))
    if bootstrap:
        seed.unlink()
    verify()
    git(checkout,"add","-A","--","checkpoint", *(["INITIALIZE_SHADOW"] if bootstrap else []))
    if not git(checkout,"diff","--cached","--name-only"):
        return "unchanged"
    git(checkout,"-c","user.name=FootballFirst Shadow","-c","user.email=footballfirst-shadow@users.noreply.github.com",
        "-c","commit.gpgsign=false","commit","-m","Persist private FootballFirst shadow checkpoint")
    return "ready"


def hosted(mode):
    name, expected_id, token = context(os.environ)
    verify = lambda: verify_target(name,expected_id,token)
    verify()
    url = f"https://github.com/{name}.git"
    with tempfile.TemporaryDirectory(prefix="ff-shadow-",dir=os.environ.get("RUNNER_TEMP")) as temp:
        base=Path(temp).resolve()
        repo=base/"archive"
        work=base/"state"
        work.mkdir(mode=0o700)
        git(base,"clone","--quiet","--depth","1","--single-branch","--branch",BRANCH,"--",url,str(repo),token=token)
        # Scheduled starts follow the Rome timetable (most find nothing to do);
        # a manual cycle collects everything and issues today's forecasts.
        timetable=schedule_mode(os.environ)
        status=checkpoint(repo,work,lambda p:auto.run(p,verified_private_hosted=True,schedule_mode=timetable),
                          verify,mode=mode)
        if status=="ready":
            verify()
            # A competing writer causes a non-fast-forward failure, never an overwrite.
            git(repo,"push","--porcelain","--",url,f"HEAD:refs/heads/{BRANCH}",token=token)
        return status


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight",action="store_true")
    args=parser.parse_args(argv)
    os.umask(0o077)
    try:
        status=hosted("preflight" if args.preflight else "cycle")
    except Exception:
        # Public log: do not print tracebacks, responses, repo identifiers, or provider data.
        print("Private FootballFirst check failed. Verify archive access, configuration and persistent state.")
        return 1
    print("Private FootballFirst preflight passed." if status=="preflight"
          else "Private FootballFirst: nothing due or changed." if status=="unchanged"
          else "Private FootballFirst cycle persisted.")
    return 0


if __name__=="__main__":
    raise SystemExit(main())
