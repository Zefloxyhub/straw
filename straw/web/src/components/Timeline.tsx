import type { DayPlan } from "../lib/types";

export function Timeline({ day }: { day: DayPlan }) {
  if (!day.account_ids.length) {
    return (
      <div className="empty">
        No accounts scheduled — set workers per day.
      </div>
    );
  }
  return (
    <>
      <div className="timeline">
        {day.batches.map((b) => (
          <div className="tl" key={b.index}>
            <span className="tl__when">
              {b.start_offset_minutes}–{b.end_offset_minutes}m
            </span>
            <span className="tl__batch">Batch {b.index + 1}</span>
            <span className="tl__accts">
              accounts {b.account_ids.join(", ")}
            </span>
          </div>
        ))}
      </div>
      {day.exceeds_day_limit ? (
        <p className="warnline">
          ⚠ Batches run past the day limit ({day.day_work_minutes}m).
        </p>
      ) : null}
    </>
  );
}
