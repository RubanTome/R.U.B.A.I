# The Brain: your Notion notes in 3D

The Brain section (`/brain`) draws every Notion page R.U.B.A.I can read as a
neuron inside a 3D brain:

- each **top-level page** of your workspace is a **lobe** with its own colour
  (up to 8; the smallest groups are gathered in "Loose notes");
- **links** come from the page tree (a page inside another), from **mentions**
  and links to other pages, and from **database relations**;
- the size of a neuron grows with its number of links.

It talks to the Notion API directly, with a read-only integration. No Claude
request is made, so it costs no tokens.

## Connect Notion (two minutes)

1. Open [notion.so/profile/integrations](https://www.notion.so/profile/integrations)
   and choose **New integration**. Name it `R.U.B.A.I`, pick your workspace and
   keep the type **Internal**.
2. In **Capabilities**, leave only **Read content** on (R.U.B.A.I never writes
   through it). Save, then copy the **Internal integration secret**.
3. In the `.env` file of R.U.B.A.I, add:

   ```
   RUBAI_NOTION_TOKEN=ntn_xxxxxxxxxxxxxxxx
   ```

   then restart R.U.B.A.I. The secret stays on your computer: `.env` is never
   committed.
4. Choose what it may read: in the integration's **Access** tab, select your
   top-level pages, or open a page in Notion, click **•••** then
   **Connections** and add R.U.B.A.I. Sub-pages are included.

Open the Brain: the first sync starts by itself.

## Syncing

- Notion allows about 3 requests per second, so the first sync reads about
  2 to 3 pages per second (a few minutes for a big workspace). The progress
  shows under the counters.
- The result is kept in `~/.rubai/notion_brain.json`. The next time, the Brain
  opens at once from this cache.
- **Sync Notion** (top right) reads Notion again. Only pages edited since the
  last sync are re-read, so it is much faster.
- For each page, R.U.B.A.I reads its first blocks (and one level inside
  toggles and columns) to find mentions and a short excerpt. Very long pages
  are only read in part.

## Troubleshooting

| What you see | What to do |
|---|---|
| "Notion refused the token" | The secret in `.env` is wrong or was regenerated: copy it again and restart. |
| "No notes yet" | The integration has no access to any page: step 4 above. |
| A page is missing | Give the integration access to it (or to a page above it), then sync. |
| Black screen with a message about WebGL | Turn on hardware acceleration in the browser settings. |
