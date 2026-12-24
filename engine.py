"""Deterministic stand-up clip selection and rendering. No model imports."""
import html
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
from urllib.parse import urlsplit, unquote
import wave

import numpy as np

SKILL = Path(os.environ.get("STANDUP_SKILL", Path.home()/".claude"/"skills"/"standup-clipper"))/"scripts"
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TAGS = "#standup #comedy #standupcomedy"


class Problem(Exception):
    pass


def run(cmd, cwd=None, timeout=1800, stop=None):
    with subprocess.Popen([str(s) for s in cmd], cwd=cwd, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=FLAGS) as p:
        deadline = time.monotonic() + timeout
        try:
            while True:
                if stop and stop.is_set():
                    raise Problem("Cancelled")
                if time.monotonic() >= deadline:
                    raise Problem("This step took too long. Try a shorter video.")
                try:
                    data, err = p.communicate(timeout=0.6)
                    break
                except subprocess.TimeoutExpired:
                    pass
        except BaseException:
            p.kill()
            p.communicate()
            raise
    if p.returncode:
        raise subprocess.CalledProcessError(p.returncode, cmd[0], stderr=err[-1500:])
    return data


def check_url(url):
    u = urlsplit(url)
    if u.scheme not in ("https","http") or not u.hostname or u.username is not None or u.port not in (None,80,443):
        raise Problem("Use a public HTTP or HTTPS video link.")
    try:
        records = socket.getaddrinfo(u.hostname, u.port or 443, type=socket.SOCK_STREAM)
    except OSError:
        raise Problem("Can't reach this site. Check your internet connection and URL.")
    if any(not ipaddress.ip_address(r[4][0]).is_global for r in records):
        raise Problem("Use a public video link. For a local file, choose Upload video.")


def download(url, work, stop):
    check_url(url)
    cmd = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist", "--playlist-items", "1",
           "--match-filter", "!is_live", "--no-progress", "--no-warnings", "--retries", "2",
           "--socket-timeout", "20", "--max-filesize", "8G", "-f", "bv*[height<=1080]+ba/b",
           "--write-subs", "--sub-langs", "en.*,en", "--sub-format", "vtt/srt/best",
           "--print", "after_move:%(title)s", "--encoding", "utf-8", "-o", "source.%(ext)s", "--", url]
    try:
        # --no-playlist still accepts standalone playlists. Limit the selection to one item.

        result = run(cmd, work, 7200, stop).decode("utf-8", "replace").strip()
    except subprocess.CalledProcessError:
        raise Problem("Download failed. Use a public, downloadable video or upload the file. Some sites require sign-in or block downloads.")
    sources = [p for p in work.glob("source.*") if p.name.count(".")==1 and p.suffix not in (".part",".vtt",".srt",".ytdl")]
    if not sources:
        raise Problem("No downloadable video found. Check the link or upload a file under 8 GB.")
    name = result.splitlines()[-1] if result else unquote(urlsplit(url).path.split("/")[-1])
    return sources[0], name[:160] or "Live set"


def probe(path):
    try:
        meta = json.loads(run(["ffprobe","-v","error","-protocol_whitelist","file,pipe",
                               "-show_entries","stream=codec_type,width,height,duration:format=duration",
                               "-of","json",path], timeout=45))
        streams = meta["streams"]
        video = next(s for s in streams if s["codec_type"]=="video")
        dur = float(meta["format"].get("duration") or video["duration"])
        if not 0 < dur <= 6*3600:
            raise Problem("Choose a recording up to 6 hours long.")
        return dur, int(video["width"]), int(video["height"]), any(s["codec_type"]=="audio" for s in streams)
    except (ValueError, KeyError, StopIteration, subprocess.CalledProcessError):
        raise Problem("Couldn't read this video. Try an MP4, MOV, WebM or MKV file.")


def secs(value):
    result = 0
    for part in value.replace(",",".").split(":"):
        result = result * 60 + float(part)
    return result


def subtitles(raw, duration):
    """Expand timed cues into approximate words, clearing non-speech cues."""
    words = []
    for block in re.split(r"\n\s*\n",raw.replace("\r","").strip()):
        cue = re.search(r"([\d:]+[.,]\d+)\s+-->\s+([\d:]+[.,]\d+)[^\n]*\n(.+)",block,re.S)
        if not cue:
            continue
        s, e = secs(cue[1]), min(duration, secs(cue[2]))
        line = html.unescape(re.sub(r"<[^>]*>|\[[^\]]*\]|\((?:laugh\w*|applause|music)\)", "", cue[3],flags=re.I))
        tokens = [w[:60] for w in line.split() if w not in ("-","♪","–",">>")]
        if words:
            s = max(s,words[-1]["e"])
        if not tokens or e <= s:
            continue
        step = (e-s)/len(tokens)
        for i,w in enumerate(tokens):
            words.append(dict(w=w,s=round(s+i*step,3),e=round(s+(i+1)*step,3)))
    return words


