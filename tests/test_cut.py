"""基于合成时间戳、临时 PCM 和虚构素材名的回归测试。"""

import json
import os
import subprocess
import sys
import unittest
import wave
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from build_cuts import keeps_for  # noqa: E402
from common import files_in, new_workspace, rate_of, sources, timestamp  # noqa: E402
from pop_scan import scan  # noqa: E402
from speech import uncovered  # noqa: E402
from timeline import remap, snap_plan, split_src  # noqa: E402
from transcribe import recognize  # noqa: E402


def write_wav(path, data):
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, 16000, 0, "NONE", ""))
        file.writeframes(data.astype("<i2").tobytes())


def dump(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


class ScheduleTests(unittest.TestCase):
    def test_short_pause_retained_and_threshold_inclusive(self):
        self.assertEqual(
            keeps_for(10, [(1, 3.49), (5, 7.5)], 100, 2.5, 0.75, 0.75), [(0, 5.75), (6.75, 10)]
        )

    def test_head_tail_and_no_speech(self):
        self.assertEqual(keeps_for(12, [(0, 4), (9, 12)], 24, 2.5, 0.75, 0.75), [(3.25, 9.75)])
        self.assertEqual(keeps_for(12, [(0, 12)], 24, 2.5, 0.75, 0.75), [(0, 12)])

    def test_silence_and_file_boundary_are_both_respected(self):
        bounds = [
            {"name": "a", "timeline_start": 0, "timeline_end": 5, "keeps": [(0, 3), (6, 8)]},
            {"name": "b", "timeline_start": 5, "timeline_end": 7, "keeps": [(2, 4)]},
        ]
        self.assertEqual(split_src(bounds, 2, 6), [("a", 2, 3), ("a", 6, 8), ("b", 2, 3)])
        with self.assertRaises(SystemExit):
            remap([{"in": 0, "out": 7.5}], bounds, manual=True)

    def test_frame_rounding_does_not_drift(self):
        fps = 60000 / 1001
        segments = [{"src": [("a", i * 0.211, (i + 1) * 0.211)]} for i in range(120)]
        snap_plan(segments, fps)
        self.assertEqual(round(segments[-1]["v3_out"] * fps), round(120 * 0.211 * fps))
        self.assertTrue(all(a["v3_out"] == b["v3_in"] for a, b in zip(segments, segments[1:])))

    def test_cfr_is_read_from_input(self):
        for f in ["25/1", "30/1", "24000/1001", "60000/1001"]:
            self.assertEqual(rate_of({"r_frame_rate": f, "avg_frame_rate": f}), Fraction(f))
        with self.assertRaises(SystemExit):
            rate_of({"r_frame_rate": "30/1", "avg_frame_rate": "27/1"})

    def test_srt_rounds_across_minute(self):
        self.assertEqual(timestamp(59.9999), "00:01:00,000")
        self.assertEqual(timestamp(3600.201), "01:00:00,201")

    def test_word_spanning_a_pause_is_left_for_probe(self):
        self.assertEqual(
            uncovered([[0, 1], [2, 4.3], [5, 6]], [{"words": [{"s": 0, "e": 3}]}]), [(5, 6)]
        )

    def test_omitted_take_is_transcribed_at_original_offset(self):
        first = {"start": 0, "end": 1, "text": "这次重新录一遍", "words": [{"s": 0, "e": 1}]}
        duplicate = {"start": 0.1, "end": 1.1, "text": first["text"], "words": [{"s": 0.1, "e": 1.1}]}
        with (
            patch("transcribe.audio_samples", return_value=np.zeros(48000)),
            patch("transcribe.regions", return_value=[[0, 1], [1.5, 3]]),
            patch("transcribe.decode", side_effect=[[first], [duplicate]]),
        ):
            result = recognize(Path("sample.wav"), "提示词")
        self.assertEqual([s["text"] for s in result], [first["text"]] * 2)
        self.assertEqual(result[1]["words"][0], {"s": 1.6, "e": 2.6})
        self.assertTrue(result[1]["recovered"])


class FileTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="koubo sample's ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.src = self.root / "相机素材"
        self.src.mkdir()
        self.home = self.root / "home"
        self.home.mkdir()

    def cli(self, script, *args, success=True):
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / script), *map(str, args)],
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=30,
            env=dict(
                os.environ, HOME=str(self.home), RESOLVE_DEBUG_LOG=str(self.root / "ResolveDebug.txt")
            ),
        )
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result

    def test_filename_case_hidden_and_duplicate_stems(self):
        for name in ["02.MP4", "01's 片.mov", ".trash.mp4", "notes.md"]:
            (self.src / name).touch()
        self.assertEqual(list(files_in(self.src)), ["01's 片", "02"])
        (self.src / "02.mov").touch()
        with self.assertRaises(SystemExit):
            files_in(self.src)

    def test_output_cannot_overwrite_original_or_existing_work(self):
        original = self.src / "01.mp4"
        original.write_bytes(b"keep")
        for work, target in [
            (self.src / "out", self.root / "new.mp4"),
            (self.root / "new", original),
            (self.root, self.root / "other.mp4"),
        ]:
            with self.assertRaises(SystemExit):
                new_workspace(self.src, work, [target])
        self.assertEqual(original.read_bytes(), b"keep")

    def test_similar_durations_do_not_mask_offset_audio(self):
        (self.src / "offset.mp4").touch()
        data = {
            "video": {
                "r_frame_rate": "25/1",
                "avg_frame_rate": "25/1",
                "duration": "4.0",
                "start_time": "0",
                "width": 640,
                "height": 360,
                "nb_frames": "100",
            },
            "audio": {
                "duration": "4.021333",
                "start_time": "0.478667",
                "sample_rate": "48000",
                "channels": 1,
            },
        }
        with patch("common.probe", return_value=data):
            with self.assertRaisesRegex(SystemExit, "音画起点"):
                sources(self.src)
            data["audio"]["start_time"] = "0.0"
            self.assertEqual(sources(self.src).frames["offset"], 100)

    def test_pop_scan_excludes_continuous_source(self):
        wav = self.root / "sound.wav"
        write_wav(wav, np.repeat([500, 500, 4000], 16000))
        frames = [{"name": "a", "start": start, "count": 30, "fps": 30} for start in [0, 30, 85]]
        self.assertEqual(scan(frames, wav), [{"time": "00:00:02,000", "ratio": 8.0, "step": 0.10681}])

    def pick(self, texts, *options, success=True):
        items = []
        vad = []
        for i, text in enumerate(texts):
            start = 0.5 + 4 * i
            words = [
                {"s": start + j * 0.13, "e": start + (j + 1) * 0.13, "p": 0.98, "w": ch}
                for j, ch in enumerate(text)
            ]
            items.append({"text": text, "start": start, "end": words[-1]["e"], "words": words})
            vad.append([start - 0.15, words[-1]["e"] + 0.15])
        duration = 4 * len(items) + 1
        dump(self.root / "asr_words.json", items)
        dump(self.root / "vad_fine.json", {"fine": vad})
        dump(
            self.root / "bounds.json",
            [{"name": "原片", "timeline_start": 0, "timeline_end": duration, "keeps": [[0, duration]]}],
        )
        write_wav(self.root / "pcm.wav", np.zeros(16000 * duration))
        return self.cli(
            "pick_takes.py",
            "asr_words.json",
            "vad_fine.json",
            "pcm.wav",
            "bounds.json",
            ".",
            *options,
            success=success,
        )

    def test_full_repeat_prefers_later_take(self):
        text = "这是一句需要完整保留的长句子"
        self.pick([text, text])
        result = read(self.root / "segments.json")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["text"], text)
        self.assertGreater(result[0]["src"][0][1], 4)

    def test_repeated_tail_keeps_first_half(self):
        self.pick(["打开窗户以后可以看见远处那棵大树", "可以看见远处那棵小树"])
        result = read(self.root / "segments.json")
        self.assertEqual("".join(s["text"] for s in result), "打开窗户以后可以看见远处那棵小树")
        self.assertLess(result[0]["in"], 1)
        self.assertGreater(result[-1]["in"], 4)

    def test_titles_can_be_kept(self):
        (self.root / "script.md").write_text(
            "## 认识相机镜头\n这是今天要演示的拍摄方法。", encoding="utf-8"
        )
        texts = ["认识相机镜头", "这是今天要演示的拍摄方法"]
        self.pick(texts, "--script", "script.md")
        self.assertEqual([s["text"] for s in read(self.root / "segments.json")], texts[1:])
        self.pick(texts, "--script", "script.md", "--keep-titles")
        self.assertEqual([s["text"] for s in read(self.root / "segments.json")], texts)

    def test_empty_transcript_stops_without_export(self):
        outcome = self.pick([], success=False)
        self.assertIn("未识别", outcome.stderr)
        self.assertFalse((self.root / "segments.json").exists())

    def test_edits_are_idempotent_and_reject_bad_ranges(self):
        self.pick(["先把窗户打开看看外面的风景", "最后调一下相机的曝光参数"])
        original = read(self.root / "segments.json")
        good = {
            "ops": [
                {"op": "set", "at": "00:01.00", "out": 2, "why": "缩短"},
                {"op": "drop", "at": 5, "why": "换一遍"},
                {"op": "add", "in": 6, "out": 7.9, "why": "补录", "text": "另一遍"},
            ]
        }
        dump(self.root / "edits.json", good)
        for _ in range(2):
            self.cli("apply_edits.py", "segments.json", "bounds.json", "edits.json")
            edited = read(self.root / "segments.json")
            self.assertEqual(edited[0]["out"], 2)
            self.assertEqual(edited[1]["src"], [["原片", 6, 7.9]])
            self.assertEqual(read(self.root / "segments.machine.json"), original)
        for op in [{"op": "add", "in": 1, "out": 3}, {"op": "set", "at": 5, "out": 100}]:
            dump(self.root / "edits.json", {"ops": [op]})
            self.cli("apply_edits.py", "segments.json", "bounds.json", "edits.json", success=False)
            self.assertEqual(read(self.root / "segments.json"), edited)

    def test_resolve_and_video_agree_at_half_frame_after_file_boundary(self):
        for name in ("first", "second"):
            (self.src / f"{name}.MOV").touch()
        bounds = [
            {"name": "first", "timeline_start": 0, "timeline_end": 9, "keeps": [[0, 9]]},
            {"name": "second", "timeline_start": 9, "timeline_end": 18, "keeps": [[0, 9]]},
        ]
        segments = [{"in": 9.45, "out": 10.15, "text": "后半句"}]
        remap(segments, bounds)
        snap_plan(segments, 30)
        dump(self.root / "bounds.json", bounds)
        dump(self.root / "segments.json", segments)
        self.cli(
            "resolve_review.py",
            "build",
            "--work",
            ".",
            "--bounds",
            "bounds.json",
            "--src",
            self.src,
            "--name",
            "半帧",
            "--fps",
            "30",
        )
        plan = read(self.root / "达芬奇审阅" / "review_plan.json")
        kept = [e for e in plan["entries"] if e["color"] not in {"Pink", "Tan"}]
        clip, start, end = segments[0]["src"][0]
        self.assertEqual([e["s"] for e in kept], [14])
        self.assertEqual(
            [(e["clip"], e["s"], e["e"]) for e in kept], [(clip, round(start * 30), round(end * 30))]
        )

    def test_partial_or_failed_log_never_reuses_an_older_completed_readback(self):
        source = self.src / "original.MOV"
        source.touch()
        review = self.root / "达芬奇审阅"
        review.mkdir()
        dump(
            review / "review_plan.json",
            {"name": "试剪", "paths": {"original": str(source)}, "fps": 30, "entries": []},
        )
        header = "idx\tcolor\tpath\tleft_offset\tsrc_start\tduration\tstart\tend"
        row = f"1\t\t{source}\t4\t0\t15\t0\t15"
        prefix = "〔精剪审阅〕"
        a = f"{prefix}RB\t试剪\tA\t{header}\n{prefix}RB\t试剪\tA\t{row}\n{prefix}RBEND\t试剪\tA\t1\n"
        log = self.root / "ResolveDebug.txt"
        for b in (
            f"{prefix}RB\t试剪\tB\t{header}\n{prefix}RB\t试剪\tB\t{row}\n",
            f"{prefix}RBLOG\t试剪\tB\t选错时间线\n",
        ):
            log.write_text(a + b, encoding="utf-8")
            r = self.cli("resolve_review.py", "readback", "--work", ".", success=False)
            self.assertIn("不完整", r.stderr)
            self.assertFalse((self.root / "segments.reviewed.json").exists())
        log.write_text(a, encoding="utf-8")
        self.cli("resolve_review.py", "readback", "--work", ".")
        self.assertEqual(read(self.root / "segments.reviewed.json")[0]["v3_out"], 0.5)

    def test_direct_render_does_not_reuse_work_or_write_in_source_folder(self):
        folder = self.root / "parts"
        folder.mkdir()
        existing = folder / "frames.json"
        existing.write_text("keep")
        for name in ("render_segments.py", "render_cut.py"):
            run = self.cli(name, "samples.json", self.src, folder, "out.mp4", success=False)
            self.assertIn("非空", run.stderr)
            run = self.cli(
                name,
                "samples.json",
                self.src,
                self.root / "empty",
                self.src / "export.mp4",
                success=False,
            )
            self.assertIn("拒绝覆盖", run.stderr)
        self.assertEqual(existing.read_text(), "keep")

    def test_readback_refuses_existing_outputs_and_media(self):
        original = self.src / "original.MOV"
        original.write_bytes(b"test video")
        occupied = self.root / "previous.json"
        occupied.write_bytes(b"saved work")
        for name in [original, occupied, self.root / "not-json.mp4"]:
            failed = self.cli(
                "resolve_review.py", "readback", "--work", ".", "--out", name, success=False
            )
            self.assertIn("新", failed.stderr)
            self.assertNotIn("Traceback", failed.stderr)
        self.assertEqual(original.read_bytes(), b"test video")
        self.assertEqual(occupied.read_bytes(), b"saved work")

    def test_resolve_review_roundtrip_without_installing(self):
        source = self.src / "原片.MOV"
        source.touch()
        self.pick(["请保留最后这次重新录制的内容"] * 2)
        self.cli(
            "resolve_review.py",
            "build",
            "--work",
            ".",
            "--bounds",
            "bounds.json",
            "--src",
            self.src,
            "--name",
            "审阅样本",
            "--fps",
            "30",
        )
        review = self.root / "达芬奇审阅"
        plan = read(review / "review_plan.json")
        self.assertEqual(len(list(review.glob("*.lua"))), 2)
        self.assertFalse(list(self.home.rglob("*.lua")))
        rows = ["idx\tcolor\tpath\tleft_offset\tsrc_start\tduration\tstart\tend"]
        at = 0
        for i, e in enumerate(plan["entries"]):
            size = e["e"] - e["s"]
            rows.append(f"{i}\t{e['color']}\t{source}\t{e['s']}\t0\t{size}\t{at}\t{at + size}")
            at += size
        self.assertIn("Pink", [e["color"] for e in plan["entries"]])
        (review / "readback.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")
        self.cli("resolve_review.py", "readback", "--work", ".")
        result = read(self.root / "segments.reviewed.json")
        self.assertEqual(len(result), 1)
        self.assertGreater(result[0]["src"][0][1], 4)
        self.assertLess(result[0]["v3_out"], 4)
        self.cli("resolve_review.py", "readback", "--work", ".", success=False)
        self.assertEqual(read(self.root / "segments.reviewed.json"), result)


if __name__ == "__main__":
    unittest.main()
