# Offline context comparison

[Raw comparison pairs](context_pairs.json) come from `python -m scripts.g2_controlled_benchmark` in the backend. The five synthetic inputs retain 16 of 16 expected top-level fields, including two ambiguous candidates and nested unknown refund status. They preserve explicit null when supplied by the fixture and raise the typed overflow at a deliberately tiny cap.

The bytes and conservative local bounds compare legacy per-payload compaction against the semantic packet, including packet metadata. These measurements cover projection size. They do not measure provider usage, diagnosis quality or model savings. Whole-prompt, locked-case and wider missing-policy scenarios remain open.
