"""Loopback-only Punchcut studio."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/".deps"))

from concurrent.futures import ThreadPoolExecutor
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
import zipfile

from flask import Flask, request, jsonify, send_file, render_template, abort, after_this_request
from waitress import serve
from engine import (Problem, download, probe, prepare, render, thumbnail, save_json, TAGS, stamp)

PORT = int(os.environ.get("PUNCHCUT_PORT","8765"))
BASE = Path(os.environ.get("PUNCHCUT_HOME", Path(os.environ.get("LOCALAPPDATA",Path.home()))/"Punchcut")).resolve()
LEGACY = ROOT/"Clips"
EXPORTS = BASE/"Exports"
CACHE = BASE/"Cache"
for d in (EXPORTS,CACHE):
    d.mkdir(parents=True,exist_ok=True)
app = Flask(__name__)
app.config.update(MAX_CONTENT_LENGTH=8*1024**3, MAX_FORM_MEMORY_SIZE=1024*1024)
executor = ThreadPoolExecutor(1)
lock = threading.RLock()
job = {}
stop = threading.Event()
catalog = {}
logging.basicConfig(filename=BASE/"studio.log",level=logging.INFO,format="%(asctime)s %(message)s")


@app.before_request
def local_only():
    if request.host not in (f"127.0.0.1:{PORT}",f"localhost:{PORT}"):
        abort(403)
    if request.method not in ("GET","HEAD") and (
            request.headers.get("X-Punchcut")!="1" or
            request.headers.get("Origin",request.host_url.rstrip("/"))!=request.host_url.rstrip("/")):
        abort(403)


@app.after_request
def headers(resp):
    resp.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.errorhandler(Problem)
def issue(e):
    return jsonify(error=str(e)),400


@app.errorhandler(413)
def big(e):
    return jsonify(error="Choose a file smaller than 8 GB."),413


def update(**kwargs):
    with lock:
        job.update(kwargs)


def sidecar(key):
    p = catalog[key]["path"]
    return CACHE/(key+".json") if p.parent==LEGACY else p.with_suffix(".json")


def persist(key):
    row = catalog[key]
    meta = sidecar(key)
    tmp = meta.with_suffix(".tmp")
    save_json(tmp,{k:v for k,v in row.items() if k!="path"})
    tmp.replace(meta)
    if row["path"].parent!=LEGACY:
        meta.with_suffix(".txt").write_text(row["title"]+"\n\n"+row["description"]+
            "\n\nSource cuts: "+str(row["cuts"])+"\n",encoding="utf-8")


def load_library():
    for meta in sorted(EXPORTS.glob("*/*.json"),reverse=True):
        if meta.with_suffix(".mp4").is_file():
            try:
                row = json.loads(meta.read_text(encoding="utf-8"))
                catalog[row["id"]] = dict(row,path=meta.with_suffix(".mp4"))
            except (ValueError,KeyError,OSError):
                logging.warning("Skipping unreadable clip record %s",meta.name)
    import hashlib
    for index,p in enumerate(sorted(LEGACY.glob("*.mp4"))):
        key = "local-"+hashlib.sha256(p.name.encode()).hexdigest()[:16]
        meta = CACHE/(key+".json")
        try:
            if meta.exists() and meta.stat().st_mtime>=p.stat().st_mtime:
                row = json.loads(meta.read_text(encoding="utf-8"))
            else:
                title = re.sub(r"^\d+\s*[-_]\s*","",p.stem)
                row = dict(id=key,title=title,description=f"{title} • Live stand-up\n\n{TAGS}",
                           source=p.name,batch="original",duration=probe(p)[0],created=-index,cuts=[])
            catalog[key] = dict(row,path=p)
            persist(key)
        except (Problem,ValueError,OSError):
            logging.warning("Could not index a local clip")


def process(batch,work,source,name,url,settings):
    def report(label,progress):
        if stop.is_set():
            raise Problem("Cancelled")
        update(label=label,progress=progress)
    try:
        if url:
            report("Downloading video",5)
            source,name = download(url,work,stop)
        update(name=name)
        clips,words,media,skill = prepare(source,name,work,settings,stop,report)
        dest = EXPORTS/batch
        dest.mkdir()
        count = len(clips)
        update(total=count,subtitles=bool(words),skill=skill,audio=media[2])
        for i,c in enumerate(clips):
            report(f"Rendering clip {i+1} of {count}",round(28+70*i/count))
            tmp = work/"output.mp4"
            dur = render(source,c,words,media,settings,work,tmp,stop)
            path = dest/(c["id"]+".mp4")
            key = batch+"-"+c["id"]
            thumbnail(tmp,CACHE/(key+".jpg"),min(dur*.22,2.8))
            with lock:
                tmp.replace(path)
                catalog[key] = dict(id=key,title=c["title"],description=c["description"],source=name,
                                    batch=batch,path=path,duration=dur,created=job["created"]-i/100,cuts=c["keep"])
                persist(key)
                update(done=i+1)
        update(state="complete",label=f"{count} clip{'s' if count!=1 else ''} ready",progress=100)
    except Problem as exc:
        update(state="cancelled" if stop.is_set() else "error",label=str(exc))
    except Exception as exc:
        logging.exception("Job failed")
        if isinstance(exc,subprocess.CalledProcessError):
            logging.error("%r",exc.stderr)
        update(state="error",label="Couldn't process the video. Check disk space and try a different MP4. See studio.log for details.")
    finally:
        shutil.rmtree(work,ignore_errors=True)


@app.get("/")
def home():
    return render_template("index.html")


@app.get("/health")
def health():
    return "Punchcut"


@app.get("/api/library")
def library():
    with lock:
        rows = sorted(catalog.values(),key=lambda r:-r["created"])
        return jsonify([{k:v for k,v in row.items() if k!="path"} for row in rows])


@app.get("/api/job")
def status():
    with lock:
        return jsonify(job)


@app.post("/api/job")
def start():
    form = request.form
    url = form.get("url","").strip()
    video = request.files.get("video")
    sub = request.files.get("subs")
    if bool(url)==bool(video) or len(url)>4096:
        raise Problem("Choose one video or paste a video link.")
    if video and Path(video.filename).suffix.lower() not in (".mp4",".mov",".mkv",".webm",".avi",".m4v"):
        raise Problem("Unsupported format. Try MP4, MOV, MKV, AVI or WebM.")
    if sub and (Path(sub.filename).suffix.lower() not in (".srt",".vtt")):
        raise Problem("Choose a timed SRT or VTT file.")
    settings = dict(length=form.get("length","medium"),frame=form.get("frame","motion"),
                    captions=form.get("captions","auto")!="off")
    n = form.get("count","0")
    if (n not in [str(i) for i in range(13)] or settings["length"] not in ("short","medium","long")
            or settings["frame"] not in ("motion","center","fit")):
        raise Problem("Check clip settings.")
    settings["count"] = int(n)
    batch = time.strftime("%Y%m%d-%H%M%S-")+uuid.uuid4().hex[:6]
    name = Path(video.filename).stem[:160] if video else "Video link"
    with lock:
        if job.get("state")=="working":
            raise Problem("Another video is already being clipped.")
        work = Path(tempfile.mkdtemp(dir=CACHE,prefix="work-"))
        stop.clear()
        job.clear()
        update(state="working",name=name,created=time.time(),batch=batch,label="Preparing source",progress=2,done=0)
    try:
        source = None
        if video:
            source = work/("source"+Path(video.filename).suffix.lower())
            video.save(source)
        if sub:
            data = sub.read(10_000_001)
            if len(data)>10_000_000:
                raise Problem("Choose subtitles under 10 MB.")
            (work/"provided.srt").write_bytes(data)
        executor.submit(process,batch,work,source,name,url,settings)
        return jsonify(batch=batch),202
    except Exception:
        update(state="error",label="Unable to import the file.")
        shutil.rmtree(work,ignore_errors=True)
        raise


@app.post("/api/cancel")
def cancel():
    stop.set()
    return jsonify(ok=True)


def get(key):
    if key not in catalog:
        abort(404)
    return catalog[key]


@app.post("/api/edit/<key>")
def edit(key):
    with lock:
        row = get(key)
        title = request.form.get("title","").strip()
        description = request.form.get("description","").strip()
        if not 0<len(title)<=160 or len(description)>3000:
            raise Problem("Enter a title and keep the description under 3,000 characters.")
        row.update(title=title,description=description)
        persist(key)
    return jsonify(ok=True)


def safe(title):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]'," ",title).strip(" .")[:90] or "Clip"


@app.get("/clip/<key>")
def video_file(key):
    row = get(key)
    return send_file(row["path"],conditional=True,as_attachment="download" in request.args,
                     download_name=safe(row["title"])+".mp4")


@app.get("/poster/<key>")
def poster(key):
    row = get(key)
    file = CACHE/(key+".jpg")
    if not file.is_file():
        tmp = CACHE/(uuid.uuid4().hex+".jpg")
        thumbnail(row["path"],tmp,min(row["duration"]*.22,2.8))
        tmp.replace(file)
    return send_file(file,max_age=3600)


@app.get("/batch/<batch>")
def archive(batch):
    with lock:
        rows = [r.copy() for r in catalog.values() if r["batch"]==batch]
    if not rows:
        abort(404)
    f = tempfile.TemporaryFile(dir=CACHE)
    with zipfile.ZipFile(f,"w",allowZip64=True) as z:
        for n,row in enumerate(sorted(rows,key=lambda r:-r["created"]),1):
            title = f"{n:02} - "+safe(row["title"])
            z.write(row["path"],title+".mp4")
            z.writestr(title+".txt",row["title"]+"\n\n"+row["description"])
    f.seek(0)
    return send_file(f,mimetype="application/zip",as_attachment=True,download_name="Punchcut-"+batch+".zip")


@app.post("/api/folder")
def folder():
    os.startfile(EXPORTS)
    return jsonify(ok=True)


def main():
    load_library()
    serve(app,host="127.0.0.1",port=PORT,threads=8,max_request_body_size=8*1024**3,channel_timeout=3600)


if __name__=="__main__":
    main()
