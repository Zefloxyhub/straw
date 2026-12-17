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

interface Play {
  play_selector: string;
  play_played_state_selector: string;
  play_pause_selector: string;
  play_like_selector: string;
  play_favourite_selector: string;
  play_follow_selector: string;
  play_dwell_seconds: number;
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
  const [play, setPlay] = useState<Play | null>(null);
  const [playErr, setPlayErr] = useState("");
  const [ready, setReady] = useState(false);

  useEffect(() => {
    if (data.data && !ready) {
      const c = data.data.cfg;
      setAuth(c.auth_url);
      setWork(c.work_url);
      setAcct(c.worker_account_id);
      setPlay({
        play_selector: c.play_selector,
        play_played_state_selector: c.play_played_state_selector,
        play_pause_selector: c.play_pause_selector,
        play_like_selector: c.play_like_selector,
        play_favourite_selector: c.play_favourite_selector,
        play_follow_selector: c.play_follow_selector,
        play_dwell_seconds: c.play_dwell_seconds,
      });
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

  async function savePlay(e: React.FormEvent) {
    e.preventDefault();
    if (!play) return;
    setPlayErr("");
    try {
      await api.saveConfig(play);
      toast.ok("Playback configuration saved");
    } catch (ex) {
      setPlayErr((ex as Error).message);
    }
  }

  if (data.loading || !ready || !play) return <Loading />;
  if (data.error || !data.data) return <ErrLine>{data.error}</ErrLine>;

  const PLAY_FIELDS: Array<{
    key: keyof Omit<Play, "play_dwell_seconds">;
    label: string;
    placeholder: string;
    required?: boolean;
  }> = [
    {
      key: "play_selector",
      label: "Play button",
      placeholder: 'button[aria-label="Play"]',
      required: true,
    },
    {
      key: "play_played_state_selector",
      label: "Played-state element — proves playback started",
      placeholder: 'button[aria-label="Pause"]',
      required: true,
    },
    {
      key: "play_pause_selector",
      label: "Pause button (optional)",
      placeholder: 'button[aria-label="Pause"]',
    },
    {
      key: "play_like_selector",
      label: "Like button (optional)",
      placeholder: 'button[aria-label="Like"]',
    },
    {
      key: "play_favourite_selector",
      label: "Favourite button (optional)",
      placeholder: 'button[aria-label="Favourite"]',
    },
    {
      key: "play_follow_selector",
      label: "Follow button (optional)",
      placeholder: 'button[aria-label="Follow"]',
    },
  ];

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

      <Block
        title="Playback — execution engine"
        note="CSS selectors for the platform's own web player. The engine clicks Play, lets a track run for the dwell, then confirms it by the played-state element. Until the first two are set, starting a run is refused."
      >
        <form onSubmit={savePlay} style={{ maxWidth: "640px" }}>
          {PLAY_FIELDS.map((f) => (
            <label className="field" key={f.key}>
              <span>
                {f.label}
                {f.required ? <em className="req"> · required</em> : null}
              </span>
              <input
                value={play[f.key]}
                onChange={(e) => setPlay({ ...play, [f.key]: e.target.value })}
                placeholder={f.placeholder}
                spellCheck={false}
              />
            </label>
          ))}
          <label className="field" style={{ maxWidth: "260px" }}>
            <span>Dwell — seconds a track plays</span>
            <input
              type="number"
              min={0}
              value={play.play_dwell_seconds}
              onChange={(e) =>
                setPlay({
                  ...play,
                  play_dwell_seconds: Math.max(0, Number(e.target.value)),
                })
              }
            />
          </label>
          <button className="btn btn--primary" type="submit">
            Save playback <span className="arrow">→</span>
          </button>
          <ErrLine>{playErr}</ErrLine>
        </form>
      </Block>
    </div>
  );
}
