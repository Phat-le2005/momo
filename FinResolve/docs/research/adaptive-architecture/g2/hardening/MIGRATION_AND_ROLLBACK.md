# Migration and rollback

0023 is additive. It preserves charged counters when a Case is deleted and closes old unstarted reservations. The simulator subject hash remains unchanged and cache contract v2 avoids replaying historical unattested envelopes. Source tests cover old simulator charge continuity.

Revert to compatibility mode by disabling the three G2 flags while keeping the schema. Downgrade deletes detached consumer links to restore the old foreign-key contract. The verification used synthetic databases only.
