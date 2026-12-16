import { useState } from "react";
import { api, session } from "../lib/api";

export function Login({ onDone }: { onDone: (username: string) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setBusy(true);
    try {
      const r = await api.login(username, password);
      session.set(r.token, r.username);
      onDone(r.username);
    } catch (ex) {
      setErr((ex as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const year = new Date().getFullYear();

  return (
    <div className="cover">
      <div className="cover__masthead">
        <div className="cover__rule-giant" />
        <div className="cover__folio">
          <span className="kicker">Straw Control</span>
          <span className="kicker">Est. {year}</span>
        </div>
        <h1 className="cover__wordmark">
          STRA<em>W</em>
        </h1>
        <p className="cover__statement">
          Account management, verification and activity — one operator surface,
          under control.
        </p>
      </div>

      <div className="cover__form-wrap">
        <span className="kicker">Access · Operators only</span>
        <form onSubmit={submit}>
          <label className="field">
            <span>Username</span>
            <input
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoFocus
              autoComplete="username"
            />
          </label>
          <label className="field">
            <span>Password</span>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
            />
          </label>
          <button className="btn btn--primary" type="submit" disabled={busy}>
            {busy ? <span className="spin" /> : "Enter"}
            {!busy && <span className="arrow">→</span>}
          </button>
          <div className="errline">{err}</div>
        </form>
        <span className="kicker" style={{ color: "var(--bone-faint)" }}>
          No public sign-up. Credentials are issued by an administrator.
        </span>
      </div>
    </div>
  );
}
