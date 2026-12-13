import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "./api";
import Visual from "./Visual";

type Doc = { id: string; title: string };
type Group = { id: string; name: string };
type Ref = {
  chunk_id: string;
  title: string;
  excerpt: string;
  locator: { page?: number; lines?: number[] };
  score: number;
};
type Row = {
  dimension: string;
  relation: string;
  explanation: string;
  cells: { document_id: string; finding: string; chunk_ids: string[] }[];
};
type Topic = { id: string; name: string };
type Paper = { id: string; year: number; title: string };
type PaperQuestion = {
  id: string;
  text: string;
  marks: number | null;
  topic: string;
  quote: string;
  chunk_id: string;
};
type ActionItem = {
  id: string;
  text: string;
  date_text: string | null;
  due_date: string | null;
  needs_review: boolean;
  quote: string;
  chunk_id: string;
};
type Frequency = {
  id: string;
  name: string;
  papers: number;
  questions: number;
  total_papers: number;
};
type Syllabus = {
  id: string;
  topic: string;
  status: string;
  effective_status: string;
  user_override: string | null;
  evidence: Ref[];
};
type Version = { id: string; version_no: number; status: string };
type Chunk = { id: string; text: string; locator: { page?: number } };
type Source = Chunk & {
  title: string;
  mime: string;
  section: string | null;
  locator: { page?: number; lines?: number[] };
};
type Saved = {
  id: string;
  target_type: string;
  target_id: string;
  body?: string;
};
type Meta = {
  title: string | null;
  authors: { family: string; given: string }[];
  year: number | null;
  venue: string | null;
  doi: string | null;
};
type Refs = {
  apa: string;
  ieee: string;
  needs_review: boolean;
  missing: string[];
};
async function write<T>(
  path: string,
  method: string,
  body?: object,
): Promise<T> {
  const csrf =
    document.cookie
      .split("; ")
      .find((c) => c.startsWith("csrf="))
      ?.slice(5) || "";
  const res = await fetch("/api" + path, {
    method,
    headers:
      body instanceof FormData
        ? { "X-CSRF-Token": csrf }
        : { "X-CSRF-Token": csrf, "Content-Type": "application/json" },
    body: body instanceof FormData ? body : JSON.stringify(body),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw Error(
      typeof data.detail === "string" ? data.detail : "Request failed",
    );
  }
  return res.status === 204 ? (undefined as T) : res.json();
}
export default function Research() {
  const [docs, setDocs] = useState<Doc[]>([]),
    [collections, setCollections] = useState<Group[]>([]),
    [selected, setSelected] = useState<string[]>([]),
    [rows, setRows] = useState<Row[]>([]),
    [collection, setCollection] = useState(""),
    [topic, setTopic] = useState(""),
    [topics, setTopics] = useState<Topic[]>([]),
    [frequency, setFrequency] = useState<Frequency[]>([]),
    [papers, setPapers] = useState<Paper[]>([]),
    [syllabus, setSyllabus] = useState<Syllabus[]>([]),
    [syllabusText, setSyllabusText] = useState("");
  const [comparison, setComparison] = useState("");
  const [history, setHistory] = useState<
    { id: string; rows: Row[]; out_of_date: boolean; created_at: string }[]
  >([]);
  useEffect(() => {
    let active = true;
    async function refresh() {
      try {
        const list = await api<typeof history>("/research/comparisons");
        if (active) setHistory(list);
      } catch {}
    }
    refresh();
    const timer = setInterval(refresh, 5000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [comparison]);
  const [document, setDocument] = useState(""),
    [year, setYear] = useState(new Date().getFullYear()),
    [metadata, setMetadata] = useState<Meta>(),
    [refs, setRefs] = useState<Refs>(),
    [authors, setAuthors] = useState(""),
    [versions, setVersions] = useState<Version[]>([]),
    [oldVersion, setOld] = useState(""),
    [newVersion, setNew] = useState(""),
    [diff, setDiff] = useState<{
      added: Chunk[];
      removed: Chunk[];
      changed: { old: Chunk; new: Chunk; diff: string[] }[];
    }>();
  const [notes, setNotes] = useState<Saved[]>([]),
    [bookmarks, setBookmarks] = useState<Saved[]>([]),
    [actions, setActions] = useState<ActionItem[]>([]),
    [questions, setQuestions] = useState<Record<string, PaperQuestion[]>>({}),
    [topicMatches, setTopicMatches] = useState<Record<string, Source[]>>({}),
    [note, setNote] = useState(""),
    [error, setError] = useState(""),
    [status, setStatus] = useState(""),
    [busy, setBusy] = useState(false);
  const [source, setSource] = useState<Source>();
  async function openSource(id: string) {
    try {
      setSource(await api<Source>("/research/chunks/" + id));
    } catch (e) {
      setError((e as Error).message);
    }
  }
  async function load() {
    try {
      const [d, c, n, b, a] = await Promise.all([
        api<Doc[]>("/documents"),
        api<Group[]>("/collections"),
        api<Saved[]>("/research/notes"),
        api<Saved[]>("/research/bookmarks"),
        api<ActionItem[]>("/research/actions"),
      ]);
      setDocs(d);
      setCollections(c);
      setNotes(n);
      setBookmarks(b);
      setActions(a);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  async function loadCollection(id: string) {
    if (!id) return;
    try {
      const [t, f, p, s] = await Promise.all([
        api<Topic[]>("/research/collections/" + id + "/topics"),
        api<Frequency[]>("/research/collections/" + id + "/frequency"),
        api<Paper[]>("/research/collections/" + id + "/papers"),
        api<Syllabus[]>("/research/collections/" + id + "/syllabus"),
      ]);
      setTopics(t);
      setFrequency(f);
      setPapers(p);
      setSyllabus(s);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  async function loadDocument(id: string) {
    if (!id) return;
    try {
      const [m, v] = await Promise.all([
        api<{ metadata: Meta; references: Refs }>(
          "/research/documents/" + id + "/metadata",
        ),
        api<Version[]>("/research/documents/" + id + "/versions"),
      ]);
      setMetadata(m.metadata);
      setRefs(m.references);
      setAuthors(
        m.metadata.authors.map((a) => a.family + ", " + a.given).join("\n"),
      );
      setVersions(v);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    load();
  }, []);
  useEffect(() => {
    loadCollection(collection);
  }, [collection]);
  useEffect(() => {
    loadDocument(document);
  }, [document]);
  useEffect(() => {
    if (
      !document ||
      !versions.some((v) => v.status === "queued" || v.status === "processing")
    )
      return;
    const timer = setInterval(() => {
      api<Version[]>("/research/documents/" + document + "/versions")
        .then(setVersions)
        .catch((e) => setError(e.message));
    }, 4000);
    return () => clearInterval(timer);
  }, [document, versions]);
  async function action(fn: () => Promise<unknown>, message: string) {
    setBusy(true);
    setError("");
    setStatus("");
    try {
      await fn();
      if (message) setStatus(message);
      await Promise.all([
        load(),
        loadCollection(collection),
        loadDocument(document),
      ]);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="research">
      {error && <p role="alert">{error}</p>}
      {status && <p role="status">{status}</p>}
      <h2>Compare documents</h2>
      <fieldset>
        <legend>Select at least two papers</legend>
        {docs.map((d) => (
          <label key={d.id}>
            <input
              type="checkbox"
              checked={selected.includes(d.id)}
              onChange={(e) =>
                setSelected((v) =>
                  e.target.checked ? [...v, d.id] : v.filter((i) => i !== d.id),
                )
              }
            />
            {d.title}
          </label>
        ))}
      </fieldset>
      <button
        disabled={selected.length < 2 || busy}
        onClick={() =>
          action(async () => {
            const r = await api<{ id: string; rows: Row[] }>(
              "/research/compare",
              {
                document_ids: selected,
              },
            );
            setComparison(r.id);
            setRows(r.rows);
          }, "Comparison ready")
        }
      >
        Compare
      </button>
      {history.length > 0 && (
        <label>
          Saved comparison
          <select
            value={comparison}
            onChange={(e) => {
              setComparison(e.target.value);
              setRows(history.find((h) => h.id === e.target.value)?.rows ?? []);
            }}
          >
            <option value="">Select comparison</option>
            {history.map((h) => (
              <option key={h.id} value={h.id}>
                {new Date(h.created_at).toLocaleString()}
                {h.out_of_date ? " · Out of date" : ""}
              </option>
            ))}
          </select>
        </label>
      )}
      {history.find((h) => h.id === comparison)?.out_of_date && (
        <p>
          Out of date. A source version has changed. Run Compare again to
          refresh the findings.
        </p>
      )}
      {rows.map((row) => (
        <article key={row.dimension}>
          <h3>
            {row.dimension} · {row.relation.replace("_", " ")}
          </h3>
          <p>{row.explanation}</p>
          {row.cells.map((cell) => (
            <section key={cell.document_id}>
              <strong>
                {docs.find((d) => d.id === cell.document_id)?.title}
              </strong>
              <p>{cell.finding}</p>
              {cell.chunk_ids.map((id) => (
                <button key={id} onClick={() => openSource(id)}>
                  Open cited passage{" "}
                </button>
              ))}
            </section>
          ))}
        </article>
      ))}
      <h2>Document references and versions</h2>
      <label>
        Document
        <select
          aria-label="Document"
          value={document}
          onChange={(e) => setDocument(e.target.value)}
        >
          <option value="">Select a document</option>
          {docs.map((d) => (
            <option key={d.id} value={d.id}>
              {d.title}
            </option>
          ))}
        </select>
      </label>
      {metadata && (
        <article>
          {versions.some(
            (v) =>
              v.status === "queued" ||
              v.status === "processing" ||
              v.status === "failed",
          ) && (
            <p>
              Version status:{" "}
              {versions.map((v) => `v${v.version_no} ${v.status}`).join(" · ")}
            </p>
          )}
          {versions.some((v) => v.status === "failed") && (
            <button
              onClick={() =>
                action(
                  () => api("/documents/" + document + "/retry", {}),
                  "Version requeued",
                )
              }
            >
              Retry failed version
            </button>
          )}
          <label>
            Title
            <input
              value={metadata.title || ""}
              onChange={(e) =>
                setMetadata({ ...metadata, title: e.target.value })
              }
            />
          </label>
          <label>
            Authors, one per line as family, given
            <textarea
              value={authors}
              onChange={(e) => setAuthors(e.target.value)}
            />
          </label>
          <label>
            Year
            <input
              type="number"
              value={metadata.year || ""}
              onChange={(e) =>
                setMetadata({
                  ...metadata,
                  year: e.target.value ? Number(e.target.value) : null,
                })
              }
            />
          </label>
          <label>
            Venue
            <input
              value={metadata.venue || ""}
              onChange={(e) =>
                setMetadata({ ...metadata, venue: e.target.value })
              }
            />
          </label>
          <label>
            DOI
            <input
              value={metadata.doi || ""}
              onChange={(e) =>
                setMetadata({ ...metadata, doi: e.target.value })
              }
            />
          </label>
          <button
            disabled={busy}
            onClick={() =>
              action(async () => {
                const a = authors
                  .split("\n")
                  .filter(Boolean)
                  .map((line) => {
                    const [family, ...given] = line.split(",");
                    return {
                      family: family.trim(),
                      given: given.join(",").trim(),
                    };
                  });
                const r = await write<{ references: Refs }>(
                  "/research/documents/" + document + "/metadata",
                  "PUT",
                  { ...metadata, authors: a },
                );
                setRefs(r.references);
              }, "Metadata saved")
            }
          >
            Save metadata
          </button>
          {refs && (
            <div>
              <p>APA: {refs.apa}</p>
              <p>IEEE: {refs.ieee}</p>
              {refs.needs_review && (
                <p>Needs review: {refs.missing.join(", ")}</p>
              )}
            </div>
          )}
        </article>
      )}
      {document && (
        <article>
          <label>
            Upload a new version
            <input
              type="file"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) {
                  const form = new FormData();
                  form.append("file", file);
                  action(
                    () =>
                      write(
                        "/research/documents/" + document + "/versions",
                        "POST",
                        form,
                      ),
                    "Version queued for indexing",
                  );
                }
                e.target.value = "";
              }}
            />
          </label>
          <label>
            Old version
            <select value={oldVersion} onChange={(e) => setOld(e.target.value)}>
              <option value="">Select</option>
              {versions
                .filter((v) => v.status === "ready")
                .map((v) => (
                  <option key={v.id} value={v.id}>
                    Version {v.version_no}
                  </option>
                ))}
            </select>
          </label>
          <label>
            New version
            <select value={newVersion} onChange={(e) => setNew(e.target.value)}>
              <option value="">Select</option>
              {versions
                .filter((v) => v.status === "ready")
                .map((v) => (
                  <option key={v.id} value={v.id}>
                    Version {v.version_no}
                  </option>
                ))}
            </select>
          </label>
          <button
            disabled={!oldVersion || !newVersion || busy}
            onClick={() =>
              action(
                async () =>
                  setDiff(
                    await api("/research/documents/" + document + "/diff", {
                      old: oldVersion,
                      new: newVersion,
                    }),
                  ),
                "Diff ready",
              )
            }
          >
            Compare versions
          </button>
          {diff && (
            <div>
              <h3>Added</h3>
              {diff.added.map((c) => (
                <p key={c.id}>
                  {c.text}{" "}
                  <a
                    href={
                      "/api/research/documents/" +
                      document +
                      "/versions/" +
                      newVersion +
                      "/file" +
                      (c.locator.page ? "#page=" + c.locator.page : "")
                    }
                    target="_blank"
                    rel="noreferrer"
                  >
                    Open new source
                  </a>
                </p>
              ))}
              <h3>Removed</h3>
              {diff.removed.map((c) => (
                <p key={c.id}>
                  {c.text}{" "}
                  <a
                    href={
                      "/api/research/documents/" +
                      document +
                      "/versions/" +
                      oldVersion +
                      "/file" +
                      (c.locator.page ? "#page=" + c.locator.page : "")
                    }
                    target="_blank"
                    rel="noreferrer"
                  >
                    Open old source
                  </a>
                </p>
              ))}
              <h3>Changed</h3>
              {diff.changed.map((c) => (
                <div key={c.old.id}>
                  <div className="version-comparison">
                    <section>
                      <h4>Old passage</h4>
                      <p>{c.old.text}</p>
                      <a
                        href={
                          "/api/research/documents/" +
                          document +
                          "/versions/" +
                          oldVersion +
                          "/file" +
                          (c.old.locator.page
                            ? "#page=" + c.old.locator.page
                            : "")
                        }
                        target="_blank"
                        rel="noreferrer"
                      >
                        Open old source
                      </a>
                    </section>
                    <section>
                      <h4>New passage</h4>
                      <p>{c.new.text}</p>
                      <a
                        href={
                          "/api/research/documents/" +
                          document +
                          "/versions/" +
                          newVersion +
                          "/file" +
                          (c.new.locator.page
                            ? "#page=" + c.new.locator.page
                            : "")
                        }
                        target="_blank"
                        rel="noreferrer"
                      >
                        Open new source
                      </a>
                    </section>
                  </div>
                  <p>{c.diff.join(" ")}</p>
                </div>
              ))}
              <a
                href={
                  "/api/research/documents/" +
                  document +
                  "/versions/" +
                  oldVersion +
                  "/file"
                }
                target="_blank"
                rel="noreferrer"
              >
                Open old source
              </a>{" "}
              ·{" "}
              <a
                href={
                  "/api/research/documents/" +
                  document +
                  "/versions/" +
                  newVersion +
                  "/file"
                }
                target="_blank"
                rel="noreferrer"
              >
                Open new source
              </a>
            </div>
          )}
        </article>
      )}
      <h2>Exam intelligence</h2>
      <label>
        Collection
        <select
          value={collection}
          onChange={(e) => setCollection(e.target.value)}
        >
          <option value="">Select a collection</option>
          {collections.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
      </label>
      {collection && (
        <>
          <label>
            New topic
            <input value={topic} onChange={(e) => setTopic(e.target.value)} />
          </label>
          <button
            disabled={!topic.trim() || busy}
            onClick={() =>
              action(async () => {
                await api("/research/collections/" + collection + "/topics", {
                  name: topic,
                });
                setTopic("");
              }, "Topic added")
            }
          >
            Add topic
          </button>
          <label>
            Past paper
            <select
              value={document}
              onChange={(e) => setDocument(e.target.value)}
            >
              <option value="">Select document</option>
              {docs.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.title}
                </option>
              ))}
            </select>
          </label>
          <label>
            Paper year
            <input
              type="number"
              value={year}
              onChange={(e) => setYear(Number(e.target.value))}
            />
          </label>
          <button
            disabled={!document || busy}
            onClick={() =>
              action(
                () =>
                  api("/research/collections/" + collection + "/papers", {
                    document_id: document,
                    year,
                  }),
                "Paper added",
              )
            }
          >
            Add past paper
          </button>
          {papers.map((p) => (
            <p key={p.id}>
              {p.title} ({p.year}){" "}
              <button
                disabled={!topics.length || busy}
                onClick={() =>
                  action(
                    () => api("/research/papers/" + p.id + "/extract", {}),
                    "Extraction complete",
                  )
                }
              >
                Extract questions
              </button>
              <button
                onClick={() =>
                  action(async () => {
                    const items = await api<PaperQuestion[]>(
                      "/research/papers/" + p.id + "/questions",
                    );
                    setQuestions((v) => ({ ...v, [p.id]: items }));
                  }, "Questions loaded")
                }
              >
                View questions
              </button>
              {questions[p.id]?.map((q) => (
                <span key={q.id} style={{ display: "block" }}>
                  {q.text} · {q.topic}{" "}
                  {q.marks !== null && `· ${q.marks} marks`}{" "}
                  <button onClick={() => openSource(q.chunk_id)}>Source</button>{" "}
                  <button
                    onClick={() =>
                      action(
                        () =>
                          api(
                            "/research/paper-questions/" + q.id + "/practice",
                            {},
                          ),
                        "Exam-style quiz created in Practice",
                      )
                    }
                  >
                    Generate similar practice
                  </button>
                </span>
              ))}
            </p>
          ))}
          {frequency.map((f) => (
            <article key={f.id}>
              {f.name} · {f.papers} of {f.total_papers} papers · {f.questions}{" "}
              questions{" "}
              <button
                onClick={() =>
                  action(async () => {
                    const x = await api<Source[]>(
                      "/research/topics/" + f.id + "/sources",
                    );
                    setTopicMatches((v) => ({ ...v, [f.id]: x }));
                    setStatus(
                      x.length
                        ? "Textbook passages found"
                        : "No textbook passages found",
                    );
                  }, "")
                }
              >
                Find textbook passages
              </button>
              {topicMatches[f.id]?.map((x) => (
                <details key={x.id}>
                  <summary>
                    {x.title} {x.locator.page && "· Page " + x.locator.page}
                  </summary>
                  <p>{x.text}</p>
                  <button onClick={() => openSource(x.id)}>Open source</button>
                </details>
              ))}
            </article>
          ))}
          <label>
            Syllabus topic
            <input
              value={syllabusText}
              onChange={(e) => setSyllabusText(e.target.value)}
            />
          </label>
          <button
            disabled={!syllabusText.trim() || busy}
            onClick={() =>
              action(async () => {
                await api("/research/collections/" + collection + "/syllabus", {
                  topic: syllabusText,
                });
                setSyllabusText("");
              }, "Syllabus topic added")
            }
          >
            Add syllabus item
          </button>
          {syllabus.map((s) => (
            <article key={s.id}>
              <strong>{s.topic}</strong> · {s.effective_status}
              <button
                onClick={() =>
                  action(
                    () => api("/research/syllabus/" + s.id + "/assess", {}),
                    "Coverage assessed",
                  )
                }
              >
                Assess coverage
              </button>
              <label>
                Override
                <select
                  value={s.user_override || ""}
                  onChange={(e) =>
                    action(
                      () =>
                        write(
                          "/research/syllabus/" + s.id + "/override",
                          "PUT",
                          { status: e.target.value || null },
                        ),
                      "Override saved",
                    )
                  }
                >
                  <option value="">Automatic</option>
                  {["full", "partial", "missing"].map((v) => (
                    <option key={v}>{v}</option>
                  ))}
                </select>
              </label>
              {s.evidence.map((e) => (
                <details key={e.chunk_id}>
                  <summary>
                    {e.title} · {Math.round(e.score * 100)}%
                  </summary>
                  <p>{e.excerpt}</p>
                  <button onClick={() => openSource(e.chunk_id)}>
                    Open passage
                  </button>
                </details>
              ))}
            </article>
          ))}
        </>
      )}
      <Visual />
      <h2>Research notes</h2>
      {document && (
        <>
          <label>
            Note on selected document
            <textarea value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
          <button
            disabled={!note.trim() || busy}
            onClick={() =>
              action(async () => {
                await api("/research/notes", {
                  target_type: "document",
                  target_id: document,
                  body: note,
                });
                setNote("");
              }, "Note saved")
            }
          >
            Save note
          </button>
          <button
            disabled={busy}
            onClick={() =>
              action(
                () =>
                  api("/research/bookmarks", {
                    target_type: "document",
                    target_id: document,
                  }),
                "Bookmark saved",
              )
            }
          >
            Bookmark document
          </button>
        </>
      )}
      {notes.map((n) => (
        <article key={n.id}>
          {n.body}{" "}
          <button
            onClick={() =>
              action(
                () => write("/research/notes/" + n.id, "DELETE"),
                "Note deleted",
              )
            }
          >
            Delete
          </button>
        </article>
      ))}
      {bookmarks.map((b) => (
        <p key={b.id}>
          {b.target_type}:{" "}
          {docs.find((d) => d.id === b.target_id)?.title || b.target_id}{" "}
          <button
            onClick={() =>
              action(
                () => write("/research/bookmarks/" + b.id, "DELETE"),
                "Bookmark deleted",
              )
            }
          >
            Delete
          </button>
        </p>
      ))}
      <h2>Action items</h2>
      {actions.map((a) => (
        <article key={a.id}>
          {a.text}
          <p>
            {a.due_date || a.date_text || "No date"}{" "}
            {a.needs_review && "· date needs review"}
          </p>
          <blockquote>{a.quote}</blockquote>
          <button onClick={() => openSource(a.chunk_id)}>Open source</button>
          <button
            onClick={() =>
              action(
                () => write("/research/action_items/" + a.id, "DELETE"),
                "Action deleted",
              )
            }
          >
            Delete
          </button>
        </article>
      ))}
      {source &&
        globalThis.document.querySelector("#source-preview") &&
        createPortal(
          <section>
            <h3>{source.title}</h3>
            <p>
              {source.locator.page
                ? "Page " + source.locator.page
                : source.locator.lines
                  ? "Lines " + source.locator.lines.join("–")
                  : source.section}
            </p>
            {source.mime === "application/pdf" && (
              <img
                src={"/api/research/chunks/" + source.id + "/highlight"}
                alt="Highlighted source"
              />
            )}
            <blockquote>{source.text}</blockquote>
          </section>,
          globalThis.document.querySelector("#source-preview")!,
        )}
    </section>
  );
}
