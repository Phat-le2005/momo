# BENCHMARK V2 GOLD & REPRODUCIBILITY AUDIT REPORT

## 1. Bit-for-Bit Reproducibility Check
- **Command:** `bench.py generate --out _v2_repro_tmp` & `bench.py validate --data _v2_repro_tmp`
- **Expected Data ID:** `9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358`
- **Observed Data ID:** `9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358` (**EXACT MATCH**)
- **Validated Counts:** `600` tasks, `10,000` background orders, `300` root groups, `50` templates, `90` structural logic signatures, `510` repeated logic signature instances, `263` exact request duplicates, `234` counterfactual groups with decision flip, splits `300 / 100 / 200`, `15,116` assertions passed, `0` failures.

## 2. Quality & Structural Findings (Audited Honestly)
1. **Amount & Version Split Leakage (Disclosed in V2 Card):** V2 assigns fixed amounts/versions to splits (`199999/200000/200001` v1-3 -> dev; `300001` v4 -> val; `600000/999999` v5-6 -> locked). Thus V2 measures shared-template context shift, NOT IID or novel-family generalization. V3 addresses this with `open_world_challenge` held-out mechanisms.
2. **Repeated Signatures vs Distinct Business Scenarios:** Only `90` of `600` tasks have unique structural logic signatures (`510` are financial/version context variants or paired counterfactuals). V3 tracks distinct root groups and structural signatures explicitly.
3. **Human Validation Status:** All 30 readable gold fixtures and 600 tasks in V2 are `SCRIPT_VALIDATED` (`HUMAN_REVIEW_PENDING`); **0** are marked `HUMAN_VALIDATED`.
4. **External Source Limitations Inherited:** MoMo docs (HTTP 403) and Olist raw CSV remain `SOURCE_UNAVAILABLE`; V2 financial rules remain synthetic Product Contract assumptions.
