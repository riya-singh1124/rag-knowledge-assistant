# Deploying the live demo (free hosting)

This guide puts the app online at a public URL for your portfolio, on free tiers:

| Part | Host | Free-tier catch |
|---|---|---|
| Next.js frontend | **Vercel** (Hobby) | 4.5 MB request-body limit, so the demo caps uploads at 4 MB |
| Django API | **Render** (Free web service) | Sleeps after 15 min idle, so the first visit takes up to ~1 min to wake |
| PostgreSQL + pgvector | **Neon** (Free) | 1 GB storage; compute scales to zero when idle |

```
Visitor ──► Vercel (Next.js + /api/backend proxy, holds API key) ──► Render (Django) ──► Neon (Postgres + pgvector)
                                                                        └──► OpenAI / Claude
```

Hosting is free. Your only running cost is model usage, which `DAILY_BUDGET_USD` caps (default $0.50/day). With `gpt-4o-mini`, a question costs roughly a few hundredths of a cent, so $0.50 covers hundreds of questions a day.

Plan for about 30–45 minutes the first time.

---

## 0. Before you start

You need:
- A GitHub account.
- An **OpenAI API key**, used for embeddings and the default chat model.
- *(Optional)* an **Anthropic API key** to enable Claude in the model picker.

**Set a hard monthly spend limit in your OpenAI (and Anthropic) billing settings.** This is a backstop on top of the app's own daily cap. The site is public, so assume people will use it.

> **Zero-cost option:** set `EMBEDDING_PROVIDER=local`, `LLM_PROVIDER=local`, `ENABLED_LLM_PROVIDERS=local`, `MIN_SIMILARITY=0.1`, `CHUNK_SIZE_TOKENS=150` and `CHUNK_OVERLAP_TOKENS=30` on Render, and skip the API keys. The offline embedder matches on keywords, so it works better with smaller chunks. Everything works offline, with extractive answers instead of LLM-written ones. That's fine for showing the architecture, but less impressive than real LLM answers.

## 1. Push the code to GitHub

From the unzipped project folder:

```bash
git init
git add .
git commit -m "RAG Knowledge Assistant"
# Create an empty repo on github.com (no README), then:
git branch -M main
git remote add origin https://github.com/<your-username>/rag-knowledge-assistant.git
git push -u origin main
```

Check that `.env` is **not** in the repo. `.gitignore` excludes it, but confirm on GitHub. Make the repo **public** if you want recruiters to read the code.

## 2. Create the database (Neon)

1. Sign up at **neon.com** and create a project.
   - **Region:** pick the one closest to your Render region. Render's default is Oregon, so choose *AWS US West 2 (Oregon)*. Use Singapore on both if your audience is mainly in Asia.
2. Open **Connect**, select **Direct connection** (turn connection pooling **off**), and copy the connection string. It looks like:
   ```
   postgresql://neondb_owner:•••@ep-xxxx.us-west-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require
   ```
   Keep it private. You don't need to enable pgvector by hand, because the app's first migration runs `CREATE EXTENSION vector` and builds the HNSW index.

## 3. Deploy the API (Render)

1. Sign up at **render.com** with GitHub.
2. **New → Blueprint**, pick your repository. Render reads `render.yaml` from the repo root.
3. Fill in the values it asks for:
   - `DATABASE_URL`: the Neon string from step 2
   - `OPENAI_API_KEY`: your key
   - `ANTHROPIC_API_KEY`: your key, or leave empty
4. Click **Apply** / **Deploy**. The first build takes a few minutes. On start, it migrates the database and indexes the three sample documents in `backend/seed_data/`.
5. When it's live, note your URL (e.g. `https://rag-assistant-api.onrender.com`) and open:
   - `…/api/ping/` should return `{"status":"ok"}`
   - `…/api/health/` should show `"database": true` and a `pgvector` version
6. In the service's **Environment** tab, reveal and copy the generated **`API_KEY`**. You'll need it in the next step.

> Every other endpoint now requires that key, so only your Vercel frontend can call the API.

## 4. Deploy the frontend (Vercel)

1. Sign up at **vercel.com** with GitHub → **Add New → Project** → import the same repo.
2. Set **Root Directory** to `frontend`. Vercel detects Next.js automatically.
3. Add **Environment Variables**:
   | Name | Value |
   |---|---|
   | `BACKEND_URL` | your Render URL, e.g. `https://rag-assistant-api.onrender.com` (no trailing slash) |
   | `BACKEND_API_KEY` | the `API_KEY` you copied from Render |
4. **Deploy.** You'll get a URL like `https://rag-knowledge-assistant.vercel.app`.

