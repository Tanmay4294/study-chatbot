import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "./api";

type Pack = { id: string; title: string; status: string };
type Quiz = {
  id: string;
  title: string;
  count: number;
  shortfall: string | null;
};
type Question = {
  id: string;
  prompt: string;
  kind: string;
  topic: string;
  difficulty: string;
  marks: number | null;
  options: string[];
};
type Ref = { chunk_id: string; title: string; location: string; text: string };
type ResponseItem = {
  question_id: string;
  prompt: string;
  topic: string;
  response: string;
  correct: boolean;
  feedback: {
    answer?: string;
    accuracy?: number;
    keywords_found?: string[];
    missing_concepts?: string[];
    clarity?: number;
    improvements?: string[];
    sample_answer?: string;
  };
  excerpts: Ref[];
};
type Result = {
  attempt_id: string;
  score: number;
  total: number;
  answers: ResponseItem[];
};
type Attempt = {
  id: string;
  title: string;
  started_at: string;
  deadline_at: string;
  submitted_at: string | null;
  score: number | null;
  total: number;
};
type Card = {
  id: string;
  question: string;
  answer: string;
  difficulty: string;
  due_at: string;
  excerpts: string[];
};
type Topic = {
  topic: string;
  accuracy: number;
  answered: number;
  last_seen: string;
  weak: boolean;
  sources: Ref[];
};
type Analytics = {
  topics: Topic[];
  attempts: Attempt[];
  cards_due: number;
  reviews: {
    card_id: string;
    rating: string;
    reviewed_at: string;
    due_at: string;
  }[];
};
type Active = {
  attempt_id: string;
  deadline_at: string;
  questions: Question[];
  submission_id: string;
};
function submissionId(attempt: string) {
  const key = "quiz-submission:" + attempt;
  const existing = sessionStorage.getItem(key);
  if (existing) return existing;
  const id = crypto.randomUUID();
  sessionStorage.setItem(key, id);
  return id;
}

