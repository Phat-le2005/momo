# Historical reference pricing sensitivity

The G0 fixture observed a partial Gemini 3.6 Flash response with 110 input tokens, 40 candidate tokens and total 180, while thought and cache fields were absent. The former projection reported USD 0.0000405 at the historical rates. Reapplying the public Standard rate needs assumptions about cache and unexplained usage. The dated complete fixture in `test_g1_usage.py` supplies both fields explicitly and is a separate reference calculation. It cannot be applied to historical responses as observed metering.

The 17.0.1 historical costs, missing attempts, frozen benchmark inputs and Oracle artifacts retain their original results. Neither actual invoice amounts nor missing component counts were backfilled.
