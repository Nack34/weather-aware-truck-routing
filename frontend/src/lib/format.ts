export function fmtDuration(seconds: number): string {
  const mins = Math.round(seconds / 60);
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  if (h >= 24) {
    const d = Math.floor(h / 24);
    return `${d}d ${h % 24}h ${String(m).padStart(2, "0")}m`;
  }
  return h ? `${h}h ${String(m).padStart(2, "0")}m` : `${m}m`;
}

const timeFmt = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
const dayTimeFmt = new Intl.DateTimeFormat(undefined, {
  weekday: "short",
  hour: "numeric",
  minute: "2-digit",
});
const fullFmt = new Intl.DateTimeFormat(undefined, {
  weekday: "short",
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
  timeZoneName: "short",
});

export const fmtTime = (iso: string | Date) => timeFmt.format(new Date(iso));
export const fmtDayTime = (iso: string | Date) => dayTimeFmt.format(new Date(iso));
export const fmtFull = (iso: string | Date) => fullFmt.format(new Date(iso));

export const fmtMiles = (mi: number) => `${Math.round(mi).toLocaleString()} mi`;
export const fmtLb = (lb: number) => `${Math.round(lb).toLocaleString()} lb`;

export function fmtNum(v: number | null | undefined, digits = 0): string {
  return v == null ? "—" : v.toFixed(digits);
}

/** Value for <input type="datetime-local"> in the browser's timezone. */
export function toLocalInput(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function nextHalfHour(): Date {
  const d = new Date();
  d.setSeconds(0, 0);
  d.setMinutes(d.getMinutes() < 30 ? 30 : 60);
  return d;
}

export const shortLabel = (label: string) => label.split(",").slice(0, 2).join(",");
