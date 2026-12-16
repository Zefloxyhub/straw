import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useAsync } from "../lib/useAsync";
import type { Config, DayPlan } from "../lib/types";
import { useToast } from "../components/Toasts";
import { Block, Loading, ErrLine } from "../components/ui";
import { Timeline } from "../components/Timeline";

type NumKey =
  | "workers_per_day"
  | "batch_size"
  | "batch_interval_minutes"
  | "account_work_minutes"
  | "batch_work_minutes"
  | "day_work_minutes";

const FIELDS: Array<{ key: NumKey; label: string; min: number }> = [
  { key: "workers_per_day", label: "Workers per day", min: 0 },
  { key: "batch_size", label: "Batch size (run together)", min: 1 },
  { key: "batch_interval_minutes", label: "Interval between batches (min)", min: 0 },
  { key: "account_work_minutes", label: "Each account works (min)", min: 0 },
  { key: "batch_work_minutes", label: "Each batch works (min)", min: 0 },
  { key: "day_work_minutes", label: "Whole day lasts (min)", min: 0 },
];

export function Schedule() {
  const toast = useToast();
  const cfg = useAsync<Config>(() => api.config(), []);
  const [form, setForm] = useState<Record<NumKey, number> | null>(null);
  const [saveErr, setSaveErr] = useState("");
  const preview = useAsync<DayPlan[]>(() => api.schedule(7), []);

  useEffect(() => {
    if (cfg.data && !form) {
      setForm({
        workers_per_day: cfg.data.workers_per_day,
        batch_size: cfg.data.batch_size,
        batch_interval_minutes: cfg.data.batch_interval_minutes,
        account_work_minutes: cfg.data.account_work_minutes,
        batch_work_minutes: cfg.data.batch_work_minutes,
        day_work_minutes: cfg.data.day_work_minutes,
      });
    }
  }, [cfg.data, form]);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!form) return;
    setSaveErr("");
    try {
      await api.saveConfig(form);
      toast.ok("Schedule saved");
      preview.reload();
    } catch (ex) {
      setSaveErr((ex as Error).message);
    }
  }

  if (cfg.loading || !form) return <Loading />;
  if (cfg.error) return <ErrLine>{cfg.error}</ErrLine>;

  return (
    <div className="spread">
      <Block
        title="Rotation &amp; timing"
        note="How many verified accounts work each day, how they batch, and for how long."
      >
        <form onSubmit={save}>
          <div className="fieldrow">
            {FIELDS.map((f) => (
              <label className="field" key={f.key}>
                <span>{f.label}</span>
                <input
                  type="number"
                  min={f.min}
                  value={form[f.key]}
                  onChange={(e) =>
                    setForm({ ...form, [f.key]: Number(e.target.value) })
                  }
                />
              </label>
            ))}
          </div>
          <button className="btn btn--primary" type="submit">
            Save schedule <span className="arrow">→</span>
          </button>
          <ErrLine>{saveErr}</ErrLine>
        </form>
      </Block>

      <Block
        title="7-day preview"
        note="Which accounts run, and when, over the coming days."
      >
        {preview.loading ? (
          <Loading />
        ) : preview.error ? (
          <ErrLine>{preview.error}</ErrLine>
        ) : (
          <div>
            {(preview.data ?? []).map((d) => (
              <div className="day" key={d.day_index}>
                <div className="day__head">
                  <span className="day__label">Day {d.day_index}</span>
                  <span className="day__accts">
                    {d.account_ids.length
                      ? "accounts " + d.account_ids.join(", ")
                      : "no workers"}
                  </span>
                </div>
                {d.account_ids.length ? <Timeline day={d} /> : null}
              </div>
            ))}
          </div>
        )}
      </Block>
    </div>
  );
}
