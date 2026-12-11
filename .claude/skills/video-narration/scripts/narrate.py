#!/usr/bin/env python3
"""시간이 적힌 대본을 남자 아나운서 목소리(Google Cloud TTS)로 읽어, 영상 시간에 맞춘 내레이션을 만든다.

사용법:
    python narrate.py <대본.txt> [--video <영상.mp4>] [--out <폴더>]
                      [--voice ko-KR-Chirp3-HD-Charon] [--rate 1.0]
                      [--max-speed 1.3] [--bgm-volume 0.25]

대본 형식(한 줄에 한 마디, 줄 앞에 시작 시각):
    00:00 안녕하십니까. 오늘의 소식을 전해 드립니다.
    0:07 첫 번째 소식입니다.
    [01:02.5] 소수점 초와 대괄호도 된다.
    1:15-1:22 끝 시각까지 적으면 그 안에 끝나도록 맞춘다.
    시각이 없는 줄은 바로 앞 줄에 이어 붙인다(긴 문장을 여러 줄로 쓸 때).
    # 로 시작하는 줄과 빈 줄은 건너뛴다.
    시각을 하나도 안 적으면 문장마다 0.5초씩 쉬며 차례로 읽는다.

시간 맞추기:
  - 각 마디는 적힌 시각에 정확히 시작한다.
  - 다음 마디 시각(또는 끝 시각, 영상 끝) 전에 다 못 읽으면 --max-speed까지 빠르게 읽는다.
    아나운서 말투가 어색해지지 않게 기본 상한은 1.3배다.
  - 그래도 넘치면 다음 마디를 뒤로 밀고 경고를 출력한다. 대본을 줄이거나 시각을 고치면 된다.

결과(--out 폴더, 기본은 대본과 같은 폴더):
  <대본이름>_narration.wav   내레이션만 담은 오디오(영상 길이에 맞춤)
  <대본이름>.srt             같은 시간표의 자막 파일
  <대본이름>_narrated.mp4    --video를 줬을 때: 영상 + 내레이션.
                             원래 소리는 내레이션이 나올 때만 --bgm-volume 정도로 줄어든다.

TTS: texttospeech.googleapis.com의 REST API를 쓴다. 인증은 환경의 프록시가 넣어 준다.
     로컬에서 돌릴 때는 GOOGLE_API_KEY 환경변수(API 키)나 gcloud 로그인 토큰을 쓴다.
목소리: 기본 ko-KR-Chirp3-HD-Charon(차분한 남자 목소리). 다른 남자 목소리는
     ko-KR-Chirp3-HD-Orus, ko-KR-Chirp3-HD-Fenrir, ko-KR-Neural2-C, ko-KR-Wavenet-D.
필요한 것: 파이썬 표준 라이브러리, ffmpeg와 ffprobe.
"""
import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import wave
from array import array

RATE = 24000  # 작업용 샘플레이트(모노 16bit)
TTS_URL = "https://texttospeech.googleapis.com/v1/text:synthesize"
TIME = r"\[?(\d+(?::\d+){0,2}(?:\.\d+)?)\]?"
LINE_RE = re.compile(rf"^\s*{TIME}(?:\s*[-~]\s*{TIME})?\s+(.+)$")


def parse_time(s):
    sec = 0.0
    for part in s.split(":"):
        sec = sec * 60 + float(part)
    return sec


def fmt_time(t):
    m, s = divmod(t, 60)
    return f"{int(m)}:{s:04.1f}"


def parse_script(path):
    """[(시작초 또는 None, 끝초 또는 None, 문장)] 목록."""
    segs = []
    with open(path, encoding="utf-8-sig") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            m = LINE_RE.match(line)
            # "3 마리"처럼 숫자로 시작하는 문장을 시각으로 오해하지 않게, 콜론이나 대괄호가 있을 때만 시각으로 본다.
            if m and (":" in m.group(1) or line.lstrip().startswith("[")):
                end = parse_time(m.group(2)) if m.group(2) else None
                segs.append([parse_time(m.group(1)), end, m.group(3).strip()])
            elif segs:
                segs[-1][2] += " " + line
            else:
                segs.append([None, None, line])
    if all(s[0] is None for s in segs):
        # 시각이 하나도 없으면 줄마다 따로 읽는다.
        with open(path, encoding="utf-8-sig") as f:
            segs = [[None, None, l.strip()] for l in f if l.strip() and not l.strip().startswith("#")]
    return segs


