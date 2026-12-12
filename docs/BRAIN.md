# The Brain: your Notion notes in 3D

The Brain section (`/brain`) draws every Notion page R.U.B.A.I can read as a
neuron inside a 3D brain:

- each **top-level page** of your workspace is a **lobe** with its own colour
  (up to 8; the smallest groups are gathered in "Loose notes");
- **links** come from the page tree (a page inside another), from **mentions**
  and links to other pages, and from **database relations**;
- the size of a neuron grows with its number of links.

It talks to the Notion API directly, with a read-only Notion connection. No Claude
request is made, so it costs no tokens.

## Connect Notion (two minutes)

You need to be an owner of the Notion workspace.

1. In Notion, open **Settings**, then **Connections**, turn on **Developer mode**
   and choose **New connection** (older workspaces: **New integration** on
   [notion.so/profile/integrations](https://www.notion.so/profile/integrations)).
   Name it `R.U.B.A.I` and pick **API token**.
2. In its **Configuration** tab, leave only **Read content** on (R.U.B.A.I never
   writes through it), then copy the **API token**.
3. In the `.env` file of R.U.B.A.I, add:

   ```
   RUBAI_NOTION_TOKEN=ntn_xxxxxxxxxxxxxxxx
   ```

   then restart R.U.B.A.I. The token stays on your computer: `.env` is never
   committed.
4. **Share your pages** with the connection, or it sees nothing: in its
   **Content access** tab choose **Edit access** and tick your top-level pages,
   or open a page in Notion, click **•••**, **Connections**, **Add connection**
   and pick R.U.B.A.I. Sub-pages are included.

Open the Brain: the first sync starts by itself. If no page is shared yet, the
Brain says so and names the connection and workspace it reached.

## Syncing

- Notion allows about 3 requests per second, so the first sync reads about
  2 to 3 pages per second (a few minutes for a big workspace). The progress
  shows under the counters.
- The result is kept in `~/.rubai/notion_brain.json`. The next time, the Brain
  opens at once from this cache.
- **Sync Notion** (top right) reads Notion again. Only pages edited since the
  last sync are re-read, so it is much faster.
- Notion's search does not always list every sub-page, so R.U.B.A.I also walks
  the tree: the sub-pages and databases found inside each page, and the rows of
  each database.
- For each page, R.U.B.A.I reads its first blocks (and a few levels inside
  toggles and columns) to find mentions and a short excerpt. Very long pages
  are only read in part.

## Troubleshooting

| What you see | What to do |
|---|---|
| "Notion refused the token" | The token in `.env` is wrong or was refreshed: copy it again and restart. |
| "No page is shared with R.U.B.A.I yet" | The token works but the connection has no page: step 4 above, then **Sync again**. A page shared a few seconds ago can take a moment to show up. |
| "may not read content" | Turn on **Read content** in the connection's Configuration tab. |
| A page is missing | Share it (or a page above it) with the connection, then sync. |
| Black screen with a message about WebGL | Turn on hardware acceleration in the browser settings. |
