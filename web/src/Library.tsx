import { useState, useEffect, useCallback, DragEvent } from "react";
import { createPortal } from "react-dom";
import OcrReview from "./OcrReview";

const kinds = ["folders", "tags", "collections"] as const;
type Kind = (typeof kinds)[number];
type Group = { id: string; name: string; parent_id?: string };
type Groups = Record<Kind, Group[]>;
type Doc = {
  id: string;
  title: string;
  filename: string;
  mime: string;
  status: string;
  error: string | null;
  folder_id: string | null;
  tags: string[];
  collections: string[];
  ocr_pages: number[];
  created_at: string;
};
async function request<T>(
  path: string,
  method = "GET",
  body?: object,
): Promise<T> {
  const headers = new Headers();
  if (method !== "GET")
    headers.set(
      "X-CSRF-Token",
      document.cookie
        .split("; ")
        .find((v) => v.startsWith("csrf="))
        ?.slice(5) ?? "",
    );
  if (body && !(body instanceof FormData))
    headers.set("Content-Type", "application/json");
  const r = await fetch("/api/" + path, {
    method,
    headers,
    body: body instanceof FormData ? body : JSON.stringify(body),
    cache: "no-store",
  });
  if (r.status === 401) location.assign("/login");
  if (!r.ok) {
    const e = await r.json().catch(() => ({}));
    throw Error(
      typeof e.detail === "string"
        ? e.detail
        : "Request failed (" + r.status + ")",
    );
  }
  return r.status === 204 ? (undefined as T) : r.json();
}
function folderOptions(
  groups: Group[],
  parent: string | null = null,
  depth = 0,
): JSX.Element[] {
  return groups
    .filter((g) => (g.parent_id ?? null) === parent)
    .flatMap((g) => [
      <option key={g.id} value={g.id}>
        {"· ".repeat(depth) + g.name}
      </option>,
      ...folderOptions(groups, g.id, depth + 1),
    ]);
}
function Preview({ doc }: { doc: Doc }) {
  const [passages, setPassages] = useState<string[]>([]),
    [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    setPassages([]);
    setError("");
    if (doc.mime.includes("wordprocessing") && doc.status === "ready")
      request<{ text: string }[]>("documents/" + doc.id + "/preview")
        .then((rows) => active && setPassages(rows.map((v) => v.text)))
        .catch((e) => active && setError(e.message));
    return () => {
      active = false;
    };
  }, [doc.id, doc.status, doc.mime]);
  const src = "/api/documents/" + doc.id + "/file";
  return (
    <section>
      <h2>{doc.filename}</h2>
      {doc.mime.includes("wordprocessing") ? (
        <div>
          {error || passages.join("\n") || "No extracted text available."}
        </div>
      ) : (
        <iframe title="Document preview" src={src} />
      )}
      <a href={src} download={doc.filename}>
        Download original
      </a>
      {doc.ocr_pages.length > 0 && (
        <p>
          {doc.status === "needs_review"
            ? `Pages needing OCR: ${doc.ocr_pages.join(", ")}`
            : `${doc.ocr_pages.length} ${doc.ocr_pages.length === 1 ? "page has" : "pages have"} no text (${doc.ocr_pages.join(", ")})`}
        </p>
      )}
    </section>
  );
}
export default function Library() {
  const [docs, setDocs] = useState<Doc[]>([]),
    [groups, setGroups] = useState<Groups>({
      folders: [],
      tags: [],
      collections: [],
    }),
    [filters, setFilters] = useState<Record<string, string>>({
      q: "",
      sort: "date",
      order: "desc",
    }),
    [selected, select] = useState(""),
    [notice, setNotice] = useState(""),
    [pending, setPending] = useState<string[]>([]),
    [tick, refresh] = useState(0);
  const [kind, setKind] = useState<Kind>("folders"),
    [name, setName] = useState(""),
    [edit, setEdit] = useState(""),
    [parent, setParent] = useState("");
  const [review, setReview] = useState("");
  const doc = docs.find((d) => d.id === selected);
  const reload = useCallback(() => refresh((n) => n + 1), []);
  useEffect(() => {
    let active = true;
    const query = new URLSearchParams(
      Object.entries(filters).filter(([, v]) => v),
    );
    request<Doc[]>("documents?" + query)
      .then((v) => active && setDocs(v))
      .catch((e) => active && setNotice(e.message));
    return () => {
      active = false;
    };
  }, [filters, tick]);
  useEffect(() => {
    let active = true;
    Promise.all(kinds.map((k) => request<Group[]>(k)))
      .then(
        ([folders, tags, collections]) =>
          active && setGroups({ folders, tags, collections }),
      )
      .catch((e) => active && setNotice(e.message));
    return () => {
      active = false;
    };
  }, [tick]);
  useEffect(() => {
    const timer = setInterval(reload, 4000);
    return () => clearInterval(timer);
  }, [reload]);
  async function change(path: string, method: string, body?: object) {
    try {
      await request(path, method, body);
      setNotice("");
      reload();
      return true;
    } catch (e) {
      setNotice((e as Error).message);
      return false;
    }
  }
  async function upload(files: FileList | null) {
    for (const file of Array.from(files ?? [])) {
      setPending((v) => [...v, file.name]);
      const body = new FormData();
      body.append("file", file);
      try {
        await request("documents", "POST", body);
      } catch (e) {
        setNotice(file.name + ": " + (e as Error).message);
      } finally {
        setPending((v) => v.filter((n) => n !== file.name));
        reload();
      }
    }
  }
  function drop(e: DragEvent) {
    e.preventDefault();
    void upload(e.dataTransfer.files);
  }
  function filter(k: string, v: string) {
    setFilters((f) => ({ ...f, [k]: v }));
  }
  const pane = document.querySelector("#source-preview");
  return (
    <div className="library">
      <label
        className="drop"
        onDragOver={(e) => e.preventDefault()}
        onDrop={drop}
      >
        Drop PDF, DOCX, TXT, PNG or JPEG files here
        <input
          type="file"
          multiple
          accept=".pdf,.docx,.txt,.png,.jpg,.jpeg"
          onChange={(e) => {
            void upload(e.target.files);
            e.target.value = "";
          }}
        />
      </label>
      {pending.map((n, i) => (
        <p key={i}>{n} · Uploading</p>
      ))}
      {notice && <p role="alert">{notice}</p>}
      {review && (
        <OcrReview
          key={review}
          documentId={review}
          onDone={() => {
            setReview("");
            reload();
          }}
        />
      )}
      <div className="filters">
        <label>
          Search titles
          <input
            type="search"
            value={filters.q}
            onChange={(e) => filter("q", e.target.value)}
          />
        </label>
        {kinds.map((k, i) => {
          const key = ["folder_id", "tag", "collection_id"][i];
          return (
            <label key={k}>
              {k}
              <select
                value={filters[key] ?? ""}
                onChange={(e) => filter(key, e.target.value)}
              >
                <option value="">All</option>
                {k === "folders"
                  ? folderOptions(groups.folders)
                  : groups[k].map((g) => (
                      <option key={g.id} value={g.id}>
                        {g.name}
                      </option>
                    ))}
              </select>
            </label>
          );
        })}
        {Object.entries({
          status: [
            "",
            "queued",
            "processing",
            "needs_review",
            "ready",
            "failed",
          ],
          sort: ["date", "title"],
          order: ["asc", "desc"],
        }).map(([k, values]) => (
          <label key={k}>
            {k}
            <select
              value={filters[k] ?? ""}
              onChange={(e) => filter(k, e.target.value)}
            >
              {values.map((v) => (
                <option key={v} value={v}>
                  {v || "All"}
                </option>
              ))}
            </select>
          </label>
        ))}
      </div>
      <table>
        <thead>
          <tr>
            <th>Document</th>
            <th>Status</th>
            <th>Added</th>
          </tr>
        </thead>
        <tbody>
          {docs.map((d) => (
            <tr key={d.id}>
              <td>
                <button onClick={() => select(d.id)}>{d.title}</button>
                {d.tags.map((id) => (
                  <small className="chip" key={id}>
                    {groups.tags.find((g) => g.id === id)?.name}
                  </small>
                ))}
              </td>
              <td>
                <span className="chip">{d.status}</span>
                {d.status === "needs_review" && (
                  <button onClick={() => setReview(d.id)}>Review OCR</button>
                )}
                {d.error && <p>{d.error}</p>}
                {d.status === "failed" && (
                  <button
                    onClick={() =>
                      change("documents/" + d.id + "/retry", "POST")
                    }
                  >
                    Retry
                  </button>
                )}
              </td>
              <td>{new Date(d.created_at).toLocaleDateString()}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {!docs.length && <p>No documents match this view.</p>}
      {doc && (
        <article>
          <h2>{doc.title}</h2>
          <label>
            Move to folder
            <select
              value={doc.folder_id ?? ""}
              onChange={(e) =>
                change("documents/" + doc.id, "PATCH", {
                  folder_id: e.target.value || null,
                })
              }
            >
              <option value="">Library root</option>
              {folderOptions(groups.folders)}
            </select>
          </label>
          {(["tags", "collections"] as const).map((k) => (
            <fieldset key={k}>
              <legend>{k}</legend>
              {groups[k].map((g) => (
                <label key={g.id}>
                  <input
                    type="checkbox"
                    checked={doc[k].includes(g.id)}
                    onChange={(e) =>
                      change("documents/" + doc.id, "PATCH", {
                        [k]: e.target.checked
                          ? [...doc[k], g.id]
                          : doc[k].filter((id) => id !== g.id),
                      })
                    }
                  />
                  {g.name}
                </label>
              ))}
            </fieldset>
          ))}
          <button
            onClick={() =>
              window.confirm("Delete " + doc.filename + "?") &&
              change("documents/" + doc.id, "DELETE")
            }
          >
            Delete document
          </button>
        </article>
      )}
      <details>
        <summary>Manage folders, tags and collections</summary>
        <label>
          Organize
          <select
            value={kind}
            onChange={(e) => {
              setKind(e.target.value as Kind);
              setEdit("");
              setName("");
              setParent("");
            }}
          >
            {kinds.map((k) => (
              <option key={k}>{k}</option>
            ))}
          </select>
        </label>
        <label>
          Item
          <select
            value={edit}
            onChange={(e) => {
              setEdit(e.target.value);
              const g = groups[kind].find((g) => g.id === e.target.value);
              setName(g?.name ?? "");
              setParent(g?.parent_id ?? "");
            }}
          >
            <option value="">New item</option>
            {groups[kind].map((g) => (
              <option key={g.id} value={g.id}>
                {g.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Name
          <input value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        {kind === "folders" && (
          <label>
            Parent folder
            <select value={parent} onChange={(e) => setParent(e.target.value)}>
              <option value="">Library root</option>
              {folderOptions(groups.folders)}
            </select>
          </label>
        )}
        <button
          disabled={!name.trim()}
          onClick={async () => {
            if (
              await change(
                edit ? kind + "/" + edit : kind,
                edit ? "PUT" : "POST",
                {
                  name,
                  ...(kind === "folders" ? { parent_id: parent || null } : {}),
                },
              )
            ) {
              setEdit("");
              setName("");
              setParent("");
            }
          }}
        >
          {edit ? "Save changes" : "Create"}
        </button>
        {edit && (
          <button
            onClick={async () => {
              if (
                confirm("Delete " + name + "?") &&
                (await change(kind + "/" + edit, "DELETE"))
              ) {
                setEdit("");
                setName("");
                setParent("");
              }
            }}
          >
            Delete item
          </button>
        )}
      </details>
      {pane && doc && createPortal(<Preview doc={doc} />, pane)}
    </div>
  );
}
