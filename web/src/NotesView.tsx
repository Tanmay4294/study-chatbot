export type NoteSource = {
  chunk_id: string;
  excerpt: string;
  title: string;
  locator: { page?: number; lines?: number[]; location?: string };
};

type NoteBlock = {
  chunk_ids: string[];
  sources?: NoteSource[];
};

export type NoteDoc = {
  title: string;
  one_line?: (NoteBlock & { text: string }) | null;
  key_points?: (NoteBlock & { text: string })[];
  tables?: (NoteBlock & {
    title: string;
    columns: string[];
    rows: string[][];
  })[];
  terms?: (NoteBlock & { term: string; meaning: string })[];
  steps?: (NoteBlock & { text: string })[];
  formulas?: (NoteBlock & { text: string })[];
  mnemonic?: (NoteBlock & { text: string }) | null;
  exam_tips?: (NoteBlock & { text: string; priority: "High" | "Medium" | "Low" })[];
};

function SourceChips({
  block,
  onOpenSource,
}: {
  block: NoteBlock;
  onOpenSource?: (chunkId: string) => void;
}) {
  const sources: NoteSource[] = block.sources?.length
    ? block.sources
    : (block.chunk_ids || []).map((id) => ({
        chunk_id: id,
        excerpt: "",
        title: "Source",
        locator: {},
      }));
  if (!sources.length) return null;
  return (
    <span className="note-sources">
      {" "}
      {sources.map((s, idx) => {
        const loc = s.locator?.page
          ? `p.${s.locator.page}`
          : s.locator?.location || `${idx + 1}`;
        return onOpenSource ? (
          <button
            key={`${s.chunk_id}-${idx}`}
            type="button"
            className="chip"
            onClick={() => onOpenSource(s.chunk_id)}
            title={s.excerpt}
          >
            {s.title || "Source"} [{loc}]
          </button>
        ) : (
          <span key={`${s.chunk_id}-${idx}`} className="chip" title={s.excerpt}>
            {s.title || "Source"} [{loc}]
          </span>
        );
      })}
    </span>
  );
}

export default function NotesView({
  notes,
  onOpenSource,
}: {
  notes: NoteDoc;
  onOpenSource?: (chunkId: string) => void;
}) {
  return (
    <div className="notes-doc">
      {notes.one_line && (
        <p>
          <strong>Summary:</strong> {notes.one_line.text}
          <SourceChips block={notes.one_line} onOpenSource={onOpenSource} />
        </p>
      )}
      {!!notes.key_points?.length && (
        <section>
          <h4>Key Points</h4>
          <ul>
            {notes.key_points.map((p, i) => (
              <li key={i}>
                {p.text}
                <SourceChips block={p} onOpenSource={onOpenSource} />
              </li>
            ))}
          </ul>
        </section>
      )}
      {!!notes.tables?.length &&
        notes.tables.map((t, i) => (
          <section key={i}>
            <h4>
              {t.title}
              <SourceChips block={t} onOpenSource={onOpenSource} />
            </h4>
            <table>
              <thead>
                <tr>
                  {t.columns.map((c, j) => (
                    <th key={j}>{c}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {t.rows.map((row, r) => (
                  <tr key={r}>
                    {row.map((cell, c) => (
                      <td key={c}>{cell}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        ))}
      {!!notes.terms?.length && (
        <section>
          <h4>Key Terms</h4>
          <dl>
            {notes.terms.map((t, i) => (
              <div key={i}>
                <dt>
                  <strong>{t.term}</strong>
                  <SourceChips block={t} onOpenSource={onOpenSource} />
                </dt>
                <dd>{t.meaning}</dd>
              </div>
            ))}
          </dl>
        </section>
      )}
      {!!notes.steps?.length && (
        <section>
          <h4>Steps</h4>
          <ol>
            {notes.steps.map((s, i) => (
              <li key={i}>
                {s.text}
                <SourceChips block={s} onOpenSource={onOpenSource} />
              </li>
            ))}
          </ol>
        </section>
      )}
      {!!notes.formulas?.length && (
        <section>
          <h4>Formulas</h4>
          <ul>
            {notes.formulas.map((f, i) => (
              <li key={i}>
                <code>{f.text}</code>
                <SourceChips block={f} onOpenSource={onOpenSource} />
              </li>
            ))}
          </ul>
        </section>
      )}
      {notes.mnemonic && (
        <p>
          <strong>Mnemonic:</strong> {notes.mnemonic.text}
          <SourceChips block={notes.mnemonic} onOpenSource={onOpenSource} />
        </p>
      )}
      {!!notes.exam_tips?.length && (
        <section>
          <h4>Exam Tips</h4>
          <ul>
            {notes.exam_tips.map((tip, i) => (
              <li key={i}>
                <span className="chip">{tip.priority}</span> {tip.text}
                <SourceChips block={tip} onOpenSource={onOpenSource} />
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
