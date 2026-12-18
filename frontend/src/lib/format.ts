/** Backend datetimes are naive UTC (SYSUTCDATETIME) serialized without an offset. */
export function parseUtc(iso: string): Date {
  const hasZone = /([zZ]|[+-]\d\d:?\d\d)$/.test(iso);
  return new Date(hasZone ? iso : `${iso}Z`);
}

const dateTimeFmt = new Intl.DateTimeFormat("en-US", {
  month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit",
});

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = parseUtc(iso);
  return Number.isNaN(d.getTime()) ? iso : dateTimeFmt.format(d);
}
