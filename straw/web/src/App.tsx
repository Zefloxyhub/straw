import { useEffect, useMemo, useState, type ReactNode } from "react";
import { api, session, setUnauthorizedHandler } from "./lib/api";
import { useToast } from "./components/Toasts";
import { PageActionProvider } from "./components/PageAction";
import { Login } from "./sections/Login";
import { Overview } from "./sections/Overview";
import { Accounts } from "./sections/Accounts";
import { Works } from "./sections/Works";
import { Tasker } from "./sections/Tasker";
import { Schedule } from "./sections/Schedule";
import { Engine } from "./sections/Engine";
import { Configuration } from "./sections/Configuration";
import { Settings } from "./sections/Settings";

type SectionId =
  | "overview"
  | "accounts"
  | "works"
  | "tasker"
  | "schedule"
  | "engine"
  | "config"
  | "settings";

interface SectionDef {
  id: SectionId;
  num: string;
  label: string;
  title: string;
  lede: string;
}

const SECTIONS: SectionDef[] = [
  { id: "overview", num: "01", label: "Overview", title: "Overview", lede: "The whole operation at a glance — accounts, catalogue and today's rotation." },
  { id: "accounts", num: "02", label: "Accounts", title: "Accounts", lede: "Add, import and verify the managed accounts through their lifecycle." },
  { id: "works", num: "03", label: "Works", title: "Works", lede: "The speaker's catalogue — albums, singles, episodes and their tracks." },
  { id: "tasker", num: "04", label: "Tasker", title: "Tasker", lede: "Share every track across the verified accounts, evenly and without repeats." },
  { id: "schedule", num: "05", label: "Schedule", title: "Schedule", lede: "Who works each day, how they batch, and for how long." },
  { id: "engine", num: "06", label: "Engine", title: "Engine", lede: "Run a day's work live — each account plays its assigned tracks, batch by batch." },
  { id: "config", num: "07", label: "Config", title: "Configuration", lede: "Where to log in, which profile to list, and which account does the listing." },
  { id: "settings", num: "08", label: "Settings", title: "Settings", lede: "Your credentials and the administrators who can reach this surface." },
];

type Auth = "checking" | "out" | "in";

export function App() {
  const [auth, setAuth] = useState<Auth>("checking");
  const [username, setUsername] = useState(session.username);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      session.clear();
      setAuth("out");
    });
  }, []);

  useEffect(() => {
    if (!session.token) {
      setAuth("out");
      return;
    }
    api
      .me()
      .then((me) => {
        setUsername(me.username);
        session.setUsername(me.username);
        setAuth("in");
      })
      .catch(() => {
        session.clear();
        setAuth("out");
      });
  }, []);

  if (auth === "checking") {
    return (
      <div className="loading" style={{ height: "100vh", alignItems: "center" }}>
        <span className="spin" />
      </div>
    );
  }

  if (auth === "out") {
    return (
      <Login
        onDone={(u) => {
          setUsername(u);
          setAuth("in");
        }}
      />
    );
  }

  return (
    <Shell
      username={username}
      onUsername={(u) => {
        setUsername(u);
        session.setUsername(u);
      }}
      onSignOut={() => {
        api.logout();
        session.clear();
        setAuth("out");
      }}
    />
  );
}

function Shell({
  username,
  onUsername,
  onSignOut,
}: {
  username: string;
  onUsername: (u: string) => void;
  onSignOut: () => void;
}) {
  const [current, setCurrent] = useState<SectionId>("overview");
  const [action, setAction] = useState<ReactNode>(null);
  const toast = useToast();

  const def = useMemo(
    () => SECTIONS.find((s) => s.id === current)!,
    [current],
  );

  const folioDate = useMemo(
    () =>
      new Date().toLocaleDateString(undefined, {
        year: "numeric",
        month: "short",
        day: "2-digit",
      }),
    [],
  );

  // Each section registers/clears its own header action via usePageAction;
  // the unmount cleanup (section subtree is keyed on `current`) clears it.
  let body: ReactNode = null;
  switch (current) {
    case "overview":
      body = <Overview />;
      break;
    case "accounts":
      body = <Accounts />;
      break;
    case "works":
      body = <Works />;
      break;
    case "tasker":
      body = <Tasker />;
      break;
    case "schedule":
      body = <Schedule />;
      break;
    case "engine":
      body = <Engine />;
      break;
    case "config":
      body = <Configuration />;
      break;
    case "settings":
      body = (
        <Settings
          username={username}
          onUsername={onUsername}
          onSignOut={() => {
            toast.ok("Signed out");
            onSignOut();
          }}
        />
      );
      break;
  }

  return (
    <div className="shell">
      <aside className="index">
        <div className="index__brand">
          <h1>Straw</h1>
          <span />
        </div>
        <nav className="index__nav">
          {SECTIONS.map((s) => (
            <button
              key={s.id}
              className={"navitem" + (s.id === current ? " is-active" : "")}
              onClick={() => setCurrent(s.id)}
            >
              <span className="navitem__num">{s.num}</span>
              <span className="navitem__label">{s.label}</span>
            </button>
          ))}
        </nav>
        <div className="index__who">
          <div className="index__who-name">
            {username}
            <small>Signed in</small>
          </div>
          <button className="signout" onClick={onSignOut}>
            Sign out
          </button>
        </div>
      </aside>

      <main className="main">
        <div className="folio">
          <span className="kicker">Straw Control</span>
          <span className="kicker">{folioDate}</span>
        </div>
        <header className="pagehead">
          <div className="pagehead__num">{def.num}</div>
          <div className="pagehead__title">
            <h2>{def.title}</h2>
            <p>{def.lede}</p>
          </div>
          <div className="pagehead__action">{action}</div>
        </header>
        <div className="page" key={current}>
          <PageActionProvider value={setAction}>{body}</PageActionProvider>
        </div>
      </main>
    </div>
  );
}
