export type ConsoleSessionSource = "guardian" | "mission-control";

/** Select an existing authorized context without merging or overwriting its capabilities. */
export function selectConsoleSession(
  requestedSource: string | null,
  guardianToken: string | null,
  missionToken: string | null,
): { source: ConsoleSessionSource; token: string | null } {
  const source = requestedSource === "guardian" || requestedSource === "mission-control"
    ? requestedSource
    : missionToken ? "mission-control" : "guardian";
  return { source, token: source === "guardian" ? guardianToken : missionToken };
}
