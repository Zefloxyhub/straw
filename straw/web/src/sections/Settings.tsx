import { useState } from "react";
import { api } from "../lib/api";
import { useAsync } from "../lib/useAsync";
import type { Admin } from "../lib/types";
import { useToast } from "../components/Toasts";
import { Block, Loading, ErrLine, fmtDate } from "../components/ui";

export function Settings({
  username,
  onUsername,
  onSignOut,
}: {
  username: string;
  onUsername: (u: string) => void;
  onSignOut: () => void;
}) {
  const toast = useToast();
  const admins = useAsync<Admin[]>(() => api.admins(), []);

  const [curPw, setCurPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [pwErr, setPwErr] = useState("");

  const [newUn, setNewUn] = useState("");
  const [unPw, setUnPw] = useState("");
  const [unErr, setUnErr] = useState("");

  const [adUser, setAdUser] = useState("");
  const [adPass, setAdPass] = useState("");
  const [adErr, setAdErr] = useState("");

  async function changePw(e: React.FormEvent) {
    e.preventDefault();
    setPwErr("");
    try {
      await api.changePassword(curPw, newPw);
      toast.ok("Password changed — please sign in again");
      setTimeout(onSignOut, 900);
    } catch (ex) {
      setPwErr((ex as Error).message);
    }
  }

  async function changeUn(e: React.FormEvent) {
    e.preventDefault();
    setUnErr("");
    try {
      await api.changeUsername(newUn, unPw);
      const u = newUn.trim().toLowerCase();
      onUsername(u);
      setNewUn("");
      setUnPw("");
      toast.ok("Username changed");
      admins.reload();
    } catch (ex) {
      setUnErr((ex as Error).message);
    }
  }

  async function addAdmin(e: React.FormEvent) {
    e.preventDefault();
    setAdErr("");
    try {
      await api.addAdmin(adUser, adPass);
      setAdUser("");
      setAdPass("");
      toast.ok("Admin added");
      admins.reload();
    } catch (ex) {
      setAdErr((ex as Error).message);
    }
  }

  async function remove(id: number) {
    try {
      await api.removeAdmin(id);
      toast.ok("Admin removed");
      admins.reload();
    } catch (ex) {
      toast.fail((ex as Error).message);
    }
  }

  return (
    <div className="spread">
      <div className="grid-2">
        <Block title="Change password">
          <form onSubmit={changePw}>
            <label className="field">
              <span>Current password</span>
              <input
                type="password"
                value={curPw}
                onChange={(e) => setCurPw(e.target.value)}
              />
            </label>
            <label className="field">
              <span>New password — min 8</span>
              <input
                type="password"
                value={newPw}
                onChange={(e) => setNewPw(e.target.value)}
              />
            </label>
            <button className="btn btn--primary" type="submit">
              Update password <span className="arrow">→</span>
            </button>
            <ErrLine>{pwErr}</ErrLine>
          </form>
        </Block>

        <Block title="Change username">
          <form onSubmit={changeUn}>
            <label className="field">
              <span>New username</span>
              <input value={newUn} onChange={(e) => setNewUn(e.target.value)} />
            </label>
            <label className="field">
              <span>Confirm with password</span>
              <input
                type="password"
                value={unPw}
                onChange={(e) => setUnPw(e.target.value)}
              />
            </label>
            <button className="btn btn--primary" type="submit">
              Update username <span className="arrow">→</span>
            </button>
            <ErrLine>{unErr}</ErrLine>
          </form>
        </Block>
      </div>

      <Block title="Administrators" note="Add another admin. There is no public sign-up.">
        <form onSubmit={addAdmin} className="fieldrow" style={{ alignItems: "end" }}>
          <label className="field">
            <span>Username</span>
            <input value={adUser} onChange={(e) => setAdUser(e.target.value)} />
          </label>
          <label className="field">
            <span>Password — min 8</span>
            <input
              type="password"
              value={adPass}
              onChange={(e) => setAdPass(e.target.value)}
            />
          </label>
          <div className="field" style={{ display: "flex", alignItems: "end" }}>
            <button className="btn btn--primary" type="submit">
              Add admin <span className="arrow">→</span>
            </button>
          </div>
        </form>
        <ErrLine>{adErr}</ErrLine>

        {admins.loading ? (
          <Loading />
        ) : (
          <table className="ledger" style={{ marginTop: "8px" }}>
            <thead>
              <tr>
                <th>ID</th>
                <th>Username</th>
                <th>Added</th>
                <th className="right"></th>
              </tr>
            </thead>
            <tbody>
              {(admins.data ?? []).map((a) => (
                <tr key={a.id}>
                  <td className="col-num">{a.id}</td>
                  <td className="col-title">
                    {a.username}
                    {a.username === username ? (
                      <span
                        className="kicker"
                        style={{ marginLeft: "12px", color: "var(--accent)" }}
                      >
                        You
                      </span>
                    ) : null}
                  </td>
                  <td className="muted">{fmtDate(a.created_at)}</td>
                  <td className="right">
                    {a.username === username ? null : (
                      <button
                        className="btn btn--sm btn--danger"
                        onClick={() => remove(a.id)}
                      >
                        Remove
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Block>
    </div>
  );
}
