import { useEffect, useState } from "react";
import { api } from "./api";
const sections = {
  notes: "Notes",
  diagram: "Diagram",
  terms: "Key terms",
  cards: "Flip cards",
  quiz: "Quiz",
  formulas: "Formulas",
};
type Job = {
  id: string;
  title: string;
  spec: { style: string };
  status: string;
  error: string | null;
};
export function DiagramAnswer({
  message,
  inspect,
}: {
  message: number;
  inspect: (id: string) => void;
}) {
  const [result, setResult] = useState<{
      svg: string;
      outline: string;
      edges: { chunk_id: string }[];
    }>(),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  return (
    <div>
      <button
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setError("");
          try {
            setResult(await api("/sites/answers/" + message + "/diagram", {}));
          } catch (e) {
            setError((e as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        {busy ? "Generating diagram…" : "Diagram this"}
      </button>
      {error && <p role="alert">{error}</p>}
      {result && (
        <figure>
          <img
            alt="Diagram of this answer"
            style={{ maxWidth: "100%", background: "white" }}
            src={"data:image/svg+xml;base64," + result.svg}
          />
          <figcaption style={{ whiteSpace: "pre-line" }}>
            {result.outline}
          </figcaption>
          {Array.from(new Set(result.edges.map((e) => e.chunk_id))).map(
            (id, i) => (
              <button key={id} onClick={() => inspect(id)}>
                Diagram source {i + 1}
              </button>
            ),
          )}
        </figure>
      )}
    </div>
  );
}
export default function Studio() {
  const [docs, setDocs] = useState<{ id: string; title: string }[]>([]),
    [doc, setDoc] = useState(""),
    [style, setStyle] = useState("glass"),
    [selected, setSelected] = useState<string[]>(Object.keys(sections)),
    [jobs, setJobs] = useState<Job[]>([]),
    [id, setId] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  async function refresh() {
    const j = await api<Job[]>("/sites");
    setJobs(j);
    return j;
  }
  useEffect(() => {
    Promise.all([api<typeof docs>("/documents?status=ready"), refresh()])
      .then(([d, j]) => {
        setDocs(d);
        setDoc(d[0]?.id ?? "");
        setId(j.find((x) => x.status === "ready")?.id ?? "");
      })
      .catch((e) => setError(e.message));
  }, []);
  const url = "/api/sites/" + id + "/html";
  return (
    <section>
      <h2>Build a study website</h2>
      <label>
        Source document
        <select
          aria-label="Source document"
          value={doc}
          onChange={(e) => setDoc(e.target.value)}
        >
          {docs.map((d) => (
            <option key={d.id} value={d.id}>
              {d.title}
            </option>
          ))}
        </select>
      </label>
      <label>
        Website style
        <select
          aria-label="Website style"
          value={style}
          onChange={(e) => setStyle(e.target.value)}
        >
          {["glass", "neo-brutal", "minimal", "neon", "notebook"].map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
      </label>
      <fieldset>
        <legend>Include sections</legend>
        {Object.entries(sections).map(([k, v]) => (
          <label key={k}>
            <input
              type="checkbox"
              checked={selected.includes(k)}
              onChange={(e) =>
                setSelected((prev) =>
                  e.target.checked ? [...prev, k] : prev.filter((x) => x !== k),
                )
              }
            />
            {v}
          </label>
        ))}
      </fieldset>
      <button
        disabled={!doc || !selected.length || busy}
        onClick={async () => {
          setBusy(true);
          setError("");
          try {
            const j = await api<{ id: string }>("/sites", {
              document_id: doc,
              style,
              sections: selected,
            });
            await refresh();
            setId(j.id);
          } catch (e) {
            setError((e as Error).message);
            await refresh().catch(() => {});
          } finally {
            setBusy(false);
          }
        }}
      >
        {busy ? "Building…" : "Build website"}
      </button>
      {error && <p role="alert">{error}</p>}
      {jobs.length > 0 && (
        <section>
          <h2>Saved builds</h2>
          {jobs.map((j) => (
            <div key={j.id}>
              <button
                disabled={j.status !== "ready"}
                onClick={() => setId(j.id)}
              >
                {j.title} · {j.spec.style}
              </button>{" "}
              {j.status} {j.error}
            </div>
          ))}
        </section>
      )}
      {id && (
        <section>
          <h2>Preview</h2>
          <a href={url + "?download=true"} download>
            Download study website
          </a>
          <iframe
            key={id}
            title="Study website"
            sandbox="allow-scripts"
            referrerPolicy="no-referrer"
            src={url}
            style={{ width: "100%", height: "65vh" }}
          />
        </section>
      )}
    </section>
  );
}
