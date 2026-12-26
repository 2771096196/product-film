"""Synthesize one local batch inside MamboTTS's Python environment."""
from __future__ import annotations

import json
from pathlib import Path
import re
import socket
import sys
import wave


def run(home, out):
    sys.path.insert(0, str(home))
    import requests
    from mambo_video import PipelineWorker
    from project_paths import API_URL, REFERENCE_AUDIO, REFERENCE_TEXT

    if API_URL != "http://127.0.0.1:9880":
        raise ValueError("只支持本机曼波引擎。")
    lines = json.loads((out / "script.json").read_text("utf8"))
    raw = out / "raw"
    todo = [line for line in lines if not (raw / (line["id"] + ".wav")).exists()]
    if not todo:
        return
    with socket.socket() as sock:
        if sock.connect_ex(("127.0.0.1", 9880)) == 0:
            raise RuntimeError("本机 9880 正在使用，请等现有任务结束。")
    worker = PipelineWorker(out / "unused.mp4", out / "unused-output.mp4",
                            "small", "zh", False, 0.0, 1.0, True)
    worker.work_dir = out
    worker.log_message.connect(lambda msg: print(msg, flush=True))
    with requests.Session() as session:
        session.trust_env = False
        try:
            worker._start_tts_engine()
            if not worker.engine_owned:
                raise RuntimeError("已有引擎占用端口，本次未向它发送文案。")
            for i, line in enumerate(todo, 1):
                uid, text = line["id"], line["spoken"]
                if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,50}", uid):
                    raise ValueError("分句编号无效。")
                print(f"配音 {i}/{len(todo)}  {uid}", flush=True)
                chars = len(re.sub(r"[\W_]", "", text))
                pending = raw / (uid + ".part.wav")
                for attempt in range(2):
                    if worker.engine_process.poll() is not None:
                        raise RuntimeError("配音引擎提前退出，请查 tts_engine.log。")
                    response = session.post(API_URL + "/", json={
                        "text": text, "text_language": "zh",
                        "speed": line["speed"], "cut_punc": "，。？！；" if attempt else "。？！；",
                        "refer_wav_path": str(REFERENCE_AUDIO),
                        "prompt_text": REFERENCE_TEXT, "prompt_language": "zh",
                    }, timeout=180, allow_redirects=False)
                    if response.status_code != 200:
                        raise RuntimeError(f"{uid} 合成失败，HTTP {response.status_code}，请查 tts_engine.log。")
                    pending.write_bytes(response.content)
                    try:
                        with wave.open(str(pending), "rb") as wav:
                            duration = wav.getnframes() / wav.getframerate()
                    except (wave.Error, EOFError):
                        duration = 0
                    if duration >= max(0.25, chars / (9 * line["speed"])):
                        pending.rename(raw / (uid + ".wav"))
                        break
                else:
                    raise RuntimeError(f"{uid} 两次合成都过短，请调整发音稿。")
        finally:
            worker._stop_tts_engine()


if __name__ == "__main__":
    try:
        run(Path(sys.argv[1]), Path(sys.argv[2]))
    except Exception as error:
        print("曼波配音失败", str(error).split("\n")[0], file=sys.stderr)
        sys.exit(2)
