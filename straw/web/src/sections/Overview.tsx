import { api } from "../lib/api";
import { useAsync } from "../lib/useAsync";
import type { AccountOverview, DayPlan, WorksSummary } from "../lib/types";
import { Block, Figure, Figures, Loading, ErrLine, fmtDate } from "../components/ui";
import { Timeline } from "../components/Timeline";

interface Bundle {
  acc: AccountOverview;
  works: WorksSummary | null;
  day: DayPlan | null;
}

export function Overview() {
  const { data, loading, error } = useAsync<Bundle>(async () => {
    const [acc, works, day] = await Promise.all([
      api.accountsOverview(),
      api.worksSummary().catch(() => null),
      api.day(0).catch(() => null),
    ]);
    return { acc, works, day };
  });

  if (loading) return <Loading />;
  if (error || !data) return <ErrLine>{error}</ErrLine>;

  const a = data.acc.accounts;
  const works = data.works;
  const day = data.day;

  return (
    <div className="spread">
      <Block title="Accounts" note="Where every managed account stands right now.">
        <Figures cols={4}>
          <Figure value={a.uploaded ?? 0} label="Uploaded" dot="uploaded" />
          <Figure value={a.unverified ?? 0} label="Unverified" dot="unverified" />
          <Figure value={a.verified ?? 0} label="Verified" dot="verified" />
          <Figure value={a.failed ?? 0} label="Failed" dot="failed" accent={!!a.failed} />
        </Figures>
      </Block>

      {works ? (
        <Block
          title="Works catalogue"
          note={`Last synced ${fmtDate(works.last_synced)}.`}
        >
          <Figures cols={4}>
            <Figure value={works.albums} label="Albums" />
            <Figure value={works.singles} label="Singles" />
            <Figure value={works.album_tracks} label="Album tracks" />
            <Figure value={works.total_tracks} label="Total tracks" accent />
          </Figures>
        </Block>
      ) : null}

      {day ? (
        <Block
          title="Today's rotation"
          note={`${day.workers_per_day} account(s) scheduled, in batches of ${day.batch_size}.`}
        >
          <Timeline day={day} />
        </Block>
      ) : null}
    </div>
  );
}
