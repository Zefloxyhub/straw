import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { useAsync } from "../lib/useAsync";
import type {
  EnginePlan,
  ExecutionRun,
  ExecutionRunDetail,
} from "../lib/types";
import { useToast } from "../components/Toasts";
import { usePageAction } from "../components/PageAction";
import {
  Block,
  Empty,
  Figure,
  Figures,
  Loading,
  Mark,
  ErrLine,
  fmtDate,
} from "../components/ui";

const LIVE = new Set(["pending", "running"]);

export function Engine() {
  const toast = useToast();
  const [day, setDay] = useState(0);
  const plan = useAsync<EnginePlan>(() => api.enginePlan(day), [day]);
  const runs = useAsync<ExecutionRun[]>(() => api.engineRuns(), []);

  // The run we are following live (its detail is polled while it is working).
  const [openId, setOpenId] = useState<number | null>(null);
  const [detail, setDetail] = useState<ExecutionRunDetail | null>(null);
  const [starting, setStarting] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const load = useCallback(async (id: number) => {
    const d = await api.engineRun(id);
    setDetail(d);
    return d;
  }, []);

  // Poll the open run while it is pending/running; stop once it settles.
  useEffect(() => {
    if (openId == null) return;
    let alive = true;
    const tick = async () => {
      try {
        const d = await load(openId);
        if (!alive) return;
        if (LIVE.has(d.run.status)) {
          timer.current = setTimeout(tick, 1500);
        } else {
          runs.reload();
        }
      } catch {
        /* leave the last good detail on screen */
      }
    };
    tick();
    return () => {
      alive = false;
      if (timer.current) clearTimeout(timer.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openId]);

  async function runDay() {
    setStarting(true);
    try {
      const d = await api.startEngineRun(day);
      setDetail(d);
      setOpenId(d.run.id);
      toast.ok(`Run No. ${d.run.id} started`);
    } catch (e) {
      toast.fail((e as Error).message);
    } finally {
      setStarting(false);
    }
  }

  usePageAction(
    () => (
      <button className="btn btn--primary" disabled={starting} onClick={runDay}>
        {starting ? "Starting…" : "Run the day"} <span className="arrow">→</span>
      </button>
    ),
    [starting, day],
  );

  async function stop() {
    if (openId == null) return;
    try {
      await api.stopEngineRun(openId);
      toast.ok("Stopping after the current track…");
      load(openId);
    } catch (e) {
      toast.fail((e as Error).message);
    }
  }

  return (
    <div className="spread">
      <Block
        title="Today's work"
        note="The accounts on rotation and the tracks the tasker assigned them. Press “Run the day” to play them, batch by batch."
      >
        <div className="dayctl">
          <label className="field field--inline">
            <span>Day</span>
            <input
              type="number"
              min={0}
              value={day}
              onChange={(e) => setDay(Math.max(0, Number(e.target.value)))}
            />
          </label>
        </div>

        {plan.loading ? (
          <Loading />
        ) : plan.error ? (
          <ErrLine>{plan.error}</ErrLine>
        ) : !plan.data || !plan.data.batches.length ? (
          <Empty>
            No accounts are scheduled for day {day}. Set “workers per day” on the
            Schedule, and build an assignment in the Tasker.
          </Empty>
        ) : (
          <>
            <Figures cols={3}>
              <Figure value={plan.data.working_accounts} label="Accounts working" />
              <Figure value={plan.data.total_tracks} label="Tracks to play" accent />
              <Figure value={plan.data.batches.length} label="Batches" />
            </Figures>
            <div className="batches">
              {plan.data.batches.map((b) => (
                <div className="batch" key={b.batch_index}>
                  <div className="batch__head">
                    Batch {b.batch_index + 1}
                    <small>{b.accounts.length} account(s) together</small>
                  </div>
                  {b.accounts.map((a) => (
                    <div className="plan__row" key={a.account_id}>
                      <span className="plan__who">{a.email}</span>
                      <span className="plan__count">{a.track_count} tracks</span>
                      <div className="plan__nums">
                        {a.tracks.map((t) => (
                          <span className="tracknum" key={t.work_item_id} title={t.title}>
                            #{t.ref_number}
                          </span>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              ))}
            </div>
          </>
        )}
      </Block>

      {detail ? (
        <LiveRun detail={detail} onStop={stop} onReload={() => openId && load(openId)} />
      ) : null}

      <Block title="Run history" note="Every day the engine has worked.">
        {runs.loading ? (
          <Loading />
        ) : runs.error ? (
          <ErrLine>{runs.error}</ErrLine>
        ) : !runs.data || !runs.data.length ? (
          <Empty>No runs yet.</Empty>
        ) : (
          <table className="ledger">
            <thead>
              <tr>
                <th>Run</th>
                <th>Day</th>
                <th>Status</th>
                <th>Accounts</th>
                <th>Tracks</th>
                <th>Started</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {runs.data.map((r) => (
                <tr key={r.id}>
                  <td className="col-num">No. {r.id}</td>
                  <td className="mono">{r.day_index}</td>
                  <td>
                    <span className="runstatus">
                      <span className={"dot " + r.status} />
                      {r.status}
                    </span>
                  </td>
                  <td className="mono">{r.account_count}</td>
                  <td className="mono">{r.step_count}</td>
                  <td className="muted">{fmtDate(r.started_at ?? r.created_at)}</td>
                  <td className="right">
                    <button
                      className="linkbtn"
                      onClick={() => setOpenId(r.id)}
                    >
                      view →
                    </button>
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

function LiveRun({
  detail,
  onStop,
}: {
  detail: ExecutionRunDetail;
  onStop: () => void;
  onReload: () => void;
}) {
  const { run, batches } = detail;
  const steps = batches.flatMap((b) => b.accounts.flatMap((a) => a.steps));
  const played = steps.filter((s) => s.status === "played").length;
  const failed = steps.filter((s) => s.status === "failed").length;
  const total = steps.length || 1;
  const settled = played + failed + steps.filter((s) => s.status === "skipped").length;
  const pct = Math.round((settled / total) * 100);
  const live = LIVE.has(run.status);

  return (
    <Block
      title={`Run No. ${run.id} — day ${run.day_index}`}
      note={
        <span className="runstatus">
          <span className={"dot " + run.status} />
          {run.status}
          {live ? " · working…" : ` · finished ${fmtDate(run.finished_at)}`}
        </span>
      }
    >
      <div className="runbar">
        <div className="runbar__track">
          <span className="runbar__fill" style={{ width: pct + "%" }} />
        </div>
        <div className="runbar__meta">
          <span>
            {played} played{failed ? ` · ${failed} failed` : ""}
          </span>
          <span className="mono">
            {settled}/{steps.length}
          </span>
        </div>
      </div>

      {live ? (
        <button className="btn btn--ghost" onClick={onStop} style={{ marginBottom: "1.25rem" }}>
          Stop the run
        </button>
      ) : null}

      <div className="batches">
        {batches.map((b) => (
          <div className="batch" key={b.batch_index}>
            <div className="batch__head">
              Batch {b.batch_index + 1}
              <small>
                {b.accounts.reduce((n, a) => n + a.played, 0)} played of{" "}
                {b.accounts.reduce((n, a) => n + a.total, 0)}
              </small>
            </div>
            {b.accounts.map((a) => (
              <div className="acctrun" key={a.account_id}>
                <div className="acctrun__head">
                  <span className="plan__who">{a.email}</span>
                  <span className="plan__count">
                    {a.played}/{a.total} played
                    {a.failed ? ` · ${a.failed} failed` : ""}
                  </span>
                </div>
                <ul className="steps">
                  {a.steps.map((s) => (
                    <li className="step" key={s.id} title={s.error ?? s.url}>
                      <span className="step__ref">#{s.ref_number}</span>
                      <span className="step__title">{s.title || s.url}</span>
                      <Mark kind={s.status} />
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        ))}
      </div>
    </Block>
  );
}
