import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useAsync } from "../lib/useAsync";
import type { AccountList, Config } from "../lib/types";
import { useToast } from "../components/Toasts";
import { Block, Loading, ErrLine } from "../components/ui";

interface Bundle {
  cfg: Config;
  verified: AccountList;
}

export function Configuration() {
  const toast = useToast();
  const data = useAsync<Bundle>(async () => {
    const [cfg, verified] = await Promise.all([
      api.config(),
      api.accounts("verified"),
    ]);
    return { cfg, verified };
  }, []);

  const [auth, setAuth] = useState("");
  const [work, setWork] = useState("");
  const [acct, setAcct] = useState("");
  const [saveErr, setSaveErr] = useState("");
  const [ready, setReady] = useState(false);

  useEffect(() => {
    if (data.data && !ready) {
      setAuth(data.data.cfg.auth_url);
      setWork(data.data.cfg.work_url);
      setAcct(data.data.cfg.worker_account_id);
      setReady(true);
    }
  }, [data.data, ready]);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setSaveErr("");
    try {
      await api.saveConfig({
        auth_url: auth,
        work_url: work,
        worker_account_id: acct,
      });
      toast.ok("Configuration saved");
    } catch (ex) {
      setSaveErr((ex as Error).message);
    }
  }

  if (data.loading || !ready) return <Loading />;
  if (data.error || !data.data) return <ErrLine>{data.error}</ErrLine>;

  return (
    <div className="spread">
      <Block
        title="Platform &amp; worker"
        note="Where to log in, which profile to list, and which verified account the worker uses."
      >
        <form onSubmit={save} style={{ maxWidth: "640px" }}>
          <label className="field">
            <span>Auth URL — login page</span>
            <input
              value={auth}
              onChange={(e) => setAuth(e.target.value)}
              placeholder="https://…/login"
            />
          </label>
          <label className="field">
            <span>Work URL — speaker profile</span>
            <input
              value={work}
              onChange={(e) => setWork(e.target.value)}
              placeholder="https://…/speaker/…"
            />
          </label>
          <label className="field">
            <span>Worker account — for listing works</span>
            <select value={acct} onChange={(e) => setAcct(e.target.value)}>
              <option value="">— earliest verified (auto) —</option>
              {data.data.verified.items.map((a) => (
                <option key={a.id} value={String(a.id)}>
                  No. {a.id} · {a.email}
                </option>
              ))}
            </select>
          </label>
          <button className="btn btn--primary" type="submit">
            Save configuration <span className="arrow">→</span>
          </button>
          <ErrLine>{saveErr}</ErrLine>
        </form>
      </Block>
    </div>
  );
}