def auth_headers():
    h = {"Content-Type": "application/json; charset=utf-8"}
    key = os.environ.get("GOOGLE_API_KEY")
    if key:
        h["X-Goog-Api-Key"] = key
    elif shutil.which("gcloud") and os.environ.get("NARRATE_USE_GCLOUD"):
        tok = subprocess.run(["gcloud", "auth", "print-access-token"], capture_output=True, text=True).stdout.strip()
        if tok:
            h["Authorization"] = f"Bearer {tok}"
    project = os.environ.get("GOOGLE_CLOUD_PROJECT")
    if project:
        h["X-Goog-User-Project"] = project
    return h


def synthesize(text, voice, rate, out_path):
    lang = "-".join(voice.split("-")[:2])
    audio = {"audioEncoding": "LINEAR16", "sampleRateHertz": RATE}
    if rate != 1.0:
        audio["speakingRate"] = rate
    body = json.dumps({"input": {"text": text}, "voice": {"languageCode": lang, "name": voice},
                       "audioConfig": audio}).encode()
    req = urllib.request.Request(TTS_URL, data=body, headers=auth_headers(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        msg = e.read().decode(errors="replace")
        try:
            msg = json.loads(msg)["error"]["message"]
        except Exception:
            pass
        sys.exit(f"TTS 요청 실패({e.code}): {msg}\n"
                 "403 'Permission denied'이면 Google Cloud 프로젝트에서 Cloud Text-to-Speech API를 켜고, "
                 "키(또는 계정)에 이 API 권한이 있는지 확인하세요.")
    with open(out_path, "wb") as f:
        f.write(base64.b64decode(data["audioContent"]))


def load_pcm(path, tempo=1.0):
    """오디오를 24kHz 모노 16bit 샘플 배열로 읽는다. tempo>1이면 음높이는 두고 빠르게."""
    filters = []
    t = tempo
    while t > 2.0:  # atempo는 한 번에 2배까지
        filters.append("atempo=2.0")
        t /= 2.0
    if abs(t - 1.0) > 1e-3:
        filters.append(f"atempo={t:.4f}")
    cmd = ["ffmpeg", "-v", "error", "-i", path]
    if filters:
        cmd += ["-af", ",".join(filters)]
    cmd += ["-f", "s16le", "-ac", "1", "-ar", str(RATE), "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    a = array("h")
    a.frombytes(raw)
    if sys.byteorder == "big":
        a.byteswap()
    return trim_silence(a)


def trim_silence(a, thresh=300):
    """TTS 앞뒤의 무음을 잘라야 시작 시각이 정확해진다(앞 50ms, 뒤 150ms는 남긴다)."""
    i, j = 0, len(a)
    while i < j and abs(a[i]) < thresh:
        i += 1
    while j > i and abs(a[j - 1]) < thresh:
        j -= 1
    return a[max(0, i - RATE // 20):min(len(a), j + RATE * 3 // 20)]


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
                          "-of", "json", path], capture_output=True, text=True, check=True).stdout
    d = json.loads(out)
    has_audio = any(s.get("codec_type") == "audio" for s in d.get("streams", []))
    return float(d["format"]["duration"]), has_audio


def write_srt(path, timeline):
    def ts(t):
        ms = int(round(t * 1000))
        h, ms = divmod(ms, 3600000)
        m, ms = divmod(ms, 60000)
        s, ms = divmod(ms, 1000)
        return f"{h:02}:{m:02}:{s:02},{ms:03}"
    with open(path, "w", encoding="utf-8") as f:
        for i, (st, en, text) in enumerate(timeline, 1):
            f.write(f"{i}\n{ts(st)} --> {ts(en)}\n{text}\n\n")


def main():
    if len(sys.argv) == 1:
        print(__doc__)
        return
    ap = argparse.ArgumentParser(description="시간이 적힌 대본 → 영상에 맞춘 TTS 내레이션")
    ap.add_argument("script")
    ap.add_argument("--video")
    ap.add_argument("--out")
    ap.add_argument("--voice", default="ko-KR-Chirp3-HD-Charon")
    ap.add_argument("--rate", type=float, default=1.0, help="기본 말 빠르기(0.25~2.0)")
    ap.add_argument("--max-speed", type=float, default=1.3, help="자리가 모자랄 때 빠르게 읽는 상한")
    ap.add_argument("--gap", type=float, default=0.5, help="시각이 없을 때 문장 사이 쉬는 초")
    ap.add_argument("--bgm-volume", type=float, default=0.25, help="내레이션 중 원래 소리 크기(0~1)")
    ap.add_argument("--fake-tts", action="store_true", help=argparse.SUPPRESS)  # 시간 맞추기 확인용
    args = ap.parse_args()

    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            sys.exit(f"{tool}이 없습니다. ffmpeg를 설치하세요.")

    segs = parse_script(args.script)
    if not segs:
        sys.exit("대본에 읽을 문장이 없습니다.")
    video_len, video_has_audio = probe(args.video) if args.video else (None, False)

    out_dir = args.out or os.path.dirname(os.path.abspath(args.script))
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(args.script))[0]
    tmp = tempfile.mkdtemp(prefix="narrate_")

    # 1. 문장마다 TTS
    clips = []
    for i, (_, _, text) in enumerate(segs):
        p = os.path.join(tmp, f"{i:03}.wav")
        if args.fake_tts:
            n = max(1, len(text.replace(" ", "")))
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            f"sine=frequency=330:sample_rate={RATE}:duration={n * 0.16:.2f}", p], check=True)
        else:
            synthesize(text, args.voice, args.rate, p)
        clips.append(p)
        print(f"  TTS {i + 1}/{len(segs)}: {text[:30]}", file=sys.stderr)

    # 2. 시간표 짜기
    timeline, pcm_parts, warnings = [], [], []
    cursor = 0.0
    for i, ((start, end, text), clip) in enumerate(zip(segs, clips)):
        pcm = load_pcm(clip)
        dur = len(pcm) / RATE
        if start is None:
            start = cursor + (args.gap if i else 0.0)
        if start < cursor - 1e-3:
            warnings.append(f"{i + 1}번 줄({fmt_time(start)}): 앞 문장이 길어 {fmt_time(cursor)}로 밀림")
            start = cursor
        # 이 문장이 쓸 수 있는 자리: 끝 시각 > 다음 시작 시각 > 영상 끝
        limit = end
        if limit is None:
            nxt = next((s[0] for s in segs[i + 1:] if s[0] is not None), None)
            limit = nxt - 0.15 if nxt is not None else video_len
        if limit is not None and dur > limit - start > 0:
            tempo = min(args.max_speed, dur / (limit - start))
            pcm = load_pcm(clip, tempo)
            dur = len(pcm) / RATE
            if dur > limit - start + 0.05:
                warnings.append(f"{i + 1}번 줄({fmt_time(start)}): {fmt_time(limit)}까지 {dur - (limit - start):.1f}초 넘침 "
                                f"(×{tempo:.2f}로 읽어도 모자람)")
            else:
                print(f"  {i + 1}번 줄: 시간에 맞추려고 ×{tempo:.2f}로 읽음", file=sys.stderr)
        timeline.append((start, start + dur, text))
        pcm_parts.append(pcm)
        cursor = start + dur

    # 3. 한 트랙으로 합치기
    total = max(cursor, video_len or 0)
    track = array("h", bytes(2 * int(total * RATE + 1)))
    for (st, _, _), pcm in zip(timeline, pcm_parts):
        off = int(round(st * RATE))
        track[off:off + len(pcm)] = pcm
    wav_path = os.path.join(out_dir, f"{stem}_narration.wav")
    with wave.open(wav_path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        if sys.byteorder == "big":
            track.byteswap()
        w.writeframes(track.tobytes())
    srt_path = os.path.join(out_dir, f"{stem}.srt")
    write_srt(srt_path, timeline)

    # 4. 영상에 입히기
    mp4_path = None
    if args.video:
        mp4_path = os.path.join(out_dir, f"{stem}_narrated.mp4")
        if video_has_audio:
            # 내레이션이 나올 때만 원래 소리를 줄인다(사이드체인 덕킹).
            ratio = max(1.5, min(20.0, 2.5 / max(args.bgm_volume, 0.05)))
            fc = ("[1:a]aresample=48000,aformat=channel_layouts=stereo,asplit=2[sc][nar];"
                  "[0:a]aresample=48000,aformat=channel_layouts=stereo[bg];"
                  f"[bg][sc]sidechaincompress=threshold=0.02:ratio={ratio:.1f}:attack=20:release=500[duck];"
                  "[duck][nar]amix=inputs=2:duration=first:normalize=0[a]")
        else:
            fc = "[1:a]aresample=48000,aformat=channel_layouts=stereo[a]"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", args.video, "-i", wav_path,
                        "-filter_complex", fc, "-map", "0:v", "-map", "[a]",
                        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", mp4_path], check=True)

    shutil.rmtree(tmp, ignore_errors=True)
    print("\n시간표:")
    for i, (st, en, text) in enumerate(timeline, 1):
        print(f"  {i:>2}. {fmt_time(st)} ~ {fmt_time(en)}  {text}")
    if video_len and cursor > video_len:
        warnings.append(f"내레이션({fmt_time(cursor)})이 영상({fmt_time(video_len)})보다 길어 끝이 잘림")
    for w in warnings:
        print(f"경고: {w}")
    print(f"\n내레이션: {wav_path}\n자막: {srt_path}")
    if mp4_path:
        print(f"영상: {mp4_path}")


if __name__ == "__main__":
    main()
