import { useState, useEffect } from "react";
import { api } from "./api";

type Item = { id: string; title: string; status: string; kind: string };
type Job = Item & {
  segments_done: number;
  segments_total: number;
  ends: number[];
  error: string | null;
  script: { speaker: string; text: string; chunk_ids: string[] }[];
};

function Playback({
  id,
  autoPlay = false,
}: {
  id: string;
  autoPlay?: boolean;
}) {
  const [job, setJob] = useState<Job>();
  const [time, setTime] = useState(0);
  const [source, setSource] = useState<{ title: string; text: string } | null>(
    null,
  );
  const [error, setError] = useState("");
  const [epoch, refresh] = useState(0);
  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const j = await api<Job>("/voice/jobs/" + id);
        if (!live) return;
        setJob(j);
        setError("");
        if (["queued", "running"].includes(j.status))
          timer = setTimeout(poll, 800);
      } catch (e) {
        if (live) {
          setError((e as Error).message);
          timer = setTimeout(poll, 3000);
        }
      }
    }
    poll();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [id, epoch]);
  async function control(action: string) {
    try {
      setJob(await api<Job>("/voice/jobs/" + id + "/" + action, {}));
      refresh((v) => v + 1);
    } catch (e) {
      setError((e as Error).message);
      refresh((v) => v + 1);
    }
  }
  const url = "/api/voice/jobs/" + id + "/audio.wav";
  const active = job?.ends.findIndex((end) => time < end);
  return (
    <section aria-label="Audio playback">
      {error && <p role="alert">{error}</p>}
      {job && (
        <>
          <p role="status">
            {job.status} · {job.segments_done} of {job.segments_total} segments
          </p>
          {job.error && <p role="alert">{job.error}</p>}
          {["queued", "running"].includes(job.status) && (
            <button onClick={() => control("cancel")}>Cancel audio</button>
          )}
          {["cancelled", "failed"].includes(job.status) && (
            <button onClick={() => control("retry")}>Retry audio</button>
          )}
          {job.status === "ready" && (
            <>
              <audio
                aria-label={job.title}
                controls
                autoPlay={autoPlay}
                src={url}
                onTimeUpdate={(e) => setTime(e.currentTarget.currentTime)}
              />
              <a href={url + "?download=true"} download>
                Download WAV
              </a>
            </>
          )}
          {job.kind !== "answer" && (
            <>
              <h3>Transcript</h3>
              <ol className="audio-lines">
                {job.script.map((line, i) => (
                  <li key={i} aria-current={i === active ? "true" : undefined}>
                    <strong>{line.speaker}</strong> {line.text}{" "}
                    {line.chunk_ids.map((chunk, j) => (
                      <button
                        key={chunk}
                        onClick={async () => {
                          try {
                            setSource(await api("/chunks/" + chunk));
                          } catch (e) {
                            setSource(null);
                            setError((e as Error).message);
                          }
                        }}
                      >
                        Source {j + 1}
                      </button>
                    ))}
                  </li>
                ))}
              </ol>
              {source && (
                <aside>
                  <h3>{source.title}</h3>
                  <blockquote>{source.text}</blockquote>
                </aside>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}

export function ReadAloud({ message }: { message: number }) {
  const [id, setId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return id ? (
    <Playback key={id} id={id} autoPlay />
  ) : (
    <>
      <button
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setError("");
          try {
            setId((await api<Job>("/voice/answers/" + message, {})).id);
          } catch (e) {
            setError((e as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        Read aloud
      </button>
      {error && <p role="alert">{error}</p>}
    </>
  );
}

export default function Audio() {
  const [docs, setDocs] = useState<Item[]>([]),
    [packs, setPacks] = useState<Item[]>([]),
    [jobs, setJobs] = useState<Item[]>([]);
  const [kind, setKind] = useState("podcast"),
    [source, setSource] = useState(""),
    [id, setId] = useState("");
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    Promise.all([
      api<Item[]>("/documents?status=ready"),
      api<Item[]>("/packs"),
      api<Item[]>("/voice/jobs"),
    ])
      .then(([d, p, j]) => {
        setDocs(d);
        setPacks(p.filter((x) => x.status === "ready"));
        setJobs(j);
        setId(j[0]?.id ?? "");
      })
      .catch((e) => setError(e.message));
  }, []);
  return (
    <section>
      <label>
        Audio format
        <select
          value={kind}
          onChange={(e) => {
            setKind(e.target.value);
            setSource("");
          }}
        >
          <option value="podcast">Two-speaker podcast</option>
          <option value="summary">Chapter summary</option>
        </select>
      </label>
      <label>
        {kind === "podcast" ? "Paper" : "Revision pack"}
        <select
          aria-label={kind === "podcast" ? "Paper" : "Revision pack"}
          value={source}
          onChange={(e) => setSource(e.target.value)}
        >
          <option value="">Choose a source</option>
          {(kind === "podcast" ? docs : packs).map((x) => (
            <option key={x.id} value={x.id}>
              {x.title}
            </option>
          ))}
        </select>
      </label>
      <button
        disabled={!source || busy}
        onClick={async () => {
          setBusy(true);
          setError("");
          try {
            const j = await api<Job>("/voice/jobs", {
              kind,
              source_id: source,
            });
            setJobs((v) => [j, ...v]);
            setId(j.id);
          } catch (e) {
            setError((e as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        Generate audio
      </button>
      {error && <p role="alert">{error}</p>}
      {jobs.length > 0 && (
        <label>
          Saved recordings
          <select value={id} onChange={(e) => setId(e.target.value)}>
            {jobs.map((j) => (
              <option key={j.id} value={j.id}>
                {j.title} · {j.kind}
              </option>
            ))}
          </select>
        </label>
      )}
      {id && <Playback key={id} id={id} />}
    </section>
  );
}
