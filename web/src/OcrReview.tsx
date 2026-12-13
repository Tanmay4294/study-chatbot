import { useEffect, useState } from "react";
import { api } from "./api";

type Word = {
  id: string;
  original: string;
  corrected: string | null;
  image_bbox: number[];
  confidence: number;
};
type Page = {
  id: string;
  page: number;
  width: number;
  height: number;
  words: Word[];
};
export default function OcrReview({
  documentId,
  onDone,
}: {
  documentId: string;
  onDone: () => void;
}) {
  const [pages, setPages] = useState<Page[]>([]),
    [values, setValues] = useState<Record<string, string>>({}),
    [manual, setManual] = useState<Record<string, string>>({}),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function load() {
    try {
      const r = await api<{ pages: Page[] }>(
        "/documents/" + documentId + "/ocr",
      );
      setPages(r.pages);
      setValues(
        Object.fromEntries(
          r.pages.flatMap((p) =>
            p.words.map((w) => [w.id, w.corrected ?? w.original]),
          ),
        ),
      );
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    load();
  }, [documentId]);
  async function confirm(skip: boolean) {
    setBusy(true);
    setError("");
    try {
      const corrections = pages.flatMap((p) =>
        p.words
          .filter((w) => values[w.id] !== (w.corrected ?? w.original))
          .map((w) => ({ id: w.id, text: values[w.id] })),
      );
      await api("/documents/" + documentId + "/ocr/confirm", {
        skip,
        corrections: skip ? [] : corrections,
      });
      onDone();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function add(page: Page) {
    setBusy(true);
    try {
      await api("/documents/" + documentId + "/ocr/" + page.id + "/text", {
        text: manual[page.id],
      });
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section>
      <h2>Review recognized text</h2>
      <p>
        Words below 60% confidence are highlighted. Correct the text before
        indexing.
      </p>
      {error && <p role="alert">{error}</p>}
      {pages.map((p) => (
        <article key={p.id}>
          <h3>Page {p.page}</h3>
          <div style={{ position: "relative", width: "100%" }}>
            <img
              style={{ width: "100%", display: "block" }}
              src={"/api/documents/" + documentId + "/ocr/" + p.id + "/image"}
              alt={"Page " + p.page}
            />
            {p.words
              .filter((w) => w.confidence < 0.6)
              .map((w) => (
                <div
                  key={w.id}
                  title={
                    w.original + " · " + Math.round(w.confidence * 100) + "%"
                  }
                  style={{
                    position: "absolute",
                    pointerEvents: "none",
                    border: "2px solid #ffb454",
                    background: "rgba(255,180,84,.25)",
                    left: (w.image_bbox[0] / p.width) * 100 + "%",
                    top: (w.image_bbox[1] / p.height) * 100 + "%",
                    width:
                      ((w.image_bbox[2] - w.image_bbox[0]) / p.width) * 100 +
                      "%",
                    height:
                      ((w.image_bbox[3] - w.image_bbox[1]) / p.height) * 100 +
                      "%",
                  }}
                />
              ))}
          </div>
          {p.words.length ? (
            p.words.map((w) => (
              <label key={w.id}>
                Word ({Math.round(w.confidence * 100)}%)
                {w.confidence < 0.6 ? " · uncertain" : ""}
                <input
                  value={values[w.id] ?? ""}
                  onChange={(e) =>
                    setValues((v) => ({ ...v, [w.id]: e.target.value }))
                  }
                />
              </label>
            ))
          ) : (
            <>
              <label>
                No words detected. Enter a transcription
                <textarea
                  value={manual[p.id] || ""}
                  onChange={(e) =>
                    setManual((v) => ({ ...v, [p.id]: e.target.value }))
                  }
                />
              </label>
              <button
                disabled={busy || !manual[p.id]?.trim()}
                onClick={() => add(p)}
              >
                Save transcription
              </button>
            </>
          )}
        </article>
      ))}
      <button disabled={busy || !pages.length} onClick={() => confirm(false)}>
        Confirm and index
      </button>
      <button disabled={busy || !pages.length} onClick={() => confirm(true)}>
        Skip corrections and index
      </button>
    </section>
  );
}
