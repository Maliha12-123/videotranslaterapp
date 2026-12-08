"""Transcribe, translate and dub a video using Groq and Edge TTS."""

import asyncio
import json
import subprocess
import wave

import edge_tts

STT_MODEL = "whisper-large-v3-turbo"
TEXT_MODEL = "openai/gpt-oss-120b"
MAX_SECONDS = 300
RATE = 48000          # sample rate of the dubbed audio
MAX_SPEEDUP = 1.5     # faster than this sounds unnatural

# name: (female voice, male voice)
LANGUAGES = {
    "English": ("en-US-AriaNeural", "en-US-GuyNeural"),
    "Urdu": ("ur-PK-UzmaNeural", "ur-PK-AsadNeural"),
    "Hindi": ("hi-IN-SwaraNeural", "hi-IN-MadhurNeural"),
    "Arabic": ("ar-SA-ZariyahNeural", "ar-SA-HamedNeural"),
    "Spanish": ("es-ES-ElviraNeural", "es-ES-AlvaroNeural"),
    "French": ("fr-FR-DeniseNeural", "fr-FR-HenriNeural"),
    "German": ("de-DE-KatjaNeural", "de-DE-ConradNeural"),
    "Turkish": ("tr-TR-EmelNeural", "tr-TR-AhmetNeural"),
    "Chinese": ("zh-CN-XiaoxiaoNeural", "zh-CN-YunxiNeural"),
    "Japanese": ("ja-JP-NanamiNeural", "ja-JP-KeitaNeural"),
    "Korean": ("ko-KR-SunHiNeural", "ko-KR-InJoonNeural"),
}


def run(*args):
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"{args[0]} failed:\n{result.stderr[-1500:]}")
    return result.stdout


def duration_of(path):
    return float(run("ffprobe", "-v", "error", "-show_entries", "format=duration",
                     "-of", "csv=p=0", str(path)).strip())


def ask(client, system, user, **options):
    reply = client.chat.completions.create(
        model=TEXT_MODEL,
        reasoning_effort="low",
        messages=[{"role": "system", "content": system},
                  {"role": "user", "content": user}],
        **options)
    return reply.choices[0].message.content


def transcribe(client, video, workdir):
    """Return (detected language, [(start, end, text), ...])."""
    audio = workdir / "speech.mp3"
    run("ffmpeg", "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000",
        "-b:a", "48k", str(audio))
    reply = client.audio.transcriptions.create(
        file=(audio.name, audio.read_bytes()),
        model=STT_MODEL,
        response_format="verbose_json").model_dump()
    lines = [(s["start"], s["end"], s["text"].strip())
             for s in reply.get("segments") or [] if s["text"].strip()]
    return reply.get("language") or "unknown", lines


def translate(client, lines, language, progress):
    """Translate in small batches to stay within the free plan limits."""
    system = (f"You translate video dialogue into natural spoken {language}, using its "
              "native script. Keep each line about as long as the original. Reply with "
              "a JSON object that has exactly the same keys as the input, with each "
              "value translated.")
    result = []
    for first in range(0, len(lines), 20):
        batch = lines[first:first + 20]
        source = {str(i): text for i, (_, _, text) in enumerate(batch)}
        for attempt in range(2):
            reply = json.loads(ask(client, system, json.dumps(source, ensure_ascii=False),
                                   response_format={"type": "json_object"}))
            if all(str(reply.get(key, "")).strip() for key in source):
                break
        else:
            raise RuntimeError("The translation came back incomplete. Please try again.")
        result += [(start, end, str(reply[str(i)]))
                   for i, (start, end, _) in enumerate(batch)]
        progress(f"Translated {len(result)}/{len(lines)} lines")
    return result


def generate_content(client, transcript, language, platform):
    return ask(client,
               f"You are a social media marketer. Write in {language}. Give 3 title "
               f"options, one caption and 10 hashtags for {platform}, based only on "
               "the transcript.",
               transcript[:8000])


def srt_time(seconds):
    ms = int(round(seconds * 1000))
    hours, ms = divmod(ms, 3_600_000)
    minutes, ms = divmod(ms, 60_000)
    secs, ms = divmod(ms, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02},{ms:03}"


def speak(text, voice, path):
    asyncio.run(edge_tts.Communicate(text, voice).save(str(path)))


def to_wav(source, target, speed=1.0):
    run("ffmpeg", "-y", "-i", str(source), "-filter:a", f"atempo={speed:.3f}",
        "-ar", str(RATE), "-ac", "1", "-c:a", "pcm_s16le", str(target))


def build_dub_track(lines, voice, total, workdir, progress):
    """Place each spoken line at its original time on a silent track."""
    track = bytearray(int(total * RATE) * 2)   # 16-bit mono silence
    cursor = 0.0

    for i, (start, end, text) in enumerate(lines):
        mp3, wav = workdir / f"{i}.mp3", workdir / f"{i}.wav"
        speak(text, voice, mp3)

        begin = max(start, cursor)             # never overlap the previous line
        next_start = lines[i + 1][0] if i + 1 < len(lines) else total
        room = max(next_start - begin, 0.3)
        speed = min(max(duration_of(mp3) / room, 1.0), MAX_SPEEDUP)
        to_wav(mp3, wav, speed)

        with wave.open(str(wav), "rb") as clip:
            data = clip.readframes(clip.getnframes())

        offset = int(begin * RATE) * 2
        fits = max(len(track) - offset, 0)
        if len(data) > fits:
            progress(f"Line {i + 1} runs past the end of the video and was cut.")
            data = data[:fits]
        track[offset:offset + len(data)] = data
        cursor = begin + len(data) / 2 / RATE
        progress(f"Voiced {i + 1}/{len(lines)}")

    output = workdir / "dub.wav"
    with wave.open(str(output), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(bytes(track))
    return output


def merge(video, dub, output, keep_background):
    command = ["ffmpeg", "-y", "-i", str(video), "-i", str(dub)]
    if keep_background:
        # Original audio stays quietly underneath, like a documentary voice-over.
        command += ["-filter_complex",
                    "[0:a]volume=0.12[bg];[bg][1:a]amix=inputs=2:duration=longest:normalize=0[a]",
                    "-map", "0:v:0", "-map", "[a]"]
    else:
        command += ["-map", "0:v:0", "-map", "1:a:0"]
    command += ["-c:v", "copy", "-c:a", "aac", str(output)]
    run(*command)


def translate_video(client, video, language, voice, keep_background, workdir,
                    progress=print):
    total = duration_of(video)
    if total > MAX_SECONDS:
        raise ValueError("Please use a video of 5 minutes or less.")

    progress("Listening to the video...")
    detected, lines = transcribe(client, video, workdir)
    if not lines:
        raise RuntimeError("No speech was found in this video.")
    progress(f"Detected language: {detected}")

    if detected.lower() != language.lower():
        lines = translate(client, lines, language, progress)

    srt = "\n".join(f"{i}\n{srt_time(s)} --> {srt_time(e)}\n{t}\n"
                    for i, (s, e, t) in enumerate(lines, 1))
    chosen = LANGUAGES[language][0 if voice == "Female" else 1]
    dub = build_dub_track(lines, chosen, total, workdir, progress)
    output = workdir / "translated.mp4"
    merge(video, dub, output, keep_background)

    return {"detected": detected, "language": language, "video": output.read_bytes(),
            "srt": srt, "text": " ".join(t for _, _, t in lines)}
