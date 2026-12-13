import { useEffect, useRef, useState } from "react";
import { api } from "../api";

export function Recorder({
  onTranscript,
  disabled,
}: {
  onTranscript: (text: string) => void;
  disabled: boolean;
}) {
  const recorder = useRef<MediaRecorder | null>(null);
  const mounted = useRef(true);
  const timer = useRef<ReturnType<typeof setTimeout>>();
  const [state, setState] = useState("idle");
  const [notice, setNotice] = useState("");
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      clearTimeout(timer.current);
      if (recorder.current) {
        recorder.current.onstop = null;
        recorder.current.stream.getTracks().forEach((t) => t.stop());
      }
    };
  }, []);
  async function start() {
    setNotice("");
    setState("requesting");
    let stream: MediaStream | undefined;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!mounted.current) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      const rec = new MediaRecorder(stream);
      recorder.current = rec;
      const chunks: BlobPart[] = [];
      rec.ondataavailable = (e) => {
        if (e.data.size) chunks.push(e.data);
      };
      rec.onstop = async () => {
        clearTimeout(timer.current);
        rec.stream.getTracks().forEach((t) => t.stop());
        setState("transcribing");
        try {
          const form = new FormData();
          form.append(
            "audio",
            new Blob(chunks, { type: rec.mimeType }),
            "question",
          );
          const result = await api<{ transcript: string }>(
            "/voice/transcribe",
            form,
          );
          if (mounted.current) {
            onTranscript(result.transcript);
            setNotice("Review your transcript, then press Send.");
          }
        } catch (e) {
          if (mounted.current) setNotice((e as Error).message);
        } finally {
          if (mounted.current) setState("idle");
        }
      };
      rec.start();
      setState("recording");
      timer.current = setTimeout(() => {
        if (rec.state === "recording") rec.stop();
      }, 119000);
    } catch {
      stream?.getTracks().forEach((t) => t.stop());
      if (mounted.current) {
        setState("idle");
        setNotice("Microphone unavailable. You can still type your question.");
      }
    }
  }
  return (
    <div>
      <button
        type="button"
        disabled={state !== "recording" && (disabled || state !== "idle")}
        onClick={() =>
          state === "recording" ? recorder.current?.stop() : start()
        }
      >
        {state === "recording"
          ? "Stop recording"
          : state === "transcribing"
            ? "Transcribing…"
            : "Ask by voice"}
      </button>
      {notice && <p role="status">{notice}</p>}
    </div>
  );
}
