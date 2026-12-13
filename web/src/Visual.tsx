import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import {
  ReactFlow,
  Background,
  Controls,
  type Node,
  type Edge,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { api } from "./api";

type Group = { id: string; name: string };
type Doc = { id: string; title: string };
type Pack = {
  id: string;
  title: string;
  status: string;
  collection_id: string | null;
};
type GNode = { id: string; label: string; aliases?: string[] };
type GEdge = {
  source: string;
  target: string;
  label: string;
  chunk_id: string;
};
type Graph = { kind: string; nodes: GNode[]; edges: GEdge[] };
type Diagram = {
  id: string;
  title: string;
  kind: string;
  graph: Graph;
  outline: string;
};
type ConceptGraph = {
  nodes: GNode[];
  edges: {
    id: string;
    source_id: string;
    target_id: string;
    relation: string;
    chunk_id: string;
    title: string;
    document_id: string;
  }[];
};
type Source = {
  id: string;
  title: string;
  text: string;
  mime: string;
  section: string | null;
  locator: { page?: number; lines?: number[] };
};
type Merge = { id: string; created_at: string };

function visibleGraph(graph: Graph, collapsed: Set<string>) {
  const hidden = new Set<string>();
  function hide(id: string, visited: Set<string>) {
    if (visited.has(id)) return;
    visited.add(id);
    graph.edges
      .filter((e) => e.source === id)
      .forEach((e) => {
        if (!collapsed.has(e.target)) {
          hidden.add(e.target);
          hide(e.target, visited);
        }
      });
  }
  collapsed.forEach((id) => hide(id, new Set()));
  return {
    nodes: graph.nodes.filter((n) => !hidden.has(n.id)),
    edges: graph.edges.filter(
      (e) =>
        !hidden.has(e.source) &&
        !hidden.has(e.target) &&
        !collapsed.has(e.source),
    ),
  };
}

export default function Visual() {
  const [collections, setCollections] = useState<Group[]>([]),
    [collection, setCollection] = useState(""),
    [docs, setDocs] = useState<Doc[]>([]),
    [packs, setPacks] = useState<Pack[]>([]),
    [selected, setSelected] = useState<string[]>([]),
    [kind, setKind] = useState("mindmap"),
    [title, setTitle] = useState("Study map"),
    [topic, setTopic] = useState(""),
    [pack, setPack] = useState("");
  const [diagrams, setDiagrams] = useState<Diagram[]>([]),
    [diagram, setDiagram] = useState(""),
    [concepts, setConcepts] = useState<ConceptGraph>({ nodes: [], edges: [] }),
    [filter, setFilter] = useState(""),
    [mode, setMode] = useState<"diagram" | "concepts">("diagram"),
    [collapsed, setCollapsed] = useState<Set<string>>(new Set()),
    [focused, setFocused] = useState(""),
    [source, setSource] = useState<Source>(),
    [keep, setKeep] = useState(""),
    [drop, setDrop] = useState(""),
    [merges, setMerges] = useState<Merge[]>([]),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    api<Group[]>("/collections")
      .then(setCollections)
      .catch((e) => setError(e.message));
  }, []);
  async function load(id = collection, doc = filter) {
    if (!id) return;
    try {
      const [d, p, g, m] = await Promise.all([
        api<Diagram[]>("/visual/diagrams?collection_id=" + id),
        api<Pack[]>("/packs"),
        api<ConceptGraph>(
          "/visual/collections/" +
            id +
            "/graph" +
            (doc ? "?document_id=" + doc : ""),
        ),
        api<Merge[]>("/visual/collections/" + id + "/merges"),
      ]);
      setDiagrams(d);
      setPacks(p.filter((x) => x.collection_id === id && x.status === "ready"));
      setConcepts(g);
      setMerges(m);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    if (!collection) return;
    api<Doc[]>("/documents?status=ready&collection_id=" + collection)
      .then(setDocs)
      .catch((e) => setError(e.message));
    setSelected([]);
    setDiagram("");
    setPack("");
    setFilter("");
    load(collection, "");
  }, [collection]);
  useEffect(() => {
    if (collection) load(collection, filter);
  }, [filter]);
  const current = diagrams.find((d) => d.id === diagram);
  const graph: Graph =
    mode === "diagram"
      ? (current?.graph ?? { kind: "mindmap", nodes: [], edges: [] })
      : {
          kind: "mindmap",
          nodes: concepts.nodes,
          edges: concepts.edges.map((e) => ({
            source: e.source_id,
            target: e.target_id,
            label: e.relation,
            chunk_id: e.chunk_id,
          })),
        };
  const filtered = visibleGraph(graph, collapsed);
  const nodes: Node[] = useMemo(
    () =>
      filtered.nodes.map((n, i) => ({
        id: n.id,
        position: { x: (i % 4) * 210, y: Math.floor(i / 4) * 110 },
        data: { label: n.label },
        style: {
          background: "#15213b",
          color: "#e8ecf8",
          border: "1px solid #3dd6c6",
        },
      })),
    [JSON.stringify(filtered.nodes)],
  );
  const edges: Edge[] = filtered.edges.map((e, i) => ({
    id: String(i),
    source: e.source,
    target: e.target,
    label: e.label,
    data: { chunk_id: e.chunk_id },
    animated: false,
  }));
  async function openSource(id: string) {
    try {
      setSource(await api<Source>("/research/chunks/" + id));
    } catch (e) {
      setError((e as Error).message);
    }
  }
  async function action(fn: () => Promise<unknown>, message: string) {
    setBusy(true);
    setError("");
    try {
      await fn();
      if (message) setNotice(message);
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function create() {
    await action(async () => {
      const r = await api<{ id: string }>("/visual/diagrams", {
        collection_id: collection,
        document_ids: selected,
        kind,
        title,
        topic,
        pack_id: pack || null,
      });
      setDiagram(r.id);
      setMode("diagram");
      setCollapsed(new Set());
    }, "Diagram generated");
  }
  const pane = globalThis.document.querySelector("#source-preview");
  return (
    <section className="visual">
      <h2>Diagrams and knowledge graph</h2>
      <label>
        Collection
        <select
          aria-label="Graph collection"
          value={collection}
          onChange={(e) => setCollection(e.target.value)}
        >
          <option value="">Choose a collection</option>
          {collections.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
      </label>
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {collection && (
        <>
          <fieldset>
            <legend>Source documents</legend>
            {docs.map((d) => (
              <label key={d.id}>
                <input
                  type="checkbox"
                  checked={selected.includes(d.id)}
                  onChange={(e) =>
                    setSelected((v) =>
                      e.target.checked
                        ? [...v, d.id]
                        : v.filter((x) => x !== d.id),
                    )
                  }
                />
                {d.title}
              </label>
            ))}
          </fieldset>
          <label>
            Diagram title
            <input
              value={title}
              maxLength={200}
              onChange={(e) => setTitle(e.target.value)}
            />
          </label>
          <label>
            Focus topic
            <input value={topic} onChange={(e) => setTopic(e.target.value)} />
          </label>
          <label>
            Diagram type
            <select value={kind} onChange={(e) => setKind(e.target.value)}>
              {[
                "mindmap",
                "flowchart",
                "architecture",
                "process",
                "comparison",
                "datastructure",
              ].map((k) => (
                <option key={k}>{k}</option>
              ))}
            </select>
          </label>
          <label>
            Include in revision pack
            <select
              aria-label="Include in revision pack"
              value={pack}
              onChange={(e) => setPack(e.target.value)}
            >
              <option value="">No pack</option>
              {packs.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.title}
                </option>
              ))}
            </select>
          </label>
          <button
            disabled={busy || !title.trim() || !selected.length}
            onClick={create}
          >
            Generate diagram
          </button>
          <button
            disabled={busy || !selected.length}
            onClick={() =>
              action(async () => {
                const result = await api<{
                  passages_processed: number;
                  relationships_added: number;
                }>("/visual/collections/" + collection + "/extract", {
                  document_ids: selected,
                });
                setMode("concepts");
                setCollapsed(new Set());
                setNotice(
                  `Processed ${result.passages_processed} passages and added ${result.relationships_added} relationships`,
                );
              }, "")
            }
          >
            Build knowledge graph
          </button>
          <div>
            <button
              aria-pressed={mode === "diagram"}
              onClick={() => {
                setMode("diagram");
                setCollapsed(new Set());
              }}
            >
              Diagrams
            </button>
            <button
              aria-pressed={mode === "concepts"}
              onClick={() => {
                setMode("concepts");
                setCollapsed(new Set());
              }}
            >
              Knowledge graph
            </button>
          </div>
          {mode === "diagram" ? (
            <label>
              Saved diagram
              <select
                value={diagram}
                onChange={(e) => {
                  setDiagram(e.target.value);
                  setCollapsed(new Set());
                }}
              >
                <option value="">Choose a diagram</option>
                {diagrams.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.title}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <label>
              Filter graph by document
              <select
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
              >
                <option value="">All documents</option>
                {docs.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.title}
                  </option>
                ))}
              </select>
            </label>
          )}
          {graph.nodes.length > 0 && (
            <>
              <p>
                Click a node to view its sources. Double-click a node to expand
                or collapse its outgoing connections. Click an edge to open its
                source.
              </p>
              <div
                style={{
                  height: 420,
                  background: "#0b1222",
                  border: "1px solid #334155",
                }}
              >
                <ReactFlow
                  nodes={nodes}
                  edges={edges}
                  fitView
                  onNodeClick={(_, n) => setFocused(n.id)}
                  onNodeDoubleClick={(_, n) =>
                    setCollapsed((old) => {
                      const next = new Set(old);
                      next.has(n.id) ? next.delete(n.id) : next.add(n.id);
                      return next;
                    })
                  }
                  onEdgeClick={(_, edge) => {
                    const id = edge.data?.chunk_id;
                    if (typeof id === "string") openSource(id);
                  }}
                >
                  <Background />
                  <Controls />
                </ReactFlow>
              </div>
              <h3>Accessible outline</h3>
              {current && mode === "diagram" ? (
                <pre style={{ whiteSpace: "pre-wrap" }}>{current.outline}</pre>
              ) : (
                <ul>
                  {graph.edges.map((e, i) => (
                    <li key={i}>
                      {graph.nodes.find((n) => n.id === e.source)?.label} →{" "}
                      {graph.nodes.find((n) => n.id === e.target)?.label} (
                      {e.label}){" "}
                      <button onClick={() => openSource(e.chunk_id)}>
                        Open source
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              {focused && (
                <section>
                  <h3>{graph.nodes.find((n) => n.id === focused)?.label}</h3>
                  <button
                    onClick={() =>
                      setCollapsed((old) => {
                        const next = new Set(old);
                        next.has(focused)
                          ? next.delete(focused)
                          : next.add(focused);
                        return next;
                      })
                    }
                  >
                    {collapsed.has(focused) ? "Expand" : "Collapse"} connections
                  </button>
                  {graph.edges
                    .filter((e) => e.source === focused || e.target === focused)
                    .map((e, i) => (
                      <p key={i}>
                        <button onClick={() => openSource(e.chunk_id)}>
                          Open supporting passage
                        </button>
                      </p>
                    ))}
                </section>
              )}
            </>
          )}
          {mode === "concepts" && (
            <article>
              <h3>Correct concepts</h3>
              <label>
                Keep
                <select value={keep} onChange={(e) => setKeep(e.target.value)}>
                  <option value="">Choose concept</option>
                  {concepts.nodes.map((n) => (
                    <option key={n.id} value={n.id}>
                      {n.label}{" "}
                      {n.aliases?.length
                        ? "(" + n.aliases.join(", ") + ")"
                        : ""}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Merge into it
                <select value={drop} onChange={(e) => setDrop(e.target.value)}>
                  <option value="">Choose concept</option>
                  {concepts.nodes.map((n) => (
                    <option key={n.id} value={n.id}>
                      {n.label}
                    </option>
                  ))}
                </select>
              </label>
              <button
                disabled={busy || !keep || !drop || keep === drop}
                onClick={() =>
                  action(
                    () =>
                      api("/visual/collections/" + collection + "/merge", {
                        keep_id: keep,
                        drop_id: drop,
                      }),
                    "Concepts merged",
                  )
                }
              >
                Merge concepts
              </button>
              {merges.map((m) => (
                <p key={m.id}>
                  Merge {new Date(m.created_at).toLocaleString()}{" "}
                  <button
                    disabled={busy}
                    onClick={() =>
                      action(
                        () =>
                          api(
                            "/visual/collections/" +
                              collection +
                              "/merges/" +
                              m.id +
                              "/undo",
                            {},
                          ),
                        "Merge undone",
                      )
                    }
                  >
                    Undo merge
                  </button>
                </p>
              ))}
            </article>
          )}
        </>
      )}
      {pane &&
        source &&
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
            {(source.mime === "application/pdf" ||
              source.mime.startsWith("image/")) && (
              <img
                style={{ width: "100%" }}
                src={"/api/research/chunks/" + source.id + "/highlight"}
                alt="Highlighted source"
              />
            )}
            <blockquote>{source.text}</blockquote>
          </section>,
          pane,
        )}
    </section>
  );
}
