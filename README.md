# Punchcut

Punchcut turns a local stand-up video or a public video link into 1080 × 1920 MP4 clips on Windows. No AI, transcription service, account or API key is needed. Local files work offline.

## Use the studio

1. Open **Punchcut - Standup Clipper** on the desktop. Choose a clip count, target length and framing before importing a video.
2. Choose **Upload video**, drag in a file or use **Paste link**. Processing begins automatically after file selection or link submission.
3. Review each clip and edit the suggested title and description. Save changes before downloading a batch. The ZIP includes MP4s and text files.
4. Open **Library** to search saved clips and download previous batches.

The app listens only on 127.0.0.1. Closing the window leaves the local server running so a job can finish. New clips are in `%LOCALAPPDATA%\Punchcut\Exports`. Existing MP4s in the project's Clips folder are indexed in place. Their metadata changes are saved separately. A temporary copy of each imported video is removed at the end of the job. Allow extra disk space for uploads and ZIP files.

## How the cuts work

The app ranks sections by pauses, volume and sustained broadband sound. These are approximations of audience reactions, so review the setup and punchline before posting. Auto framing uses the area of greatest movement within the clip. Center uses a fixed crop and Fit preserves the full shot. Short sources can produce fewer clips than requested.

Embedded text subtitles, supported English subtitles from a link, or an SRT/VTT selected before uploading can supply titles and captions. Word timing is interpolated inside each cue. With no text available, the app uses the source name and time range. Burned-in text cannot be read or removed. Choose Off to avoid layering captions on already-captioned videos.

When timed text and audio are present, Punchcut runs the existing standup-clipper skill's laughs.py and plan.py if available under `~/.claude/skills/standup-clipper/scripts`. Set STANDUP_SKILL to a different trusted skill folder if needed. The app does not modify or distribute the skill. Without the skill the built-in clip selector still works. The renderer uses FFmpeg with NVIDIA encoding when available and a CPU fallback. It measures loudness and checks duration, dimensions and audio sync.

Use trusted recordings and downloadable URLs you have permission to clip. Website restrictions, login requirements or changes in yt-dlp support can prevent downloads. Try a file upload in those cases. The limit is 8 GB and six hours per source.

## Set up on another Windows PC

Install Python 3.12 and FFmpeg with ffprobe, libx264 and subtitles support on PATH. Run the following in PowerShell from this directory.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\Shortcut.ps1 -Python (Resolve-Path .\.venv\Scripts\python.exe).Path
```

Use the shortcut, or run `python app.py` with those dependencies installed and open http://127.0.0.1:8765/. The shortcut opens an Edge app window or falls back to the default browser. Rerun the shortcut script if the project folder moves.

## Tests

Run `python -m unittest discover -s tests -v` with the dependencies installed. The tests use an isolated temporary output directory and a short silent test pattern. No video files or third-party skill files are included in this repository.
