# Evidence and read admission decisions

- Use additive PostgreSQL tables for attempts, consumer links and refresh tickets. Case evidence is still a Case projection and keeps its EVD IDs and cascade behavior.
- Share only exact, versioned simulator order observations. Other simulator reads can consume shared budget without creating cache entries. Commerce HTTP stays on its accepted bound connector path.
- Derive the subject from the existing G1 resolver after validating the Case, active session, stored source and world epoch. Read keys include scope, grants, arguments, version and contract revision.
- Take the subject transaction lock and commit logical admission first. Take a session-level flight lock, then physical slots, then commit the started attempt. Release flight and slot locks after result capture. Use no G1 inference locks in this path.
- Stage TIMEOUT and ERROR as failure. A read that returns after its guard or a material version changes is audit-only. A same-key active flight cannot spawn another physical read while its lock is held.
- Keep financial verification on the existing independent paths. Cache and follower evidence cannot stand in for physical current-run provenance. Existing EVD history and G1 receipts are preserved by migration.
