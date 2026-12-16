import { useRef, useState } from "react";
import { api } from "../lib/api";
import { useAsync } from "../lib/useAsync";
import { useToast } from "../components/Toasts";
import { usePageAction } from "../components/PageAction";
import { Block, Empty, Loading, Mark, ErrLine } from "../components/ui";

const FILTERS: Array<{ k: string; label: string }> = [
  { k: "", label: "all" },
  { k: "uploaded", label: "uploaded" },
  { k: "unverified", label: "unverified" },
  { k: "verified", label: "verified" },
  { k: "failed", label: "failed" },
];

export function Accounts() {
  const toast = useToast();
  const [filter, setFilter] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [addErr, setAddErr] = useState("");
  const [csvErr, setCsvErr] = useState("");
  const [busyRow, setBusyRow] = useState<number | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const list = useAsync(() => api.accounts(filter), [filter]);

  usePageAction(
    () => (
      <button
        className="btn"
        onClick={async () => {
          try {
            await api.verifyAll();
            toast.ok("Verification started");
            setTimeout(() => list.reload(), 800);
          } catch (e) {
            toast.fail((e as Error).message);
          }
        }}
      >
        Verify all unverified
      </button>
    ),
    [filter],
  );

  async function addOne(e: React.FormEvent) {
    e.preventDefault();
    setAddErr("");
    try {
      const r = await api.addAccount(email, password);
      toast.ok(`Added ${r.email} → ${r.status}`);
      setEmail("");
      setPassword("");
      list.reload();
    } catch (ex) {
      setAddErr((ex as Error).message);
    }
  }

  async function upload(e: React.FormEvent) {
    e.preventDefault();
    setCsvErr("");
    const f = fileRef.current?.files?.[0];
    if (!f) {
      setCsvErr("Choose a file");
      return;
    }
    try {
      const r = await api.uploadCsv(f);
      toast.ok(
        `${r.total_rows} rows · ${r.accepted_count} accepted · ${r.duplicate_count} dup · ${r.invalid_count} invalid`,
      );
      if (fileRef.current) fileRef.current.value = "";
      list.reload();
    } catch (ex) {
      setCsvErr((ex as Error).message);
    }
  }

  async function verifyRow(id: number) {
    setBusyRow(id);
    try {
      const r = await api.verifyAccount(id);
      toast.ok(`Account → ${r.account.status}`);
      list.reload();
    } catch (ex) {
      toast.fail((ex as Error).message);
    } finally {
      setBusyRow(null);
    }
  }

  return (
    <div className="spread">
      <div className="grid-2">
        <Block title="Add one account" note="Saved as uploaded, then checked and moved to unverified.">
          <form onSubmit={addOne}>
            <label className="field">
              <span>Gmail</span>
              <input
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@gmail.com"
              />
            </label>
            <label className="field">
              <span>Password</span>
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
            <button className="btn btn--primary" type="submit">
              Add account <span className="arrow">→</span>
            </button>
            <ErrLine>{addErr}</ErrLine>
          </form>
        </Block>

        <Block title="Upload CSV" note="Columns: email, password. Rows are counted, then checked.">
          <form onSubmit={upload}>
            <label className="field">
              <span>CSV file</span>
              <input ref={fileRef} type="file" accept=".csv,text/csv" />
            </label>
            <button className="btn btn--primary" type="submit">
              Upload &amp; process <span className="arrow">→</span>
            </button>
            <ErrLine>{csvErr}</ErrLine>
          </form>
        </Block>
      </div>

      <Block
        title="Accounts"
        note={
          <div className="filters">
            {FILTERS.map((f) => (
              <button
                key={f.k}
                className={"chip" + (f.k === filter ? " is-active" : "")}
                onClick={() => setFilter(f.k)}
              >
                {f.label}
              </button>
            ))}
          </div>
        }
      >
        {list.loading ? (
          <Loading />
        ) : list.error ? (
          <ErrLine>{list.error}</ErrLine>
        ) : !list.data || !list.data.items.length ? (
          <Empty>No accounts{filter ? ` with status ${filter}` : ""} yet.</Empty>
        ) : (
          <>
            <table className="ledger">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Email</th>
                  <th>Status</th>
                  <th>Attempts</th>
                  <th>Last error</th>
                  <th className="right">Action</th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((acc) => (
                  <tr key={acc.id}>
                    <td className="col-num">{acc.id}</td>
                    <td className="col-title">{acc.email}</td>
                    <td>
                      <Mark kind={acc.status} />
                    </td>
                    <td className="mono muted">{acc.attempt_count}</td>
                    <td className="muted">{acc.last_error || "—"}</td>
                    <td className="right">
                      {acc.status === "unverified" || acc.status === "failed" ? (
                        <button
                          className="btn btn--sm"
                          disabled={busyRow === acc.id}
                          onClick={() => verifyRow(acc.id)}
                        >
                          {busyRow === acc.id ? <span className="spin" /> : "Verify"}
                        </button>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="ledger__foot">{list.data.total} total</p>
          </>
        )}
      </Block>
    </div>
  );
}