Both variables are server-side only (no `NEXT_PUBLIC_` prefix), so the key never reaches the browser.

## 5. Check it works

Open your Vercel URL and run through this list:

- [ ] On a cold start, a "Waking up the API server…" banner appears, then the three sample documents load, marked *Sample*.
- [ ] Click an example question. You should get an answer with `[1]` citation chips, and clicking one opens the source passage.
- [ ] "What is the capital of France?" should return **No relevant context**. This shows the assistant refuses to answer outside its documents.
- [ ] Upload a small `.md` or `.pdf` and ask about it.
- [ ] The **Observability** tab shows the queries, with latency, tokens and cost.
- [ ] Switch the model to Claude, if you added the key.

## 6. Add it to your portfolio

Use the **Vercel URL** as the live link, and the GitHub repo as the code link. A blurb you can adapt:

> **RAG Knowledge Assistant** · [Live demo](https://your-app.vercel.app) · [Code](https://github.com/you/rag-knowledge-assistant)
> Ask questions answered only from indexed documents, with verified citations. Next.js/TypeScript frontend, Django REST + PostgreSQL/pgvector backend, OpenAI and Claude. Every query logs latency per stage, token cost and failure mode to a live observability dashboard.
> *Free hosting: the first load may take ~1 minute while the server wakes up.*

Tips:
- Add a screenshot or a short GIF of a cited answer and the Observability page. Many people won't wait for a cold start.
- Ask a few questions yourself after deploying so the Observability page has data.

---

## Optional extras

**Avoid cold starts.** Add a GitHub repository variable `BACKEND_PING_URL` = `https://<your-render-url>/api/ping/` (*Settings → Secrets and variables → Actions → Variables*). The included `keep-warm.yml` workflow then pings every 10 minutes. `/api/ping/` doesn't touch the database, so Neon still sleeps. One always-on service uses about 744 of Render's 750 free hours a month. GitHub pauses scheduled workflows in repos with no activity for 60 days.

**Custom domain.** In Vercel: *Project → Settings → Domains*.

**Admin panel.** Set `DJANGO_SUPERUSER_USERNAME`, `DJANGO_SUPERUSER_EMAIL` and `DJANGO_SUPERUSER_PASSWORD` on Render. The start script creates that user, and `/admin/` on the Render URL then lets you browse documents, query logs and daily spend.

**Tune the demo** (Render → Environment, then redeploy):

| Variable | Default | Effect |
|---|---|---|
| `DAILY_BUDGET_USD` | 0.50 | Model spend allowed per UTC day; afterwards the API returns `budget_exceeded` |
| `ALLOW_UPLOADS` | true | `false` limits visitors to the sample documents |
| `MAX_DOCUMENTS` | 20 | Max visitor uploads kept at once |
| `VISITOR_DOC_TTL_HOURS` | 24 | Visitor uploads older than this are deleted |
| `THROTTLE_QUERY` / `THROTTLE_UPLOAD` | 10/min, 3/min | Per-visitor rate limits |

To add your own pinned sample documents, put `.md`, `.txt` or `.pdf` files in `backend/seed_data/` and push.

**Updating.** Pushing to `main` redeploys both Render and Vercel automatically.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Frontend says "The API server is unreachable" | Check `BACKEND_URL` on Vercel (https, no trailing slash) and that the Render service is live |
| Errors with `unauthorized` | `BACKEND_API_KEY` on Vercel doesn't match `API_KEY` on Render; redeploy Vercel after changing env vars |
| Render deploy fails at `migrate` | Wrong `DATABASE_URL`; use Neon's **direct** (non-pooled) string, including `?sslmode=require` |
| Render log: `seed_demo … provider_not_configured` | `OPENAI_API_KEY` missing; add it and redeploy (samples index on next start) |
| `400 Bad Request` from Render | Hostname not allowed; `DJANGO_ALLOWED_HOSTS` must include `.onrender.com` (or your custom domain) |
| Upload fails with 413 | File over the 4.5 MB Vercel body limit; keep `MAX_UPLOAD_BYTES` at 4000000 |
| Every answer says "no relevant context" | With `local` embeddings, use `MIN_SIMILARITY=0.1` and `CHUNK_SIZE_TOKENS=150` (chunk size applies to newly indexed docs, so start with a fresh database) |
| `budget_exceeded` | Daily cap reached; raise `DAILY_BUDGET_USD` or wait for the UTC day to roll over |

Render's **Logs** tab shows the structured JSON logs (`rag.query.completed`, `rag.ingest.failed`, …) with request ids. These match the request id shown under each answer in the UI.