export default function Practice() {
  const [packs, setPacks] = useState<Pack[]>([]),
    [quizzes, setQuizzes] = useState<Quiz[]>([]),
    [cards, setCards] = useState<Card[]>([]),
    [analytics, setAnalytics] = useState<Analytics>();
  const [packsLoaded, setPacksLoaded] = useState(false);
  const [pack, setPack] = useState(""),
    [count, setCount] = useState(10),
    [difficulty, setDifficulty] = useState("medium"),
    [minutes, setMinutes] = useState(30);
  const [active, setActive] = useState<Active>(),
    [responses, setResponses] = useState<Record<string, string>>({}),
    [result, setResult] = useState<Result>(),
    [notice, setNotice] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [now, setNow] = useState(Date.now()),
    [reviewIds, setReviewIds] = useState<Record<string, string>>({});
  async function load() {
    try {
      const [p, q, c, a] = await Promise.all([
        api<Pack[]>("/packs"),
        api<Quiz[]>("/quizzes"),
        api<Card[]>("/cards/due"),
        api<Analytics>("/analytics"),
      ]);
      setPacks(p.filter((x) => x.status === "ready"));
      setPacksLoaded(true);
      setQuizzes(q);
      setCards(c);
      setAnalytics(a);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    load();
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  async function run<T>(fn: () => Promise<T>, after: (value: T) => void) {
    setError("");
    setBusy(true);
    try {
      after(await fn());
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  function create() {
    run(
      () =>
        api<{ id: string; count: number; shortfall: string | null }>(
          "/quizzes",
          { pack_id: pack, count, difficulty },
        ),
      (r) =>
        setNotice(
          r.shortfall || "Quiz generated with " + r.count + " questions.",
        ),
    );
  }
  function start(id: string) {
    run(
      () =>
        api<Omit<Active, "submission_id">>("/quizzes/" + id + "/start", {
          minutes,
        }),
      (r) => {
        setActive({ ...r, submission_id: submissionId(r.attempt_id) });
        setResponses({});
        setResult(undefined);
        setNotice("");
      },
    );
  }
  function submit() {
    if (!active) return;
    run(
      () =>
        api<Result>("/attempts/" + active.attempt_id + "/submit", {
          submission_id: active.submission_id,
          answers: active.questions.map((q) => ({
            question_id: q.id,
            response: responses[q.id] || "",
          })),
        }),
      (r) => {
        setResult(r);
        setActive(undefined);
      },
    );
  }
  function rate(card: Card, rating: string) {
    const id = reviewIds[card.id] || crypto.randomUUID();
    setReviewIds((v) => ({ ...v, [card.id]: id }));
    run(
      () =>
        api<{ due_at: string }>("/cards/" + card.id + "/review", {
          submission_id: id,
          rating,
        }),
      (r) => {
        setNotice("Next review: " + new Date(r.due_at).toLocaleString());
        setReviewIds((v) => {
          const copy = { ...v };
          delete copy[card.id];
          return copy;
        });
      },
    );
  }
  const seconds = active
    ? Math.max(0, Math.ceil((Date.parse(active.deadline_at) - now) / 1000))
    : 0;
  return (
    <section className="practice">
      <h2>Generate a quiz</h2>
      {packsLoaded && !packs.length && (
        <p>Practice needs a ready revision pack. <Link to="/revision">Create or retry a pack in Revision</Link>.</p>
      )}
      <label>
        Revision pack
        <select value={pack} onChange={(e) => setPack(e.target.value)}>
          <option value="">Select a ready pack</option>
          {packs.map((p) => (
            <option key={p.id} value={p.id}>
              {p.title}
            </option>
          ))}
        </select>
      </label>
      <label>
        Questions
        <select
          value={count}
          onChange={(e) => setCount(Number(e.target.value))}
        >
          {[10, 20, 50].map((n) => (
            <option key={n}>{n}</option>
          ))}
        </select>
      </label>
      <label>
        Difficulty
        <select
          value={difficulty}
          onChange={(e) => setDifficulty(e.target.value)}
        >
          {["easy", "medium", "hard"].map((x) => (
            <option key={x}>{x}</option>
          ))}
        </select>
      </label>
      <button disabled={!pack || busy} onClick={create}>
        Generate questions
      </button>
      {notice && <p role="status">{notice}</p>}
      {error && <p role="alert">{error}</p>}
      <h2>Practice tests and mock exams</h2>
      {analytics?.attempts
        .filter((a) => !a.submitted_at)
        .map((a) => (
          <article key={a.id}>
            {a.title} · Deadline {new Date(a.deadline_at).toLocaleString()}{" "}
            <button
              disabled={busy || !!active}
              onClick={() =>
                run(
                  () => api<Omit<Active, "submission_id">>("/attempts/" + a.id),
                  (r) => {
                    setActive({
                      ...r,
                      submission_id: submissionId(r.attempt_id),
                    });
                    setResponses({});
                    setResult(undefined);
                  },
                )
              }
            >
              Resume test
            </button>
          </article>
        ))}
      <label>
        Time limit in minutes
        <input
          type="number"
          min={1}
          max={240}
          value={minutes}
          onChange={(e) => setMinutes(Number(e.target.value))}
        />
      </label>
      {quizzes.map((q) => (
        <article key={q.id}>
          <strong>{q.title}</strong> · {q.count} questions
          {q.shortfall && <p>{q.shortfall}</p>}
          <button
            disabled={busy || !!active || !q.count}
            onClick={() => start(q.id)}
          >
            Start timed test
          </button>
        </article>
      ))}
      {active && (
        <section>
          <h2>Timed test</h2>
          <p role="timer">
            Time remaining {Math.floor(seconds / 60)}:
            {String(seconds % 60).padStart(2, "0")}
          </p>
          {active.questions.map((q, i) => (
            <article key={q.id}>
              <p>
                {i + 1}. {q.prompt}
              </p>
              <small>
                {q.topic} · {q.difficulty}{" "}
                {q.marks !== null && `· ${q.marks} marks`}
              </small>
              {q.kind === "mcq" ? (
                q.options.map((o, n) => (
                  <label key={n}>
                    <input
                      type="radio"
                      name={q.id}
                      checked={responses[q.id] === String(n)}
                      onChange={() =>
                        setResponses((v) => ({ ...v, [q.id]: String(n) }))
                      }
                    />
                    {o}
                  </label>
                ))
              ) : q.kind === "true_false" ? (
                ["true", "false"].map((v) => (
                  <label key={v}>
                    <input
                      type="radio"
                      name={q.id}
                      checked={responses[q.id] === v}
                      onChange={() =>
                        setResponses((x) => ({ ...x, [q.id]: v }))
                      }
                    />
                    {v}
                  </label>
                ))
              ) : (
                <textarea
                  aria-label={"Answer " + (i + 1)}
                  value={responses[q.id] || ""}
                  onChange={(e) =>
                    setResponses((v) => ({ ...v, [q.id]: e.target.value }))
                  }
                />
              )}
            </article>
          ))}
          <button disabled={busy} onClick={submit}>
            Submit test
          </button>
        </section>
      )}
      {result && (
        <section>
          <h2>
            Score {result.score} / {result.total}
          </h2>
          {result.answers.map((a) => (
            <article key={a.question_id}>
              <h3>{a.prompt}</h3>
              <p>
                {a.correct ? "Correct" : "Review"} · Your answer:{" "}
                {a.response || "(no answer)"}
              </p>
              {a.feedback.answer && <p>Answer: {a.feedback.answer}</p>}
              {a.feedback.accuracy !== undefined && (
                <>
                  <p>
                    Accuracy {a.feedback.accuracy}% · Clarity{" "}
                    {a.feedback.clarity}%
                  </p>
                  <p>
                    Found: {a.feedback.keywords_found?.join(", ") || "None"}
                  </p>
                  <p>
                    Missing: {a.feedback.missing_concepts?.join(", ") || "None"}
                  </p>
                  <p>{a.feedback.improvements?.join(" ")}</p>
                  <p>Sample answer: {a.feedback.sample_answer}</p>
                </>
              )}
              {a.excerpts.map((x) => (
                <details key={x.chunk_id}>
                  <summary>
                    {x.title} · {x.location || "Source passage"}
                  </summary>
                  <p>{x.text}</p>
                  {x.location.startsWith("Page ") && (
                    <a
                      href={"/api/chunks/" + x.chunk_id + "/highlight"}
                      target="_blank"
                      rel="noreferrer"
                    >
                      Open highlighted PDF page
                    </a>
                  )}
                </details>
              ))}
            </article>
          ))}
        </section>
      )}
      <h2>Cards due ({cards.length})</h2>
      {cards.map((c) => (
        <article key={c.id}>
          <details>
            <summary>{c.question}</summary>
            <p>{c.answer}</p>
          </details>
          <p>{c.difficulty}</p>
          {["difficult", "medium", "easy"].map((r) => (
            <button key={r} disabled={busy} onClick={() => rate(c, r)}>
              {r}
            </button>
          ))}
        </article>
      ))}
      <h2>Study analytics</h2>
      <p>{analytics?.cards_due ?? 0} cards due</p>
      <h3>Scores over time</h3>
      {analytics?.attempts
        .filter((a) => a.submitted_at)
        .map((a) => (
          <article key={a.id}>
            <button
              onClick={() =>
                run(() => api<Result>("/attempts/" + a.id), setResult)
              }
            >
              {a.title} · {a.score}/{a.total}
            </button>{" "}
            · {new Date(a.submitted_at!).toLocaleString()}
          </article>
        ))}
      <h3>Topic accuracy and recommended sources</h3>
      {analytics?.topics.map((t) => (
        <article key={t.topic}>
          <strong>{t.topic}</strong> · {Math.round(t.accuracy * 100)}% across{" "}
          {t.answered} answers {t.weak && <strong> · Weak topic</strong>}
          <p>Last seen {new Date(t.last_seen).toLocaleString()}</p>
          {t.sources.map((s) => (
            <details key={s.chunk_id}>
              <summary>
                {s.title} · {s.location || "Source passage"}
              </summary>
              <p>{s.text}</p>
              {s.location.startsWith("Page ") && (
                <a
                  href={"/api/chunks/" + s.chunk_id + "/highlight"}
                  target="_blank"
                  rel="noreferrer"
                >
                  Open highlighted PDF page
                </a>
              )}
            </details>
          ))}
        </article>
      ))}
      <h3>Revision history</h3>
      {analytics?.reviews.map((r, i) => (
        <p key={i}>
          {r.rating} · {new Date(r.reviewed_at).toLocaleString()} · next{" "}
          {new Date(r.due_at).toLocaleString()}
        </p>
      ))}
    </section>
  );
}
