import { useEffect, useState } from "react";
import { api } from "./api";
import NotesView, { NoteDoc } from "./NotesView";

type Item = { id: string; title?: string; name?: string };
type Pack = {
  id: string;
  title: string;
  status: string;
  error: string | null;
  conversation_id: string | null;
  collection_id: string | null;
  settings: object;
  revision_no: number;
  current_revision_id: string;
  root_id: string | null;
};
type Section = {
  id: string;
  kind: string;
  title: string;
  body: string;
  excerpts: string[];
  notes?: NoteDoc | null;
};
type Card = {
  id: string;
  question: string;
  answer: string;
  difficulty: string;
  state: string;
  excerpts: string[];
};
type Detail = Pack & { sections: Section[]; cards: Card[] };

export default function Revision() {
  const [packs, setPacks] = useState<Pack[]>([]),
    [conversations, setConversations] = useState<Item[]>([]),
    [collections, setCollections] = useState<Item[]>([]);
  const [source, setSource] = useState(""),
    [selected, setSelected] = useState(""),
    [detail, setDetail] = useState<Detail>(),
    [error, setError] = useState(""),
    [difficulty, setDifficulty] = useState("all"),
    [busy, setBusy] = useState(false);
  const [review, setReview] = useState<{
    id: string;
    token: string;
    available: boolean;
    changes: {
      chapter: string;
      document: string;
      status: string;
      diff: {
        added: { text: string }[];
        removed: { text: string }[];
        changed: { old: { text: string }; new: { text: string } }[];
      };
    }[];
    rebuild: string[];
    reuse: string[];
  } | null>(null);
  async function load() {
    try {
      const [p, c, g] = await Promise.all([
        api<Pack[]>("/packs"),
        api<Item[]>("/conversations"),
        api<Item[]>("/collections"),
      ]);
      setPacks(p);
      setConversations(c);
      setCollections(g);
      if (selected) setDetail(await api<Detail>("/packs/" + selected));
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    load();
    const timer = setInterval(load, 4000);
    return () => clearInterval(timer);
  }, [selected]);
  async function generate(value = source) {
    if (!value) return;
    setBusy(true);
    setError("");
    try {
      const [kind, id] = value.split(":");
      const pack = await api<{ id: string }>(
        "/packs",
        kind === "conversation"
          ? { conversation_id: id, settings: {} }
          : { collection_id: id, settings: {} },
      );
      setSelected(pack.id);
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function retry(id: string) {
    try {
      await api("/packs/" + id + "/retry", {});
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
  }
  async function cardState(card: Card, state: string) {
    try {
      await api("/packs/" + selected + "/cards/" + card.id, { state });
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
  }
  return (
    <section className="revision">
      <label>
        Source
        <select value={source} onChange={(e) => setSource(e.target.value)}>
          <option value="">Select a conversation or collection</option>
          <optgroup label="Conversations">
            {conversations.map((c) => (
              <option key={c.id} value={"conversation:" + c.id}>
                {c.title}
              </option>
            ))}
          </optgroup>
          <optgroup label="Collections">
            {collections.map((c) => (
              <option key={c.id} value={"collection:" + c.id}>
                {c.name}
              </option>
            ))}
          </optgroup>
        </select>
      </label>
      <button disabled={!source || busy} onClick={() => generate()}>
        Generate revision pack
      </button>
      {error && <p role="alert">{error}</p>}
      <h2>Revision packs</h2>
      {packs.length === 0 && <p>No revision packs yet.</p>}
      {packs.map((p) => (
        <article key={p.id}>
          <button onClick={() => setSelected(p.id)}>{p.title}</button> ·{" "}
          {p.status} · Revision {p.revision_no}
          {p.status === "ready" &&
            packs.find((x) => x.id === (p.root_id || p.id))
              ?.current_revision_id === p.id && (
              <button
                onClick={async () => {
                  try {
                    const r = await api<NonNullable<typeof review>>(
                      "/packs/" + p.id + "/updates",
                    );
                    setReview({ ...r, id: p.id });
                    setError("");
                  } catch (e) {
                    setError((e as Error).message);
                  }
                }}
              >
                Review source updates
              </button>
            )}
          {review?.id === p.id && (
            <section>
              <h3>Source changes</h3>
              {!review.available && <p>No publishable update.</p>}
              {review.changes.map((c, i) => (
                <details key={i}>
                  <summary>
                    {c.document} · {c.chapter} · {c.status}
                  </summary>
                  {c.diff.added.map((u, j) => (
                    <p key={"a" + j}>Added · {u.text}</p>
                  ))}
                  {c.diff.removed.map((u, j) => (
                    <p key={"r" + j}>Removed · {u.text}</p>
                  ))}
                  {c.diff.changed.map((u, j) => (
                    <p key={j}>
                      <del>{u.old.text}</del> <ins>{u.new.text}</ins>
                    </p>
                  ))}
                </details>
              ))}
              <p>Rebuild · {review.rebuild.join(", ") || "None"}</p>
              <p>Reuse · {review.reuse.join(", ") || "None"}</p>
              {review.available && (
                <button
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      const r = await api<{ id: string }>(
                        "/packs/" + p.id + "/updates",
                        { token: review.token },
                      );
                      setSelected(r.id);
                      setReview(null);
                      await load();
                    } catch (e) {
                      setError((e as Error).message);
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  Approve update
                </button>
              )}
            </section>
          )}
          {p.error && <p>{p.error}</p>}
          {p.status === "failed" && (
            <button onClick={() => retry(p.id)}>Retry</button>
          )}
          <button
            disabled={busy}
            onClick={() =>
              generate(
                p.conversation_id
                  ? "conversation:" + p.conversation_id
                  : "collection:" + p.collection_id,
              )
            }
          >
            Regenerate
          </button>
          {p.status === "ready" && (
            <>
              <a href={"/api/packs/" + p.id + "/download/html"}>
                Download HTML
              </a>{" "}
              <a href={"/api/packs/" + p.id + "/download/md"}>
                Download Markdown
              </a>
            </>
          )}
        </article>
      ))}
      {detail && (
        <section>
          <h2>{detail.title}</h2>
          {detail.status !== "ready" && <p>{detail.status}</p>}
          {detail.sections.map((s) => (
            <details key={s.id}>
              <summary>{s.title}</summary>
              {s.notes ? (
                <NotesView notes={s.notes} />
              ) : (
                <p style={{ whiteSpace: "pre-wrap" }}>{s.body}</p>
              )}
              {s.excerpts.map((e, i) => (
                <blockquote key={i} style={{ whiteSpace: "pre-wrap" }}>
                  {e}
                </blockquote>
              ))}
            </details>
          ))}
          {detail.cards.length > 0 && (
            <>
              <h2>Flashcards</h2>
              <label>
                Difficulty
                <select
                  value={difficulty}
                  onChange={(e) => setDifficulty(e.target.value)}
                >
                  {["all", "easy", "medium", "hard"].map((x) => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
              </label>
              {detail.cards
                .filter(
                  (c) => difficulty === "all" || c.difficulty === difficulty,
                )
                .map((c) => (
                  <article key={c.id}>
                    <details>
                      <summary>{c.question}</summary>
                      <p>{c.answer}</p>
                    </details>
                    <p>
                      {c.difficulty} · {c.state}
                    </p>
                    <button onClick={() => cardState(c, "saved")}>
                      Save card
                    </button>
                    <button onClick={() => cardState(c, "difficult")}>
                      Mark difficult
                    </button>
                  </article>
                ))}
            </>
          )}
        </section>
      )}
    </section>
  );
}
