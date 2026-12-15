import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Recorder } from "./components/Recorder";
import { DiagramAnswer } from "./Studio";
import { ReadAloud } from "./Audio";
import { api } from "./api";
import NotesView, { NoteDoc } from "./NotesView";

type Passage = {
  id: string;
  document_id: string;
  title: string;
  text: string;
  mime: string;
  section: string | null;
  page_width?: number;
  page_height?: number;
  locator: { page?: number; lines?: number[] };
};
type Ref = { chunk_id: string; excerpt: string; title: string };
type Claim = { text: string; supported: boolean; sources: Ref[] };
type Message = {
  id?: number;
  role: "user" | "assistant";
  content: string;
  claims: Claim[];
  notes?: NoteDoc | null;
};
type Conversation = {
  id: string;
  title: string;
  selected_document_ids: string[];
};
type Doc = { id: string; title: string };
function where(p: Passage) {
  return p.locator.page
    ? "Page " + p.locator.page
    : p.locator.lines
      ? "Lines " + p.locator.lines.join("–")
      : p.section || "Document passage";
}
async function ask(
  body: object,
  onStatus: (s: string) => void,
  onToken: (t: string) => void,
) {
  const csrf =
    document.cookie
      .split("; ")
      .find((c) => c.startsWith("csrf="))
      ?.slice(5) || "";
  const res = await fetch("/api/chat/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
    body: JSON.stringify({
      idempotency_key: crypto.randomUUID(),
      ...body,
    }),
  });
  if (!res.ok || !res.body)
    throw Error("Unable to open conversation (" + res.status + ")");
  const reader = res.body.getReader(),
    decoder = new TextDecoder();
  let buffer = "",
    final: Message | null = null;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let end;
      while ((end = buffer.indexOf("\n\n")) >= 0) {
        const lines = buffer.slice(0, end).split("\n");
        buffer = buffer.slice(end + 2);
        const event = lines[0].slice(7),
          data = JSON.parse(lines[1].slice(6));
        if (event === "status") onStatus(data.step);
        if (event === "token") onToken(data.t);
        if (event === "error") throw Error(data.message);
        if (event === "final")
          final = {
            role: "assistant",
            id: data.message_id,
            content: data.text,
            claims: data.claims,
            notes: data.notes || null,
          };
      }
    }
  } finally {
    reader.releaseLock();
  }
  if (!final)
    throw Error(
      "Connection interrupted. Reopen the conversation to check its history.",
    );
  return final;
}
export default function Chat() {
  const [docs, setDocs] = useState<Doc[]>([]),
    [ids, setIds] = useState<string[]>([]),
    [convos, setConvos] = useState<Conversation[]>([]),
    [id, setId] = useState(""),
    [messages, setMessages] = useState<Message[]>([]);
  const [search, setSearch] = useState(false),
    [mode, setMode] = useState("reranked"),
    [q, setQ] = useState(""),
    [page, setPage] = useState(""),
    [pageEnd, setPageEnd] = useState(""),
    [results, setResults] = useState<Passage[]>([]),
    [source, setSource] = useState<Passage | null>(null),
    [pinned, pin] = useState<Passage | null>(null);
  const [learningMode, setLearningMode] = useState("technical");
  const [answerFormat, setAnswerFormat] = useState<"plain" | "notes">("plain");
  const [region, setRegion] = useState<{
    bbox: [number, number, number, number];
    page: number;
    document_id: string;
  } | null>(null);
  const [drag, setDrag] = useState<[number, number] | null>(null);
  const [busy, setBusy] = useState(false),
    [status, setStatus] = useState(""),
    [partial, setPartial] = useState(""),
    [error, setError] = useState("");
  useEffect(() => {
    Promise.all([
      api<Doc[]>("/documents?status=ready"),
      api<Conversation[]>("/conversations"),
    ])
      .then(([d, c]) => {
        setDocs(d);
        setConvos(c);
      })
      .catch((e) => setError(e.message));
  }, []);
  async function open(next: string) {
    setError("");
    setBusy(true);
    try {
      const c = next
        ? await api<Conversation & { messages: Message[] }>(
            "/conversations/" + next,
          )
        : null;
      setId(next);
      setIds(
        c?.selected_document_ids.filter((v) => docs.some((d) => d.id === v)) ??
          [],
      );
      setMessages(c?.messages ?? []);
      setResults([]);
      setSource(null);
      pin(null);
      setRegion(null);
      setQ("");
      setPage("");
      setPageEnd("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function inspect(chunk: string) {
    try {
      setSource(await api<Passage>("/chunks/" + chunk));
    } catch (e) {
      setError((e as Error).message);
      setSource(null);
    }
  }
  async function submit() {
    const question = q.trim();
    if (!question || !ids.length || busy) return;
    setBusy(true);
    setError("");
    setPartial("");
    setStatus("Searching");
    try {
      const params = {
        mode,
        question,
        page: region?.page ?? (page ? Number(page) : undefined),
        page_end: region ? undefined : pageEnd ? Number(pageEnd) : undefined,
        bbox: region?.bbox,
        chunk_ids: pinned && !region ? [pinned.id] : undefined,
        document_ids: region ? [region.document_id] : ids,
      };
      if (search) {
        setResults(await api<Passage[]>("/search", params));
        setStatus("Search complete");
      } else {
        let conversation = id;
        if (!conversation) {
          const c = await api<Conversation>("/conversations", {
            document_ids: ids,
          });
          conversation = c.id;
          setId(c.id);
          setConvos((old) => [c, ...old]);
        }
        const answer = await ask(
          {
            ...params,
            conversation_id: conversation,
            answer_format: answerFormat,
            learning_mode: learningMode,
          },
          setStatus,
          (t) => setPartial((v) => v + t),
        );
        setMessages((v) => [
          ...v,
          { role: "user", content: question, claims: [] },
          answer,
        ]);
        setQ("");
        setStatus("");
        setConvos(await api<Conversation[]>("/conversations"));
      }
    } catch (e) {
      setError((e as Error).message);
      setStatus("");
    } finally {
      setBusy(false);
      setPartial("");
    }
  }
  const pane = document.querySelector("#source-preview");
  async function finish() {
    try {
      const pack = await api<{ id: string }>("/packs", {
        conversation_id: id,
        settings: {},
      });
      setStatus("Revision pack queued: " + pack.id);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  async function saveAnswer(messageId: number) {
    try {
      const all =
        await api<{ id: string; conversation_id: string; status: string }[]>(
          "/packs",
        );
      const pack = all.find(
        (p) => p.conversation_id === id && p.status === "ready",
      );
      if (!pack)
        throw Error(
          "Finish the session and wait for its revision pack to be ready first.",
        );
      await api("/packs/" + pack.id + "/answers", { message_id: messageId });
      setStatus("Answer saved to revision pack");
    } catch (e) {
      setError((e as Error).message);
    }
  }
  return (
    <section className="chat">
      <fieldset disabled={busy}>
        {id && !search && (
          <button type="button" onClick={finish}>
            Finish session
          </button>
        )}
        <div className="tabs">
          <button
            aria-pressed={!search}
            onClick={() => {
              setSearch(false);
              setStatus("");
            }}
          >
            Conversation
          </button>
          <button
            aria-pressed={search}
            onClick={() => {
              setSearch(true);
              setStatus("");
            }}
          >
            Semantic search
          </button>
        </div>
        {!search && (
          <label>
            Saved conversation
            <select value={id} onChange={(e) => open(e.target.value)}>
              <option value="">New conversation</option>
              {convos.map((c) => (
                <option value={c.id} key={c.id}>
                  {c.title}
                </option>
              ))}
            </select>
          </label>
        )}
        <fieldset>
          <legend>Search in documents</legend>
          {docs.map((d) => (
            <label key={d.id}>
              <input
                type="checkbox"
                checked={ids.includes(d.id)}
                onChange={(e) => {
                  setIds((v) =>
                    e.target.checked
                      ? [...v, d.id]
                      : v.filter((i) => i !== d.id),
                  );
                  pin(null);
                  setRegion(null);
                  setResults([]);
                }}
              />
              {d.title}
            </label>
          ))}
          {!docs.length && <p>Upload a document in Library to start.</p>}
        </fieldset>
        <div className="filters">
          {!search && (
            <>
              <label>
                Answer format
                <select
                  value={answerFormat}
                  onChange={(e) =>
                    setAnswerFormat(e.target.value as "plain" | "notes")
                  }
                >
                  <option value="plain">Plain</option>
                  <option value="notes">Notes</option>
                </select>
              </label>
              <label>
                Learning mode
                <select
                  value={learningMode}
                  onChange={(e) => setLearningMode(e.target.value)}
                >
                  {[
                    "beginner",
                    "technical",
                    "teacher",
                    "examples",
                    "exam",
                    "revision",
                    "socratic",
                    "interview",
                  ].map((m) => (
                    <option key={m}>{m}</option>
                  ))}
                </select>
              </label>
            </>
          )}
          <label>
            Retrieval mode
            <select value={mode} onChange={(e) => setMode(e.target.value)}>
              {["keyword", "vector", "hybrid", "reranked"].map((m) => (
                <option key={m}>{m}</option>
              ))}
            </select>
          </label>
          <label>
            PDF page (optional)
            <input
              type="number"
              min={1}
              value={page}
              onChange={(e) => setPage(e.target.value)}
            />
          </label>
          <label>
            Through page (optional)
            <input
              type="number"
              min={1}
              value={pageEnd}
              onChange={(e) => setPageEnd(e.target.value)}
            />
          </label>
        </div>
        {pinned && (
          <button onClick={() => pin(null)}>
            Clear passage filter · {pinned.title}
          </button>
        )}
        {region && (
          <button onClick={() => setRegion(null)}>Clear drawn region</button>
        )}
      </fieldset>
      {search
        ? results.map((r) => (
            <article key={r.id}>
              <button onClick={() => inspect(r.id)}>
                {r.title} · {where(r)}
              </button>
              <p>{r.text}</p>
            </article>
          ))
        : messages.map((m, i) => (
            <article key={i}>
              <small>{m.role === "user" ? "You" : "Study Chatbot"}</small>
              {m.notes ? (
                <NotesView notes={m.notes} onOpenSource={inspect} />
              ) : m.claims?.length ? (
                m.claims.map((c, j) => (
                  <div key={j}>
                    {c.text}{" "}
                    {c.supported ? (
                      c.sources.map((r, k) => (
                        <button
                          title={r.excerpt}
                          key={r.chunk_id}
                          onClick={() => inspect(r.chunk_id)}
                        >
                          {r.title} [{k + 1}]
                        </button>
                      ))
                    ) : (
                      <em>Uncited sentence</em>
                    )}
                  </div>
                ))
              ) : (
                <p>{m.content}</p>
              )}
              {m.role === "assistant" &&
                m.id &&
                (m.claims.length > 0 || Boolean(m.notes)) && (
                <button onClick={() => saveAnswer(m.id!)}>
                  Save to Revision Pack
                </button>
              )}
              {m.role === "assistant" && m.id && (
                <>
                  <ReadAloud message={m.id} />
                  {(m.claims?.some(c=>c.supported) || m.notes) && <DiagramAnswer key={m.id} message={m.id} inspect={inspect} />}
                  <button
                    onClick={async () => {
                      try {
                        await api("/research/bookmarks", {
                          target_type: "message",
                          target_id: String(m.id),
                        });
                        setStatus("Answer bookmarked");
                      } catch (e) {
                        setError((e as Error).message);
                      }
                    }}
                  >
                    Bookmark answer
                  </button>
                  <button
                    onClick={async () => {
                      const body = window.prompt("Note for this answer");
                      if (!body) return;
                      try {
                        await api("/research/notes", {
                          target_type: "message",
                          target_id: String(m.id),
                          body,
                        });
                        setStatus("Answer note saved");
                      } catch (e) {
                        setError((e as Error).message);
                      }
                    }}
                  >
                    Note on answer
                  </button>
                </>
              )}
            </article>
          ))}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <label>
          {search ? "Search passages" : "Ask a question"}
          <textarea
            required
            maxLength={2000}
            value={q}
            disabled={busy}
            onChange={(e) => setQ(e.target.value)}
          />
        </label>
        {!search && <Recorder key={id} disabled={busy} onTranscript={setQ} />}
        <button disabled={busy || !ids.length || !q.trim() || q.length > 2000}>
          {search ? "Search" : "Send"}
        </button>
      </form>
      {status && (
        <p role="status">
          {status}
          {search && status === "Search complete"
            ? " · " + results.length + " passages"
            : ""}
        </p>
      )}
      {partial && <article>{partial}</article>}
      {error && <p role="alert">{error}</p>}
      {pane &&
        source &&
        createPortal(
          <section>
            <h2>{source.title}</h2>
            <small>{where(source)}</small>
            {(source.mime === "application/pdf" ||
              source.mime.startsWith("image/")) && (
              <div
                style={{ position: "relative", touchAction: "none" }}
                onPointerDown={(e) => {
                  const r = e.currentTarget.getBoundingClientRect();
                  setDrag([
                    (e.clientX - r.left) / r.width,
                    (e.clientY - r.top) / r.height,
                  ]);
                  e.currentTarget.setPointerCapture(e.pointerId);
                }}
                onPointerUp={(e) => {
                  if (
                    !drag ||
                    !source.page_width ||
                    !source.page_height ||
                    !source.locator.page
                  )
                    return;
                  const r = e.currentTarget.getBoundingClientRect();
                  const x = Math.max(
                      0,
                      Math.min(1, (e.clientX - r.left) / r.width),
                    ),
                    y = Math.max(
                      0,
                      Math.min(1, (e.clientY - r.top) / r.height),
                    );
                  const x0 = Math.min(drag[0], x) * source.page_width,
                    x1 = Math.max(drag[0], x) * source.page_width,
                    y0 = Math.min(drag[1], y) * source.page_height,
                    y1 = Math.max(drag[1], y) * source.page_height;
                  if (x1 - x0 > 3 && y1 - y0 > 3) {
                    setRegion({
                      bbox: [x0, y0, x1, y1],
                      page: source.locator.page,
                      document_id: source.document_id,
                    });
                    pin(null);
                    setStatus("Region selected for retrieval");
                  }
                  setDrag(null);
                }}
              >
                <img
                  draggable={false}
                  src={"/api/chunks/" + source.id + "/highlight"}
                  alt={"Highlighted source on " + where(source)}
                />
                {region &&
                  source.page_width &&
                  source.page_height &&
                  region.document_id === source.document_id &&
                  region.page === source.locator.page && (
                    <div
                      aria-label="Selected region"
                      style={{
                        position: "absolute",
                        pointerEvents: "none",
                        border: "2px solid #3dd6c6",
                        background: "rgba(61,214,198,.2)",
                        left: (region.bbox[0] / source.page_width) * 100 + "%",
                        top: (region.bbox[1] / source.page_height) * 100 + "%",
                        width:
                          ((region.bbox[2] - region.bbox[0]) /
                            source.page_width) *
                            100 +
                          "%",
                        height:
                          ((region.bbox[3] - region.bbox[1]) /
                            source.page_height) *
                            100 +
                          "%",
                      }}
                    />
                  )}
              </div>
            )}
            <blockquote>{source.text}</blockquote>
            <button
              disabled={busy}
              onClick={() => {
                setRegion(null);
                pin(source);
              }}
            >
              Search within this passage
            </button>
            {["Explain", "Summarize", "Derive"].map((action) => (
              <button
                key={action}
                onClick={() => {
                  if (
                    !region ||
                    region.document_id !== source.document_id ||
                    region.page !== source.locator.page
                  ) {
                    pin(source);
                    setRegion(null);
                  }
                  setSearch(false);
                  const chosen = window.getSelection()?.toString().trim();
                  setQ(
                    action +
                      (chosen
                        ? " the selected text: " + chosen.slice(0, 500)
                        : region
                          ? " this selected region."
                          : " this passage."),
                  );
                }}
              >
                {action}
              </button>
            ))}
            <button
              onClick={async () => {
                try {
                  await api("/research/bookmarks", {
                    target_type: "chunk",
                    target_id: source.id,
                  });
                  setStatus("Passage bookmarked");
                } catch (e) {
                  setError((e as Error).message);
                }
              }}
            >
              Bookmark passage
            </button>
            <button
              onClick={async () => {
                const body = window.prompt("Note for this passage");
                if (!body) return;
                try {
                  await api("/research/notes", {
                    target_type: "chunk",
                    target_id: source.id,
                    body,
                  });
                  setStatus("Note saved");
                } catch (e) {
                  setError((e as Error).message);
                }
              }}
            >
              Add note
            </button>
            <button
              onClick={async () => {
                try {
                  const result = await api<{
                    items: {
                      text: string;
                      quote: string;
                      date_text: string | null;
                      chunk_id: string;
                    }[];
                  }>("/research/chunks/" + source.id + "/extract-actions", {});
                  if (!result.items.length) {
                    setStatus("No action items found");
                    return;
                  }
                  for (const item of result.items)
                    await api("/research/actions", item);
                  setStatus("Action items saved");
                } catch (e) {
                  setError((e as Error).message);
                }
              }}
            >
              Extract action items
            </button>
            <button
              onClick={async () => {
                try {
                  const packs =
                    await api<{ id: string; title: string; status: string }[]>(
                      "/packs",
                    );
                  const ready = packs.filter((p) => p.status === "ready");
                  const choice = window.prompt(
                    "Enter pack number: " +
                      ready.map((p, i) => i + 1 + ". " + p.title).join("  "),
                  );
                  if (!choice) return;
                  const pack = ready[Number(choice) - 1];
                  if (!pack) throw Error("Choose a valid pack");
                  const question = window.prompt("Flashcard question");
                  if (!question) return;
                  const selectedText = window.getSelection()?.toString().trim();
                  const answer = window.prompt(
                    "Flashcard answer",
                    selectedText || source.text.slice(0, 600),
                  );
                  if (!answer) return;
                  await api("/research/selection/cards", {
                    pack_id: pack.id,
                    chunk_id: source.id,
                    question,
                    answer,
                  });
                  setStatus("Card saved");
                } catch (e) {
                  setError((e as Error).message);
                }
              }}
            >
              Make card
            </button>
          </section>,
          pane,
        )}
    </section>
  );
}