def read_captions(source, work, duration):
    paths = sorted([*work.glob("*.srt"),*work.glob("*.vtt")],key=lambda p: not p.name.startswith("provided"))
    if not paths:
        try:
            run(["ffmpeg","-v","error","-protocol_whitelist","file,pipe","-i",source,"-map","0:s:0",
                 "-c:s","srt",work/"embedded.srt"],timeout=120)
            paths = [work/"embedded.srt"]
        except subprocess.CalledProcessError:
            return []
    for file in paths:
        if file.stat().st_size < 12_000_000:
            words = subtitles(file.read_text(encoding="utf-8-sig",errors="replace"),duration)
            if words:
                return words
    return []


def levels(path):
    """50ms loudness plus spectral flatness. Sustained broadband sound favors crowd reactions."""
    db, texture = [], []
    with wave.open(str(path),"rb") as wav:
        while buf := wav.readframes(16000*20):
            data = np.frombuffer(buf,"<i2")
            x = data[:len(data)//800*800].reshape(-1,800).astype("f") / 32768
            if len(x):
                db.append(10*np.log10(np.mean(x*x,axis=1)+1e-12))
                bands = np.abs(np.fft.rfft(x*np.hanning(800),axis=1))[:,9:190]+1e-7
                texture.append(np.exp(np.log(bands).mean(1))/bands.mean(1))
    return np.concatenate(db), np.concatenate(texture)


def pick(db, texture, duration, count, length, words, laughs):
    """Choose non-overlapping windows in different parts of the set. Rank by audience energy."""
    lo,hi = {"short":(12,25),"medium":(25,60),"long":(45,90)}[length]
    if not count:
        count = min(10,max(2,round(duration/((lo+hi)*.72))))
    count = max(1,min(count,int(duration//max(10,lo*.65))))
    width = duration/count
    floor,peak = np.percentile(db,[12,90])
    loud = np.clip((db-floor)/max(6,peak-floor),0,1)
    crowd = loud * np.clip(texture / max(.1,np.percentile(texture,85)),0,1)
    smooth = np.convolve(crowd,np.ones(26)/26,mode="same")
    quiet = 1-np.convolve(loud,np.ones(6)/6,mode="same")
    starts = [(0.,1.)]
    for i,w in enumerate(words):
        if i==0 or w["s"]-words[i-1]["e"]>.35 or words[i-1]["w"].endswith((".","?","!")):
            starts.append((w["s"],1.))
    starts += [(i/20,float(quiet[i])) for i in range(2,len(quiet)-2,4) if quiet[i]>.4]
    chosen = []
    for k in range(count):
        left,right = k*width,(k+1)*width
        minimum = min(lo,width*.82)
        ideal = min(width,(lo+hi)/2)
        candidates = []
        def add(end,bonus):
            end = min(end,right)
            if end<left+minimum:
                return
            ix = min(len(quiet)-1,max(0,int(end*20)-1))
            score = float(smooth[max(0,ix-13)] + .28*quiet[ix]) + bonus
            score -= .45*max(0,ideal-(end-left))/ideal
            candidates.append((score,end))
        for t in np.arange(left+minimum,right,.25):
            add(t,0.)
        add(right,.12)
        for laugh in laughs:
            if left+minimum <= laugh["e"] <= right:
                add(min(laugh["e"],laugh["s"]+2.2),1+min(laugh["score"],10)/4)
        score,end = max(candidates)
        low = max(left,end-hi)
        target = max(left,end-ideal)
        available = [(weight-abs(t-target)/ideal,t) for t,weight in starts if low<=t<=end-minimum]
        start = max(available)[1] if available else target
        chosen.append((score,round(start,3),round(end,3)))
    return [(s,e) for _,s,e in sorted(chosen,key=lambda x:-x[0])]


def stamp(t):
    return f"{int(t)//60}:{int(t)%60:02d}"


def copy_for(name, i, start, end, words):
    name = re.sub(r"^\d+\s*[-_]\s*","",name.replace("_"," ")).strip() or "Stand-up set"
    opening = " ".join(w["w"] for w in words if start-.05<=w["s"]<min(end,start+9))
    first = re.split(r"(?<=[.?!])\s",opening)[0].strip(" -")
    hook = " ".join(first.split()[:7]).rstrip(",.")
    if len(hook.split())<3:
        hook = ""
    elif len(first.split())>7:
        hook += "…"
    title = hook or f"{name} · Part {i}"
    subject = f"“{first}”\n\n" if hook else ""
    description = f"{subject}From {name} • {stamp(start)}–{stamp(end)}\n\n{TAGS}"
    return title[:160],description


def save_json(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False),encoding="utf-8")


def prepare(source, name, work, settings, stop, report):
    duration,w,h,audio = probe(source)
    if duration<3:
        raise Problem("Use a video at least 3 seconds long.")
    report("Reading subtitles and audio",14)
    words = read_captions(source,work,duration)
    if (work/"provided.srt").exists() and not words:
        raise Problem("No readable cues in the subtitle file. Use timed UTF-8 SRT or VTT.")
    wav = work/"audio.wav"
    if audio:
        run(["ffmpeg","-v","error","-protocol_whitelist","file,pipe","-i",source,"-vn","-ac","1","-ar","16000",wav],stop=stop)
        db,texture = levels(wav)
    else:
        db = texture = np.zeros(int(duration*20))
    report("Finding pauses and audience reactions",23)
    laughs = []
    use_skill = bool(words and audio and all((SKILL/f).is_file() for f in ("laughs.py","plan.py")))
    if use_skill:
        save_json(work/"words.json",words)
        run([sys.executable,"-B","-X","utf8",SKILL/"laughs.py",wav,work],stop=stop)
        laughs = json.loads((work/"laughs.json").read_text())
    windows = pick(db,texture,duration,settings["count"],settings["length"],words,laughs)
    clips = []
    for i,(s,e) in enumerate(windows,1):
        selected = [x for x in words if x["s"]>=s-.05 and x["e"]<=e+.05]
        title,desc = copy_for(name,i,s,e,selected)
        clips.append(dict(id=f"{i:02}",start=s,end=e,title=title,description=desc,keep=[[s,e]],
                          zoom=[[max(s,e-3.6),e,1.15]],punch=[" ".join(x["w"] for x in selected[-3:])]))
    if use_skill:
        save_json(work/"bits.json",{"work":str(work),"clips":clips})
        run([sys.executable,"-B","-X","utf8",SKILL/"plan.py",work/"bits.json",work/"plan.json"],stop=stop)
        plans = {c["id"]:c for c in json.loads((work/"plan.json").read_text())["clips"]}
        for c in clips:
            plan = plans.get(c["id"])
            if not plan:
                continue
            keep = [[max(0,s),min(e,duration,c["end"])] for s,e in plan["keep"] if min(e,duration,c["end"])-s>.2]
            if len(keep)<=30 and sum(e-s for s,e in keep)>=(c["end"]-c["start"])*.60:
                c.update(keep=keep,zoom=plan["zoom"])
    return clips,words,(w,h,audio),use_skill



def ass_time(t):
    cs = max(0,round(t*100))
    return f"{cs//360000}:{cs//6000%60:02d}:{cs//100%60:02d}.{cs%100:02d}"


def write_ass(file, words, ranges, zoom_at):
    lines = ["""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Segoe UI Black,104,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,7,3,5,60,60,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"""]
    offset = 0.
    for s,e in ranges:
        for word in words:
            if not s<=word["s"]<e:
                continue
            start,finish = ass_time(offset+word["s"]-s),ass_time(offset+min(word["e"],e)-s)
            text = re.sub(r"[{}\\]","",word["w"]).strip(",.").upper()
            style = r"\fscx85\fscy85\t(0,80,\fscx100\fscy100)"
            if word["s"]>=zoom_at:
                style = r"\c&H00FFFF&\fscx88\fscy88\t(0,90,\fscx118\fscy118)"
            lines.append(f"Dialogue: 0,{start},{finish},Cap,,0,0,0,,{{{style}}}{text}")
        offset += e-s
    file.write_text("\n".join(lines)+"\n",encoding="utf-8")


def frame_center(source,start,end,stop):
    # Estimate stage position from movement in the upper 2/3. No face model.
    buf = run(["ffmpeg","-v","error","-ss",start,"-protocol_whitelist","file,pipe","-i",source,"-t",end-start,
               "-an","-vf","fps=3,scale=160:90","-pix_fmt","gray","-f","rawvideo","-"],stop=stop)
    frames = np.frombuffer(buf,np.uint8).reshape(-1,90,160)
    if len(frames)<3:
        return .5
    energy = np.abs(np.diff(frames[:,7:62,:].astype(float),axis=0))
    energy = energy[energy.mean(axis=(1,2))<18]
    if not len(energy):
        return .5
    profile = np.maximum(energy.mean(axis=(0,1)) - 1.5,0)
    if profile.sum()<5:
        return .5
    return float(np.clip(np.searchsorted(profile.cumsum(),profile.sum()/2)/160,.15,.85))


def render(source, c, words, media, settings, work, dst, stop):
    w,h,audio = media
    s0,e0 = c["keep"][0][0],c["keep"][-1][1]
    z = c["zoom"][0][0]
    focus = frame_center(source,s0,e0,stop) if settings["frame"]=="motion" and w/h>.65 else .5
    parts = []
    for s,e in c["keep"]:
        if s+.2<z<e-.2:
            parts.extend([(s,z,1),(z,e,1.15)])
        else:
            parts.append((s,e,1.15 if s>=z else 1))
    fl,inputs = [],[]
    elapsed = 0
    for i,(s,e,zoom) in enumerate(parts):
        frames = round((elapsed+e-s)*30) - round(elapsed*30)
        elapsed += e-s
        cut = f"start={s-s0:.4f}:end={e-s0:.4f}"
        if settings["frame"]=="fit":
            video = "scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=1080:1920:(ow-iw)/2:(oh-ih)/2"
        else:
            video = (f"crop='trunc(min(iw,ih*9/16)/{zoom}/2)*2':'trunc(min(ih,iw*16/9)/{zoom}/2)*2':"
                     f"'max(0,min(iw-ow,iw*{focus:.5f}-ow/2))':'(ih-oh)*0.34',scale=1080:1920:flags=bicubic")
        fl.append(f"[0:v:0]trim={cut},setpts=PTS-STARTPTS,fps=30,tpad=stop_mode=clone:stop_duration=1,"
                  f"trim=end_frame={frames},{video},setsar=1,format=yuv420p[v{i}]")
        inputs.append(f"[v{i}]")
    fl.append("".join(inputs)+f"concat=n={len(parts)}:v=1:a=0[vv]")
    subs = ""
    if words and settings["captions"]:
        write_ass(work/"captions.ass",words,c["keep"],z)
        subs = ",subtitles=captions.ass"
    fl.append("[vv]setpts=N/(30*TB)"+subs+"[video]")
    cmd = ["ffmpeg","-v","error","-y","-ss",s0,"-t",e0-s0+.1,"-protocol_whitelist","file,pipe","-i",source]
    if audio:
        tracks = []
        for i,(s,e) in enumerate(c["keep"]):
            tracks.append(f"[0:a:0]atrim=start={s-s0:.4f}:end={e-s0:.4f},asetpts=PTS-STARTPTS,"
                          f"afade=d=0.008,afade=t=out:st={e-s-.008:.4f}:d=0.008[a{i}]")
        tracks.append("".join(f"[a{i}]" for i in range(len(tracks)))+
                      f"concat=n={len(tracks)}:v=0:a=1,loudnorm=I=-14:TP=-1:LRA=11,aresample=48000[sound]")
        run(cmd+["-filter_complex",";".join(tracks),"-map","[sound]","mix.wav"],work,stop=stop)
        measured = run(["ffmpeg","-v","error","-i","mix.wav","-af",
                        "ebur128=metadata=1,ametadata=print:key=lavfi.r128.I:file=-","-f","null","-"],work,stop=stop)
        values = re.findall(rb"lavfi.r128.I=(-?[\d.]+)",measured)
        level = float(values[-1]) if values else -14
        gain = max(-5,min(5,-14-level)) if level>-60 else 0
        cmd += ["-i","mix.wav"]
    cmd += ["-filter_complex_threads","3","-filter_complex",";".join(fl),"-map","[video]"]
    if audio:
        cmd += ["-map","1:a","-af",f"volume={gain:.3f}dB,alimiter=limit=0.89:latency=true:level=false",
                "-c:a","aac","-b:a","192k"]
    out = ["-r","30","-pix_fmt","yuv420p","-movflags","+faststart",dst]
    try:
        run(cmd+["-c:v","h264_nvenc","-preset","p5","-cq","19","-b:v","0"]+out,work,stop=stop)
    except subprocess.CalledProcessError:
        run(cmd+["-c:v","libx264","-preset","veryfast","-crf","18","-threads","6"]+out,work,stop=stop)
    dur,ow,oh,sound = probe(dst)
    expected = sum(e-s for s,e in c["keep"])
    if (ow,oh)!=(1080,1920) or sound!=audio or abs(dur-expected)>.35:
        raise Problem("Output did not pass the duration or format check. Try another source.")
    if audio:
        tracks = json.loads(run(["ffprobe","-v","error","-show_entries","stream=duration","-of","json",dst]))["streams"]
        if abs(float(tracks[0]["duration"])-float(tracks[1]["duration"]))>.15:
            raise Problem("Audio sync check failed. Try converting the source to MP4.")
    return dur


def thumbnail(src,dst,at=2.8):
    run(["ffmpeg","-y","-v","error","-ss",at,"-i",src,"-vf","scale=450:-2",
         "-frames:v","1","-q:v","3",dst],timeout=60)
