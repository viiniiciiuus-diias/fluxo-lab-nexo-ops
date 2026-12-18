# Nexo Ops · billing, freight and logistics systems

> **Fluxo Lab** is my portfolio. **Nexo Ops** is the demo version: a faithful copy of systems I built and run in production in the billing department of a
> Brazilian distributor. The company (*Nexo Ops Distribuidora*), customers, tax IDs (CNPJ), carriers, people and
> numbers are all **fictional**. Same code; the data is generated on the fly.

**Start here:** https://viiniiciiuus-diias.github.io/fluxo-lab-nexo-ops/ (one page, opens instantly).

**Live demo (fictional data, "Entrar como visitante" button):** portal https://portal-nexo-ops.onrender.com (user `admin.demo`,
password `NexoOps#Portfolio2026`) · billing https://nexo-ops-faturamento.streamlit.app ·
freight https://nexo-ops-fretes.streamlit.app (free tiers: first visit may take a minute to wake up).

![Portal](docs/prints/02_portal_inicio.png)

| System | What it does | Stack |
| --- | --- | --- |
| `analise_faturamento` | Reads Brazilian e-invoice XMLs (NF-e), cancellations, voided ranges, correction letters, order PDFs; builds a SQLite database and dashboards (revenue, sales, regions, data health, order-to-invoice flow, order release, product mix with ABC curve, cancellations, customer returns, receivables, customer credit quality and a cross-filtering analytics hub) | Python, pandas, SQLite, Streamlit, Plotly |
| `frete_analytics` | Freight quotes (message builder, responses, follow-ups), quote analysis, freight spreadsheet updater, delivery manifests, proof-of-delivery photos, delivery scheduling, carrier incidents | Python, pandas, SQLite, Streamlit, openpyxl, python-docx |
| `portal` | Single entry point: login, role-based page permissions, tamper-evident audit log (HMAC chain), optional TOTP 2FA, a command-center home page, per-user color themes shared with the dashboards, a top module menu and a **3D warehouse map** (stock entry by boxes) | Flask, waitress, three.js |
| `renomeador_notas` | Watches the download folder and renames/files invoices, XMLs, bank slips and orders by their content; splits batch-printed invoice and bank-slip PDFs into one file per invoice | Python, watchdog, PyMuPDF |

## Run it

Python 3.14. Windows: double-click `iniciar_demo.bat`. Linux/Mac: `./iniciar_demo.sh`.
Portal http://localhost:8600 · Billing http://localhost:8601 · Freight http://localhost:8602.
Demo users `admin.demo`, `faturamento.demo`, `logistica.demo`, `estoque.demo`, `financeiro.demo`,
`consulta.demo`, password `NexoOps#Portfolio2026`.

## Highlights

- Source files are read-only; every file is fingerprinted (SHA-256) so the importer (runs every 5 minutes)
  never processes a document twice.
- Orders and invoices share no number: they are matched by customer tax ID + amount + date, checked against
  product codes, with human review when the match is not exact.
- The official freight spreadsheet is written through Excel itself (xlwings) because openpyxl would destroy its
  pivot tables; only empty cells are written, after a preview.
- Portal security: scrypt passwords, lockout, idle/absolute session timeouts, CSRF, `__Host-` cookies, strict
  CSP, TOTP, HMAC-chained audit log; dashboards listen on 127.0.0.1 only behind Caddy `forward_auth`.
- 681 automated tests plus a smoke test that opens all 33 dashboard pages (`demo/conferir_telas.py`).
- `demo/gerar_dados.py` creates a fake network share (≈2,100 NF-e XMLs over 12 months, PDFs, spreadsheets) and runs
  the system's **own importer**, so the database looks exactly like production.

Details (in Portuguese) in [README.md](README.md). MIT license.
