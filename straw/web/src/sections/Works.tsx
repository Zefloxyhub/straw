import { useState } from "react";
import { api } from "../lib/api";
import { useAsync } from "../lib/useAsync";
import type { WorksSummary } from "../lib/types";
import { useToast } from "../components/Toasts";
import { usePageAction } from "../components/PageAction";
import { Block, Empty, Figure, Figures, Loading, Mark, ErrLine, fmtDate } from "../components/ui";

const KINDS: Array<{ k: string; label: string }> = [
  { k: "", label: "all" },
  { k: "album", label: "album" },
  { k: "compilation", label: "compilation" },
  { k: "track", label: "track" },
  { k: "episode", label: "episode" },
];

export function Works() {
  const toast = useToast();
  const [kind, setKind] = useState("");
  const [syncing, setSyncing] = useState(false);

  const summary = useAsync<WorksSummary | null>(
    () => api.worksSummary().catch(() => null),
    [],
  );
  const list = useAsync(() => api.works(kind), [kind]);

  usePageAction(
    () => (
      <button
        className="btn btn--primary"
        disabled={syncing}
        onClick={async () => {
          setSyncing(true);
          try {
            await api.scanWorks();
            toast.ok("Sync started — listing the speaker's works");
            setTimeout(() => {
              summary.reload();
              list.reload();
              setSyncing(false);
            }, 2500);
          } catch (e) {
            toast.fail((e as Error).message);
            setSyncing(false);
          }
        }}
      >
        {syncing ? <span className="spin" /> : "⟳"} Sync now
      </button>
    ),
    [syncing, kind],
  );

  async function remove(id: number) {
    try {
      await api.removeWork(id);
      toast.ok("Removed from our list");
      summary.reload();
      list.reload();
    } catch (e) {
      toast.fail((e as Error).message);
    }
  }
  async function restore(id: number) {
    try {
      await api.restoreWork(id);
      toast.ok("Restored");
      summary.reload();
      list.reload();
    } catch (e) {
      toast.fail((e as Error).message);
    }
  }

  const s = summary.data;

  return (
    <div className="spread">
      <Block
        title="Catalogue summary"
        note={
          s
            ? `Last synced ${fmtDate(s.last_synced)}. ${s.removed} removed from our list.`
            : "Configure a work URL and press Sync."
        }
      >
        {summary.loading ? (
          <Loading />
        ) : !s ? (
          <Empty>No catalogue yet. Set a work URL in Configuration, then Sync.</Empty>
        ) : (
          <>
            <Figures cols={4}>
              <Figure value={s.albums} label="Albums" />
              <Figure value={s.compilations} label="Compilations" />
              <Figure value={s.singles} label="Singles" />
              <Figure value={s.episodes} label="Episodes" />
            </Figures>
            <Figures cols={2}>
              <Figure value={s.album_tracks} label="Album tracks" />
              <Figure value={s.total_tracks} label="Total tracks" accent />
            </Figures>
          </>
        )}
      </Block>

      <Block
        title="Works"
        note={
          <div className="filters">
            {KINDS.map((f) => (
              <button
                key={f.k}
                className={"chip" + (f.k === kind ? " is-active" : "")}
                onClick={() => setKind(f.k)}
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
          <Empty>No works{kind ? ` of kind ${kind}` : ""}.</Empty>
        ) : (
          <>
            <table className="ledger">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Kind</th>
                  <th>Title</th>
                  <th>In album</th>
                  <th>URL</th>
                  <th className="right">Action</th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((w) => (
                  <tr key={w.id} className={w.removed ? "is-removed" : ""}>
                    <td className="col-num">{w.ref_number}</td>
                    <td>
                      <Mark kind={w.kind} />
                    </td>
                    <td className="col-title">{w.title || "—"}</td>
                    <td className="mono muted">{w.parent_id ?? "—"}</td>
                    <td>
                      <a
                        className="linkout"
                        href={w.url}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        open ↗
                      </a>
                    </td>
                    <td className="right">
                      {w.removed ? (
                        <button className="btn btn--sm" onClick={() => restore(w.id)}>
                          Restore
                        </button>
                      ) : (
                        <button
                          className="btn btn--sm btn--danger"
                          onClick={() => remove(w.id)}
                        >
                          Remove
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="ledger__foot">
              {list.data.total} rows — removed shown faded
            </p>
          </>
        )}
      </Block>
    </div>
  );
}
