import {
  createContext,
  useContext,
  useState,
  useEffect,
  FormEvent,
} from "react";
import { createRoot } from "react-dom/client";
import {
  BrowserRouter,
  Routes,
  Route,
  Navigate,
  Link,
  NavLink,
  useParams,
} from "react-router-dom";
import { api, ensureCsrf } from "./api";
import { Button } from "./components/Button";
import "./style.css";
import Library from "./Library";
import Studio from "./Studio";
import Audio from "./Audio";
import Chat from "./Chat";
import Revision from "./Revision";
import Practice from "./Practice";
import Research from "./Research";

type User = { id: string; email: string };
type Dashboard = {
  recent_uploads: unknown[];
  saved_content: unknown[];
  study_activity: unknown[];
};
const Auth = createContext<{
  user: User | null;
  setUser: (u: User | null) => void;
}>({ user: null, setUser: () => {} });
const sections = [
  "Library",
  "Chat",
  "Revision",
  "Practice",
  "Research",
  "Audio",
  "Studio",
];
const empty = [
  "Your document library is empty.",
  "Your conversations will appear here.",
  "Your revision packs will appear here.",
  "Your practice sessions will appear here.",
  "Your research comparisons will appear here.",
];

function Account({ register }: { register: boolean }) {
  const { user, setUser } = useContext(Auth);
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  if (user) return <Navigate to="/" replace />;
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError("");
    const fields = Object.fromEntries(new FormData(e.currentTarget));
    try {
      await ensureCsrf();
      setUser(
        await api<User>(register ? "/auth/register" : "/auth/login", fields),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="auth">
      <form onSubmit={submit}>
        <small>Research Workspace</small>
        <h1>{register ? "Create an account" : "Welcome back"}</h1>
        <label>
          Email
          <input name="email" type="email" autoComplete="email" required />
        </label>
        <label>
          Password
          <input
            name="password"
            type="password"
            minLength={10}
            maxLength={200}
            autoComplete={register ? "new-password" : "current-password"}
            required
          />
        </label>
        {register && <p>Use at least 10 characters.</p>}
        <Button disabled={busy}>
          {register ? "Create account" : "Sign in"}
        </Button>
        {error && <p role="alert">{error}</p>}
        <Link to={register ? "/login" : "/register"}>
          {register ? "Already registered? Sign in" : "Create an account"}
        </Link>
      </form>
    </main>
  );
}

function Workspace() {
  const { user, setUser } = useContext(Auth);
  const { area } = useParams();
  const [data, setData] = useState<Dashboard>(),
    [error, setError] = useState("");
  useEffect(() => {
    if (user)
      api<Dashboard>("/me/dashboard")
        .then(setData)
        .catch((e) => setError(e.message));
  }, [user]);
  if (!user) return <Navigate to="/login" replace />;
  const selected = sections.find((s) => s.toLowerCase() === area);
  if (area && !selected) return <Navigate to="/" replace />;
  async function logout() {
    try {
      await api("/auth/logout", {});
      setUser(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  return (
    <div className="workspace">
      <nav>
        <Link to="/">
          <small>Research Workspace</small>
        </Link>
        {sections.map((s) => (
          <NavLink key={s} to={"/" + s.toLowerCase()}>
            {s}
          </NavLink>
        ))}
        <footer>
          {user.email}
          <Button variant="secondary" onClick={logout}>
            Sign out
          </Button>
        </footer>
      </nav>
      <main>
        <small>Private workspace</small>
        <h1>{selected ?? "Your dashboard"}</h1>
        {error && <p role="alert">{error}</p>}
        {selected === "Library" ? (
          <Library />
        ) : selected === "Studio" ? (
          <Studio />
        ) : selected === "Audio" ? (
          <Audio />
        ) : selected === "Research" ? (
          <Research />
        ) : selected === "Practice" ? (
          <Practice />
        ) : selected === "Revision" ? (
          <Revision />
        ) : selected === "Chat" ? (
          <Chat />
        ) : selected ? (
          <article>{empty[sections.indexOf(selected)]}</article>
        ) : data ? (
          <div>
            {Object.entries({
              "Recent uploads": data.recent_uploads,
              "Saved content": data.saved_content,
              "Study activity": data.study_activity,
            }).map(([label, items]) => (
              <article key={label}>
                <h2>{label}</h2>
                <p>{items.length} items</p>
              </article>
            ))}
          </div>
        ) : (
          !error && <p>Loading dashboard…</p>
        )}
      </main>
      <aside>
        <h2>Sources</h2>
        <div id="source-preview">
          {selected !== "Library" &&
            selected !== "Chat" &&
            selected !== "Research" && (
              <p>Select a document to see its sources here.</p>
            )}
        </div>
      </aside>
    </div>
  );
}
function App() {
  const [user, setUser] = useState<User | null>(null),
    [ready, setReady] = useState(false);
  useEffect(() => {
    api<User>("/auth/me")
      .then(setUser)
      .finally(() => setReady(true))
      .catch(() => {});
  }, []);
  if (!ready) return <main>Opening workspace…</main>;
  return (
    <Auth.Provider value={{ user, setUser }}>
      <Routes>
        <Route
          path="/login"
          element={<Account key="login" register={false} />}
        />
        <Route path="/register" element={<Account key="register" register />} />
        <Route path="/:area?" element={<Workspace />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Auth.Provider>
  );
}
createRoot(document.getElementById("root")!).render(
  <BrowserRouter>
    <App />
  </BrowserRouter>,
);
