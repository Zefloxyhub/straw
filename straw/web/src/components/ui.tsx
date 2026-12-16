import type { CSSProperties, ReactNode } from "react";

export function Loading() {
  return (
    <div className="loading">
      <span className="spin" />
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function ErrLine({ children }: { children?: ReactNode }) {
  return <div className="errline">{children}</div>;
}

export function Block({
  title,
  note,
  children,
}: {
  title: string;
  note?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="block">
      <div className="block__head">
        <h3>{title}</h3>
        {note ? <div className="block__note">{note}</div> : null}
      </div>
      {children}
    </section>
  );
}

export function Figures({
  cols = 4,
  children,
}: {
  cols?: number;
  children: ReactNode;
}) {
  return (
    <div className="figures" style={{ "--cols": cols } as CSSProperties}>
      {children}
    </div>
  );
}

export function Figure({
  value,
  label,
  dot,
  accent,
}: {
  value: ReactNode;
  label: string;
  dot?: string;
  accent?: boolean;
}) {
  return (
    <div className={"figure" + (accent ? " is-accent" : "")}>
      <div className="figure__val">{value}</div>
      <div className="figure__label">
        {dot ? <span className={"dot " + dot} /> : null}
        {label}
      </div>
    </div>
  );
}

export function Mark({ kind }: { kind: string }) {
  return (
    <span className={"mark " + kind}>
      <span className="tick" />
      {kind}
    </span>
  );
}

export function fmtDate(s: string | null | undefined): string {
  if (!s) return "—";
  const d = new Date(s);
  return isNaN(d.getTime()) ? "—" : d.toLocaleString();
}
