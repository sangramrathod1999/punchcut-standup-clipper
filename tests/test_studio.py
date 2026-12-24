"""Run with python -m unittest discover -s tests."""
import io
import os
from pathlib import Path
import tempfile
import time
import unittest
import zipfile

TEMP = tempfile.TemporaryDirectory()
os.environ["PUNCHCUT_HOME"] = TEMP.name
import app
import engine


class Tests(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()
        self.local = {"base_url":f"http://127.0.0.1:{app.PORT}","headers":{"X-Punchcut":"1"}}

    def test_routes(self):
        self.assertEqual(self.client.get("/",**self.local).status_code,200)
        self.assertEqual(self.client.get("/api/library",base_url="http://untrusted.net").status_code,403)
        self.assertEqual(self.client.post("/api/job",base_url=self.local["base_url"]).status_code,403)
        self.assertEqual(self.client.post("/api/job",data={"count":"20"},**self.local).status_code,400)
        self.assertEqual(self.client.get("/clip/unknown",**self.local).status_code,404)

    def test_local_urls_blocked(self):
        for url in ["file:///a.mp4","https://localhost/test","http://127.0.0.1","http://[::1]"]:
            with self.assertRaises(engine.Problem):
                engine.check_url(url)

    def test_timed_text(self):
        for separator in [",","."]:
            words=engine.subtitles("1\n00:00:01,000 --> 00:00:03,000\n<i>Hello room</i> [applause]".replace(",",separator),5)
            self.assertEqual(words,[{"s":1.0,"e":2.0,"w":"Hello"},{"s":2.0,"e":3.0,"w":"room"}])

    def test_windows(self):
        levels=engine.np.zeros(12000)
        windows=sorted(engine.pick(levels,levels,600,6,"medium",[],[]))
        self.assertEqual(len(windows),6)
        self.assertTrue(all(25<=e-s<=60 for s,e in windows))
        self.assertTrue(all(a[1]<=b[0] for a,b in zip(windows,windows[1:])))

    def test_export(self):
        path=Path(TEMP.name)/"sample.mp4"
        engine.run(["ffmpeg","-v","error","-y","-f","lavfi","-i","testsrc2=duration=5:size=320x180:rate=25",
                    "-an","-c:v","libx264",path])
        data={"video":(io.BytesIO(path.read_bytes()),path.name)}
        response=self.client.post("/api/job",data=data,**self.local)
        self.assertEqual(response.status_code,202)
        end=time.monotonic()+90
        while app.job["state"]=="working" and time.monotonic()<end:
            time.sleep(.2)
        self.assertEqual(app.job["state"],"complete",app.job)
        batch=response.json["batch"]
        key=batch+"-01"
        self.assertEqual(engine.probe(app.catalog[key]["path"])[1:3],(1080,1920))
        post={"title":"New title","description":"New description"}
        self.assertEqual(self.client.post("/api/edit/"+key,data=post,**self.local).status_code,200)
        with self.client.get("/batch/"+batch,**self.local) as response:
            with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
                self.assertIsNone(archive.testzip())
                self.assertEqual(archive.read("01 - New title.txt"),b"New title\n\nNew description")
