import { api } from "../lib/api";
import { useAsync } from "../lib/useAsync";
import type { TaskPlan, TaskRunSummary } from "../lib/types";
import { useToast } from "../components/Toasts";
import { usePageAction } from "../components/PageAction";
import { Block, Empty, Loading, ErrLine, fmtDate } from "../components/ui";

interface Bundle {
  runs: TaskRunSummary[];
  plan: TaskPlan | null;
}

export function Tasker() {
  const toast = useToast();
  const data = useAsync<Bundle>(async () => {
    const runs = await api.tasks();
    const plan = runs.length ? await api.taskPlan(runs[0].id) : null;
    return { runs, plan };
  }, []);

  usePageAction(
    () => (
      <button
        className="btn btn--primary"
        onClick={async () => {
          try {
            await api.buildTask();
            toast.ok("Tracks shared across verified accounts");
            data.reload();
          } catch (e) {
            toast.fail((e as Error).message);
          }
        }}
      >
        Build assignment <span className="arrow">→</span>
      </button>
    ),
    [],
  );

  if (data.loading) return <Loading />;
  if (data.error) return <ErrLine>{data.error}</ErrLine>;

  const runs = data.data?.runs ?? [];
  const plan = data.data?.plan ?? null;

  if (!runs.length || !plan) {
    return (
      <Empty>
        No task runs yet. Press “Build assignment” to share tracks across the
        verified accounts.
      </Empty>
    );
  }

  return (
    <div className="spread">
      <Block
        title={`Latest run — No. ${plan.run.id}`}
        note={`${plan.run.track_count} tracks across ${plan.run.account_count} account(s), ${plan.run.per_account} each. ${fmtDate(plan.run.created_at)}`}
      >
        <div className="plan">
          {plan.accounts.map((p) => (
            <div className="plan__row" key={p.email}>
              <span className="plan__who">{p.email}</span>
              <span className="plan__count">{p.track_count} tracks</span>
              <div className="plan__nums">
                {p.tracks.map((t, i) => (
                  <span className="tracknum" key={i} title={t.title ?? ""}>
                    #{t.ref_number}
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>
      </Block>

      <Block title="History">
        <table className="ledger">
          <thead>
            <tr>
              <th>Run</th>
              <th>Tracks</th>
              <th>Accounts</th>
              <th>Per account</th>
              <th>When</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((r) => (
              <tr key={r.id}>
                <td className="col-num">No. {r.id}</td>
                <td className="mono">{r.track_count}</td>
                <td className="mono">{r.account_count}</td>
                <td className="mono">{r.per_account}</td>
                <td className="muted">{fmtDate(r.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Block>
    </div>
  );
}
