# KEGE infrastructure monitoring

Prometheus scrapes the VPS host, Docker containers, PostgreSQL, NGINX, Alloy,
Loki, and Grafana every 15 seconds. Metrics are retained for 15 days with a
2 GB storage cap. Prometheus and exporters are internal to the Compose network;
Grafana remains the only published monitoring UI.

In Grafana, open the **KEGE** folder:

- **KEGE — сервер и контейнеры**: host CPU, RAM, disk, load, container CPU/RAM/network, restarts, scrape health, and active NGINX connections.
- **KEGE — PostgreSQL**: exporter health, connections vs configured limit, transactions, cache hit ratio, deadlocks, temporary files, locks, and database reads.
- **KEGE — HTTP запросы и задержки**: request rate, HTTP 5xx/499 counts, NGINX p95 request time, slow requests, and upstream errors.
- **KEGE — логи**: error and warning totals, error trends by service, filtered error streams, and all logs. Alloy extracts severity from application JSON, PostgreSQL text logs, and NGINX error logs.

The four current dashboards cover server and containers, PostgreSQL, HTTP requests, and logs. They are provisioned from `monitoring/grafana/dashboards`; use the provisioned Loki (`loki`) and Prometheus (`prometheus`) datasource UIDs.

NGINX access logs are structured JSON and include request time, upstream
response time, upstream status, HTTP status, URL, and user agent. This makes
slow or reset requests searchable in Loki even when the backend has no error.

Host/container metrics use node-exporter and cAdvisor. cAdvisor requires
privileged access and read-only mounts of host process, system, and Docker
metadata. PostgreSQL metrics use the configured database user. To add the new
monitoring services or update dashboards after pulling changes:

```sh
docker compose -f docker-compose.prod.yml pull prometheus node-exporter cadvisor postgres-exporter nginx-exporter
docker compose -f docker-compose.prod.yml up -d --build
```

Useful Prometheus checks in Grafana Explore:

```promql
up
sum by (name) (rate(container_cpu_usage_seconds_total{name=~".*kege_.*"}[5m]))
sum by (state) (pg_stat_activity_count)
```
