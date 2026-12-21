"""Run only inside the pinned local Faster Whisper image."""
import json
import sys

import av
from faster_whisper import WhisperModel

audio = sys.argv[1]
with av.open(audio) as media:
    duration = media.duration / 1_000_000
model = WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=2, local_files_only=True)
segments, _ = model.transcribe(audio, language="en", word_timestamps=True, vad_filter=True)
words = [[word.word, word.start, word.end] for segment in segments for word in (segment.words or [])]
print(json.dumps({"duration": duration, "words": words}))
