# Loopback Shared Sandbox runbook

Use the standalone `FinResolve/infra/docker-compose.zalopay-shared.yml` with Docker Compose v2. Use a new private env file outside Git, readable only by the owner. Set distinct randomly generated values for `ZLP_DEMO_DB_PASSWORD`, `ZLP_DEMO_AUTH_SECRET`, `ZLP_DEMO_READ_KEY`, and `ZLP_DEMO_MERCHANT_PASSWORD`. Set `ZLP_DEMO_KEY1` to the published request key of app 2554 from the [official start page](https://developers.zalopay.vn/v2/start/). Use only this env with this Compose file.

```bash
compose=(docker compose --env-file "$ZLP_PRIVATE_ENV" -f FinResolve/infra/docker-compose.zalopay-shared.yml)
"${compose[@]}" config --quiet
"${compose[@]}" --parallel 2 up -d --build --wait commerce-api commerce-web finresolve-read
"${compose[@]}" ps
```

Open FinShop at `http://localhost:3112`, Merchant Center at `/merchant`, Commerce API at `http://localhost:8112/readyz` and the isolated FinResolve read view at `http://localhost:3002/shared-sandbox`. The database has no published port. The FinResolve view accepts the synthetic local payment ID and obtains read-only evidence server-side. The Merchant Center uses the isolated merchant password.

1. Leave the isolated worker stopped for the Merchant path. Add a synthetic item to the existing cart and use the ZaloPay Shared Sandbox checkout option. Use only the card listed in the [Sandbox instructions](https://docs.zalopay.vn/vi/docs/developer-tools/test-instructions/testing/) and stop if the checkout requests real funding or an unsupported instrument.
2. Wait for the Query time shown in FinShop. Select **Truy vấn Sandbox** in Merchant Center. Use **Lịch sử Query** to verify the actor. The browser return is a read of local status. Stock and order confirmation await the worker.
3. Start the isolated worker and verify order status and once-only reservation consumption. A second test payment can use automatic Query. An independent unpaid order should expire and release its reservation. The first checkpoint is at the original 15-minute deadline. Retries are bounded and use the same references.

```bash
"${compose[@]}" up -d --no-build commerce-worker
"${compose[@]}" logs --tail=60 commerce-worker
"${compose[@]}" stop
```

Stopping retains the project volumes. Keep this project separate from Competition, the dual-provider profile and the tunnel. No shared event delivery, callback gateway, refund, production or real fulfillment. To roll back, stop this project and keep its DB on the current schema. A downgrade that would lose stored credential scope is rejected.
